"""Kompakts CRNN modelis LV numuru OCR (CNN → BiLSTM → CTC), ~0,54 M parametru, ~75 M MAC.

Ievade [N, 1, 32, 128] (sk. radar.vision.lvocr.preprocess), izvade [N, 32, 37] logits
(klase 0 – CTC tukšais simbols). Arhitektūra izvēlēta pēc latentuma mērījumiem: ONNX opset 17,
~2,3 ms uz 1 CPU pavediena (noslogotā sistēmā), kas iekļaujas < 3 ms budžetā kopā ar dekodēšanu.
"""
from __future__ import annotations

import torch
from torch import nn

from ..vision.lvocr import CHARSET, IMG_H, IMG_W

N_CLASSES = len(CHARSET) + 1


def _cbr(cin: int, cout: int, k=3, p=1) -> list[nn.Module]:
    return [nn.Conv2d(cin, cout, k, padding=p, bias=False), nn.BatchNorm2d(cout), nn.ReLU(inplace=True)]


class CRNN(nn.Module):
    def __init__(self, n_classes: int = N_CLASSES, hidden: int = 112, dropout: float = 0.1):
        super().__init__()
        self.cnn = nn.Sequential(
            *_cbr(1, 32), nn.MaxPool2d(2, 2),                                # 16×64
            *_cbr(32, 48), nn.MaxPool2d(2, 2),                               # 8×32
            *_cbr(48, 96), nn.MaxPool2d((2, 1), (2, 1)),                     # 4×32
            *_cbr(96, 160), nn.MaxPool2d((2, 1), (2, 1)),                    # 2×32
            *_cbr(160, 192, k=(2, 1), p=0),                                  # 1×32
        )
        self.drop = nn.Dropout(dropout)
        self.rnn = nn.LSTM(192, hidden, num_layers=1, bidirectional=True, batch_first=True)
        self.fc = nn.Linear(hidden * 2, n_classes)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        f = self.cnn(x)                    # N, 192, 1, 32
        f = f.squeeze(2).permute(0, 2, 1)  # N, 32, 192
        f, _ = self.rnn(self.drop(f))
        return self.fc(f)                  # N, T=32, C


def encode_targets(texts: list[str]) -> tuple[torch.Tensor, torch.Tensor]:
    idx = {c: i + 1 for i, c in enumerate(CHARSET)}
    flat = [idx[c] for t in texts for c in t]
    return torch.tensor(flat, dtype=torch.long), torch.tensor([len(t) for t in texts], dtype=torch.long)


def greedy_decode(logits: torch.Tensor) -> list[str]:
    best = logits.argmax(-1).cpu().numpy()
    out = []
    for row in best:
        s, prev = [], 0
        for c in row:
            if c != prev and c != 0:
                s.append(CHARSET[c - 1])
            prev = c
        out.append("".join(s))
    return out


def export_onnx(model: CRNN, path, opset: int = 17) -> None:
    """ONNX eksports ar dinamisku partijas izmēru."""
    model = model.eval().float().cpu()
    dummy = torch.zeros(1, 1, IMG_H, IMG_W)
    kw = dict(input_names=["image"], output_names=["logits"], opset_version=opset,
              dynamic_axes={"image": {0: "n"}, "logits": {0: "n"}})
    try:
        torch.onnx.export(model, dummy, str(path), dynamo=False, **kw)
    except TypeError:  # vecākas torch versijas bez `dynamo` parametra
        torch.onnx.export(model, dummy, str(path), **kw)
