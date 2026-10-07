"""Ātrās iestatīšanas (Quick Setup) REST API: ceļa meklēšana kartē, mācīšanās sesija (automātiskā
kalibrācija no satiksmes), rezultāta piemērošana (versijēta kalibrācija + joslas + mērīšanas zona + zona
un ātrums + vieta, režīms "Monitorings"), pārbaudes (kontrolattālums, kontrolbrauciens) un režīma maiņa.

Reģistrācija (server.py):  app.include_router(api_autosetup.make_router(deps))
`deps`: manager() → Manager, user, need(role), audit(u, action, target="", details=None).
Tiesības: stāvokli maina tikai administrators (ar auditu); lasa supervisor/auditor/admin;
kopsavilkumu (režīms kameru tabulā) – jebkurš autentificēts lietotājs.
Privātums: numura zīmes teksts/jaucējvērtība nekad netiek atgriezta (caurbraukšanas notikumi bez numura).
"""
from __future__ import annotations

import copy
import json
import logging
import math
import threading
import time
from collections import deque
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import autosetup as A
from . import calibration as K
from . import config as C
from .api_calib import _cfg_cal, _cid, _err, _frame_size, _limit, _opts, _role, _scene_value

log = logging.getLogger("radar.autosetup.api")

ADMIN = ("admin",)
READ_ROLES = ("supervisor", "auditor", "admin")
MAX_SESSIONS = 2            # vienlaicīgas mācīšanās sesijas (CPU/RAM)
MAX_OWN = 1                 # no tām ar pašu YOLO analīzi (GPU)
KEEP_DONE_S = 3600          # pabeigtās sesijas stāvoklis pieejams 1 h
PASSAGE_BUF = 300
PASSAGE_KEYS = ("ts", "track", "speed", "sigma", "valid", "reason", "cls", "calibration_version", "calibration_hash")
LOOKUP_TTL_S = 600
LOOKUP_MAX = 128
MMDD = r"^(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$"

_STATES: list = []


# ------------------------------------------------------------------------------------- modeļi
class LookupIn(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    heading_deg: float | None = Field(default=None, ge=0, le=360)


class SeasonalIn(BaseModel):
    model_config = {"populate_by_name": True}
    value: int = Field(ge=5, le=250)
    from_: str = Field(alias="from", pattern=MMDD)
    to: str = Field(pattern=MMDD)


class ZoneIn(BaseModel):
    type: Literal["urban", "residential_zone", "rural_paved", "rural_gravel", "motorway"]
    posted: int | None = Field(default=None, ge=5, le=250)
    posted_heavy: int | None = Field(default=None, ge=5, le=250)
    seasonal: SeasonalIn | None = None


class PlaceIn(BaseModel):
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)
    heading_deg: float | None = Field(default=None, ge=0, le=360)
    road: str = Field(default="", max_length=120)
    place: str = Field(default="", max_length=120)
    zone: ZoneIn | None = None


class StartIn(PlaceIn):
    height_m: float | None = Field(default=None, ge=1.0, le=40.0)
    lane_width_m: float | None = Field(default=None, ge=2.2, le=5.5)
    restart: bool = False


class ApplyIn(PlaceIn):
    acknowledge: bool = False
    replace_lanes: bool | None = None
    comment: str = Field(default="", max_length=2000)


class ControlIn(BaseModel):
    a: list[float] = Field(min_length=2, max_length=2)
    b: list[float] = Field(min_length=2, max_length=2)
    distance_m: float = Field(gt=0, le=1000)


class DriveIn(BaseModel):
    gps_kmh: float = Field(ge=0, le=300)
    ts: float | None = Field(default=None, ge=0, le=1e11)
    track: int | None = Field(default=None, ge=0, le=2 ** 31)
    note: str = Field(default="", max_length=300)


class ModeIn(BaseModel):
    mode: Literal["monitoring", "enforcement"]
    comment: str = Field(default="", max_length=500)


