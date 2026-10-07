"""Kalibrācijas studijas REST API: kadri (pilna izšķirtspēja, "tīrais fons"), tiešraide bez
pārklājumiem, sausais aprēķins, saglabāšana ar versiju vēsturi un auditu, atgriešana, mērlineāls,
automātiskais ieteikums no satiksmes, kontrolbraucienu protokoli un ainas (zonu/joslu) iestatījumi.

Reģistrācija (server.py):  app.include_router(api_calib.make_router(deps))
`deps`: manager() → Manager, user, need(role), audit(u, action, target="", details=None).
"""
from __future__ import annotations

import asyncio
import copy
import json
import logging
import math
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Literal

import cv2
import numpy as np
from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from . import calibration as K
from . import config as C

log = logging.getLogger("radar.calib")

MAX_BODY = 512 * 1024
EDIT_ROLES = ("supervisor", "admin")       # auditors (tāds pats līmenis) kalibrāciju nemaina
SCENE_KEYS = ("name", "source", "enabled", "loop", "realtime", "location", "zone", "rules", "measurement_zone",
              "lanes", "speed_lines", "stop_line", "traffic_light_roi", "no_stopping_zones", "approach_point",
              "signal", "speed_window_s", "track_lost_s", "stopped_alert_s", "bus_lane_min_s", "min_headway_s",
              "headway_duration_s", "offset_s")
RESTART_KEYS = ("source", "enabled", "loop", "realtime", "offset_s")
POSTED_DEFAULT = {"urban": 50, "residential_zone": 20, "rural_paved": 90, "rural_gravel": 80}
OPT_LIMITS = {"click_px": (0.05, 20), "world_m": (0.0005, 5), "ref_abs_m": (0.0, 5), "ref_rel": (0.0, 0.2),
              "preset_rel": (0.0, 0.3), "width_m": (0.001, 1), "det_px": (0.1, 20), "time_s": (0.0, 0.2)}
CRED_RE = re.compile(r"(//)([^/@\s]+)@")


# ------------------------------------------------------------------------------------- modeļi
class SolveIn(BaseModel):
    method: Literal["points", "lanes", "vanishing"]
    inputs: dict = Field(default_factory=dict)
    checks: list[dict] = Field(default_factory=list, max_length=60)
    zone: list[list[float]] | None = Field(default=None, max_length=64)
    opts: dict = Field(default_factory=dict)
    overlays: dict = Field(default_factory=dict)
    frame_size: list[int] | None = Field(default=None, min_length=2, max_length=2)


class SaveIn(SolveIn):
    comment: str = Field(min_length=5, max_length=2000)
    acknowledge: bool = False
    apply_zone: bool = True


class RollbackIn(BaseModel):
    comment: str = Field(min_length=5, max_length=2000)


class MeasureIn(BaseModel):
    a: list[float] = Field(min_length=2, max_length=2)
    b: list[float] = Field(min_length=2, max_length=2)
    homography: list[list[float]] | None = None
    h_cov: list[list[float]] | None = None
    frame_size: list[int] | None = Field(default=None, min_length=2, max_length=2)


class AutoIn(BaseModel):
    zone: list[list[float]] | None = Field(default=None, max_length=64)
    checks: list[dict] = Field(default_factory=list, max_length=60)
    use_frame: bool = True
    opts: dict = Field(default_factory=dict)


class Pass(BaseModel):
    ts: float | None = None
    measured_kmh: float = Field(ge=0, le=400)
    sigma_kmh: float | None = Field(default=None, ge=0, le=100)
    reference_kmh: float = Field(gt=0, le=400)
    track: int | None = None
    note: str = Field(default="", max_length=300)


class VerifyIn(BaseModel):
    passes: list[Pass] = Field(min_length=1, max_length=200)
    reference: str = Field(min_length=2, max_length=200)
    comment: str = Field(default="", max_length=2000)


# ------------------------------------------------------------------------------------- palīgi
def _limit(request: Request):
    n = request.headers.get("content-length")
    if n and n.isdigit() and int(n) > MAX_BODY:
        raise HTTPException(413, "Pieprasījums par lielu")


def _cid(cid: str) -> str:
    if not K.CID_RE.match(cid or ""):
        raise HTTPException(400, "Nederīgs kameras ID")
    return cid


def _role(u: dict, roles=EDIT_ROLES):
    if u.get("role") not in roles:
        raise HTTPException(403, "Nepietiekamas tiesības")


