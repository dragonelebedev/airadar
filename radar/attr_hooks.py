"""TL atribūtu un ReID āķi kameras apstrādei (camera.py → CameraWorker._finalize).

Visi publiskie izsaukumi ir aizsargāti (nekad nemet izņēmumu kameras pavedienā) un lēti:
  * on_finalize() – vienreiz celiņa noslēgumā (nevis katrā kadrā): izmēri, kategorija,
    virsbūve, krāsa (~3–10 ms CPU);
  * classes() – ierobežojuma / soda klase likuma funkcijām (pro reo);
  * on_passage() – tikai izgriezuma kopija un ielikšana rindā; iezīmju izvilkšana, indekss,
    klonu pārbaude un trauksme notiek atsevišķā fona pavedienā (ierobežota rinda).
"""
from __future__ import annotations

import copy
import logging
import queue
import re
import statistics
import threading
import time
from collections import deque
from pathlib import Path

import cv2
import numpy as np

from .vision import attributes as A
from .vision import reid as R

log = logging.getLogger("radar.attributes")

HOOK_DEFAULTS = {
    **A.DEFAULTS,
    "registry_flags": True,     # reģistra kategorijas/krāsas neatbilstības karodziņi
    "max_pending": 64,          # ReID fona rindas garums (pārpildes gadījumā novērojumu izlaiž)
    "crop_max_px": 320,         # ReID izgriezuma garākā mala
    "reid": R.REID_DEFAULTS,
}

TEXT = {
    "plate_clone_suspect": {
        "lv": "Iespējami viltoti (klonēti) numuri: tas pats numurs redzēts uz atšķirīga transportlīdzekļa",
        "ru": "Возможны поддельные (клонированные) номера: тот же номер замечен на другом транспортном средстве",
        "en": "Possible cloned plate: the same plate was seen on a different vehicle",
    },
}

_UID_RE = re.compile(r"[^A-Za-z0-9_.-]")
_STATS: dict[str, deque] = {}
_LOC: dict[str, tuple[float, float]] = {}
_STATE = {"dropped": 0, "processed": 0, "alerts": 0, "errors": 0, "last_purge": 0.0}
_Q: queue.Queue | None = None
_THREAD: threading.Thread | None = None
_LOCK = threading.Lock()


# ------------------------------------------------------------------ konfigurācija
def _merge(base: dict, over: dict | None) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def config(svc_or_cfg) -> dict:
    cfg = svc_or_cfg if isinstance(svc_or_cfg, dict) else getattr(svc_or_cfg, "cfg", {}) or {}
    return _merge(HOOK_DEFAULTS, cfg.get("attributes") or {})


def _retention(svc, c: dict) -> tuple[float, float]:
    priv = (getattr(svc, "cfg", {}) or {}).get("privacy", {})
    rc = c["reid"]
    keep = float(rc.get("retention_hours") or priv.get("passage_retention_hours", 24))
    emb = float(rc.get("emb_retention_hours") or priv.get("section_match_window_hours", 2))
    return keep, min(emb, keep)


# ------------------------------------------------------------------ celiņa noslēgums
def _best_box(tr):
    for d in tr.best_dets or ():
        if getattr(d, "track_id", None) == tr.id:
            return tuple(float(v) for v in d.box)
    if tr.last_det is not None and not tr.best_dets:
        return tuple(float(v) for v in tr.last_det.box)
    return None


def _track_boxes(tr) -> list:
    out = []
    for it in getattr(tr, "boxes", None) or ():
        b = it[1] if len(it) == 2 and hasattr(it[1], "__len__") else it
        if len(b) == 4:
            out.append(tuple(float(v) for v in b))
    return out


def obs_uid(cam_id: str, tr) -> str:
    return _UID_RE.sub("_", f"{cam_id}-{tr.id}-{int(tr.first_wall * 1000)}")


def on_finalize(worker, tr):
    """Aprēķina un piesaista celiņam TL atribūtus (tr.va). Atgriež VehicleAttributes vai None."""
    if getattr(tr, "va_done", False):
        return getattr(tr, "va", None)
    tr.va_done, tr.va = True, None
    try:
        c = config(worker.svc)
        if not c.get("enabled", True) or tr.best_frame is None:
            return None
        box = _best_box(tr)
        if box is None:
            return None
        cal = (worker.cam.get("calibration") or {}) if isinstance(worker.cam, dict) else {}
        va = A.analyze(tr.best_frame, box, calib=getattr(worker, "calib", None),
                       camera_params=A.camera_params_from_config(cal), coco_votes=tr.cls_votes,
                       boxes=_track_boxes(tr), trajectory=list(tr.img_motion), cfg=c)
        tr.va = va
        tr.va_uid = obs_uid(worker.id, tr)
        _STATS.setdefault(worker.id, deque(maxlen=500)).append(va.latency_ms)
        return va
    except Exception as e:
        _STATE["errors"] += 1
        log.warning("[%s] TL atribūti: %s", getattr(worker, "id", "?"), e)
        return None


