"""Metroloģiskās lauka pārbaudes REST API (/api/metrology).

Reģistrācija (server.py):  app.include_router(api_metrology.make_router(deps))
`deps`: manager() → Manager (.cfg, .svc, .cams), user, need(role), audit(u, action, target="", details=None).

Tiesības: lasīšana – jebkurš autentificēts lietotājs; sesiju/braucienu labošana un protokola izveide –
supervisor/admin (auditors tikai lasa); pieņemšanas kritēriju maiņa – tikai admin.
Numura zīmes netiek glabātas vai atgrieztas atklātā veidā (tikai HMAC pseidonīms, API atgriež has_plate).
"""
from __future__ import annotations

import logging
import re
import threading

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import metrology as MT

log = logging.getLogger("radar.metrology.api")

EDIT_ROLES = ("supervisor", "admin")
CID_RE = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")
MAX_CSV_CHARS = 2_000_000


class SessionIn(BaseModel):
    camera_id: str = Field(min_length=1, max_length=64)
    title: str | None = Field(default=None, max_length=300)
    location: str | None = Field(default=None, max_length=300)
    reference_device: str | None = Field(default=None, max_length=300)
    reference_serial: str | None = Field(default=None, max_length=120)
    reference_cert: str | None = Field(default=None, max_length=300)
    operator: str | None = Field(default=None, max_length=200)
    conditions: str | None = Field(default=None, max_length=500)
    notes: str | None = Field(default=None, max_length=2000)
    t_from: float | None = None
    t_to: float | None = None
    clock_offset_s: float | None = Field(default=None, ge=-3600, le=3600)
    match_window_s: float | None = Field(default=None, ge=0.1, le=30)
    criteria: dict | None = None


