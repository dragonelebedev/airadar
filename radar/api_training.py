"""REST API: nepārtrauktās mācīšanās konveijers – datu kopa, vācēja konfigurācija, iezīmēšanas rinda,
apmācības darbi un modeļu reģistrs.

Tiesības: apmācības dati ir personas dati (numuri, cilvēki) → viss ir tikai administratoram, izņemot
tikai lasāmu kopsavilkumu (statistika, darbu saraksts, modeļu reģistrs bez attēliem) vadītājam
(supervisor). Visas izmaiņas tiek auditētas. Attēli tiek pasniegti tikai no datu kopas direktorijas
(aizsardzība pret ceļa pārlēkšanu – `safe_join`).

deps = SimpleNamespace(manager(), user, need(role), audit(u, action, target="", details=None)).
"""
from __future__ import annotations

import base64
import logging
import re
import threading
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from .training.collector import COLLECTOR
from .training.common import is_safe_id, label_classes
from .training.jobs import JOB_TYPES, JOBS
from .training.registry import KINDS, PRIMARY, REGISTRY, PromotionError

log = logging.getLogger("radar.api_training")

_CAM = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_MID = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")
_lock = threading.Lock()


class ConfigPatch(BaseModel):
    patch: dict = Field(default_factory=dict)


class SubmitReq(BaseModel):
    action: str = Field(..., pattern="^(accept|correct|reject)$")
    boxes: list[dict] | None = None
    plate_text: str | None = Field(None, max_length=16)
    plate_box: list[float] | None = Field(None, min_length=4, max_length=4)
    foreign: bool = False
    note: str = Field("", max_length=500)


class JobReq(BaseModel):
    type: str = Field(..., max_length=40)
    params: dict = Field(default_factory=dict)


class PromoteReq(BaseModel):
    force: bool = False
    reason: str = Field("", max_length=500)


def ensure_configured(manager) -> None:
    """Vācējs, darbu izpildītājs un reģistrs – konfigurē vienreiz (arī ja Manager to vēl nav izdarījis)."""
    with _lock:
        cfg = manager.cfg
        base = Path(cfg["system"]["data_dir"])
        if COLLECTOR.base is None or COLLECTOR.store is None:
            COLLECTOR.configure(cfg, base)
        if REGISTRY.base is None:
            REGISTRY.configure(base)
        if JOBS.base is None:
            JOBS.configure(base, cfg, training_cfg_fn=lambda: dict(COLLECTOR.cfg))