def classes(worker, tr, coco_cls: str) -> dict:
    """{'limit_class', 'fine_class', 'basis'} – kad atribūti nav droši, paliek COCO klase."""
    try:
        c = config(worker.svc)
        r = A.enforcement_classes(coco_cls, getattr(tr, "va", None), float(c["min_conf"]),
                                  float(c["heavy_min_conf"]), bool(c["lenient_on_doubt"]))
        tr.va_classes = r
        return r
    except Exception as e:  # pragma: no cover
        log.warning("klases noteikšana: %s", e)
        return {"limit_class": coco_cls, "fine_class": coco_cls, "basis": "coco"}


def vehicle_dict(tr) -> dict | None:
    """Pilns apraksts pārkāpuma 'measured.vehicle' laukam (pierādījumu paketē)."""
    va = getattr(tr, "va", None)
    if va is None:
        return None
    try:
        d = va.as_dict()
        d["enforcement"] = getattr(tr, "va_classes", None)
        d["obs"] = getattr(tr, "va_uid", None)
        return d
    except Exception:  # pragma: no cover
        return None


def compact(tr) -> dict | None:
    """Īss kopsavilkums caurbraukšanas notikumam (websocket)."""
    va = getattr(tr, "va", None)
    if va is None:
        return None
    dm = va.dims
    return {"category": va.category, "category_conf": round(va.category_conf, 2),
            "heavy_prob": round(va.heavy_prob, 2), "body": va.body,
            "colour": va.colour.name if va.colour else None,
            "length_m": dm.length_m if dm and dm.measured.get("length") else None,
            "width_m": dm.width_m if dm and dm.measured.get("width") else None,
            "height_m": dm.height_m if dm and dm.measured.get("height") else None}


def colour_name(tr, fallback: str) -> str:
    va = getattr(tr, "va", None)
    if va is None or va.colour is None:
        return fallback
    return va.colour.name


def registry_flags(tr, reg: dict | None, svc=None) -> list[str]:
    """Reģistra datu neatbilstības (tikai karodziņi pārskatītājam, nekad automātisks sods)."""
    try:
        if svc is not None and not config(svc).get("registry_flags", True):
            return []
        return ["registry_" + f for f in A.registry_consistency(getattr(tr, "va", None), reg)]
    except Exception:  # pragma: no cover
        return []


# ------------------------------------------------------------------ ReID (fona pavediens)
def _crop(frame, box, max_px: int):
    c = A._crop(frame, box, 0.04)
    if c is None or c.size == 0:
        return None
    h, w = c.shape[:2]
    k = max_px / max(h, w)
    if k < 1:
        c = cv2.resize(c, (max(1, int(w * k)), max(1, int(h * k))), interpolation=cv2.INTER_AREA)
    return np.ascontiguousarray(c).copy()


def _remember_location(cam: dict):
    loc = (cam or {}).get("location") or {}
    try:
        if loc.get("lat") is not None and loc.get("lon") is not None:
            _LOC[str(cam["id"])] = (float(loc["lat"]), float(loc["lon"]))
    except (TypeError, ValueError, KeyError):
        pass


def on_passage(worker, tr, plate, pconf: float, passage_id: int | None = None, wall: float | None = None):
    """Ieliek ReID rindā (nebloķē). plate – plates.Plate vai None."""
    try:
        svc = worker.svc
        c = config(svc)
        rc = c["reid"]
        if not c.get("enabled", True) or not rc.get("enabled", True):
            return
        va = getattr(tr, "va", None)
        box = _best_box(tr)
        if tr.best_frame is None or box is None:
            return
        crop = _crop(tr.best_frame, box, int(c["crop_max_px"]))
        if crop is None:
            return
        _remember_location(worker.cam)
        ph = None
        if plate is not None and getattr(plate, "valid", False) and getattr(plate, "text", None):
            ph = svc.plate_hash(plate.text)
        job = {"svc": svc, "cam": worker.id, "cam_cfg": worker.cam, "tr_id": tr.id,
               "uid": getattr(tr, "va_uid", None) or obs_uid(worker.id, tr),
               "ts": float(wall or time.time()), "va": va, "crop": crop, "plate_key": ph,
               "plate_display": getattr(plate, "display", None) if ph else None,
               "pconf": float(pconf or 0.0), "passage_id": passage_id, "cfg": c}
        q = _ensure_thread(c)
        try:
            q.put_nowait(job)
        except queue.Full:
            _STATE["dropped"] += 1
    except Exception as e:
        _STATE["errors"] += 1
        log.warning("ReID rinda: %s", e)


