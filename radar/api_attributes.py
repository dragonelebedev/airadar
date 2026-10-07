"""REST API: TL atribūti (statuss, autoparka sastāvs un kalibrācijas pārbaude, analīze pēc
pieprasījuma) un ReID operatora norādes vidējā ātruma posmiem.

deps = SimpleNamespace(manager(), user, need(role), audit(u, action, target="", details=None)).
Numura zīmes teksts šeit netiek atklāts – tikai pazīme, vai numurs nolasīts.
"""
from __future__ import annotations

import logging
import re
import statistics
import time
from collections import Counter
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import attr_hooks
from .vision import attributes as A
from .vision import reid as R

log = logging.getLogger("radar.api_attributes")

_UID = re.compile(r"^[A-Za-z0-9_.-]{1,160}$")
_CAM = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")

HINT_NOTICE = {
    "lv": "Tikai norāde operatoram – izskata līdzība nav pierādījums. Identitāti pārbauda cilvēks.",
    "ru": "Только подсказка оператору – сходство внешнего вида не является доказательством. Личность проверяет человек.",
    "en": "Operator hint only – appearance similarity is not evidence. A human must confirm identity.",
}


class AnalyzeReq(BaseModel):
    camera_id: str = Field(..., min_length=1, max_length=64)
    box: list[float] = Field(..., min_length=4, max_length=4, description="normalizēts [x1,y1,x2,y2]")


def _table_exists(db) -> bool:
    try:
        return bool(db.q("SELECT name FROM sqlite_master WHERE type='table' AND name='vehicle_observations'"))
    except Exception:  # pragma: no cover
        return False


def _median(v):
    return round(statistics.median(v), 3) if v else None


def fleet_summary(rows: list[dict]) -> dict:
    """Sastāvs un kalibrācijas pārbaude: droši M1 ar izmērītiem izmēriem pret atsauces vidējiem."""
    cats, bodies, cols = Counter(), Counter(), Counter()
    m1 = {"length_m": [], "width_m": [], "height_m": []}
    heavy = {"length_m": [], "width_m": [], "height_m": []}
    for r in rows:
        cats[r["category"] if (r.get("category_conf") or 0) >= 0.75 else "?"] += 1
        bodies[r.get("body") or "?"] += 1
        cols[r["colour"] if (r.get("colour_conf") or 0) >= 0.5 else A.UNKNOWN_COLOUR] += 1
        tgt = m1 if r.get("category") == "M1" and (r.get("category_conf") or 0) >= 0.9 else \
            heavy if r.get("category") in A.HEAVY_CATS and (r.get("category_conf") or 0) >= 0.6 else None
        if tgt is not None:
            for k in tgt:
                if r.get(k) is not None:
                    tgt[k].append(float(r[k]))
    ref = A.CAT_DIMS["M1"]
    check = {}
    for i, k in enumerate(("length_m", "width_m", "height_m")):
        med = _median(m1[k])
        n = len(m1[k])
        st = "insufficient"
        ratio = None
        if med is not None:
            ratio = round(med / ref[i][0], 3)
            if n >= 15:
                st = "ok" if abs(ratio - 1) <= (0.10 if k == "length_m" else 0.07) else "suspect"
        check[k] = {"n": n, "median": med, "reference": ref[i][0], "ratio": ratio, "status": st}
    overall = "suspect" if any(c["status"] == "suspect" for c in check.values()) else \
        "ok" if any(c["status"] == "ok" for c in check.values()) else "insufficient"
    return {"n": len(rows), "categories": dict(cats), "bodies": dict(bodies), "colours": dict(cols),
            "m1_dims": {k: _median(v) for k, v in m1.items()},
            "heavy_dims": {k: _median(v) for k, v in heavy.items()},
            "calibration_check": {"status": overall, "by_dim": check}}