def make_router(deps) -> APIRouter:
    r = APIRouter(prefix="/api/training", tags=["training"])
    admin = deps.need("admin")
    sup = deps.need("supervisor")

    def store():
        ensure_configured(deps.manager())
        if COLLECTOR.store is None:
            raise HTTPException(503, "Datu kopa nav pieejama")
        return COLLECTOR.store

    def item_or_404(iid: int) -> dict:
        it = store().item(iid)
        if it is None:
            raise HTTPException(404, "Ieraksts nav atrasts")
        return it

    # ------------------------------------------------------------ pārskats
    @r.get("/stats")
    def stats(u=Depends(sup)):
        st = store().stats()
        m = deps.manager()
        st["collector"] = COLLECTOR.runtime()
        st["camera_flags"] = {cid: COLLECTOR.camera_enabled(cid) for cid in (m.cams or {})}
        st["camera_names"] = {cid: (c.get("name") or cid) for cid, c in (m.cams or {}).items()}
        st["label_classes"] = label_classes(COLLECTOR.cfg)
        return st

    @r.get("/config")
    def get_config(u=Depends(admin)):
        store()
        return COLLECTOR.public_config()

    @r.put("/config")
    def put_config(b: ConfigPatch, u=Depends(admin)):
        store()
        try:
            res = COLLECTOR.update_config(b.patch)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        deps.audit(u, "training.config", "collector", {"patch": b.patch})
        return res

    # ------------------------------------------------------------ iezīmēšana
    def _view(it: dict) -> dict:
        s = store()
        v = s.view(it)
        v["has_plate_crop"] = it["kind"] == "plate" and s.plate_crop_path(it).exists()
        v["history"] = s.history(it["id"])
        return v

    @r.get("/queue/next")
    def queue_next(kind: str = Query("frame", pattern="^(frame|plate)$"), camera: str | None = None,
                   exclude: str = Query("", max_length=2000), u=Depends(admin)):
        if camera and not _CAM.match(camera):
            raise HTTPException(400, "Nederīga kamera")
        ex = [int(x) for x in exclude.split(",") if x.strip().isdigit()][:200]
        it = store().next_item(u["username"], kind, camera, exclude=ex)
        if it is None:
            return {"item": None, "classes": label_classes(COLLECTOR.cfg)}
        return {"item": _view(it), "classes": label_classes(COLLECTOR.cfg)}

    @r.get("/items")
    def items(kind: str | None = Query(None, pattern="^(frame|plate)$"),
              status: str | None = Query(None, pattern="^(new|skipped|accepted|corrected|rejected)$"),
              camera: str | None = None, split: str | None = Query(None, pattern="^(train|val|gap)$"),
              limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0), u=Depends(admin)):
        if camera and not _CAM.match(camera):
            raise HTTPException(400, "Nederīga kamera")
        s = store()
        return [s.view(it) for it in s.list_items(kind, status, camera, split, limit, offset)]

    @r.get("/items/{iid}")
    def item(iid: int, u=Depends(admin)):
        return _view(item_or_404(iid))

    @r.post("/items/{iid}/submit")
    def submit(iid: int, b: SubmitReq, u=Depends(admin)):
        item_or_404(iid)
        try:
            it = store().submit(iid, u["username"], b.action, boxes=b.boxes, plate_text=b.plate_text,
                                plate_box=b.plate_box, foreign=b.foreign, note=b.note)
        except PermissionError as e:
            raise HTTPException(409, str(e)) from None
        except (ValueError, TypeError) as e:
            raise HTTPException(400, str(e)) from None
        deps.audit(u, "training.label", str(iid), {"action": b.action, "kind": it["kind"]})
        return _view(it)

    @r.post("/items/{iid}/skip")
    def skip(iid: int, u=Depends(admin)):
        item_or_404(iid)
        store().skip(iid, u["username"])
        return {"ok": True}

    @r.get("/items/{iid}/image")
    def image(iid: int, u=Depends(admin)):
        it = item_or_404(iid)
        try:
            p = store().abs_path(it["path"])
        except ValueError:
            raise HTTPException(400, "Nederīgs ceļš") from None
        if not p.is_file():
            raise HTTPException(404, "Attēls nav atrasts")
        return FileResponse(str(p), media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    @r.get("/items/{iid}/plate")
    def plate_crop(iid: int, u=Depends(admin)):
        it = item_or_404(iid)
        if it["kind"] != "plate":
            raise HTTPException(400, "Nav numura ieraksts")
        try:
            p = store().plate_crop_path(it)
        except ValueError:
            raise HTTPException(400, "Nederīgs ceļš") from None
        if not p.is_file():
            raise HTTPException(404, "Izgriezums nav atrasts")
        return FileResponse(str(p), media_type="image/png", headers={"Cache-Control": "no-store"})

    # ------------------------------------------------------------ darbi
    @r.get("/job_types")
    def job_types(u=Depends(sup)):
        out = {}
        for k, spec in JOB_TYPES.items():
            ps = {}
            for n, s in spec["params"].items():
                if s[0] in (int, float):
                    ps[n] = {"type": s[0].__name__, "min": s[1], "max": s[2]}
                elif s[0] is bool:
                    ps[n] = {"type": "bool"}
                elif s[0] is str:
                    ps[n] = {"type": "str", "max": s[2]}
                else:
                    ps[n] = {"type": "choice", "choices": list(s)}
            out[k] = {"gpu": spec["gpu"], "params": ps}
        return out

    @r.get("/jobs")
    def jobs(limit: int = Query(30, ge=1, le=200), u=Depends(sup)):
        store()
        return JOBS.list(limit)

    @r.post("/jobs")
    def start_job(b: JobReq, u=Depends(admin)):
        store()
        if b.type not in JOB_TYPES:
            raise HTTPException(400, "Nezināms darba tips")
        try:
            j = JOBS.submit(b.type, b.params, u["username"])
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        deps.audit(u, "training.job_start", j["id"], {"type": b.type, "params": j["params"]})
        return j

    def _jid(jid: str) -> str:
        if not is_safe_id(jid):
            raise HTTPException(400, "Nederīgs darba ID")
        return jid

    @r.get("/jobs/{jid}")
    def job_status(jid: str, u=Depends(sup)):
        store()
        st = JOBS.status(_jid(jid))
        if st is None:
            raise HTTPException(404, "Darbs nav atrasts")
        return st

    @r.get("/jobs/{jid}/log")
    def job_log(jid: str, max_bytes: int = Query(16000, ge=1000, le=200000), u=Depends(admin)):
        store()
        if JOBS.status(_jid(jid)) is None:
            raise HTTPException(404, "Darbs nav atrasts")
        return Response(JOBS.log_tail(jid, max_bytes), media_type="text/plain; charset=utf-8")

    @r.post("/jobs/{jid}/cancel")
    def job_cancel(jid: str, u=Depends(admin)):
        store()
        try:
            j = JOBS.cancel(_jid(jid), u["username"])
        except KeyError:
            raise HTTPException(404, "Darbs nav atrasts") from None
        deps.audit(u, "training.job_cancel", jid)
        return j

    # ------------------------------------------------------------ modeļi
    @r.get("/models")
    def models(u=Depends(sup)):
        store()
        d = REGISTRY.public()
        d["events"] = REGISTRY.events(50)
        d["kinds"] = list(KINDS)
        d["primary_metric"] = PRIMARY
        return d

    def _mid(mid: str) -> dict:
        if not _MID.match(mid):
            raise HTTPException(400, "Nederīgs modeļa ID")
        store()
        m = REGISTRY.get(mid)
        if m is None:
            raise HTTPException(404, "Modelis nav atrasts")
        return m

    @r.get("/models/{mid}/compare")
    def compare(mid: str, u=Depends(sup)):
        _mid(mid)
        return REGISTRY.compare(mid)

    @r.post("/models/{mid}/promote")
    def promote(mid: str, b: PromoteReq, u=Depends(admin)):
        _mid(mid)
        try:
            return REGISTRY.promote(mid, user=u["username"], force=b.force, reason=b.reason,
                                    audit=lambda usr, action, target, details: deps.audit(u, action, target, details))
        except PromotionError as e:
            raise HTTPException(409, str(e)) from None

    @r.post("/models/rollback/{kind}")
    def rollback(kind: str, u=Depends(admin)):
        if kind not in KINDS:
            raise HTTPException(400, "Nezināms modeļa veids")
        store()
        try:
            return REGISTRY.rollback(kind, user=u["username"],
                                     audit=lambda usr, action, target, details: deps.audit(u, action, target, details))
        except PromotionError as e:
            raise HTTPException(409, str(e)) from None

    @r.post("/models/{mid}/evaluate")
    def evaluate(mid: str, u=Depends(admin)):
        m = _mid(mid)
        try:
            j = JOBS.submit("evaluate", {"model_id": mid, "kind": m["kind"]}, u["username"])
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        deps.audit(u, "training.job_start", j["id"], {"type": "evaluate", "model": mid})
        return j

    # ------------------------------------------------------------ sintētiskie numuri
    @r.get("/synth/preview")
    def synth_preview(n: int = Query(6, ge=1, le=24), seed: int | None = Query(None, ge=0, le=2**31 - 1),
                      u=Depends(admin)):
        from .training import synth
        out = []
        for s in synth.preview(n, seed):
            out.append({"text": s["text"], "display": s["display"], "kind": s["kind"],
                        "clean": "data:image/png;base64," + base64.b64encode(s["clean"]).decode(),
                        "augmented": "data:image/png;base64," + base64.b64encode(s["augmented"]).decode()})
        return out

    return r
