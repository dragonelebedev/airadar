"""Neironu tīklu iesaiņojumi: transportlīdzekļu detekcija + izsekošana (YOLO/ByteTrack),
numura zīmju atpazīšana (ANPR), luksofora stāvoklis, krāsa, privātuma aizmiglošana."""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass

import cv2
import numpy as np

log = logging.getLogger("radar.models")

# COCO klases → sistēmas klases
COCO = {0: "person", 1: "bicycle", 2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}
VEHICLES = {"car", "motorcycle", "bus", "truck"}


@dataclass
class Det:
    track_id: int
    cls: str
    conf: float
    box: tuple[float, float, float, float]  # x1, y1, x2, y2 pikseļos

    @property
    def ref_point(self) -> tuple[float, float]:
        """Saskares punkts ar ceļu – rāmja apakšējās malas centrs."""
        x1, y1, x2, y2 = self.box
        return ((x1 + x2) / 2.0, y2)


def pick_device(pref: str = "auto") -> str:
    if pref not in ("auto", None, ""):
        return pref
    try:
        import torch
        if torch.cuda.is_available():
            return "cuda:0"
    except Exception:  # pragma: no cover
        pass
    return "cpu"


class VehicleTracker:
    """YOLO + ByteTrack. Katrai kamerai sava instance (izsekotāja stāvoklis ir kamerai piesaistīts)."""

    def __init__(self, weights: str = "yolo11s.pt", device: str = "auto", imgsz: int = 960,
                 conf: float = 0.3, half: bool = True):
        from ultralytics import YOLO
        self.model = YOLO(weights)
        self.device = pick_device(device)
        self.half = half and self.device.startswith("cuda")
        self.imgsz = imgsz
        self.conf = conf
        log.info("YOLO %s ielādēts uz %s", weights, self.device)

    def __call__(self, frame: np.ndarray) -> list[Det]:
        r = self.model.track(frame, persist=True, classes=list(COCO), conf=self.conf,
                             imgsz=self.imgsz, device=self.device, half=self.half,
                             tracker="bytetrack.yaml", verbose=False)[0]
        out: list[Det] = []
        b = r.boxes
        if b is None or b.id is None:
            return out
        ids = b.id.int().cpu().tolist()
        cls = b.cls.int().cpu().tolist()
        conf = b.conf.cpu().tolist()
        xyxy = b.xyxy.cpu().numpy()
        for i, c, p, bx in zip(ids, cls, conf, xyxy):
            out.append(Det(int(i), COCO.get(int(c), str(c)), float(p), tuple(map(float, bx))))
        return out


class PlateReader:
    """ANPR: numura zīmes detektors + OCR (fast-alpr, ONNX). Koplietots starp kamerām."""

    _lock = threading.Lock()

    def __init__(self, detector_model: str = "yolo-v9-t-384-license-plate-end2end",
                 ocr_model: str = "cct-s-v2-global-model"):
        self.ok = False
        try:
            from fast_alpr import ALPR
            try:
                self.alpr = ALPR(detector_model=detector_model, ocr_model=ocr_model)
            except Exception:
                log.warning("OCR modelis %s nav pieejams, izmantoju noklusējuma", ocr_model)
                self.alpr = ALPR(detector_model=detector_model,
                                 ocr_model="cct-xs-v2-global-model")
            self.ok = True
        except Exception as e:  # pragma: no cover
            log.error("ANPR nav pieejams: %s", e)
        self.lvocr = None
        self._lv_path = None
        self._plate_det = None
        self._pd_path = None
        self._reg_ver = None
        self._refresh_models()

    def _refresh_models(self):
        """Aktīvie apmācītie modeļi no reģistra (lēti; izsauc pirms katra nolasījuma)."""
        try:
            from ..training.registry import REGISTRY
            if REGISTRY.base is None or REGISTRY.version == self._reg_ver:
                return
            self._reg_ver = REGISTRY.version
            p = REGISTRY.active_path("plate_ocr")
            if p and str(p).endswith(".onnx"):
                if p != self._lv_path:
                    from .lvocr import LVOCR
                    rd = LVOCR(p)
                    if rd.ok:
                        self.lvocr, self._lv_path = rd, p
            else:
                self.lvocr, self._lv_path = None, None
            d = REGISTRY.active_path("plate_detector")
            if d and str(d).endswith(".pt"):
                if d != self._pd_path:
                    from ultralytics import YOLO
                    self._plate_det, self._pd_path = YOLO(d), d
            else:
                self._plate_det, self._pd_path = None, None
        except Exception as e:
            log.warning("Apmācīto ANPR modeļu ielāde neizdevās: %s", e)

    def read_ex(self, crop: np.ndarray) -> list[dict]:
        """Kā read(), bet ar apvienošanu un alternatīvām: [{text, conf, box, source, alternatives}]."""
        from . import lvocr as _lv
        self._refresh_models()
        base = self.read(crop)
        if self._plate_det is not None and not base and crop is not None and crop.size:
            with self._lock:
                r = self._plate_det.predict(crop, imgsz=384, conf=0.25, verbose=False)[0]
            if r.boxes is not None and len(r.boxes):
                x1, y1, x2, y2 = (int(v) for v in r.boxes.xyxy[0].tolist())
                base = [("", 0.0, (x1, y1, x2, y2))]
        out = []
        for text, conf, box in base[:1]:
            lv = None
            if self.lvocr is not None:
                x1, y1, x2, y2 = box
                pc = crop[max(0, y1 - 3):y2 + 3, max(0, x1 - 5):x2 + 5]
                lv = self.lvocr.read(pc)
            f = _lv.fuse([(text, conf, box)] if text else [], lv)
            if f.get("text"):
                out.append({**f, "box": box})
        return out

    def read(self, crop: np.ndarray) -> list[tuple[str, float, tuple[int, int, int, int]]]:
        """Atgriež [(teksts, ticamība, plate_box_crop_koordinātās)]."""
        if not self.ok or crop is None or crop.size == 0:
            return []
        h, w = crop.shape[:2]
        scale = 1.0
        if max(h, w) < 480:  # mazus izgriezumus palielinām
            scale = 480 / max(h, w)
            crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        with self._lock:
            try:
                res = self.alpr.predict(crop)
            except Exception as e:
                log.debug("ANPR kļūda: %s", e)
                return []
        out = []
        for r in res or []:
            ocr = getattr(r, "ocr", None)
            if not ocr or not getattr(ocr, "text", None):
                continue
            c = ocr.confidence
            if isinstance(c, (list, tuple, np.ndarray)):
                c = float(np.mean(c)) if len(c) else 0.0
            bb = r.detection.bounding_box
            box = tuple(int(v / scale) for v in (bb.x1, bb.y1, bb.x2, bb.y2))
            det_c = float(getattr(r.detection, "confidence", 1.0) or 1.0)
            out.append((ocr.text, float(c) * (0.5 + 0.5 * det_c), box))
        return out


