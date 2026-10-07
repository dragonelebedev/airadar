"""LV numura zīmju OCR (CRNN + CTC, ONNX uz onnxruntime CPU).

Inference daļa – bez torch atkarības. Ievade: numura zīmes izgriezums (BGR), izvade: teksts ar
Latvijas gramatikas ierobežotu dekodēšanu, kalibrēta secības ticamība, ticamība katram simbolam un
labākais neierobežotais nolasījums. `fuse()` apvieno fast-alpr un LV OCR rezultātus PlateReader vajadzībām.

Priekšapstrāde (`preprocess`) ir kopīga apmācībai un inferencei – tās maiņa prasa modeļa pārapmācību.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path

import cv2
import numpy as np

from ..legal import plates as lvplates

log = logging.getLogger("radar.lvocr")

CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"   # klase 0 = CTC tukšais simbols, i+1 = CHARSET[i]
IMG_H, IMG_W = 32, 128
TWO_ROW_ASPECT = 2.0                               # w/h zem šī → divrindu zīme (motocikli, kvadrātveida)
PREPROC_VERSION = "lvocr-pre-1"
LETTERS = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
DIGITS = set("0123456789")

# Stingrās veidnes: (nosaukums, burtu skaits sākumā, ciparu skaita diapazons)
TEMPLATES = (("standard", 2, (1, 4)), ("trailer", 1, (3, 4)))


# ---------------------------------------------------------------- priekšapstrāde
def to_input_gray(crop: np.ndarray) -> np.ndarray:
    """BGR/pelēktoņu izgriezums → uint8 [32, 128]. Divrindu zīmes (w/h < 2) sadala augšējā un
    apakšējā pusē un saliek blakus vienā rindā (CTC lasa no kreisās uz labo)."""
    g = crop if crop.ndim == 2 else cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    h, w = g.shape[:2]
    if h < 2 or w < 2:
        raise ValueError("pārāk mazs izgriezums")
    if w / h < TWO_ROW_ASPECT:
        top = g[: max(1, int(round(h * 0.56)))]
        bot = g[min(h - 1, int(round(h * 0.44))):]
        return np.hstack([cv2.resize(top, (IMG_W // 2, IMG_H), interpolation=cv2.INTER_AREA),
                          cv2.resize(bot, (IMG_W // 2, IMG_H), interpolation=cv2.INTER_AREA)])
    interp = cv2.INTER_AREA if w > IMG_W else cv2.INTER_CUBIC
    return cv2.resize(g, (IMG_W, IMG_H), interpolation=interp)


def standardize(g: np.ndarray) -> np.ndarray:
    """uint8 [32,128] → float32 [1,32,128]: (x − vidējais) / (std + 8). Tas pats tiek darīts apmācībā."""
    g = g.astype(np.float32)
    return ((g - g.mean()) / (g.std() + 8.0))[None]


def preprocess(crop: np.ndarray) -> np.ndarray:
    """Izgriezums → modeļa ievade float32 [1, 32, 128]."""
    return standardize(to_input_gray(crop))


# ---------------------------------------------------------------- CTC dekodēšana
def _softmax(z: np.ndarray, temperature: float = 1.0) -> np.ndarray:
    z = z / max(1e-3, float(temperature))
    z = z - z.max(-1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(-1, keepdims=True)


def _allowed(template, pos: int, ch: str) -> bool:
    if template is None:
        return True
    _, n_letters, (dmin, dmax) = template
    if pos < n_letters:
        return ch in LETTERS
    return ch in DIGITS and pos < n_letters + dmax


def _complete(template, text: str) -> bool:
    if template is None:
        return len(text) > 0
    _, n_letters, (dmin, dmax) = template
    return n_letters + dmin <= len(text) <= n_letters + dmax


def beam_search(probs: np.ndarray, beam: int = 8, template=None, prune: float = 1e-3,
                top_k: int = 5) -> list[tuple[str, float]]:
    """CTC prefiksu stara meklēšana (varbūtību telpā). `template` ierobežo, kurš simbols drīkst būt
    kurā pozīcijā. Atgriež [(teksts, P(teksts|x))] dilstošā secībā (tikai pabeigtas veidnes)."""
    T, C = probs.shape
    beams: dict[str, list[float]] = {"": [1.0, 0.0]}   # prefikss → [P_beidzas_ar_blank, P_beidzas_ar_simbolu]
    for t in range(T):
        p = probs[t]
        top = np.argpartition(-p, top_k)[:top_k] if C > top_k else np.arange(C)
        cand = [int(c) for c in top if c != 0 and p[c] > prune]
        nb: dict[str, list[float]] = {}
        pb_ = float(p[0])
        for pre, (b, nbk) in beams.items():
            tot = b + nbk
            e = nb.setdefault(pre, [0.0, 0.0])
            e[0] += tot * pb_                                   # tukšais simbols
            if pre:
                last = CHARSET.index(pre[-1]) + 1
                e[1] += nbk * float(p[last])                    # atkārtots simbols bez tukšā
            for c in cand:
                ch = CHARSET[c - 1]
                pc = float(p[c])
                if pre and c == last:
                    if not _allowed(template, len(pre), ch):
                        continue
                    ne = nb.setdefault(pre + ch, [0.0, 0.0])
                    ne[1] += b * pc                             # tas pats simbols pēc tukšā → jauns simbols
                else:
                    if not _allowed(template, len(pre), ch):
                        continue
                    ne = nb.setdefault(pre + ch, [0.0, 0.0])
                    ne[1] += tot * pc
        beams = dict(sorted(nb.items(), key=lambda kv: -(kv[1][0] + kv[1][1]))[:beam])
    out = [(k, v[0] + v[1]) for k, v in beams.items() if _complete(template, k)]
    out.sort(key=lambda kv: -kv[1])
    return out


def char_confidences(probs: np.ndarray, text: str) -> list[float]:
    """Viterbi piespiedu izlīdzināšana: katram simbolam – maksimālā varbūtība tā izlīdzinātajos kadros."""
    if not text:
        return []
    T = probs.shape[0]
    lab = [0]
    for ch in text:
        lab += [CHARSET.index(ch) + 1, 0]
    S = len(lab)
    lp = np.log(probs + 1e-12)
    NEG = -1e30
    dp = np.full((T, S), NEG)
    bp = np.zeros((T, S), np.int16)
    dp[0, 0] = lp[0, lab[0]]
    if S > 1:
        dp[0, 1] = lp[0, lab[1]]
    lab_a = np.array(lab)
    skip_ok = np.zeros(S, bool)
    for s in range(2, S):
        skip_ok[s] = lab[s] != 0 and lab[s] != lab[s - 2]
    for t in range(1, T):
        prev = dp[t - 1]
        c0 = prev
        c1 = np.concatenate([[NEG], prev[:-1]])
        c2 = np.where(skip_ok, np.concatenate([[NEG, NEG], prev[:-2]]), NEG)
        stack = np.stack([c0, c1, c2])
        arg = stack.argmax(0)
        dp[t] = stack.max(0) + lp[t, lab_a]
        bp[t] = arg
    s = S - 1 if S == 1 or dp[T - 1, S - 1] >= dp[T - 1, S - 2] else S - 2
    path = [s]
    for t in range(T - 1, 0, -1):
        s = s - int(bp[t, s])
        path.append(s)
    path.reverse()
    conf = [0.0] * len(text)
    for t, s in enumerate(path):
        if lab[s] != 0:
            k = (s - 1) // 2
            conf[k] = max(conf[k], float(probs[t, lab[s]]))
    return [round(c, 4) for c in conf]


def decode(logits: np.ndarray, temperature: float = 1.0, beam: int = 8, margin: float = 0.05) -> dict:
    """Gramatikas ierobežota dekodēšana. Stingrā veidne (AB-1234 / A-123) tiek izvēlēta, ja tās
    varbūtība ≥ margin × brīvās dekodēšanas labākā varbūtība (LV formāti a priori daudz biežāki)."""
    probs = _softmax(np.asarray(logits, np.float32), temperature)
    free = beam_search(probs, beam)
    f_text, f_p = free[0] if free else ("", 0.0)
    best_t, best_p, best_kind = "", 0.0, ""
    for tpl in TEMPLATES:
        r = beam_search(probs, beam, tpl)
        if r and r[0][1] > best_p:
            best_t, best_p, best_kind = r[0][0], r[0][1], tpl[0]
    if best_t and (best_t == f_text or best_p >= margin * f_p):
        text, p, mode = best_t, best_p, "strict"
    else:
        text, p, mode = f_text, f_p, "free"
    info = lvplates.parse(text)
    return {"text": text, "conf": round(float(min(1.0, p)), 4), "chars": char_confidences(probs, text),
            "free_text": f_text, "free_conf": round(float(min(1.0, f_p)), 4), "mode": mode,
            "kind": info.kind if info.text == text else "unknown",
            "valid": bool(info.valid and info.text == text), "display": info.display if info.text == text else text}


# ---------------------------------------------------------------- ONNX inference
class LVOCR:
    """LV OCR inference. Viens ONNX sesijas objekts, droša lietošana no vairākiem pavedieniem."""

    def __init__(self, onnx_path: str | Path, meta_path: str | Path | None = None, threads: int = 1):
        self.ok = False
        self.path = Path(onnx_path)
        self.meta: dict = {}
        self.temperature = 1.0
        self._lock = threading.Lock()
        try:
            import onnxruntime as ort
            mp = Path(meta_path) if meta_path else self.path.with_suffix(".json")
            if mp.exists():
                self.meta = json.loads(mp.read_text(encoding="utf-8"))
                if self.meta.get("charset", CHARSET) != CHARSET or self.meta.get("preproc", PREPROC_VERSION) != PREPROC_VERSION:
                    raise ValueError("modeļa rakstzīmju kopa/priekšapstrāde nesakrīt ar šo versiju")
                self.temperature = float(self.meta.get("temperature", 1.0))
            so = ort.SessionOptions()
            so.intra_op_num_threads = max(1, int(threads))
            so.inter_op_num_threads = 1
            so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            self.sess = ort.InferenceSession(str(self.path), so, providers=["CPUExecutionProvider"])
            self.inp = self.sess.get_inputs()[0].name
            self.ok = True
            log.info("LV OCR ielādēts: %s (T=%.2f)", self.path.name, self.temperature)
        except Exception as e:
            log.error("LV OCR nav pieejams (%s): %s", self.path, e)

    def logits(self, crops: list[np.ndarray]) -> np.ndarray:
        x = np.stack([preprocess(c) for c in crops]).astype(np.float32)
        with self._lock:
            return self.sess.run(None, {self.inp: x})[0]

    def read(self, crop: np.ndarray) -> dict | None:
        """Atgriež {text, conf, chars, free_text, free_conf, mode, kind, valid, display, ms} vai None."""
        if not self.ok or crop is None or crop.size == 0 or min(crop.shape[:2]) < 4:
            return None
        t0 = time.perf_counter()
        try:
            lg = self.logits([crop])[0]
        except Exception as e:  # pragma: no cover
            log.debug("LV OCR kļūda: %s", e)
            return None
        r = decode(lg, self.temperature)
        r["ms"] = round((time.perf_counter() - t0) * 1000, 2)
        return r

    def read_batch(self, crops: list[np.ndarray]) -> list[dict | None]:
        ok_idx = [i for i, c in enumerate(crops) if c is not None and c.size and min(c.shape[:2]) >= 4]
        out: list[dict | None] = [None] * len(crops)
        if not self.ok or not ok_idx:
            return out
        lg = self.logits([crops[i] for i in ok_idx])
        for k, i in enumerate(ok_idx):
            out[i] = decode(lg[k], self.temperature)
        return out


# ---------------------------------------------------------------- apvienošana ar fast-alpr
def _norm_read(r) -> tuple[str, float]:
    if r is None:
        return "", 0.0
    if isinstance(r, dict):
        return lvplates.clean(r.get("text", "")), float(r.get("conf", 0.0) or 0.0)
    return lvplates.clean(r[0]), float(r[1] or 0.0)


def _lv_valid(text: str) -> bool:
    if not text:
        return False
    p = lvplates.parse(text)
    return bool(p.valid and p.text == text)


def fuse(fast_alpr_reads, lvocr_read: dict | None, alpr_calibration: float = 1.0) -> dict:
    """Apvieno fast-alpr nolasījumus [(teksts, ticamība, rāmis) | {text, conf}] ar LV OCR rezultātu.

    Noteikumi: (1) teksti sakrīt → ticamība 1-(1-c1)(1-c2); (2) tikai viens atbilst LV gramatikai bez
    korekcijas → tas; (3) abi derīgi, bet atšķiras → augstākā kalibrētā ticamība × 0,6 (nesaskaņa);
    (4) neviens nav derīgs → augstākā ticamība × 0,5. `alternatives` – abi lasījumi pierādījumiem.
    `alpr_calibration` – pakāpe fast-alpr ticamībai (c**k), kas to pietuvina faktiskajai precizitātei."""
    best_a = max((r for r in (fast_alpr_reads or []) if _norm_read(r)[0]), key=lambda r: _norm_read(r)[1], default=None)
    ta, ca = _norm_read(best_a)
    ca = float(ca) ** float(alpr_calibration) if ca > 0 else 0.0
    tl, cl = (lvplates.clean(lvocr_read.get("text", "")), float(lvocr_read.get("conf", 0.0))) if lvocr_read else ("", 0.0)
    va, vl = _lv_valid(ta), _lv_valid(tl)
    alts = []
    if ta:
        alts.append({"reader": "fast_alpr", "text": ta, "conf": round(ca, 4), "lv_valid": va})
    if tl:
        alts.append({"reader": "lvocr", "text": tl, "conf": round(cl, 4), "lv_valid": vl,
                     "chars": lvocr_read.get("chars"), "free_text": lvocr_read.get("free_text"),
                     "mode": lvocr_read.get("mode")})
    if not ta and not tl:
        return {"text": "", "conf": 0.0, "source": "none", "agree": False, "alternatives": alts}
    if ta and tl and ta == tl:
        return {"text": ta, "conf": round(1 - (1 - ca) * (1 - cl), 4), "source": "agree", "agree": True,
                "alternatives": alts}
    if not tl or not ta:
        text, conf, src, valid = (ta, ca, "fast_alpr", va) if ta else (tl, cl, "lvocr", vl)
        return {"text": text, "conf": round(conf * (1.0 if valid else 0.5), 4), "source": src, "agree": False,
                "alternatives": alts}
    if va != vl:
        text, conf, src = (ta, ca, "fast_alpr") if va else (tl, cl, "lvocr")
        return {"text": text, "conf": round(conf * 0.8, 4), "source": src, "agree": False, "alternatives": alts}
    text, conf, src = (ta, ca, "fast_alpr") if ca >= cl else (tl, cl, "lvocr")
    return {"text": text, "conf": round(conf * (0.6 if va else 0.5), 4), "source": src, "agree": False,
            "alternatives": alts}


def benchmark(model: LVOCR, n: int = 200) -> dict:
    """Latentuma mērījums (ms/izgriezums, tikai CPU) uz nejaušiem izgriezumiem 30×140."""
    rng = np.random.default_rng(0)
    crop = (rng.random((30, 140, 3)) * 255).astype(np.uint8)
    for _ in range(10):
        model.read(crop)
    ts = []
    for _ in range(n):
        t0 = time.perf_counter()
        model.read(crop)
        ts.append((time.perf_counter() - t0) * 1000)
    ts.sort()
    return {"p50_ms": round(ts[len(ts) // 2], 3), "p95_ms": round(ts[int(len(ts) * 0.95)], 3),
            "mean_ms": round(sum(ts) / len(ts), 3)}