def _mask(src) -> str:
    """Avots pārlūkam (jebkurai lomai): vārdnīcas avotam (onvif/rtsp ar password/token laukiem) – maskēts
    JSON, virknei – lietotājs:parole@ un slepenie vaicājuma parametri (?token=…) aizstāti ar ***."""
    from . import sources as SRC
    if isinstance(src, (dict, list)):
        return json.dumps(SRC.mask_spec(src), ensure_ascii=False, sort_keys=True)
    return SRC.mask_text(CRED_RE.sub(r"\1***@", str(src or "")))


def _err(code: str, status: int = 422, **params):
    raise HTTPException(status, {"code": code, "params": params})


def _posted(cam: dict) -> int:
    z = cam.get("zone") or {}
    try:
        return int(z.get("posted") or POSTED_DEFAULT.get(z.get("type"), 90))
    except (TypeError, ValueError):
        return 90


def _src_fps(w) -> float | None:
    s = getattr(w, "source", None)
    f = getattr(s, "fps", None)
    return float(f) if f else None


def _fps(w) -> float:
    for f in (getattr(w, "fps", 0.0) if w else 0.0, _src_fps(w) if w else None):
        if f and 1.0 < float(f) < 240:
            return float(f)
    return 25.0


def _frame_size(m, cid: str, w, hint=None) -> tuple[int, int]:
    if w is not None and getattr(w, "frame_size", (0, 0))[0]:
        return tuple(int(x) for x in w.frame_size)
    fs = ((m.cams.get(cid) or {}).get("calibration") or {}).get("frame_size")
    if fs and len(fs) == 2:
        return int(fs[0]), int(fs[1])
    if hint and len(hint) == 2 and 16 <= hint[0] <= 20000 and 16 <= hint[1] <= 20000:
        return int(hint[0]), int(hint[1])
    return 1920, 1080


def _opts(m, cid: str, w, body: dict | None) -> dict:
    cam = m.cams.get(cid) or {}
    sysc = (m.cfg or {}).get("system", {}) or {}
    ccfg = (m.cfg or {}).get("calibration", {}) or {}
    o: dict = {}
    for k, (lo, hi) in OPT_LIMITS.items():
        for src in (ccfg, body or {}):
            v = src.get(k)
            if v is None or v == "":
                continue
            try:
                v = float(v)
            except (TypeError, ValueError):
                _err("bad_input", field=k)
            if not (lo <= v <= hi) or not math.isfinite(v):
                _err("bad_input", field=k)
            o[k] = v
    posted = _posted(cam)
    sp = (body or {}).get("speed_kmh")
    try:
        o["speed_kmh"] = int(min(250, max(10, float(sp)))) if sp not in (None, "") else min(250, posted + 20)
    except (TypeError, ValueError):
        _err("bad_input", field="speed_kmh")
    o["posted_kmh"] = posted
    td = (body or {}).get("travel_dir")
    if td is not None:
        try:
            td = [float(td[0]), float(td[1])]
            if not all(map(math.isfinite, td)) or math.hypot(*td) == 0:
                raise ValueError
            o["travel_dir"] = td
        except (TypeError, ValueError, IndexError):
            _err("bad_input", field="travel_dir")
    o["fps"] = _fps(w)
    o["imgsz"] = int(sysc.get("imgsz", 960) or 960)
    o["window_s"] = float(cam.get("speed_window_s", 1.2) or 1.2)
    return o


def _zone(z):
    if not z:
        return None
    try:
        a = np.asarray(z, dtype=np.float64).reshape(-1, 2)
    except ValueError:
        _err("bad_input", field="zone")
    if len(a) < 3 or not np.all(np.isfinite(a)) or np.any(a < -0.5) or np.any(a > 1.5):
        _err("bad_input", field="zone")
    return a.tolist()


def _ov(o: dict) -> dict:
    try:
        g = float(o.get("grid_step", 5))
    except (TypeError, ValueError):
        g = 5.0
    return {"grid_step": g if g in (0.0, 1.0, 2.0, 5.0, 10.0, 20.0) else 5.0}


SCHED_RE = re.compile(r"^(weekdays )?([01]?\d|2[0-3]):[0-5]\d-([01]?\d|2[0-3]):[0-5]\d"
                      r"(,\s*([01]?\d|2[0-3]):[0-5]\d-([01]?\d|2[0-3]):[0-5]\d)*$")
VCLASSES = {"car", "truck", "bus", "motorcycle", "bicycle"}


