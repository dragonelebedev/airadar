"""Apmācības datu vācējs no tiešraides kamerām.

Karstā ceļa āķi (`offer_frame`, `offer_plate`) ir lēti un nekad nebloķē kameras ciklu: lēmums par
izlasi tiek pieņemts dažās mikrosekundēs, izvēlētais kadrs nonāk ierobežotā rindā, un visu smago
darbu (pHash dublikāti, aizmiglošana, JPEG, JSON, indekss, kvota) veic atsevišķs pavediens.
Rinda pilna → kadrs tiek atmests.

Izlases politika katrai kamerai:
  * laika izlase – 1 kadrs ik `frame_interval_s` sekundes;
  * aktīvā mācīšanās – ārpuskārtas "grūtie" piemēri (ne biežāk kā `hard_interval_s`): neskaidra
    detektora ticamība, klases maiņa viena trajektorijā, OCR lasītāju nesaskaņa, nakts/vājš apgaismojums,
    retas klases.

Privātums (VDAR): dati ir personas dati (numuri, cilvēki) – piekļuve tikai administratoram, glabāšanas
termiņš, kvota, personu sejas/silueti aizmiglojas pirms saglabāšanas; mērķis aprakstīts DATA_CARD.md.
"""
from __future__ import annotations

import logging
import queue
import threading
import time
from collections import Counter, deque
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from ..legal import plates as lvplates
from .common import (TRAINING_DEFAULTS, VEHICLE_CLASSES, StateFileError, datasets_dir, label_classes, luma,
                     phash, hamming, read_state_json, safe_id, write_bytes_atomic, write_json_atomic)
from .dataset import RIGA, DatasetStore

log = logging.getLogger("radar.training.collector")

_EDITABLE = {  # lauki, ko administrators var mainīt no saskarnes, un to tipi/robežas
    "enabled": bool, "default_camera_enabled": bool, "frame_interval_s": (float, 0.5, 3600),
    "hard_interval_s": (float, 0.2, 3600), "hard_threshold": (float, 0.0, 1.0), "night_luma": (float, 0, 255),
    "plate_interval_s": (float, 0.1, 3600), "plate_per_track": (int, 0, 20), "dedup_hamming": (int, 0, 32),
    "queue_size": (int, 1, 256), "max_side": (int, 0, 8192), "jpeg_quality": (int, 50, 100),
    "quota_gb": (float, 0.1, 10000), "retention_days": (float, 1, 3650),
    "verified_retention_days": (float, 1, 3650), "blur_persons": ("faces", "full", "none"),
    "blur_plates_in_frames": bool, "include_vru": bool, "pseudo_min_conf": (float, 0.05, 0.99),
    "ocr_pseudo_min_conf": (float, 0.05, 0.999), "eval_min_verified": (int, 0, 100000),
    "job_priority": ("below_normal", "normal"),
}


def _det_tuple(d):
    """models.Det | dict | tuple → (track_id, cls, conf, (x1,y1,x2,y2))."""
    if hasattr(d, "box"):
        return d.track_id, d.cls, float(d.conf), d.box
    if isinstance(d, dict):
        return d.get("track_id"), d.get("cls"), float(d.get("conf", 1.0)), d.get("box") or d.get("xyxy")
    return d[0], d[1], float(d[2]), d[3]


def _reads_norm(reads) -> list[dict]:
    out = []
    for r in reads or []:
        if isinstance(r, dict):
            t, c, src = r.get("text"), r.get("conf"), r.get("reader", "")
        else:
            t, c = r[0], r[1]
            src = r[2] if len(r) > 2 and isinstance(r[2], str) else "fast_alpr"
        if t:
            out.append({"text": str(t)[:16], "conf": round(float(c or 0), 4), "reader": src or "fast_alpr"})
    return out


def merge_config(system_cfg: dict | None, overrides: dict | None) -> dict:
    cfg = {**TRAINING_DEFAULTS, **((system_cfg or {}).get("training") or {})}
    for k, v in (overrides or {}).items():
        if k == "cameras" and isinstance(v, dict):
            cfg["cameras"] = {**(cfg.get("cameras") or {}), **v}
        else:
            cfg[k] = v
    return cfg


