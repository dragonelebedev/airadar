"""Kalibrācijas studijas āķi CameraWorker plūsmai (radar/camera.py).

Visi āķi ir lēti (O(1) uz detekciju), nekad nemet izņēmumu kameras pavedienā un degradējas klusi:
- `init(worker)`                  – `worker.traj_log` (pabeigto celiņu trajektorijas automātiskajam ieteikumam);
- `sample(tr, d, W, H, t)`        – celiņa paraugs (laiks, atskaites punkts, rāmis) normalizētās koordinātās;
- `plate_box(tr, ox, oy, box, W, H)` – ANPR numura zīmes rāmis (izgriezuma koord. → normalizēts kadrs);
- `on_finalize(worker, tr, cls)`  – trajektorija → `worker.traj_log` (≤40 punkti);
- `passage_event(worker, tr, cls, speed, wall)` – WebSocket notikums "passage" (bez numura – privātums);
- `cite(worker)`                  – kalibrācijas versija + SHA-256 mērījuma ierakstam (pierādījumi/PDF).
"""
from __future__ import annotations

import logging
from collections import deque

from . import calibration as K

log = logging.getLogger("radar.calib")

TRAJ_LOG_LEN = 600          # pabeigtie celiņi atmiņā (≈ 600 × 3 KB)
TRACK_SAMPLES = 160         # paraugi uz celiņu (izretina līdz 40 pie pabeigšanas)
PLATE_BOXES = 12


def init(worker) -> None:
    try:
        if not isinstance(getattr(worker, "traj_log", None), deque):
            worker.traj_log = deque(maxlen=TRAJ_LOG_LEN)
    except Exception:  # pragma: no cover - āķis nedrīkst apturēt kameru
        log.debug("calib_hooks.init", exc_info=True)


def sample(tr, d, W: int, H: int, t: float) -> None:
    """Viens celiņa paraugs: (t, ref_x, ref_y, x1, y1, x2, y2) normalizēti 0..1."""
    try:
        s = getattr(tr, "_calib_samples", None)
        if s is None:
            s = deque(maxlen=TRACK_SAMPLES)
            tr._calib_samples = s
        x, y = d.ref_point
        x1, y1, x2, y2 = d.box
        s.append((float(t), x / W, y / H, x1 / W, y1 / H, x2 / W, y2 / H))
    except Exception:  # pragma: no cover
        log.debug("calib_hooks.sample", exc_info=True)


def plate_box(tr, ox: float, oy: float, box, W: int, H: int) -> None:
    """ANPR rāmis izgriezuma koordinātās (ox, oy = izgriezuma kreisais augšējais stūris kadrā)."""
    try:
        pb = getattr(tr, "_calib_plates", None)
        if pb is None:
            pb = tr._calib_plates = []
        if len(pb) >= PLATE_BOXES:
            return
        bx1, by1, bx2, by2 = (float(v) for v in box)
        if bx2 - bx1 < 4 or by2 - by1 < 2:
            return
        pb.append([(ox + bx1) / W, (oy + by1) / H, (ox + bx2) / W, (oy + by2) / H])
    except Exception:  # pragma: no cover
        log.debug("calib_hooks.plate_box", exc_info=True)


def on_finalize(worker, tr, cls: str) -> None:
    try:
        tl = getattr(worker, "traj_log", None)
        if tl is None:
            return
        e = K.traj_entry(cls, list(getattr(tr, "_calib_samples", None) or ()),
                         getattr(tr, "_calib_plates", None) or ())
        if e is not None:
            tl.append(e)
    except Exception:  # pragma: no cover
        log.debug("calib_hooks.on_finalize", exc_info=True)


def passage_event(worker, tr, cls: str, speed, wall: float) -> dict:
    """Caurbraukšanas notikums kontrolbraucienam (bez numura zīmes). Saglabā vecās atslēgas
    (kind, camera_id, vclass, speed, ts) un pievieno studijai vajadzīgās."""
    ev = {"kind": "passage", "type": "passage", "camera_id": worker.id, "camera": worker.id, "vclass": cls,
          "cls": cls, "speed": round(speed.kmh, 1) if speed else None, "ts": wall}
    try:
        ev.update({"track": int(tr.id),
                   "sigma": round(float(speed.sigma_kmh), 2) if speed else None,
                   "valid": bool(speed.valid) if speed else False,
                   "reason": (speed.reason if speed else "no_speed") or ""})
        ev.update(cite(worker))
    except Exception:  # pragma: no cover
        log.debug("calib_hooks.passage_event", exc_info=True)
    return ev


def cite(worker) -> dict:
    try:
        c = getattr(worker, "calib", None)
        return c.citation() if c is not None and hasattr(c, "citation") else {}
    except Exception:  # pragma: no cover
        return {}