def _ensure_thread(c: dict) -> queue.Queue:
    global _Q, _THREAD
    with _LOCK:
        if _Q is None:
            _Q = queue.Queue(maxsize=int(max(4, c.get("max_pending", 64))))
        if _THREAD is None or not _THREAD.is_alive():
            _THREAD = threading.Thread(target=_loop, name="reid", daemon=True)
            _THREAD.start()
    return _Q


def _loop():
    svc_seen = None
    while True:
        try:
            job = _Q.get(timeout=30)
        except queue.Empty:
            job = None
        jobs = [job] if job else []
        while job and len(jobs) < 16:
            try:
                jobs.append(_Q.get_nowait())
            except queue.Empty:
                break
        if jobs:
            svc_seen = jobs[0]["svc"]
            try:
                _process(jobs)
            except Exception as e:  # pragma: no cover
                _STATE["errors"] += 1
                log.warning("ReID apstrāde: %s", e)
        if svc_seen is not None and time.time() - _STATE["last_purge"] > 60:
            _STATE["last_purge"] = time.time()
            purge(svc_seen)


def _section_cams(svc) -> set:
    out = set()
    for s in getattr(svc, "sections", None) or []:
        out.update(x for x in (s.get("entry_camera"), s.get("exit_camera")) if x)
    return out


def _process(jobs: list[dict]):
    c = jobs[0]["cfg"]
    emb = R.get_embedder(c["reid"])
    vecs, kind = emb.embed([j["crop"] for j in jobs])
    for j, v in zip(jobs, vecs):
        svc = j["svc"]
        idx = R.get_index(svc, j["cfg"]["reid"])
        o = make_observation(j, v, kind)
        store = j["cfg"]["reid"].get("store_crops", "sections")
        if store == "all" or (store == "sections" and j["cam"] in _section_cams(svc)):
            try:
                d = svc.transient_dir() / "reid"
                d.mkdir(parents=True, exist_ok=True)
                p = d / f"{o.uid}.jpg"
                cv2.imwrite(str(p), j["crop"], [cv2.IMWRITE_JPEG_QUALITY, 85])
                o.evidence = str(p)
            except Exception as e:  # pragma: no cover
                log.warning("ReID izgriezums: %s", e)
        idx.add(o)
        _STATE["processed"] += 1
        det = _clone_detector(idx, j["cfg"]["reid"]["clone"])
        hit = det.check(o, dict(_LOC))
        if hit:
            _raise_clone_alert(svc, j, o, *hit)


_DETECTORS: dict[int, R.CloneDetector] = {}


def _clone_detector(idx, cfg) -> R.CloneDetector:
    d = _DETECTORS.get(id(idx))
    if d is None or d.index is not idx:
        d = _DETECTORS[id(idx)] = R.CloneDetector(idx, cfg)
    else:
        d.cfg = {**R.REID_DEFAULTS["clone"], **cfg}
    return d


def make_observation(j: dict, v, kind: str) -> R.Observation:
    va = j.get("va")
    svc = j["svc"]
    keep, emb_keep = _retention(svc, j["cfg"])
    ts = j["ts"]
    o = R.Observation(uid=j["uid"], camera_id=j["cam"], track_id=int(j["tr_id"]), ts=ts,
                      plate_key=j.get("plate_key"), plate_conf=j.get("pconf", 0.0),
                      emb=None if v is None else np.asarray(v, np.float32), emb_kind=kind,
                      emb_expires_at=ts + emb_keep * 3600, expires_at=ts + keep * 3600,
                      passage_id=j.get("passage_id"))
    if va is not None:
        o.category, o.category_conf, o.heavy_prob = va.category, float(va.category_conf), float(va.heavy_prob)
        o.dims_ok = A._dims_ok(va.dims)
        if va.colour is not None:
            o.colour, o.colour_conf = va.colour.name, float(va.colour.conf)
        o.body, o.body_conf = va.body, float(va.body_conf)
        if va.dims is not None:
            m = va.dims.measured
            o.length_m = va.dims.length_m if m.get("length") else None
            o.width_m = va.dims.width_m if m.get("width") else None
            o.height_m = va.dims.height_m if m.get("height") else None
    return o


