"""Juridiskās konfigurācijas, pierādījumu verifikācijas un valsts integrāciju REST API.

Reģistrācija (server.py):  app.include_router(api_legal.make_router(deps))
`deps`: manager() → Manager (.cfg, .svc), user, need(role), audit(u, action, target="", details=None).

  GET  /api/legal/sources                 normatīvo aktu saraksts + pārbaudes statuss (autentificēts)
  GET  /api/legal/verify?uid=&code=       lēmuma PDF QR koda pārbaude. Publiski TIKAI, ja system.yaml
                                          legal.public_verify: true; citādi nepieciešama autentifikācija.
                                          Atbilde bez personas datiem (statuss, veids, datums).
  GET  /api/legal/integrations            adapteru statuss (supervisor/auditor/admin)
  GET  /api/legal/integrations/queries    apstrādes nolūku žurnāls (VDAR 30. pants; supervisor/auditor/admin)
  POST /api/legal/integrations/{key}/test adaptera pārbaude ar testa numuru (tikai admin; nolūks system_test)
"""
from __future__ import annotations

import inspect
import logging
import re
import threading
import time
from collections import defaultdict, deque
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from . import evidence
from . import integrations as I
from .legal import law

log = logging.getLogger("radar.legal.api")

UID_RE = re.compile(r"^LV-[A-Z0-9_\-]{1,40}-\d{8}-\d{6}-[0-9A-F]{6}$")
PUBLIC_RATE = (20, 60.0)      # 20 pieprasījumi / 60 s no vienas IP adreses
TYPE_PUBLIC = {"speeding": {"lv": "Ātruma pārsniegšana", "ru": "Превышение скорости", "en": "Speeding"},
               "red_light": {"lv": "Brauciens pie aizlieguma signāla", "ru": "Проезд на запрещающий сигнал",
                             "en": "Red light"},
               "bus_lane": {"lv": "Sabiedriskā transporta josla", "ru": "Полоса общественного транспорта",
                            "en": "Bus lane"}}


class TestIn(BaseModel):
    plate: str = Field(min_length=2, max_length=12)
    country: str | None = Field(default=None, min_length=2, max_length=2)