# ------------------------------------------------------------------------------------- stāvoklis
class _State:
    """Viena maršrutētāja stāvoklis: sesijas, pēdējie caurbraukšanas notikumi (bez numura), uzziņu kešs."""

    def __init__(self):
        self.sessions: dict[str, A.Session] = {}
        self.meta: dict[str, dict] = {}
        self.lock = threading.Lock()
        self.cfg_lock = threading.RLock()
        self.passages: dict[str, deque] = {}
        self.bus = None
        self.lookups: dict[tuple, tuple[float, dict]] = {}
        self.lookup_sem = threading.BoundedSemaphore(2)

    def on_event(self, ev):
        if not isinstance(ev, dict) or ev.get("kind") != "passage":
            return
        cid = ev.get("camera_id")
        if not isinstance(cid, str) or not K.CID_RE.match(cid):
            return
        p = {k: ev.get(k) for k in PASSAGE_KEYS}
        if p["cls"] is None:
            p["cls"] = ev.get("vclass")
        p["source"] = "live"
        dq = self.passages.get(cid)
        if dq is None:
            if len(self.passages) >= 256:
                return
            dq = self.passages.setdefault(cid, deque(maxlen=PASSAGE_BUF))
        dq.append(p)

    def attach(self, m):
        bus = getattr(getattr(m, "svc", None), "bus", None)
        if bus is None or bus is self.bus:
            return
        with self.lock:
            if bus is self.bus:
                return
            if self.bus is not None:
                try:
                    self.bus.unsubscribe(self.on_event)
                except Exception:  # pragma: no cover
                    pass
            bus.subscribe(self.on_event)
            self.bus = bus

    def stop_all(self):
        for s in list(self.sessions.values()):
            try:
                s.stop()
            except Exception:  # pragma: no cover
                log.debug("autosetup stop", exc_info=True)
        if self.bus is not None:
            try:
                self.bus.unsubscribe(self.on_event)
            except Exception:  # pragma: no cover
                pass
            self.bus = None


def stop_all() -> None:
    """Servera izslēgšanai: aptur visas ātrās iestatīšanas sesijas (visos maršrutētājos)."""
    for st in list(_STATES):
        st.stop_all()


# ------------------------------------------------------------------------------------- palīgi
def _now_iso(ts: float | None = None) -> str:
    return datetime.fromtimestamp(ts if ts is not None else time.time(), K.RIGA).isoformat(timespec="seconds")


def _iso_ts(s) -> float | None:
    try:
        return datetime.fromisoformat(str(s)).timestamp() if s else None
    except (TypeError, ValueError):
        return None


def _pt(v, field: str) -> list[float]:
    x, y = float(v[0]), float(v[1])
    if not (math.isfinite(x) and math.isfinite(y)) or not (-0.05 <= x <= 1.05 and -0.05 <= y <= 1.05):
        _err("bad_input", field=field)
    return [x, y]


def _zone_cfg(old: dict | None, z: ZoneIn) -> dict:
    """ZoneIn → kameras `zone` sadaļa. Zīmē norādīto ātrumu glabā tikai, ja tas atšķiras no likumā
    noteiktā (CSN 102. – zīme attiecas uz visiem TL, tāpēc noklusējuma vērtība nedrīkst kļūt par "zīmi")."""
    out = dict(old or {})
    out["type"] = z.type
    if z.posted and z.posted != A.default_limit(z.type):
        out["posted"] = int(z.posted)
    else:
        out.pop("posted", None)
    if z.posted_heavy:
        out["posted_heavy"] = int(z.posted_heavy)
    else:
        out.pop("posted_heavy", None)
    if z.seasonal:
        out["seasonal"] = {"value": int(z.seasonal.value), "from": z.seasonal.from_, "to": z.seasonal.to}
    else:
        out.pop("seasonal", None)
    return out


def _limit_of(zone: dict | None) -> int:
    z = zone or {}
    try:
        return int(z.get("posted") or A.default_limit(z.get("type") or "urban"))
    except (TypeError, ValueError):
        return 90


def _location_cfg(old: dict | None, b: PlaceIn) -> dict | None:
    if b.lat is None or b.lon is None:
        return None
    out = dict(old or {})
    out.update({"lat": round(float(b.lat), 6), "lon": round(float(b.lon), 6)})
    if b.heading_deg is not None:
        out["heading_deg"] = round(float(b.heading_deg) % 360.0, 1)
    if b.road.strip():
        out["road"] = b.road.strip()[:120]
    if b.place.strip():
        out["place"] = b.place.strip()[:120]
    return out