def _pts(v, field: str, lo: int, hi: int = 64) -> list:
    """Normalizēti punkti [[x, y], ...] (0..1 ar nelielu rezervi) – citādi 422."""
    try:
        a = np.asarray(v, dtype=np.float64).reshape(-1, 2)
    except (TypeError, ValueError):
        _err("bad_input", field=field)
    if not lo <= len(a) <= hi or not np.all(np.isfinite(a)) or np.any(a < -0.05) or np.any(a > 1.05):
        _err("bad_input", field=field)
    return [[round(float(x), 5), round(float(y), 5)] for x, y in a]


def _pos(v, field: str, hi: float = 1e5) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        _err("bad_input", field=field)
    if not math.isfinite(f) or not 0 < f <= hi:
        _err("bad_input", field=field)
    return f


def _scene_value(k: str, v):
    """Ainas ģeometrijas validācija, lai nekorekts ieraksts nevarētu apturēt kameras pavedienu."""
    if v is None or v == []:
        return v
    if k == "measurement_zone":
        return _pts(v, k, 3)
    if k == "stop_line":
        return _pts(v, k, 2, 2)
    if k == "approach_point":
        return _pts([v], k, 1, 1)[0]
    if k == "traffic_light_roi":
        try:
            x, y, w, h = (float(t) for t in v)
        except (TypeError, ValueError):
            _err("bad_input", field=k)
        if not all(map(math.isfinite, (x, y, w, h))) or not (0 <= x <= 1 and 0 <= y <= 1 and 0 < w <= 1 and 0 < h <= 1):
            _err("bad_input", field=k)
        return [round(x, 5), round(y, 5), round(w, 5), round(h, 5)]
    if k == "speed_lines":
        if not isinstance(v, dict):
            _err("bad_input", field=k)
        out = {s: _pts(v[s], k, 2, 2) for s in ("a", "b") if v.get(s)}
        if v.get("distance_m") not in (None, ""):
            out["distance_m"] = _pos(v["distance_m"], k, 1000)
        return out
    if k == "lanes":
        if not isinstance(v, list) or len(v) > 32:
            _err("bad_input", field=k)
        out = []
        for i, ln in enumerate(v):
            if not isinstance(ln, dict):
                _err("bad_input", field=k)
            o = {"id": str(ln.get("id") or i + 1)[:20], "polygon": _pts(ln.get("polygon"), k, 3),
                 "kind": ln.get("kind") if ln.get("kind") in ("normal", "bus") else "normal"}
            if ln.get("direction"):
                o["direction"] = _pts(ln["direction"], k, 2, 2)
            o["allowed_classes"] = [str(c) for c in (ln.get("allowed_classes") or ["bus"]) if str(c) in VCLASSES][:8]
            o["allowed_plate_kinds"] = [str(c)[:20] for c in (ln.get("allowed_plate_kinds") or ["taxi"])][:8]
            sch = str(ln.get("schedule") or "").strip()
            if sch:
                if len(sch) > 200 or not SCHED_RE.match(sch):
                    _err("bad_schedule", field=k, value=sch[:40])
                o["schedule"] = sch
            out.append(o)
        return out
    if k == "no_stopping_zones":
        if not isinstance(v, list) or len(v) > 32:
            _err("bad_input", field=k)
        return [{"polygon": _pts(z.get("polygon") if isinstance(z, dict) else None, k, 3),
                 "max_dwell_s": _pos(z.get("max_dwell_s", 60), k, 86400),
                 "name": str(z.get("name") or f"Zona {i + 1}")[:80]} for i, z in enumerate(v)]
    if k in ("zone", "location", "rules", "signal") and not isinstance(v, dict):
        _err("bad_input", field=k)
    if k == "rules":
        return {str(a)[:40]: bool(b) for a, b in v.items()}
    if k == "zone" and v.get("posted") not in (None, ""):
        v = {**v, "posted": int(_pos(v["posted"], k, 250))}
    return v


def _cfg_cal(rec: dict) -> dict:
    """Versijas ieraksts → kompakta `calibration` sadaļa kameras YAML (ar versiju un jaucējvērtību)."""
    q = {k: v for k, v in (rec.get("quality") or {}).items() if k not in ("h_cov",)}
    out = {"image_points": rec["image_points"], "world_points": rec["world_points"], "method": rec.get("method"),
           "inputs": rec.get("inputs") or {}, "homography": rec.get("homography"), "frame_size": rec.get("frame_size"),
           "camera": rec.get("camera"), "quality": q, "checks": rec.get("checks") or [],
           "version": rec.get("version"), "hash": rec.get("hash"), "saved_at": rec.get("saved_at"),
           "saved_by": rec.get("saved_by"), "comment": rec.get("comment")}
    if rec.get("rollback_of"):
        out["rollback_of"] = rec["rollback_of"]
    return out