def make_router(deps) -> APIRouter:
    r = APIRouter(prefix="/api/legal", tags=["legal"])
    hits: dict[str, deque] = defaultdict(deque)
    hits_lock = threading.Lock()

    def mgr():
        m = deps.manager()
        if m is None:
            raise HTTPException(503, "Sistēma startē")
        return m

    def audit(u, action, target="", details=None):
        try:
            deps.audit(u, action, target, details)
        except Exception:
            log.exception("audita ieraksts neizdevās: %s %s", action, target)

    def reader(u: dict):
        if u.get("role") not in ("supervisor", "auditor", "admin"):
            raise HTTPException(403, "Nepietiekamas tiesības")

    def auth(request: Request) -> dict:
        """deps.user izsaukums ārpus Depends (verifikācijai, kas var būt publiska)."""
        fn = deps.user
        kw = {}
        for name in inspect.signature(fn).parameters:
            if name == "request":
                kw[name] = request
            elif name == "authorization":
                kw[name] = request.headers.get("authorization")
            elif name == "token":
                kw[name] = request.query_params.get("token")
            else:
                kw[name] = None
        return fn(**kw)

    def rate_ok(ip: str) -> bool:
        n, win = PUBLIC_RATE
        now = time.monotonic()
        with hits_lock:
            q = hits[ip]
            while q and now - q[0] > win:
                q.popleft()
            if len(q) >= n:
                return False
            q.append(now)
            if len(hits) > 10000:
                for k in [k for k, v in hits.items() if not v][:5000]:
                    hits.pop(k, None)
            return True

    # ---------------------------------------------------------------- normatīvie akti
    @r.get("/sources")
    def sources(u=Depends(deps.user)):
        meta = (law.legal().get("meta") or {})
        return {"sources": law.sources(), "summary": law.verification_summary(),
                "nsv_eur": meta.get("nsv_eur"), "primary_access": meta.get("primary_access"),
                "owner_liability": law.legal().get("owner_liability"),
                "measurement_error": law.legal().get("measurement_error")}

    # ---------------------------------------------------------------- QR verifikācija
    @r.get("/verify")
    def verify(request: Request, uid: str = Query(..., max_length=80), code: str = Query(..., max_length=40)):
        m = mgr()
        legal_cfg = (m.cfg.get("legal") or {})
        public = bool(legal_cfg.get("public_verify", False))
        ip = request.client.host if request.client else "?"
        u = None
        if public:
            if not rate_ok(ip):
                raise HTTPException(429, "Pārāk daudz pieprasījumu")
        else:
            u = auth(request)
        norm = evidence.normalize_code(code)
        uid = uid.strip().upper()
        not_found = HTTPException(404, "Lieta ar šādu kodu nav atrasta")
        if not UID_RE.match(uid) or len(norm) < 16:
            raise not_found
        rows = m.svc.db.q("SELECT * FROM violations WHERE uid=?", (uid,))
        if not rows or not str(rows[0].get("record_hash") or "").lower().startswith(norm):
            raise not_found
        v = rows[0]
        if v.get("status") == "purged":
            res = {"ok": None, "problems": ["Pierādījumu faili dzēsti saskaņā ar glabāšanas termiņu"]}
        else:
            res = evidence.verify_violation(v, m.svc.sign_key)
        out = {"uid": uid, "verification_code": evidence.verification_code(v["record_hash"]),
               "integrity_ok": res["ok"], "type": v.get("type"),
               "type_text": TYPE_PUBLIC.get(v.get("type") or "", {}),
               "date": datetime.fromtimestamp(float(v["ts"]), evidence.RIGA).date().isoformat() if v.get("ts") else None,
               "device_id": m.svc.device_id,
               "message": {"lv": "Pierādījumu pakete nav mainīta" if res["ok"] else "Integritātes pārbaude NEIZDEVĀS",
                           "ru": "Пакет доказательств не изменён" if res["ok"] else "Проверка целостности НЕ ПРОЙДЕНА",
                           "en": "Evidence package unaltered" if res["ok"] else "Integrity check FAILED"}}
        if u is not None:                     # autentificētam lietotājam – detalizēti iemesli
            out["problems"] = res.get("problems", [])
            out["status"] = v.get("status")
            audit(u, "evidence_verify", uid, {"ok": res["ok"]})
        else:
            try:
                m.svc.db.audit("public", "evidence_verify_public", uid, ip=ip, details={"ok": res["ok"]})
            except Exception:
                log.exception("audits")
        return out

    # ---------------------------------------------------------------- integrācijas
    @r.get("/integrations")
    def integrations(u=Depends(deps.user)):
        reader(u)
        reg = mgr().svc.registry
        st = getattr(reg, "status", None)
        out = st() if callable(st) else {"name": getattr(getattr(reg, "inner", reg), "name", "?")}
        out["purposes"] = I.PURPOSES
        return out

    @r.get("/integrations/queries")
    def queries(adapter: str | None = Query(None, max_length=40), case_id: str | None = Query(None, max_length=80),
                plate: str | None = Query(None, max_length=12), since: float | None = Query(None, ge=0),
                limit: int = Query(200, ge=1, le=5000), u=Depends(deps.user)):
        reader(u)
        reg = mgr().svc.registry
        if not callable(getattr(reg, "queries", None)):
            return {"items": [], "note": "Reģistra adapteris neatbalsta apstrādes žurnālu"}
        subject = None
        if plate:
            p = I.plates.parse(plate)
            if not p.valid:
                raise HTTPException(400, "Nederīgs numurs")
            subject = reg.plog.pseudonym(p.text)
        if adapter and adapter not in I.ADAPTERS:
            raise HTTPException(400, "Nezināms adapteris")
        items = reg.queries(limit=limit, adapter=adapter, case_id=case_id, subject=subject, since=since)
        audit(u, "integration_log_view", adapter or "", {"case_id": case_id, "by_plate": bool(plate),
                                                         "n": len(items)})
        return {"items": items}

    @r.post("/integrations/{key}/test")
    def test(key: str, b: TestIn, u=Depends(deps.user)):
        if u.get("role") != "admin":
            raise HTTPException(403, "Nepietiekamas tiesības (nepieciešams admin)")
        if key not in I.ADAPTERS or key == "eadrese":
            raise HTTPException(400, "Nezināms vai netestējams adapteris")
        reg = mgr().svc.registry
        if not hasattr(reg, "adapters") or key not in reg.adapters:
            raise HTTPException(409, "Adapteris nav konfigurēts")
        a = reg.adapters[key]
        p = I.plates.parse(b.plate)
        if key != "eucaris" and not p.valid:
            raise HTTPException(400, "Nederīgs LV numurs")
        t0 = time.perf_counter()
        try:
            with I.query_context("system_test", case_id=None, user=u.get("username", "?")):
                if key == "csdd_vehicles":
                    res = a.vehicle(p.text)
                elif key == "octa":
                    res = a.policy(p.text)
                elif key == "inspection":
                    res = a.inspection(p.text)
                elif key == "wanted":
                    res = a.check(p.text)
                else:
                    if not b.country:
                        raise HTTPException(400, "Norādiet valsts kodu (piem. LT)")
                    res = a.owner(b.country.upper(), re.sub(r"[^A-Z0-9]", "", b.plate.upper()))
            outcome = "ok" if res is not None else "not_found"
        except I.AdapterError as e:
            res, outcome = None, f"{type(e).__name__}: {e}"
        ms = round((time.perf_counter() - t0) * 1000, 1)
        audit(u, "integration_test", key, {"outcome": outcome[:200], "latency_ms": ms})
        # Testa atbildē personas datus (īpašnieku) neatgriežam – tikai lauku nosaukumus
        fields = sorted(res.keys()) if isinstance(res, dict) else []
        return {"adapter": key, "outcome": outcome, "latency_ms": ms, "fields": fields, "status": a.status()}

    return r