class Collector:
    def __init__(self):
        self.cfg: dict = dict(TRAINING_DEFAULTS)
        self.base: Path | None = None
        self.store: DatasetStore | None = None
        self.enabled = False
        self.source = "live"
        self.split_cfg: dict | None = None
        self.stats: Counter = Counter()
        self._q: queue.Queue = queue.Queue(maxsize=16)
        self._last: dict = {}
        self._last_hard: dict = {}
        self._last_plate: dict = {}
        self._plate_n: dict = {}
        self._tracks: dict = {}
        self._luma: dict = {}
        self._hashes: dict = {}
        self._rare: set = set()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._busy = threading.Event()
        self._lock = threading.Lock()
        self._last_maint = 0.0
        self._saved_since_quota = 0
        self._saved_ok: tuple | None = None   # (bāze, pēdējais derīgais collector.json saturs)

    # ================================================================ konfigurācija
    def _read_saved(self, base: Path) -> dict:
        """collector.json → dict; nav faila → {}; bojāts → StateFileError."""
        saved = read_state_json(datasets_dir(base) / "collector.json", {})
        if saved is None:
            return {}
        if not isinstance(saved, dict):
            raise StateFileError("collector.json: negaidīta struktūra")
        return saved

    def configure(self, system_cfg: dict | None, data_dir=None, source: str = "live",
                  overrides: dict | None = None) -> "Collector":
        """Izsauc Manager startā (un bootstrap skripts). Droši izsaukt atkārtoti."""
        base = Path(data_dir or (system_cfg or {}).get("system", {}).get("data_dir") or ".")
        with self._lock:
            self.base = base
            self._system_cfg = system_cfg or {}
            try:
                saved = self._read_saved(base)
                self._saved_ok = (base, saved)
            except StateFileError as e:
                # bojāts fails NEDRĪKST ieslēgt vākšanu visās kamerās (noklusējumi) – pēdējais derīgais vai izslēgts
                if self._saved_ok and self._saved_ok[0] == base:
                    saved = self._saved_ok[1]
                    log.error("%s – izmantoju pēdējo derīgo vācēja konfigurāciju", e)
                else:
                    saved = {"enabled": False}
                    log.error("%s – apmācības datu vākšana izslēgta, līdz fails tiek izlabots", e)
            self.cfg = merge_config(system_cfg, {**saved, **(overrides or {})})
            self.source = source
            if self.store is None or self.store.root != datasets_dir(base):
                self.store = DatasetStore(base, self.cfg)
            else:
                self.store.tcfg = self.cfg
            if self._q.maxsize != int(self.cfg["queue_size"]) and self._q.empty():
                self._q = queue.Queue(maxsize=int(self.cfg["queue_size"]))
            self.enabled = bool(self.cfg.get("enabled", True))
            self._refresh_rare()
            self.write_data_card()
            if self._thread is None or not self._thread.is_alive():
                self._stop.clear()
                self._thread = threading.Thread(target=self._worker, name="train-collector", daemon=True)
                self._thread.start()
        log.info("Apmācības datu vākšana %s (%s)", "ieslēgta" if self.enabled else "izslēgta", base)
        return self

    def update_config(self, patch: dict) -> dict:
        """Administratora izmaiņas (validētas) → <data>/datasets/collector.json."""
        if self.base is None:
            raise RuntimeError("vācējs nav konfigurēts")
        try:
            saved = dict(self._read_saved(self.base))
        except StateFileError as e:   # nepārrakstām bojātu failu ar daļēju saturu
            raise StateFileError(f"{e} – izlabojiet vai dzēsiet failu") from None
        for k, v in (patch or {}).items():
            if k == "cameras":
                if not isinstance(v, dict):
                    raise ValueError("cameras: jābūt objektam")
                cams = dict(saved.get("cameras") or {})
                for cid, cv in v.items():
                    if not isinstance(cv, dict) or not isinstance(cv.get("enabled"), bool):
                        raise ValueError("cameras.<id>.enabled: jābūt true/false")
                    cams[safe_id(cid)] = {"enabled": cv["enabled"]}
                saved["cameras"] = cams
                continue
            spec = _EDITABLE.get(k)
            if spec is None:
                raise ValueError(f"lauku nevar mainīt: {k}")
            if spec is bool:
                if not isinstance(v, bool):
                    raise ValueError(f"{k}: jābūt true/false")
            elif isinstance(spec, tuple) and isinstance(spec[0], str):
                if v not in spec:
                    raise ValueError(f"{k}: atļauts {', '.join(spec)}")
            else:
                typ, lo, hi = spec
                try:
                    v = typ(v)
                except (TypeError, ValueError):
                    raise ValueError(f"{k}: nederīga vērtība") from None
                if not (lo <= v <= hi):
                    raise ValueError(f"{k}: robežās {lo}–{hi}")
            saved[k] = v
        write_json_atomic(datasets_dir(self.base) / "collector.json", saved)
        self.configure(self._system_cfg, self.base, self.source)
        return self.public_config()

    def public_config(self) -> dict:
        c = {k: self.cfg.get(k) for k in _EDITABLE}
        c["cameras"] = self.cfg.get("cameras") or {}
        c["extra_classes"] = self.cfg.get("extra_classes") or []
        c["label_classes"] = label_classes(self.cfg)
        c["split_block_s"] = self.cfg.get("split_block_s")
        c["val_fraction"] = self.cfg.get("val_fraction")
        c["purpose"] = self.cfg.get("purpose")
        return c

    def camera_enabled(self, cam_id: str) -> bool:
        cams = self.cfg.get("cameras") or {}
        for key in (safe_id(cam_id), cam_id):   # saskarne glabā ar safe_id atslēgu, system.yaml – ar oriģinālo
            c = cams.get(key)
            if c is not None and "enabled" in c:
                return bool(c["enabled"])
        return bool(self.cfg.get("default_camera_enabled", True))

    def runtime(self) -> dict:
        return {"enabled": self.enabled, "queue": self._q.qsize(), "queue_max": self._q.maxsize,
                "stats": dict(self.stats), "rare_classes": sorted(self._rare)}

    def shutdown(self, timeout: float = 5.0):
        self.flush(timeout)
        self._stop.set()

    def flush(self, timeout: float = 30.0) -> bool:
        """Gaida, līdz rinda iztukšota (bootstrap, testi)."""
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout:
            if self._q.empty() and not self._busy.is_set():
                return True
            time.sleep(0.02)
        return False

    # ================================================================ karstais ceļš
    def offer_frame(self, cam_id: str, frame: np.ndarray, dets, t: float | None = None,
                    wall: float | None = None) -> bool:
        """Izsauc pēc detekcijas katrā kadrā. Atgriež True, ja kadrs ielikts rindā saglabāšanai."""
        if not self.enabled or frame is None or self.store is None:
            return False
        try:
            if not self.camera_enabled(cam_id):
                return False
            cfg = self.cfg
            t = time.monotonic() if t is None else float(t)
            self.stats["offered"] += 1
            dl = [_det_tuple(d) for d in dets or []]
            score, reasons = self._hardness(cam_id, frame, dl, t)
            due = t - self._last.get(cam_id, -1e18) >= float(cfg["frame_interval_s"])
            if not due:
                if score < float(cfg["hard_threshold"]):
                    return False
                if t - self._last_hard.get(cam_id, -1e18) < float(cfg["hard_interval_s"]):
                    return False
            item = ("frame", cam_id, frame.copy(), dl, t, time.time() if wall is None else float(wall),
                    score, reasons)
            try:
                self._q.put_nowait(item)
            except queue.Full:
                self.stats["dropped_full"] += 1
                return False
            if due:
                self._last[cam_id] = t
            self._last_hard[cam_id] = t
            self.stats["queued_frames"] += 1
            return True
        except Exception as e:  # pragma: no cover – āķis nedrīkst apturēt kameru
            self.stats["errors"] += 1
            log.debug("offer_frame: %s", e)
            return False

    def offer_plate(self, cam_id: str, vehicle_crop: np.ndarray, plate_box, reads, voted_text: str = "",
                    voted_conf: float = 0.0, track_id=None, t: float | None = None,
                    wall: float | None = None, vehicle_cls: str | None = None) -> bool:
        """Izsauc pēc ANPR nolasījuma (ANPR pavedienā). plate_box – izgrieztā attēla koordinātās."""
        if not self.enabled or vehicle_crop is None or plate_box is None or self.store is None:
            return False
        try:
            if not self.camera_enabled(cam_id) or getattr(vehicle_crop, "size", 0) == 0:
                return False
            cfg = self.cfg
            t = time.monotonic() if t is None else float(t)
            key = (cam_id, track_id)
            if track_id is not None and self._plate_n.get(key, 0) >= int(cfg["plate_per_track"]):
                return False
            rn = _reads_norm(reads)
            texts = {lvplates.clean(r["text"]) for r in rn if r["text"]}
            reasons = []
            if len(texts) > 1:
                reasons.append("ocr_disagree")
            vt = lvplates.clean(voted_text or "")
            if vt and texts and vt not in texts:
                reasons.append("vote_disagree")
            best = max((r["conf"] for r in rn), default=0.0)
            if best < 0.6 or (voted_conf and voted_conf < 0.6):
                reasons.append("low_ocr_conf")
            hard = bool(reasons)
            if not hard and t - self._last_plate.get(cam_id, -1e18) < float(cfg["plate_interval_s"]):
                return False
            item = ("plate", cam_id, vehicle_crop.copy(), [float(v) for v in plate_box], rn, vt,
                    float(voted_conf or 0), track_id, t, time.time() if wall is None else float(wall), reasons,
                    vehicle_cls)
            try:
                self._q.put_nowait(item)
            except queue.Full:
                self.stats["dropped_full"] += 1
                return False
            self._last_plate[cam_id] = t
            if track_id is not None:
                self._plate_n[key] = self._plate_n.get(key, 0) + 1
                if len(self._plate_n) > 5000:
                    self._plate_n.clear()
            self.stats["queued_plates"] += 1
            return True
        except Exception as e:  # pragma: no cover
            self.stats["errors"] += 1
            log.debug("offer_plate: %s", e)
            return False

    def _hardness(self, cam_id: str, frame, dl, t: float) -> tuple[float, list]:
        """Nenoteiktības novērtējums 0..1 no lētām pazīmēm (bez attēla apstrādes)."""
        cfg = self.cfg
        lo, hi = cfg["ambiguous_conf"]
        parts, reasons = [], []
        amb = sum(1 for _, c, p, _ in dl if c in VEHICLE_CLASSES and lo <= p < hi)
        if amb:
            parts.append(min(0.6, 0.3 * amb))
            reasons.append("low_conf")
        tr = self._tracks.setdefault(cam_id, {})
        flip = False
        for tid, c, p, _ in dl:
            if tid is None or c not in VEHICLE_CLASSES:
                continue
            e = tr.get(tid)
            if e is None:
                e = tr[tid] = [{}, t]
            e[0][c] = e[0].get(c, 0) + 1
            e[1] = t
            if len(e[0]) > 1 and sorted(e[0].values())[-2] >= 2:
                flip = True
        if flip:
            parts.append(0.6)
            reasons.append("class_flip")
        if len(tr) > 400:
            for k in [k for k, v in tr.items() if t - v[1] > 30]:
                del tr[k]
        if self._rare and any(c in self._rare for _, c, _, _ in dl):
            parts.append(0.5)
            reasons.append("rare_class")
        n = self.stats["offered"]
        if cam_id not in self._luma or n % 25 == 0:
            self._luma[cam_id] = luma(frame, 32)
        if self._luma[cam_id] < float(cfg["night_luma"]):
            parts.append(0.4)
            reasons.append("night")
        s = 1.0
        for p in parts:
            s *= 1.0 - p
        return 1.0 - s, reasons

    # ================================================================ rakstītājs
    def _worker(self):
        while not self._stop.is_set():
            try:
                item = self._q.get(timeout=0.5)
            except queue.Empty:
                self._maintenance()
                continue
            self._busy.set()
            try:
                if item[0] == "frame":
                    self._save_frame(*item[1:])
                else:
                    self._save_plate(*item[1:])
            except Exception:
                self.stats["errors"] += 1
                log.exception("apmācības datu saglabāšana")
            finally:
                self._busy.clear()
            self._maintenance()

    def _dir(self, cam_id: str, wall: float) -> tuple[Path, str]:
        dt = datetime.fromtimestamp(wall, RIGA)
        rel = f"raw/{safe_id(cam_id)}/{dt:%Y-%m-%d}"
        d = self.store.root / rel
        d.mkdir(parents=True, exist_ok=True)
        return d, rel

    def _is_dup(self, cam_id: str, h: int, strict: bool) -> bool:
        lim = int(self.cfg["dedup_hamming"])
        if strict:
            lim = min(lim, 2)
        dq = self._hashes.setdefault(cam_id, deque(maxlen=2000))
        dup = any(hamming(h, o) <= lim for o in dq)
        if not dup:
            dq.append(h)
        return dup

    def _blur(self, img: np.ndarray, boxes: list[dict]):
        mode = self.cfg.get("blur_persons", "faces")
        from ..vision.models import blur_region
        for b in boxes:
            x1, y1, x2, y2 = b["xyxy"]
            if b["cls"] == "person" and mode != "none":
                if mode == "full":
                    blur_region(img, (x1, y1, x2, y2), 31)
                else:  # galvas apgabals: augšējā ~22% rāmja
                    blur_region(img, (x1, y1, x2, y1 + 0.22 * (y2 - y1)), 31)
            elif self.cfg.get("blur_plates_in_frames") and b["cls"] in VEHICLE_CLASSES:
                w, h = x2 - x1, y2 - y1
                blur_region(img, (x1 + 0.2 * w, y1 + 0.55 * h, x2 - 0.2 * w, y2), 31)

    def _save_frame(self, cam_id, frame, dl, t, wall, score, reasons):
        H, W = frame.shape[:2]
        small = cv2.resize(frame, (64, 64), interpolation=cv2.INTER_AREA)
        h = phash(small)
        if self._is_dup(cam_id, h, strict=score >= 0.7):
            self.stats["dedup"] += 1
            return
        lum = luma(frame, 8)
        if lum < float(self.cfg["night_luma"]) and "night" not in reasons:
            reasons = reasons + ["night"]
            score = 1 - (1 - score) * 0.6
        k = 1.0
        ms = int(self.cfg.get("max_side") or 0)
        if ms and max(H, W) > ms:
            k = ms / max(H, W)
            frame = cv2.resize(frame, (int(round(W * k)), int(round(H * k))), interpolation=cv2.INTER_AREA)
        h2, w2 = frame.shape[:2]
        boxes = []
        for tid, c, p, b in dl:
            if c is None or b is None:
                continue
            x1, y1, x2, y2 = [float(v) * k for v in b]
            x1, y1, x2, y2 = max(0.0, x1), max(0.0, y1), min(w2, x2), min(h2, y2)
            if x2 - x1 < 2 or y2 - y1 < 2:
                continue
            boxes.append({"cls": str(c), "conf": round(float(p), 4), "track_id": None if tid is None else int(tid),
                          "xyxy": [round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1)]})
        self._blur(frame, boxes)
        ok, jpg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, int(self.cfg["jpeg_quality"])])
        if not ok:
            return
        d, rel = self._dir(cam_id, wall)
        stem = f"{datetime.fromtimestamp(wall, RIGA):%H%M%S}_{int((wall % 1) * 1000):03d}_f{h & 0xFFFFFF:06x}"
        write_bytes_atomic(d / f"{stem}.jpg", jpg.tobytes())
        meta = {"v": 1, "kind": "frame", "camera": cam_id, "ts": wall, "t": t, "w": w2, "h": h2,
                "orig_size": [W, H], "source": self.source, "priority": round(score, 4), "reasons": reasons,
                "luma": round(lum, 1), "phash": f"{h:016x}", "blur_persons": self.cfg.get("blur_persons"),
                "boxes": boxes, "model": (self._system_cfg.get("system") or {}).get("model")}
        write_json_atomic(d / f"{stem}.json", meta)
        nbytes = len(jpg) + (d / f"{stem}.json").stat().st_size
        allowed = set(label_classes(self.cfg))
        classes = dict(Counter(b["cls"] for b in boxes if b["cls"] in allowed and b["conf"] >= 0.5))
        self.store.add_item(kind="frame", camera=cam_id, ts=wall, path=f"{rel}/{stem}.jpg", nbytes=nbytes,
                            w=w2, h=h2, priority=score, reasons=reasons, classes=classes,
                            phash=f"{h:016x}", source=self.source, split_cfg=self.split_cfg)
        self.stats["saved_frames"] += 1
        self._saved_since_quota += 1

    def _save_plate(self, cam_id, crop, pb, reads, voted_text, voted_conf, track_id, t, wall, reasons, vcls):
        H, W = crop.shape[:2]
        x1, y1, x2, y2 = [int(round(v)) for v in pb]
        x1, y1, x2, y2 = max(0, x1), max(0, y1), min(W, x2), min(H, y2)
        if x2 - x1 < 6 or y2 - y1 < 3:
            return
        pc = crop[y1:y2, x1:x2]
        h = phash(cv2.resize(pc, (64, 32), interpolation=cv2.INTER_AREA))
        if self._is_dup(f"plate:{cam_id}", h, strict=True):
            self.stats["dedup"] += 1
            return
        # Pseidoiezīme: šī izgriezuma labākais nolasījums; uzticama tikai, ja sakrīt ar daudzkadru balsojumu
        best = max(reads, key=lambda r: r["conf"], default=None)
        ptext = lvplates.clean(best["text"]) if best else ""
        pconf = float(best["conf"]) if best else 0.0
        if voted_text:
            if ptext == voted_text:
                pconf = max(pconf, min(0.99, voted_conf + 0.1))
            else:
                pconf *= 0.5
        lum = luma(pc, 2)
        if lum < float(self.cfg["night_luma"]):
            reasons = reasons + ["night"]
        score = min(1.0, 0.25 + 0.25 * len(reasons) + 0.5 * (1 - pconf))
        d, rel = self._dir(cam_id, wall)
        stem = f"{datetime.fromtimestamp(wall, RIGA):%H%M%S}_{int((wall % 1) * 1000):03d}_p{h & 0xFFFFFF:06x}"
        ok, jpg = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 95])
        ok2, png = cv2.imencode(".png", pc)
        if not (ok and ok2):
            return
        write_bytes_atomic(d / f"{stem}.jpg", jpg.tobytes())
        write_bytes_atomic(d / f"{stem}_plate.png", png.tobytes())
        info = lvplates.parse(ptext) if ptext else None
        meta = {"v": 1, "kind": "plate", "camera": cam_id, "ts": wall, "t": t, "w": W, "h": H,
                "source": self.source, "track_id": track_id, "vehicle_cls": vcls,
                "plate_box": [x1, y1, x2, y2], "reads": reads,
                "voted": {"text": voted_text, "conf": round(voted_conf, 4)},
                "pseudo_text": ptext, "pseudo_conf": round(pconf, 4),
                "lv": {"display": info.display, "kind": info.kind, "valid": info.valid} if info else None,
                "priority": round(score, 4), "reasons": reasons, "luma": round(lum, 1), "phash": f"{h:016x}"}
        write_json_atomic(d / f"{stem}.json", meta)
        nbytes = len(jpg) + len(png) + (d / f"{stem}.json").stat().st_size
        self.store.add_item(kind="plate", camera=cam_id, ts=wall, path=f"{rel}/{stem}.jpg", nbytes=nbytes, w=W, h=H,
                            priority=score, reasons=reasons, plate_text=ptext or None, plate_conf=round(pconf, 4),
                            phash=f"{h:016x}", source=self.source, split_cfg=self.split_cfg)
        self.stats["saved_plates"] += 1
        self._saved_since_quota += 1

    # ================================================================ apkope
    def _refresh_rare(self):
        try:
            cc = self.store.class_counts() if self.store else Counter()
            top = max([cc.get(c, 0) for c in VEHICLE_CLASSES] + [1])
            self._rare = {c for c in VEHICLE_CLASSES if cc.get(c, 0) < 0.1 * top} if top >= 50 else \
                {"motorcycle", "bus"}
        except Exception:  # pragma: no cover
            self._rare = set()

    def _maintenance(self, force: bool = False):
        now = time.time()
        if not force and self._saved_since_quota < 50 and now - self._last_maint < 600:
            return
        self._last_maint = now
        self._saved_since_quota = 0
        try:
            n1 = self.store.purge_retention(float(self.cfg["retention_days"]),
                                            float(self.cfg["verified_retention_days"]), now)
            n2 = self.store.evict_to_quota(int(float(self.cfg["quota_gb"]) * 1e9))
            if n1 or n2:
                self.stats["evicted"] += n1 + n2
                log.info("Apmācības dati: dzēsti %d (termiņš) + %d (kvota)", n1, n2)
            # eksporti satur cietās saites/kopijas – bez šī dzēstie kadri paliktu diskā
            n3 = self.store.purge_exports(float(self.cfg["retention_days"]), now)
            if n3:
                log.info("Apmācības dati: dzēsti %d novecojuši eksporti", n3)
            self._refresh_rare()
        except Exception:  # pragma: no cover
            log.exception("apmācības datu apkope")

    # ================================================================ datu karte
    def write_data_card(self):
        if self.base is None:
            return
        c = self.cfg
        cams = ", ".join(f"{k}={'ieslēgta' if v.get('enabled') else 'izslēgta'}"
                         for k, v in sorted((c.get("cameras") or {}).items())) or "visas (noklusējums)"
        txt = f"""# DATA CARD — AI RADAR apmācības dati

Ģenerēts automātiski: {datetime.now(RIGA):%Y-%m-%d %H:%M} (mainās līdz ar vācēja konfigurāciju).

## Mērķis (VDAR 5. panta 1. punkta b) apakšpunkts)
{c.get('purpose')}
Dati netiek izmantoti pārkāpumu konstatēšanai, personu identificēšanai vai profilēšanai; tie kalpo tikai
atpazīšanas modeļu (transportlīdzekļi, numura zīmes, numura OCR) apmācībai un kvalitātes mērīšanai.

## Datu kategorijas
- Satiksmes kadri (JPEG, garākā mala ≤ {c.get('max_side') or 'oriģināls'} px) ar automātiskām pseidoiezīmēm (YOLO rāmji, klase, ticamība).
- Transportlīdzekļu izgriezumi ar numura zīmes rāmi un OCR kandidātiem (numurs ir personas dati).
- Personas: {'sejas apgabals aizmiglots' if c.get('blur_persons') == 'faces' else ('viss siluets aizmiglots' if c.get('blur_persons') == 'full' else 'NETIEK aizmiglotas')} pirms saglabāšanas; 'person' rāmji paliek kā iezīmes.
- Numuri pilnajos kadros: {'aizmiglota' if c.get('blur_plates_in_frames') else 'netiek aizmigloti (vajadzīgi numura detektora apmācībai)'}.

## Glabāšana un dzēšana
- Nepārbaudīti dati: {c.get('retention_days')} dienas; pārbaudīti (iezīmēti): {c.get('verified_retention_days')} dienas.
- Diska kvota: {c.get('quota_gb')} GB; pārsniedzot dzēš vecākos (vispirms nepārbaudītos).
- Atrašanās vieta: `{datasets_dir(self.base)}` (lokāls serveris, ne mākonis).

## Piekļuve
- Tikai lomai `admin` (iezīmēšana, attēli, eksports, apmācība). `supervisor` redz tikai apkopojošu statistiku.
- Katra pārbaude (pieņemts/labots/noraidīts) tiek reģistrēta ar lietotāju un laiku (`verifications` tabula);
  piekļuve un konfigurācijas izmaiņas – sistēmas audita žurnālā.

## Avoti
- Kameras: {cams}.
- Izlase: 1 kadrs / {c.get('frame_interval_s')} s + grūtie piemēri (aktīvā mācīšanās), dublikāti atmesti (pHash).

## Sadale un novērtēšana
- train/val sadale pa blokiem kamera × {c.get('split_block_s')} s (nevis pa atsevišķiem kadriem), val daļa {c.get('val_fraction')},
  bloku malās {c.get('split_guard_s')} s izslēgtas – lai novērtējums nebūtu pārspīlēts.
- Modeli aktivizē tikai tad, ja tas pārspēj aktīvo modeli uz TĀS PAŠAS kontroles kopas (vai administrators
  piespiedu kārtā ar pamatojumu, kas tiek auditēts).

## Ierobežojumi
- Pseidoiezīmes ir automātiskas un var saturēt kļūdas; galīgajai kvalitātes kontrolei izmanto cilvēka pārbaudītus datus.
- Pirms produktīvas lietošanas nepieciešams DPIA (VDAR 35. pants) un saskaņošana ar DVI.
"""
        try:
            p = datasets_dir(self.base) / "DATA_CARD.md"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(txt, encoding="utf-8")
        except OSError:  # pragma: no cover
            log.warning("DATA_CARD.md nav ierakstāms")


COLLECTOR = Collector()