# ---------------------------------------------------------------------------
# Luksofora stāvoklis no attēla apgabala (ROI)

def traffic_light_state(frame: np.ndarray, roi_px) -> str:
    """'red' | 'yellow' | 'green' | 'unknown' pēc spilgto pikseļu nokrāsas."""
    x, y, w, h = [int(v) for v in roi_px]
    if w <= 2 or h <= 2:
        return "unknown"
    patch = frame[max(0, y):y + h, max(0, x):x + w]
    if patch.size == 0:
        return "unknown"
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    bright = (hsv[..., 2] > 150) & (hsv[..., 1] > 90)
    if bright.sum() < max(4, 0.01 * bright.size):
        return "unknown"
    hue = hsv[..., 0][bright]
    red = np.sum((hue < 10) | (hue > 165))
    yellow = np.sum((hue >= 12) & (hue <= 35))
    green = np.sum((hue >= 45) & (hue <= 95))
    best = max((red, "red"), (yellow, "yellow"), (green, "green"))
    return best[1] if best[0] > 0.3 * bright.sum() else "unknown"


# ---------------------------------------------------------------------------
# Transportlīdzekļa krāsa (salīdzināšanai ar CSDD reģistru – viltotu numuru atklāšana)

_COLORS = {
    "balta": (0, 0, 230), "melna": (0, 0, 30), "pelēka": (0, 0, 128), "sudraba": (0, 0, 180),
    "sarkana": (0, 200, 160), "zila": (115, 180, 140), "zaļa": (60, 160, 120),
    "dzeltena": (28, 200, 200), "brūna": (12, 160, 90), "oranža": (15, 210, 220),
}


def vehicle_color(crop: np.ndarray) -> str:
    if crop is None or crop.size == 0:
        return "nezināma"
    h, w = crop.shape[:2]
    core = crop[int(h * 0.15):int(h * 0.6), int(w * 0.2):int(w * 0.8)]  # virsbūves centrs
    if core.size == 0:
        return "nezināma"
    hsv = cv2.cvtColor(cv2.resize(core, (32, 32)), cv2.COLOR_BGR2HSV).reshape(-1, 3).astype(float)
    hh, s, v = np.median(hsv[:, 0]), np.median(hsv[:, 1]), np.median(hsv[:, 2])
    if s < 45:
        if v > 200:
            return "balta"
        if v < 55:
            return "melna"
        return "sudraba" if v > 150 else "pelēka"
    best, bd = "nezināma", 1e9
    for name, (ch, cs, cv) in _COLORS.items():
        if cs == 0:
            continue
        dh = min(abs(hh - ch), 180 - abs(hh - ch))
        d = dh * 3 + abs(s - cs) * 0.3 + abs(v - cv) * 0.3
        if d < bd:
            best, bd = name, d
    return best


# ---------------------------------------------------------------------------
# Privātums (VDAR/GDPR): personu un citu numuru aizmiglošana pierādījumos

def blur_region(img: np.ndarray, box, k: int = 31):
    x1, y1, x2, y2 = [int(v) for v in box]
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(img.shape[1], x2), min(img.shape[0], y2)
    if x2 - x1 < 2 or y2 - y1 < 2:
        return
    roi = img[y1:y2, x1:x2]
    small = cv2.resize(roi, (max(1, (x2 - x1) // 12), max(1, (y2 - y1) // 12)))
    img[y1:y2, x1:x2] = cv2.resize(small, (x2 - x1, y2 - y1), interpolation=cv2.INTER_NEAREST)


def anonymize(img: np.ndarray, dets: list[Det], keep_track: int | None,
              blur_persons: bool = True, blur_plates: bool = True) -> np.ndarray:
    out = img.copy()
    for d in dets:
        if d.track_id == keep_track:
            continue
        x1, y1, x2, y2 = d.box
        if blur_persons and d.cls in ("person", "bicycle"):
            blur_region(out, d.box)
        elif blur_plates and d.cls in VEHICLES:
            # Numura zīme parasti ir rāmja apakšējā centrālajā daļā
            w, h = x2 - x1, y2 - y1
            blur_region(out, (x1 + 0.2 * w, y1 + 0.55 * h, x2 - 0.2 * w, y2))
    return out