def _legacy_inputs(cal: dict) -> dict | None:
    ip, wp = cal.get("image_points") or [], cal.get("world_points") or []
    if len(ip) >= 4 and len(ip) == len(wp):
        return {"points": [{"img": list(a), "world": list(b), "label": str(i + 1)} for i, (a, b) in enumerate(zip(ip, wp))]}
    return None


# ------------------------------------------------------------------------------------- maršrutētājs
def make_router(deps) -> APIRouter:
    r = APIRouter(prefix="/api/calib", tags=["calibration"])
    sem = threading.BoundedSemaphore(2)
    plate_cache: dict[str, tuple[float, int, bytes, tuple[int, int]]] = {}
    live_cache: dict[tuple[str, int], tuple[int, bytes]] = {}
    store_box: dict[str, K.CalibStore] = {}
    cfg_lock = threading.Lock()

    def mgr():
        m = deps.manager()
        if m is None:
            raise HTTPException(503, "Sistēma startē")
        return m

    def store(m) -> K.CalibStore:
        base = C.data_dir(m.cfg) / "calibration"
        s = store_box.get(str(base))
        if s is None:
            s = store_box[str(base)] = K.CalibStore(base)
        return s

    def cam_of(m, cid: str) -> dict:
        cam = m.cams.get(_cid(cid))
        if cam is None:
            raise HTTPException(404, "Kamera nav atrasta")
        return cam

    def worker(m, cid: str, need_frame: bool = False):
        w = m.workers.get(cid)
        if need_frame and (w is None or getattr(w, "latest_raw", None) is None):
            _err("no_frame", 409)
        return w

    def heavy(fn, *a, **kw):
        if not sem.acquire(timeout=20):
            _err("busy", 429)
        try:
            return fn(*a, **kw)
        finally:
            sem.release()

    def audit(u, action, target, details):
        try:
            deps.audit(u, action, target, details)
        except Exception:   # audits nedrīkst nojaukt darbību, bet kļūdu reģistrējam
            log.exception("audita ieraksts neizdevās: %s %s", action, target)

    def write_cfg(m, cid: str, cam: dict, restart: bool = False):
        with cfg_lock:
            C.save_camera(cam)
            m.cams[cid] = cam
        w = m.workers.get(cid)
        if not cam.get("enabled", True):
            m.stop(cid)
        elif restart or w is None or getattr(w, "status", "") in ("error", "ended"):
            m.start(cid)
        else:
            w.reconfigure(cam)

    # -------------------------------------------------------------- uzziņas
    @r.get("/presets")
    def presets(u=Depends(deps.user)):
        return {"presets": K.PRESETS, "methods": list(K.METHODS), "solver": K.SOLVER}

    @r.get("/{cid}/state")
    def state(cid: str, u=Depends(deps.user)):
        m = mgr()
        cam = cam_of(m, cid)
        w = worker(m, cid)
        st = store(m)
        cal = copy.deepcopy(cam.get("calibration") or {})
        scene = {k: copy.deepcopy(cam.get(k)) for k in SCENE_KEYS if k in cam}
        scene["source"] = _mask(cam.get("source"))
        head = st.head(cid)
        o = _opts(m, cid, w, {})
        return {"id": cid, "scene": scene, "source_masked": scene["source"] != str(cam.get("source") or ""),
                "calibration": cal, "legacy_inputs": None if cal.get("version") else _legacy_inputs(cal),
                "head": None if not head else {"version": head["version"], "hash": head["hash"]},
                "chain": st.verify(cid, cal if cal.get("hash") else None),
                "running": w is not None, "status": getattr(w, "status", None),
                "frame_size": list(_frame_size(m, cid, w)), "fps": o["fps"], "source_fps": _src_fps(w),
                "imgsz": o["imgsz"], "window_s": o["window_s"], "posted_kmh": o["posted_kmh"],
                "speed_kmh": o["speed_kmh"],
                "traj_log": None if w is None or not hasattr(w, "traj_log") else len(w.traj_log),
                "role": u.get("role"), "can_save": u.get("role") in EDIT_ROLES, "can_scene": u.get("role") == "admin",
                "uncertainty": {**K.UNC, **{k: v for k, v in o.items() if k in K.UNC}}, "rating": K.RATING}

    # -------------------------------------------------------------- kadri
    @r.get("/{cid}/frame")
    async def frame(cid: str, avg: int = Query(0, ge=0, le=25), q: int = Query(92, ge=50, le=100),
                    u=Depends(deps.user)):
        m = mgr()
        cam_of(m, cid)
        w = worker(m, cid, need_frame=True)
        kind = "live"
        if avg <= 1:
            img = w.latest_raw
        else:
            hit = plate_cache.get(cid)
            if hit and hit[1] >= avg and time.time() - hit[0] < 120:
                return Response(hit[2], media_type="image/jpeg", headers={
                    "Cache-Control": "no-store", "X-Frame-Kind": "median", "X-Frame-Count": str(hit[1]),
                    "X-Frame-Size": f"{hit[3][0]}x{hit[3][1]}"})
            first = w.latest_raw
            n = int(min(avg, max(3, (256 * 1024 * 1024) // max(1, first.nbytes))))
            frames, last, t0 = [first], first, time.monotonic()
            spacing = 0.35
            while len(frames) < n and time.monotonic() - t0 < 15:
                await asyncio.sleep(spacing)
                cur = w.latest_raw
                if cur is not None and cur is not last and cur.shape == first.shape:
                    frames.append(cur)
                    last = cur
            img = await asyncio.to_thread(K.median_stack, frames) if len(frames) >= 3 else first
            kind = "median" if len(frames) >= 3 else "live"
        try:
            ok, jpg = await asyncio.to_thread(cv2.imencode, ".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, q])
        except cv2.error as e:
            log.warning("Kadra kodēšana neizdevās: %s", e)
            ok = False
        if not ok:
            _err("encode_failed", 500)
        b = jpg.tobytes()
        size = (int(img.shape[1]), int(img.shape[0]))
        if kind == "median":
            plate_cache[cid] = (time.time(), len(frames), b, size)
        return Response(b, media_type="image/jpeg", headers={
            "Cache-Control": "no-store", "X-Frame-Kind": kind, "X-Frame-Size": f"{size[0]}x{size[1]}",
            "X-Frame-Count": str(len(frames) if kind == "median" else 1)})

    @r.get("/{cid}/live")
    async def live(cid: str, request: Request, width: int = Query(1920, ge=320, le=3840),
                   fps: float = Query(10, ge=1, le=25), u=Depends(deps.user)):
        """Tiešraide bez pārklājumiem (sākotnējais kadrs) – kalibrēšanai pār dzīvo attēlu."""
        m = mgr()
        cam_of(m, cid)
        w = worker(m, cid, need_frame=True)

        def enc(img):
            h0, w0 = img.shape[:2]
            if w0 > width:
                try:
                    img = cv2.resize(img, (width, int(round(h0 * width / w0))), interpolation=cv2.INTER_AREA)
                except cv2.error:   # OpenCV paralēlā izpilde nav pieejama – vienkārša retināšana
                    st = int(np.ceil(w0 / width))
                    img = np.ascontiguousarray(img[::st, ::st])
            try:
                ok, j = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])
            except cv2.error as e:
                log.warning("Tiešraides kadra kodēšana neizdevās: %s", e)
                return None
            return j.tobytes() if ok else None

        async def gen():
            last = None
            while True:
                if await request.is_disconnected():
                    break
                img = w.latest_raw
                if img is not None and img is not last:
                    last = img
                    key = (cid, width)
                    c = live_cache.get(key)
                    if c and c[0] == id(img):
                        jpg = c[1]
                    else:
                        jpg = await asyncio.to_thread(enc, img)
                        if key not in live_cache and len(live_cache) >= 32:
                            live_cache.pop(next(iter(live_cache)), None)   # ierobežota atmiņa (FIFO)
                        live_cache[key] = (id(img), jpg)
                    if jpg:
                        yield (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " + str(len(jpg)).encode() +
                               b"\r\n\r\n" + jpg + b"\r\n")
                await asyncio.sleep(1.0 / fps)
        return StreamingResponse(gen(), media_type="multipart/x-mixed-replace; boundary=frame",
                                 headers={"Cache-Control": "no-store"})

    # -------------------------------------------------------------- aprēķins
    def run_solve(m, cid: str, b: SolveIn, mc_n: int) -> tuple[dict, dict]:
        w = worker(m, cid)
        fs = _frame_size(m, cid, w, b.frame_size)
        o = _opts(m, cid, w, b.opts)
        res = heavy(K.solve, b.method, K.sanitize_inputs(b.method, b.inputs), fs, checks=K.sanitize_checks(b.checks),
                    zone=_zone(b.zone), opts=o, mc_n=mc_n, overlays=_ov(b.overlays))
        return res, o

    @r.post("/{cid}/solve", dependencies=[Depends(_limit)])
    def solve(cid: str, b: SolveIn, u=Depends(deps.user)):
        m = mgr()
        cam_of(m, cid)
        res, _ = run_solve(m, cid, b, 60 if b.method == "lanes" else 150)
        return res

    @r.put("/{cid}", dependencies=[Depends(_limit)])
    def save(cid: str, b: SaveIn, u=Depends(deps.user)):
        _role(u)
        m = mgr()
        cam = cam_of(m, cid)
        res, o = run_solve(m, cid, b, 200 if b.method == "lanes" else 400)
        if not res.get("ok"):
            e = res.get("error") or {}
            _err(e.get("code", "solve_failed"), **(e.get("params") or {}))
        rating = res["quality"]["rating"]
        if rating == "red" and not b.acknowledge:
            _err("rating_red_ack_required", 409, reasons=res["quality"].get("reasons"))
        rec = {"method": b.method, "inputs": K.sanitize_inputs(b.method, b.inputs),
               "checks": K.sanitize_checks(b.checks), "measurement_zone": _zone(b.zone),
               "frame_size": res["frame_size"], "image_points": res["image_points"],
               "world_points": res["world_points"], "homography": res["homography"], "camera": res.get("camera"),
               "quality": res["quality"], "warnings": res.get("warnings"), "assumptions": res.get("assumptions"),
               "region": res.get("region"), "travel_dir": res.get("travel_dir"), "solver": K.SOLVER,
               "acknowledged_red": bool(rating == "red"),
               "conditions": {k: o.get(k) for k in ("fps", "imgsz", "window_s", "speed_kmh", "posted_kmh")}}
        st = store(m)
        try:
            out = st.save(cid, rec, u.get("username", "?"), b.comment)
        except K.CalibError as e:
            _err(e.code, 409)
        new = copy.deepcopy(cam)
        new["calibration"] = _cfg_cal(out)
        if b.apply_zone and b.zone:
            new["measurement_zone"] = _zone(b.zone)
        write_cfg(m, cid, new)
        audit(u, "calibration_save", cid, {"version": out["version"], "hash": out["hash"], "method": b.method,
                                           "rating": rating, "comment": b.comment,
                                           "u95_pct": (res["quality"].get("speed") or {}).get("u95_pct")})
        log.info("[%s] kalibrācija v%s saglabāta (%s, %s)", cid, out["version"], b.method, rating)
        return {"ok": True, "version": out["version"], "hash": out["hash"], "rating": rating,
                "calibration": new["calibration"]}

    # -------------------------------------------------------------- vēsture
    @r.get("/{cid}/history")
    def history(cid: str, u=Depends(deps.user)):
        m = mgr()
        cam = cam_of(m, cid)
        st = store(m)
        cal = cam.get("calibration") or {}
        return {"items": st.history(cid)[::-1], "current": {"version": cal.get("version"), "hash": cal.get("hash")},
                "chain": st.verify(cid, cal if cal.get("hash") else None)}

    @r.get("/{cid}/history/{v}")
    def history_get(cid: str, v: int, against: int | None = Query(None, ge=1), u=Depends(deps.user)):
        m = mgr()
        cam_of(m, cid)
        st = store(m)
        rec = st.get(cid, v)
        if rec is None:
            raise HTTPException(404, "Versija nav atrasta")
        other_v = against if against is not None else (v - 1 if v > 1 else None)
        other = st.get(cid, other_v) if other_v else None
        return {"record": rec, "hash_ok": K.record_hash(rec) == rec.get("hash"),
                "diff_against": other_v if other else None, "diff": K.diff_records(other, rec) if other else []}

    @r.post("/{cid}/rollback/{v}", dependencies=[Depends(_limit)])
    def rollback(cid: str, v: int, b: RollbackIn, u=Depends(deps.user)):
        _role(u)
        m = mgr()
        cam = cam_of(m, cid)
        st = store(m)
        rec = st.get(cid, v)
        if rec is None:
            raise HTTPException(404, "Versija nav atrasta")
        if K.record_hash(rec) != rec.get("hash"):
            _err("history_tampered", 409, version=v)
        out = st.save(cid, rec, u.get("username", "?"), b.comment, rollback_of=v)
        new = copy.deepcopy(cam)
        new["calibration"] = _cfg_cal(out)
        if rec.get("measurement_zone"):
            new["measurement_zone"] = rec["measurement_zone"]
        write_cfg(m, cid, new)
        audit(u, "calibration_rollback", cid, {"to": v, "version": out["version"], "hash": out["hash"],
                                               "comment": b.comment})
        return {"ok": True, "version": out["version"], "hash": out["hash"], "calibration": new["calibration"]}

    # -------------------------------------------------------------- lineāls
    @r.post("/{cid}/measure", dependencies=[Depends(_limit)])
    def measure(cid: str, b: MeasureIn, u=Depends(deps.user)):
        m = mgr()
        cam = cam_of(m, cid)
        w = worker(m, cid)
        fs = _frame_size(m, cid, w, b.frame_size)
        cal = cam.get("calibration") or {}
        Hn, cov = b.homography, b.h_cov
        if Hn is None:
            Hn = cal.get("homography")
            if Hn is None and len(cal.get("image_points") or []) >= 4:
                Hm, _ = cv2.findHomography(np.asarray(cal["image_points"], float),
                                           np.asarray(cal["world_points"], float), 0)
                Hn = None if Hm is None else Hm.tolist()
            if cov is None and cal.get("version"):
                rec = store(m).get(cid, int(cal["version"]))
                cov = ((rec or {}).get("quality") or {}).get("h_cov")
        if Hn is None:
            _err("not_calibrated", 409)
        A = np.asarray(Hn, dtype=np.float64)
        if A.shape != (3, 3) or not np.all(np.isfinite(A)) or abs(np.linalg.det(A)) < 1e-300:
            _err("bad_input", field="homography")
        if cov is not None:
            cv_ = np.asarray(cov, dtype=np.float64)
            if cv_.shape != (9, 9) or not np.all(np.isfinite(cv_)):
                cov = None
        o = _opts(m, cid, w, {})
        try:
            return K._clean(K.measure(A, b.a, b.b, fs, cov, o.get("click_px", K.UNC["click_px"])))
        except K.CalibError as e:
            _err(e.code)

    # -------------------------------------------------------------- automātiskais ieteikums
    @r.post("/{cid}/auto", dependencies=[Depends(_limit)])
    def auto(cid: str, b: AutoIn, u=Depends(deps.user)):
        m = mgr()
        cam_of(m, cid)
        w = worker(m, cid)
        if w is None:
            _err("camera_not_running", 409)
        log_ = getattr(w, "traj_log", None)
        if log_ is None:
            _err("auto_no_traj_log", 409)
        trajs = list(log_)
        fs = _frame_size(m, cid, w)
        frame = w.latest_raw if b.use_frame else None
        boxes = []
        try:
            for tr in list(getattr(w, "tracks", {}).values())[:80]:
                d = getattr(tr, "last_det", None)
                if d is not None:
                    x1, y1, x2, y2 = d.box
                    boxes.append([x1 / fs[0], y1 / fs[1], x2 / fs[0], y2 / fs[1]])
        except (TypeError, ValueError, AttributeError):
            boxes = []
        o = _opts(m, cid, w, b.opts)
        res = heavy(K.auto_calibrate, trajs, fs, frame=frame, vehicle_boxes=boxes, zone=_zone(b.zone),
                    checks=K.sanitize_checks(b.checks), opts=o, mc_n=120, overlays={"grid_step": 5})
        res["n_trajectories"] = len(trajs)
        return res

    # -------------------------------------------------------------- kontrolbraucieni
    def ver_path(m, cid: str) -> Path:
        return C.data_dir(m.cfg) / "calibration" / _cid(cid) / "verifications.jsonl"

    @r.get("/{cid}/verifications")
    def verifications(cid: str, u=Depends(deps.user)):
        m = mgr()
        cam_of(m, cid)
        p = ver_path(m, cid)
        items = []
        if p.exists():
            for line in p.read_text(encoding="utf-8").splitlines()[-50:]:
                try:
                    items.append(json.loads(line))
                except ValueError:
                    continue
        return {"items": items[::-1]}

    @r.post("/{cid}/verifications", dependencies=[Depends(_limit)])
    def verification_add(cid: str, b: VerifyIn, u=Depends(deps.user)):
        _role(u)
        m = mgr()
        cam = cam_of(m, cid)
        cal = cam.get("calibration") or {}
        rows = []
        for p in b.passes:
            err = p.measured_kmh - p.reference_kmh
            tol = max(3.0, 0.03 * p.reference_kmh)        # likumā paredzētais ierīces kļūdas atskaitījums
            rows.append({**p.model_dump(), "err_kmh": err, "err_pct": 100 * err / p.reference_kmh,
                         "within_deduction": abs(err) <= tol})
        e = np.array([r_["err_pct"] for r_ in rows])
        summary = {"n": len(rows), "mean_err_pct": float(e.mean()),
                   "sd_err_pct": float(e.std(ddof=1)) if len(e) > 1 else None,
                   "max_abs_err_pct": float(np.abs(e).max()),
                   "all_within_deduction": all(r_["within_deduction"] for r_ in rows)}
        now = time.time()
        rec = {"ts": round(now, 3), "at": datetime.fromtimestamp(now, K.RIGA).isoformat(timespec="seconds"),
               "by": u.get("username"), "camera_id": cid, "calibration_version": cal.get("version"),
               "calibration_hash": cal.get("hash"), "reference": b.reference, "comment": b.comment,
               "passes": rows, "summary": summary}
        p = ver_path(m, cid)
        p.parent.mkdir(parents=True, exist_ok=True)
        with cfg_lock, open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps(K._clean(rec), ensure_ascii=False) + "\n")
        audit(u, "calibration_verification", cid, {"version": cal.get("version"), "hash": cal.get("hash"), **summary})
        return {"ok": True, "record": K._clean(rec)}

    # -------------------------------------------------------------- aina (zonas, joslas, noteikumi, avots)
    @r.put("/{cid}/scene", dependencies=[Depends(_limit)])
    def scene(cid: str, body: dict = Body(...), u=Depends(deps.user)):
        """Ainas iestatījumi bez kalibrācijas (to maina tikai versijētā saglabāšana). Tikai administrators.
        Jaunai kamerai izveido konfigurāciju."""
        _role(u, ("admin",))
        _cid(cid)
        m = mgr()
        old = m.cams.get(cid)
        cam = copy.deepcopy(old) if old else {"id": cid, "enabled": True, "loop": True, "realtime": True,
                                              "calibration": {"image_points": [], "world_points": []}}
        if len(json.dumps(body, default=str)) > MAX_BODY:
            _err("too_large", 413)
        for k in SCENE_KEYS:
            if k not in body:
                continue
            v = body[k]
            if k == "source":
                v = str(v or "").strip()
                if not v or len(v) > 2000 or any(ch in v for ch in "\r\n\x00"):
                    _err("bad_input", field="source")
                if old and v == _mask(old.get("source")):
                    v = old.get("source")       # maskēts → paturam esošo (ar akreditācijas datiem)
                elif v.startswith("{"):         # vārdnīcas avots (JSON); "***" atjauno tikai tam pašam galapunktam
                    from . import sources as SRC
                    try:
                        v = SRC.restore_secrets(json.loads(v), (old or {}).get("source"))
                        SRC.parse_spec(v)
                    except (ValueError, TypeError, AttributeError):
                        _err("bad_input", field="source")
            elif k == "name":
                v = str(v or "")[:120]
            elif k in ("enabled", "loop", "realtime"):
                v = bool(v)
            elif k in ("speed_window_s", "track_lost_s", "stopped_alert_s", "bus_lane_min_s", "min_headway_s",
                       "headway_duration_s", "offset_s"):
                try:
                    v = float(v)
                except (TypeError, ValueError):
                    _err("bad_input", field=k)
                if not math.isfinite(v) or not -1e6 < v < 1e6:
                    _err("bad_input", field=k)
            elif v is not None and not isinstance(v, (dict, list)):
                _err("bad_input", field=k)
            else:
                v = _scene_value(k, v)
            if v is None or v == [] and k in ("measurement_zone", "stop_line", "approach_point"):
                cam.pop(k, None)
            else:
                cam[k] = v
        if not cam.get("source"):
            _err("bad_input", field="source")
        cam["id"] = cid
        restart = old is None or any((old or {}).get(k) != cam.get(k) for k in RESTART_KEYS)
        write_cfg(m, cid, cam, restart=restart)
        audit(u, "camera_scene", cid, {"keys": sorted(k for k in SCENE_KEYS if k in body and k != "source"),
                                       "source_changed": bool(old and old.get("source") != cam.get("source")),
                                       "created": old is None})
        return {"ok": True, "restarted": restart}

    return r