def _display(cam: dict, st: dict) -> str:
    """Režīms kameru tabulai: monitoring | enforcement | enforcement_locked."""
    if st["legacy"]:
        return "enforcement" if ((cam.get("rules") or {}).get("speeding")) else "monitoring"
    if st["mode"] != "enforcement":
        return "monitoring"
    return "enforcement" if A.speeding_allowed(cam) else "enforcement_locked"


def _enf(cam: dict, now: float | None = None) -> dict:
    now = time.time() if now is None else now
    st = A.enforcement_status(cam, now)
    v = st.get("verification") or {}
    exp = (float(v["ts"]) + A.CHECK_VALID_S) if v.get("ts") else None
    st.update({"display": _display(cam, st), "speeding_rule": bool((cam.get("rules") or {}).get("speeding")),
               "verification_expires_at": _now_iso(exp) if exp else None,
               "verification_expired": bool(exp is not None and now > exp),
               "check_valid_days": round(A.CHECK_VALID_S / 86400)})
    return st


# ------------------------------------------------------------------------------------- maršrutētājs
def make_router(deps) -> APIRouter:
    r = APIRouter(prefix="/api/autosetup", tags=["autosetup"])
    S = _State()
    _STATES.append(S)
    store_box: dict[str, K.CalibStore] = {}

    def mgr():
        m = deps.manager()
        if m is None:
            raise HTTPException(503, "Sistēma startē")
        S.attach(m)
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

    def audit(u, action, target, details):
        try:
            deps.audit(u, action, target, details)
        except Exception:   # audits nedrīkst nojaukt darbību, bet kļūdu reģistrējam
            log.exception("audita ieraksts neizdevās: %s %s", action, target)

    def write_cfg(m, cid: str, cam: dict, restart: bool = False):
        with S.cfg_lock:
            C.save_camera(cam)
            m.cams[cid] = cam
        w = m.workers.get(cid)
        if not cam.get("enabled", True):
            m.stop(cid)
        elif restart or w is None or getattr(w, "status", "") in ("error", "ended"):
            m.start(cid)
        else:
            w.reconfigure(cam)

    def checks_log(m, cid: str, rec: dict):
        p = C.data_dir(m.cfg) / "calibration" / _cid(cid) / "autosetup_checks.jsonl"
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            with S.cfg_lock, open(p, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
        except OSError:
            log.exception("[%s] pārbaudes žurnāls", cid)

    def session_view(cid: str, full: bool = False) -> dict | None:
        s = S.sessions.get(cid)
        if s is None:
            return None
        out = s.snapshot(full=full)
        meta = S.meta.get(cid) or {}
        out["applied"] = meta.get("applied")
        out["zone"] = meta.get("zone")
        out["location"] = meta.get("location")
        out["height_m"] = meta.get("height_m")
        out["lane_width_m"] = meta.get("lane_width_m")  # lai 1. solis atkārtotai palaišanai paturētu ievadīto
        return out

    def gc_sessions():
        now = time.time()
        for k, s in list(S.sessions.items()):
            if not s.alive() and now - (S.meta.get(k) or {}).get("ended_at", now) > KEEP_DONE_S:
                S.sessions.pop(k, None)
                S.meta.pop(k, None)
            elif not s.alive() and "ended_at" not in (S.meta.get(k) or {}):
                S.meta.setdefault(k, {})["ended_at"] = now

    def set_cam(m, cid: str, cam: dict, fn):
        """Kameras konfigurācijas maiņa zem bloķēšanas (pēdējā versija no m.cams)."""
        with S.cfg_lock:
            new = copy.deepcopy(m.cams.get(cid) or cam)
            fn(new)
            write_cfg(m, cid, new)
        return new

    # -------------------------------------------------------------- uzziņas
    @r.get("/zone_types")
    def zone_types(u=Depends(deps.user)):
        _role(u, READ_ROLES)
        seas = None
        try:
            from .legal import law
            seas = (law.legal().get("speed_limits") or {}).get("seasonal")
        except Exception:  # pragma: no cover
            seas = None
        return {"items": A.zone_types(), "seasonal": seas or [{"value": 100, "from": "03-01", "to": "11-30"}]}

    @r.post("/road_lookup", dependencies=[Depends(_limit)])
    def road_lookup(b: LookupIn, u=Depends(deps.user)):
        _role(u, READ_ROLES)
        m = mgr()
        url = ((m.cfg or {}).get("autosetup") or {}).get("overpass_url")
        url = None if url is None else str(url)
        key = (round(b.lat, 4), round(b.lon, 4), None if b.heading_deg is None else round(b.heading_deg / 15.0))
        now = time.monotonic()
        hit = S.lookups.get(key)
        if hit and now - hit[0] < LOOKUP_TTL_S:
            return {**hit[1], "cached": True}
        if not S.lookup_sem.acquire(timeout=10):
            _err("busy", 429)
        try:
            res = A.road_lookup(b.lat, b.lon, b.heading_deg, url=url)
        except ValueError:
            _err("bad_coordinates")
        finally:
            S.lookup_sem.release()
        if res.get("ok"):
            if len(S.lookups) >= LOOKUP_MAX:
                S.lookups.clear()
            S.lookups[key] = (now, res)
        return res

    @r.get("/overview")
    def overview(u=Depends(deps.user)):
        """Režīms katrai kamerai (kameru tabulai) – bez pārbaudes detaļām; jebkurš lietotājs."""
        m = mgr()
        now = time.time()
        out = {}
        for cid, cam in list(m.cams.items()):
            st = _enf(cam, now)
            s = S.sessions.get(cid)
            out[cid] = {"mode": st["mode"], "display": st["display"], "legacy": st["legacy"],
                        "verified": st["verified"], "reason": st["reason"],
                        "session": None if s is None else s.status}
        return {"items": out}

    # -------------------------------------------------------------- sesija
    @r.get("/{cid}/status")
    def status(cid: str, full: bool = False, u=Depends(deps.user)):
        _role(u, READ_ROLES)
        m = mgr()
        cam = cam_of(m, cid)
        with S.lock:
            gc_sessions()
        cal = cam.get("calibration") or {}
        return {"camera_id": cid, "name": cam.get("name") or cid, "session": session_view(cid, full),
                "enforcement": _enf(cam), "zone": cam.get("zone") or None, "location": cam.get("location") or None,
                "calibration": {"version": cal.get("version"), "hash": cal.get("hash"), "method": cal.get("method"),
                                "calibrated": bool(cal.get("homography")), "frame_size": cal.get("frame_size"),
                                "rating": (cal.get("quality") or {}).get("rating")},
                "running": m.workers.get(cid) is not None}

    @r.post("/{cid}/start", dependencies=[Depends(_limit)])
    def start(cid: str, b: StartIn, u=Depends(deps.user)):
        _role(u, ADMIN)
        m = mgr()
        cam = cam_of(m, cid)
        with S.lock:
            gc_sessions()
            old = S.sessions.get(cid)
            if old is not None and old.alive():
                if not b.restart:
                    _err("already_running", 409)
                old.stop()
                old.join(5)
            alive = [s for k, s in S.sessions.items() if k != cid and s.alive()]
            if len(alive) >= MAX_SESSIONS:
                _err("busy", 429, max=MAX_SESSIONS)
            w = m.workers.get(cid)
            use_worker = (w is not None and getattr(w, "traj_log", None) is not None
                          and getattr(w, "status", "") not in ("error", "ended"))
            if not use_worker and sum(1 for s in alive if s.feed.kind == "own") >= MAX_OWN:
                _err("busy", 429, max=MAX_OWN)
            zone = _zone_cfg(cam.get("zone"), b.zone) if b.zone else dict(cam.get("zone") or {})
            o = _opts(m, cid, w, {})
            lim = _limit_of(zone)
            o["posted_kmh"] = lim
            o["speed_kmh"] = min(250, lim + 20)
            if use_worker:
                feed = A.WorkerFeed(lambda: m.workers.get(cid))
            else:
                sysc = (m.cfg or {}).get("system", {}) or {}
                feed = A.OwnFeed(cam, get_worker=lambda: m.workers.get(cid), duration_s=A.OWN_ANALYSIS_S,
                                 model=str(sysc.get("model") or "yolo11s.pt"), device=str(sysc.get("device") or "auto"))
            sess = A.Session(cid, feed, opts=o, height_m=b.height_m, lane_width_m=b.lane_width_m,
                             max_s=A.MAX_WAIT_S, frame_size=_frame_size(m, cid, w))
            S.sessions[cid] = sess
            S.meta[cid] = {"zone": zone or None, "location": _location_cfg(cam.get("location"), b),
                           "height_m": b.height_m, "lane_width_m": b.lane_width_m,
                           "started_by": u.get("username"), "applied": None}
            sess.start()
        audit(u, "autosetup_start", cid, {"source": feed.kind, "zone": zone.get("type"), "limit_kmh": lim,
                                          "height_m": b.height_m})
        log.info("[%s] ātrā iestatīšana: sesija sākta (%s)", cid, feed.kind)
        return {"ok": True, "session": session_view(cid)}

    @r.post("/{cid}/stop")
    def stop(cid: str, u=Depends(deps.user)):
        _role(u, ADMIN)
        m = mgr()
        cam_of(m, cid)
        s = S.sessions.get(cid)
        if s is None:
            _err("no_session", 404)
        s.stop()
        audit(u, "autosetup_stop", cid, {"status": s.status})
        return {"ok": True, "session": session_view(cid)}

    @r.post("/{cid}/apply", dependencies=[Depends(_limit)])
    def apply(cid: str, b: ApplyIn, u=Depends(deps.user)):
        _role(u, ADMIN)
        m = mgr()
        cam = cam_of(m, cid)
        s = S.sessions.get(cid)
        res = copy.deepcopy(s.result) if s is not None and s.result else None
        if not res or not res.get("ok"):
            _err("no_result", 409)
        meta = S.meta.get(cid) or {}
        asm = res.get("assessment") or {}
        rating = asm.get("rating") or "red"
        if rating == "red" and not b.acknowledge:
            _err("rating_red_ack_required", 409, reasons=asm.get("reasons"))
        zimg = (res.get("zone") or {}).get("image")
        rec = {"method": "auto", "inputs": {}, "checks": [],
               "measurement_zone": _scene_value("measurement_zone", zimg) if zimg else None,
               "frame_size": res["frame_size"], "image_points": res["image_points"],
               "world_points": res["world_points"], "homography": res["homography"], "camera": res.get("camera"),
               "quality": res.get("quality"), "warnings": res.get("warnings"), "assumptions": res.get("assumptions"),
               "region": res.get("region"), "travel_dir": res.get("travel_dir"), "solver": K.SOLVER,
               "acknowledged_red": bool(rating == "red"),
               "conditions": {k: s.opts.get(k) for k in ("fps", "imgsz", "window_s", "speed_kmh", "posted_kmh")},
               "autosetup": {"assessment": asm, "estimate": res.get("estimate"), "scale": res.get("scale"),
                             "source": s.feed.kind, "tracks": s.usable, "plates": s.plates,
                             "lanes": len(res.get("lanes") or []), "height_m": meta.get("height_m")}}
        comment = (b.comment or "").strip() or "Ātrā iestatīšana (automātiskā kalibrācija no satiksmes)"
        try:
            out = store(m).save(cid, rec, u.get("username", "?"), comment)
        except K.CalibError as e:
            _err(e.code, 409)
        zone = _zone_cfg(cam.get("zone"), b.zone) if b.zone else meta.get("zone")
        loc = _location_cfg(cam.get("location"), b) if b.lat is not None else meta.get("location")
        lanes = res.get("lanes") or []
        asu_old = cam.get("autosetup") or {}
        replace = b.replace_lanes if b.replace_lanes is not None else \
            (not cam.get("lanes") or bool(asu_old.get("lanes_auto")))
        info = {}

        def upd(new: dict):
            new["calibration"] = _cfg_cal(out)
            if zimg:
                new["measurement_zone"] = rec["measurement_zone"]
            if replace and lanes:
                new["lanes"] = _scene_value("lanes", [{"id": ln.get("id"), "polygon": ln.get("polygon"),
                                                       "kind": "normal", "direction": ln.get("direction")}
                                                      for ln in lanes[:16]])
            if res.get("approach_point"):
                new["approach_point"] = _scene_value("approach_point", res["approach_point"])
            if zone:
                new["zone"] = zone
            if loc:
                new["location"] = loc
            rules, saved = A.monitoring_rules(new.get("rules"))
            asu = dict(new.get("autosetup") or {})
            if new.get("mode") == "monitoring" and "saved_rules" in asu:
                saved = asu["saved_rules"]          # jau monitoringā – paturam sākotnējos noteikumus
            new["rules"] = rules
            new["mode"] = "monitoring"
            asu.update({"saved_rules": saved, "applied_at": _now_iso(), "applied_by": u.get("username"),
                        "version": out["version"], "rating": rating,
                        "lanes_auto": bool(lanes) if replace else bool(asu.get("lanes_auto"))})
            new["autosetup"] = asu
            info["cam"] = new
        set_cam(m, cid, cam, upd)
        s.stop()
        meta["applied"] = {"version": out["version"], "hash": out["hash"], "at": _now_iso(), "rating": rating}
        S.meta[cid] = meta
        audit(u, "autosetup_apply", cid, {"version": out["version"], "hash": out["hash"], "rating": rating,
                                          "zone": (zone or {}).get("type"), "limit_kmh": _limit_of(zone),
                                          "lanes": len(lanes) if replace else None, "mode": "monitoring"})
        log.info("[%s] ātrā iestatīšana: kalibrācija v%s piemērota (%s), režīms monitorings",
                 cid, out["version"], rating)
        new = info["cam"]
        return {"ok": True, "version": out["version"], "hash": out["hash"], "rating": rating, "mode": "monitoring",
                "lanes_replaced": bool(replace and lanes), "enforcement": _enf(new)}

    # -------------------------------------------------------------- pārbaudes
    def store_check(m, cid: str, u, chk: dict, action: str) -> dict:
        cam = m.cams.get(cid) or {}
        cal = cam.get("calibration") or {}
        rec = A.check_record(chk, cal, u.get("username", "?"))

        def upd(new: dict):
            c = dict(new.get("calibration") or {})
            c["verification"] = rec        # pēdējā pārbaude nosaka (arī neveiksmīga bloķē sodus)
            new["calibration"] = c
        new = set_cam(m, cid, cam, upd)
        checks_log(m, cid, {**rec, "camera_id": cid})
        audit(u, action, cid, {"passed": rec.get("passed"), "reason": rec.get("reason"),
                               "version": rec.get("calibration_version"), "hash": rec.get("calibration_hash"),
                               **{k: rec.get(k) for k in ("distance_m", "measured_m", "error_pct", "gps_kmh",
                                                          "measured_kmh", "error_kmh", "tolerance_kmh") if k in rec}})
        return {"ok": True, "passed": bool(rec.get("passed")), "check": rec, "enforcement": _enf(new)}

    def calibrated(cam: dict) -> dict:
        cal = cam.get("calibration") or {}
        if not cal.get("homography"):
            _err("not_calibrated", 409)
        return cal

    @r.post("/{cid}/verify/control_distance", dependencies=[Depends(_limit)])
    def verify_control(cid: str, b: ControlIn, u=Depends(deps.user)):
        _role(u, ADMIN)
        m = mgr()
        cam = cam_of(m, cid)
        cal = calibrated(cam)
        a, bb = _pt(b.a, "a"), _pt(b.b, "b")
        fs = tuple(cal.get("frame_size") or _frame_size(m, cid, m.workers.get(cid)))
        try:
            chk = A.check_control_distance(cal["homography"], a, bb, b.distance_m, fs)
        except (ValueError, TypeError, ZeroDivisionError):
            _err("bad_input", field="homography")
        return store_check(m, cid, u, chk, "autosetup_verify_distance")

    def recent_passages(m, cid: str, cal: dict, ts: float | None, window: float) -> tuple[list, list]:
        live = list(S.passages.get(cid) or [])
        rows = []
        try:
            t = float(ts if ts is not None else time.time())
            lo = max(t - window, _iso_ts(cal.get("saved_at")) or 0.0)
            db = getattr(getattr(m, "svc", None), "db", None)
            if db is not None:
                for r_ in db.q("SELECT track_id, ts, speed_kmh, speed_sigma, vclass FROM passages "
                               "WHERE camera_id=? AND ts>=? AND ts<=? AND speed_kmh IS NOT NULL "
                               "ORDER BY ts DESC LIMIT 200", (cid, lo, t + window)):
                    rows.append({"ts": r_.get("ts"), "track": r_.get("track_id"), "speed": r_.get("speed_kmh"),
                                 "sigma": r_.get("speed_sigma"), "cls": r_.get("vclass"), "valid": None,
                                 "source": "db"})
        except Exception:  # pragma: no cover - DB nav obligāta
            log.debug("autosetup passages db", exc_info=True)
        return live, rows

    @r.get("/{cid}/passages")
    def passages(cid: str, u=Depends(deps.user)):
        """Pēdējie caurbraukšanas notikumi kontrolbraucienam (bez numura zīmes)."""
        _role(u, READ_ROLES)
        m = mgr()
        cam_of(m, cid)
        items = list(S.passages.get(cid) or [])[-20:][::-1]
        return {"items": [{k: p.get(k) for k in (*PASSAGE_KEYS, "source")} for p in items]}

    @r.post("/{cid}/verify/drive", dependencies=[Depends(_limit)])
    def verify_drive(cid: str, b: DriveIn, u=Depends(deps.user)):
        _role(u, ADMIN)
        m = mgr()
        cam = cam_of(m, cid)
        cal = calibrated(cam)
        now = time.time()
        if b.ts is not None and abs(b.ts - now) > 86400:
            _err("bad_input", field="ts")
        live, rows = recent_passages(m, cid, cal, b.ts, A.DRIVE_WINDOW_S)
        p = A.match_passage(live, b.ts, track=b.track, calibration_hash=cal.get("hash"))
        if p is None:
            p = A.match_passage(rows, b.ts, track=b.track)
        chk = A.check_drive(b.gps_kmh, p)
        if p is not None and isinstance(chk.get("passage"), dict):
            chk["passage"]["source"] = p.get("source")
            chk["dt_s"] = round(abs(float(p.get("ts") or 0) - float(b.ts if b.ts is not None else now)), 1)
        if b.note:
            chk["note"] = b.note
        return store_check(m, cid, u, chk, "autosetup_verify_drive")

    # -------------------------------------------------------------- režīms
    @r.get("/{cid}/enforcement")
    def enforcement(cid: str, u=Depends(deps.user)):
        _role(u, READ_ROLES)
        m = mgr()
        return _enf(cam_of(m, cid))

    @r.post("/{cid}/mode", dependencies=[Depends(_limit)])
    def mode(cid: str, b: ModeIn, u=Depends(deps.user)):
        _role(u, ADMIN)
        m = mgr()
        cam = cam_of(m, cid)
        if b.mode == "enforcement":
            st = _enf(cam)
            if not st["enforcement_allowed"]:
                _err("enforcement_locked", 409, reason=st["reason"] or "not_verified")
            if st["verification_expired"]:
                _err("enforcement_locked", 409, reason="verification_expired")

        def upd(new: dict):
            asu = dict(new.get("autosetup") or {})
            if b.mode == "enforcement":
                new["rules"] = A.enforcement_rules(new.get("rules"), asu.pop("saved_rules", None))
            else:
                rules, saved = A.monitoring_rules(new.get("rules"))
                if not (new.get("mode") == "monitoring" and "saved_rules" in asu):
                    asu["saved_rules"] = saved
                new["rules"] = rules
            new["mode"] = b.mode
            asu.update({"mode_at": _now_iso(), "mode_by": u.get("username")})
            new["autosetup"] = asu
        new = set_cam(m, cid, cam, upd)
        st = _enf(new)
        audit(u, "autosetup_mode", cid, {"mode": b.mode, "comment": b.comment[:500],
                                         "verification": (st.get("verification") or {}).get("id"),
                                         "version": (new.get("calibration") or {}).get("version")})
        log.info("[%s] režīms: %s", cid, b.mode)
        return {"ok": True, "mode": b.mode, "enforcement": st}

    return r