def make_router(deps) -> APIRouter:
    r = APIRouter(tags=["attributes"])

    def svc():
        return deps.manager().svc

    @r.get("/api/attributes/status")
    def status(u=Depends(deps.user)):
        return attr_hooks.status(svc())

    @r.get("/api/attributes/fleet")
    def fleet(camera_id: str | None = None, hours: float = Query(24.0, gt=0, le=24 * 31),
              u=Depends(deps.need("supervisor"))):
        if camera_id and not _CAM.match(camera_id):
            raise HTTPException(400, "camera_id")
        db = svc().db
        if not _table_exists(db):
            return {**fleet_summary([]), "camera_id": camera_id, "hours": hours}
        sql = ("SELECT camera_id, category, category_conf, colour, colour_conf, body, length_m, width_m, "
               "height_m FROM vehicle_observations WHERE ts>=?")
        a: list = [time.time() - hours * 3600]
        if camera_id:
            sql += " AND camera_id=?"
            a.append(camera_id)
        rows = db.q(sql + " ORDER BY ts DESC LIMIT 20000", a)
        return {**fleet_summary(rows), "camera_id": camera_id, "hours": hours}

    @r.post("/api/attributes/analyze")
    def analyze(b: AnalyzeReq, u=Depends(deps.need("admin"))):
        if not _CAM.match(b.camera_id):
            raise HTTPException(400, "camera_id")
        x1, y1, x2, y2 = b.box
        if not all(0.0 <= v <= 1.0 for v in b.box) or x2 - x1 < 0.003 or y2 - y1 < 0.003:
            raise HTTPException(400, "box")
        w = deps.manager().workers.get(b.camera_id)
        if w is None:
            raise HTTPException(404, "camera")
        frame = getattr(w, "latest_raw", None)
        if frame is None:
            raise HTTPException(409, "no frame")
        H, W = frame.shape[:2]
        box = (x1 * W, y1 * H, x2 * W, y2 * H)
        cal = (w.cam.get("calibration") or {}) if isinstance(w.cam, dict) else {}
        camp = A.camera_params_from_config(cal)
        va = A.analyze(frame.copy(), box, calib=getattr(w, "calib", None), camera_params=camp,
                       cfg=attr_hooks.config(svc()))
        cam = A.camera_for(getattr(w, "calib", None), (W, H), camp)
        deps.audit(u, "attributes_analyze", b.camera_id, {"box": [round(v, 4) for v in b.box]})
        return {"attributes": va.as_dict(), "camera_model": cam.info() if cam else None,
                "enforcement": A.enforcement_classes("car", va)}

    # ---------------------------------------------------------------- ReID
    def _index():
        s = svc()
        idx = getattr(s, "_vehicle_index", None)
        if idx is None:
            if not _table_exists(s.db):
                raise HTTPException(404, "reid index")
            idx = R.get_index(s, attr_hooks.config(s)["reid"])
        return idx

    def _sections_for(cam_id: str) -> list[dict]:
        return [x for x in (svc().sections or []) if cam_id in (x.get("entry_camera"), x.get("exit_camera"))]

    @r.get("/api/reid/section_hints")
    def section_hints(violation_id: int | None = Query(None, ge=1), uid: str | None = None,
                      u=Depends(deps.need("operator"))):
        s = svc()
        if violation_id is not None:
            v = s.db.violation(violation_id)
            if not v:
                raise HTTPException(404, "violation")
            m = v.get("measured") if isinstance(v.get("measured"), dict) else {}
            uid = ((m or {}).get("vehicle") or {}).get("obs")
        if not uid or not _UID.match(uid):
            raise HTTPException(404, "observation")
        o = _index().get(uid)
        if o is None:
            return {"observation": None, "sections": [], "notice": HINT_NOTICE, "reason": "expired_or_unknown"}
        c = attr_hooks.config(s)["reid"]["section"]
        out = []
        for sec in _sections_for(o.camera_id):
            out.append({"id": sec.get("id"), "name": sec.get("name"),
                        "role": "exit" if sec.get("exit_camera") == o.camera_id else "entry",
                        "candidates": R.section_candidates(_index(), o, sec, c)})
        deps.audit(u, "reid_section_hints", uid, {"violation_id": violation_id,
                                                   "n": sum(len(x["candidates"]) for x in out)})
        return {"observation": o.public(), "sections": out, "notice": HINT_NOTICE}

    @r.get("/api/reid/recent")
    def recent(camera_id: str, minutes: float = Query(30.0, gt=0, le=24 * 60), unread_only: bool = True,
               u=Depends(deps.need("operator"))):
        if not _CAM.match(camera_id):
            raise HTTPException(400, "camera_id")
        now = time.time()
        obs = _index().window(camera_id, now - minutes * 60, now, limit=200)
        if unread_only:
            obs = [o for o in obs if not o.plate_key or o.plate_conf < 0.6]
        obs.sort(key=lambda o: -o.ts)
        deps.audit(u, "reid_recent", camera_id, {"minutes": minutes, "n": len(obs)})
        return [o.public() for o in obs[:200]]

    @r.get("/api/reid/observations/{uid}/image")
    def obs_image(uid: str, u=Depends(deps.need("operator"))):
        if not _UID.match(uid):
            raise HTTPException(404)
        o = _index().get(uid)
        if o is None or not o.evidence:
            raise HTTPException(404)
        base = (svc().transient_dir() / "reid").resolve()
        p = Path(o.evidence).resolve()
        if base not in p.parents or not p.is_file():
            raise HTTPException(404)
        deps.audit(u, "reid_image_view", uid)
        return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    return r