class SessionPatch(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    location: str | None = Field(default=None, max_length=300)
    reference_device: str | None = Field(default=None, max_length=300)
    reference_serial: str | None = Field(default=None, max_length=120)
    reference_cert: str | None = Field(default=None, max_length=300)
    operator: str | None = Field(default=None, max_length=200)
    conditions: str | None = Field(default=None, max_length=500)
    notes: str | None = Field(default=None, max_length=2000)
    t_from: float | None = None
    t_to: float | None = None
    clock_offset_s: float | None = Field(default=None, ge=-3600, le=3600)
    match_window_s: float | None = Field(default=None, ge=0.1, le=30)
    criteria: dict | None = None


class RunIn(BaseModel):
    ts: str | float = Field(description="ISO 8601, 'dd.mm.yyyy HH:MM:SS' (Rīgas laiks) vai Unix sekundes")
    ref_kmh: float = Field(ge=1, le=350)
    lane: str | None = Field(default=None, max_length=20)
    plate: str | None = Field(default=None, max_length=20)
    note: str | None = Field(default=None, max_length=200)


class RunsIn(BaseModel):
    runs: list[RunIn] = Field(min_length=1, max_length=500)


class CsvIn(BaseModel):
    csv: str = Field(min_length=1, max_length=MAX_CSV_CHARS)


def make_router(deps) -> APIRouter:
    r = APIRouter(prefix="/api/metrology", tags=["metrology"])
    gen_lock = threading.Lock()

    def mgr():
        m = deps.manager()
        if m is None:
            raise HTTPException(503, "Sistēma startē")
        return m

    def editor(u: dict):
        if u.get("role") not in EDIT_ROLES:
            raise HTTPException(403, "Nepietiekamas tiesības (nepieciešams supervisor vai admin)")

    def admin(u: dict):
        if u.get("role") != "admin":
            raise HTTPException(403, "Nepietiekamas tiesības (nepieciešams admin)")

    def audit(u, action, target="", details=None):
        try:
            deps.audit(u, action, target, details)
        except Exception:
            log.exception("audita ieraksts neizdevās: %s %s", action, target)

    def cam_check(m, cid: str) -> dict:
        if not CID_RE.match(cid or ""):
            raise HTTPException(400, "Nederīgs kameras ID")
        cams = getattr(m, "cams", None)
        if cams is not None and cid not in cams:
            raise HTTPException(404, "Kamera nav atrasta")
        return (cams or {}).get(cid) or {}

    def sess(m, sid: str) -> dict:
        if not MT.SID_RE.match(sid or ""):
            raise HTTPException(400, "Nederīgs sesijas ID")
        s = MT.get_session(m.svc.db, sid)
        if not s:
            raise HTTPException(404, "Sesija nav atrasta")
        return s

    def wrap(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except KeyError:
            raise HTTPException(404, "Nav atrasts") from None
        except PermissionError as e:
            raise HTTPException(409, str(e)) from None
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

    # ---------------------------------------------------------------- kritēriji
    @r.get("/criteria")
    def get_criteria(u=Depends(deps.user)):
        m = mgr()
        return {"criteria": MT.criteria(m.svc.db, m.cfg), "defaults": MT.DEFAULT_CRITERIA,
                "limits": MT.CRITERIA_LIMITS, "settings": MT.settings(m.cfg)}

    @r.put("/criteria")
    def put_criteria(body: dict = Body(...), u=Depends(deps.user)):
        admin(u)
        m = mgr()
        clean = wrap(MT.save_criteria, m.svc.db, body.get("criteria", body), u.get("username", "?"))
        audit(u, "metrology_criteria", "", clean)
        return {"ok": True, "criteria": MT.criteria(m.svc.db, m.cfg)}

    # ---------------------------------------------------------------- sesijas
    @r.get("/sessions")
    def sessions(camera_id: str | None = Query(None, max_length=64), limit: int = Query(100, ge=1, le=500),
                 u=Depends(deps.user)):
        m = mgr()
        if camera_id and not CID_RE.match(camera_id):
            raise HTTPException(400, "Nederīgs kameras ID")
        return {"items": MT.list_sessions(m.svc.db, camera_id, limit)}

    @r.post("/sessions")
    def session_new(b: SessionIn, u=Depends(deps.user)):
        editor(u)
        m = mgr()
        cam_check(m, b.camera_id)
        s = wrap(MT.create_session, m.svc.db, b.camera_id, b.model_dump(), u.get("username", "?"), m.cfg)
        audit(u, "metrology_session_create", s["id"], {"camera_id": b.camera_id})
        return s

    @r.get("/sessions/{sid}")
    def session_get(sid: str, u=Depends(deps.user)):
        return sess(mgr(), sid)

    @r.patch("/sessions/{sid}")
    def session_patch(sid: str, b: SessionPatch, u=Depends(deps.user)):
        editor(u)
        m = mgr()
        sess(m, sid)
        s = wrap(MT.update_session, m.svc.db, sid, b.model_dump(exclude_unset=True))
        audit(u, "metrology_session_update", sid, b.model_dump(exclude_unset=True, exclude={"notes"}))
        return s

    @r.post("/sessions/{sid}/runs")
    def runs_add(sid: str, b: RunsIn, u=Depends(deps.user)):
        editor(u)
        m = mgr()
        sess(m, sid)
        items = []
        for i, x in enumerate(b.runs, 1):
            try:
                items.append({"ts": MT.parse_ts(str(x.ts)), "ref_kmh": float(x.ref_kmh), "lane": x.lane,
                              "plate": x.plate, "note": x.note})
            except ValueError as e:
                raise HTTPException(400, f"Brauciens {i}: {e}") from None
        n = wrap(MT.add_runs, m.svc.db, sid, items, u.get("username", "?"), "manual", m.svc.plate_hash,
                 int(MT.settings(m.cfg)["max_runs"]))
        audit(u, "metrology_runs_add", sid, {"n": n, "source": "manual"})
        return {"ok": True, "added": n}

    @r.post("/sessions/{sid}/runs/csv")
    def runs_csv(sid: str, b: CsvIn, u=Depends(deps.user)):
        editor(u)
        m = mgr()
        sess(m, sid)
        st = MT.settings(m.cfg)
        if len(b.csv.encode("utf-8")) > int(st["max_csv_bytes"]):
            raise HTTPException(413, "CSV fails ir par lielu")
        items, errors = MT.parse_csv(b.csv, int(st["max_runs"]))
        if errors and not items:
            raise HTTPException(400, {"errors": errors[:50]})
        n = wrap(MT.add_runs, m.svc.db, sid, items, u.get("username", "?"), "csv", m.svc.plate_hash,
                 int(st["max_runs"])) if items else 0
        audit(u, "metrology_runs_add", sid, {"n": n, "source": "csv", "errors": len(errors)})
        return {"ok": True, "added": n, "errors": errors[:50], "n_errors": len(errors)}

    @r.delete("/sessions/{sid}/runs/{run_id}")
    def run_delete(sid: str, run_id: int, u=Depends(deps.user)):
        editor(u)
        m = mgr()
        sess(m, sid)
        if not wrap(MT.delete_run, m.svc.db, sid, run_id):
            raise HTTPException(404, "Brauciens nav atrasts")
        audit(u, "metrology_run_delete", sid, {"run_id": run_id})
        return {"ok": True}

    @r.get("/sessions/{sid}/evaluate")
    def evaluate(sid: str, u=Depends(deps.user)):
        m = mgr()
        sess(m, sid)
        return wrap(MT.evaluate_session, m.svc.db, sid, m.cfg)

    @r.post("/sessions/{sid}/protocol")
    def protocol(sid: str, u=Depends(deps.user)):
        editor(u)
        m = mgr()
        s = sess(m, sid)
        cam = cam_check(m, s["camera_id"])
        if not gen_lock.acquire(timeout=30):
            raise HTTPException(429, "Notiek cita protokola izveide")
        try:
            res = wrap(MT.generate_protocol, m.svc, sid, u.get("username", "?"),
                       m.cfg.get("system", {}).get("name", "AI RADAR Latvija"), cam or None,
                       lambda action, target, details: audit(u, action, target, details))
        finally:
            gen_lock.release()
        return res

    # ---------------------------------------------------------------- protokoli
    @r.get("/protocols")
    def protocols(camera_id: str | None = Query(None, max_length=64), limit: int = Query(100, ge=1, le=500),
                  u=Depends(deps.user)):
        m = mgr()
        if camera_id and not CID_RE.match(camera_id):
            raise HTTPException(400, "Nederīgs kameras ID")
        return {"items": MT.list_protocols(m.svc.db, camera_id, limit)}

    def pfile(m, pid: str, name: str):
        if not MT.PID_RE.match(pid or ""):
            raise HTTPException(400, "Nederīgs protokola ID")
        try:
            d = MT.protocol_dir(m.svc.base, pid)
        except ValueError:
            raise HTTPException(400, "Nederīgs protokola ID") from None
        f = d / name
        if not f.is_file():
            raise HTTPException(404, "Fails nav atrasts")
        return f

    @r.get("/protocols/{pid}/pdf")
    def protocol_pdf(pid: str, u=Depends(deps.user)):
        m = mgr()
        f = pfile(m, pid, "protocol.pdf")
        audit(u, "metrology_protocol_download", pid, {"format": "pdf"})
        return FileResponse(f, media_type="application/pdf", filename=f"{pid}.pdf")

    @r.get("/protocols/{pid}/json")
    def protocol_json(pid: str, u=Depends(deps.user)):
        m = mgr()
        f = pfile(m, pid, "protocol.json")
        return FileResponse(f, media_type="application/json", filename=f"{pid}.json")

    @r.get("/protocols/{pid}/verify")
    def protocol_verify(pid: str, u=Depends(deps.user)):
        m = mgr()
        if not MT.PID_RE.match(pid or ""):
            raise HTTPException(400, "Nederīgs protokola ID")
        return wrap(MT.verify_protocol, m.svc.db, m.svc.base, m.svc.sign_key, pid)

    # ---------------------------------------------------------------- caurbraucieni
    @r.get("/passages")
    def passages(camera_id: str = Query(..., max_length=64), t_from: float = Query(...), t_to: float = Query(...),
                 u=Depends(deps.user)):
        m = mgr()
        cam_check(m, camera_id)
        if not (0 <= t_to - t_from <= 7 * 86400):
            raise HTTPException(400, "Laika intervāls 0–7 dienas")
        rows = MT.get_passages(m.svc.db, camera_id, t_from, t_to)[:5000]
        for x in rows:
            x["has_plate"] = bool(x.pop("plate_hash", None))
        return {"items": rows}

    return r