def _label(img, text: str):
    out = img.copy()
    s = max(0.4, out.shape[1] / 500)
    cv2.rectangle(out, (0, 0), (out.shape[1], int(22 * s)), (20, 20, 20), -1)
    cv2.putText(out, text, (4, int(16 * s)), cv2.FONT_HERSHEY_SIMPLEX, 0.5 * s, (255, 255, 255), 1, cv2.LINE_AA)
    return out


def _side_by_side(a, b):
    imgs = [x for x in (a, b) if x is not None and x.size]
    if not imgs:
        return None
    h = max(160, min(360, max(i.shape[0] for i in imgs)))
    rs = [cv2.resize(i, (max(1, int(i.shape[1] * h / i.shape[0])), h)) for i in imgs]
    return cv2.hconcat(rs) if len(rs) > 1 else rs[0]


def _raise_clone_alert(svc, j: dict, o: R.Observation, other: R.Observation, res: dict):
    other_img = None
    if other.evidence:
        try:
            other_img = cv2.imread(other.evidence)
        except Exception:  # pragma: no cover
            other_img = None
    t = lambda x: time.strftime("%d.%m %H:%M:%S", time.localtime(x))  # noqa: E731
    snap = _side_by_side(_label(j["crop"], f"{o.camera_id} {t(o.ts)}"),
                         _label(other_img, f"{other.camera_id} {t(other.ts)}") if other_img is not None else None)
    data = {"plate": j.get("plate_display"), "text": TEXT["plate_clone_suspect"]["lv"],
            "text_i18n": TEXT["plate_clone_suspect"], "reasons": res["reasons"], "strong": res["strong"],
            "similarity": res.get("similarity"), "dt_s": res.get("dt_s"),
            "current": o.public(), "previous": other.public(), "hint_only": True}
    try:
        svc.create_alert(o.camera_id, "plate_clone_suspect", "warning" if res["strong"] else "info", data, snap)
        _STATE["alerts"] += 1
    except Exception as e:  # pragma: no cover
        log.warning("klonu trauksme: %s", e)


def purge(svc) -> int:
    """Dzēš novecojušos ReID ierakstus un izgriezumus (VDAR termiņi)."""
    try:
        idx = getattr(svc, "_vehicle_index", None)
        if idx is None:
            return 0
        base = (svc.transient_dir() / "reid").resolve()
        n = 0
        for p in idx.purge():
            try:
                pp = Path(p).resolve()
                if base in pp.parents:
                    pp.unlink(missing_ok=True)
                    n += 1
            except Exception:  # pragma: no cover
                pass
        return n
    except Exception as e:  # pragma: no cover
        log.warning("ReID tīrīšana: %s", e)
        return 0


# ------------------------------------------------------------------ palaišana un statuss
def warmup(manager) -> None:
    """Izsauc Manager.__init__ beigās: ielādē indeksu, sāk CNN svaru ielādi fonā."""
    R.opencv_parallel_warmup()
    try:
        svc = manager.svc
        c = config(svc)
        for cam in (getattr(manager, "cams", None) or {}).values():
            _remember_location(cam)
        if c.get("enabled", True) and c["reid"].get("enabled", True):
            R.get_index(svc, c["reid"])
            R.get_embedder(c["reid"]).start_background()
            _ensure_thread(c)
    except Exception as e:
        log.warning("TL atribūtu iesildīšana: %s", e)


def latency_stats() -> dict:
    out = {}
    for cam, d in list(_STATS.items()):
        v = sorted(d)
        if v:
            out[cam] = {"n": len(v), "median_ms": round(statistics.median(v), 2),
                        "p95_ms": round(v[min(len(v) - 1, int(0.95 * len(v)))], 2), "max_ms": round(v[-1], 2)}
    return out


def status(svc) -> dict:
    c = config(svc)
    idx = getattr(svc, "_vehicle_index", None)
    emb = R._EMB
    return {"enabled": bool(c.get("enabled", True)), "version": A.MODEL_VERSION,
            "reid_enabled": bool(c["reid"].get("enabled", True)),
            "embedder": emb.info() if emb else None, "index": idx.stats() if idx else None,
            "queue": _Q.qsize() if _Q else 0, "counters": dict(_STATE),
            "latency": latency_stats(),
            "thresholds": {"min_conf": c["min_conf"], "heavy_min_conf": c["heavy_min_conf"],
                           "lenient_on_doubt": c["lenient_on_doubt"]},
            "learned": {"body_model": bool(c.get("body_model")), "make_model": bool(c.get("make_model"))}}
