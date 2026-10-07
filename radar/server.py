"""REST API + tiešraides straumes + WebSocket notikumi + tīmekļa saskarne."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import secrets
import socket
import threading
import time
from pathlib import Path
from types import SimpleNamespace

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import api_attributes, api_autosetup, api_calib, api_legal, api_metrology, api_sources, api_training
from . import attr_hooks
from . import config as C
from . import evidence
from .camera import CameraWorker
from .engine import Services
from .legal import law

log = logging.getLogger("radar.server")
WEB = C.ROOT / "web"
ROLES = {"operator": 1, "supervisor": 2, "auditor": 2, "admin": 3}


class Manager:
    def __init__(self):
        self.cfg = C.load_system()
        self.svc = Services(self.cfg)
        self.workers: dict[str, CameraWorker] = {}
        self.cams = C.load_cameras()
        base = C.data_dir(self.cfg)
        from . import sources as SRC
        SRC.configure(base, self.cfg)
        try:    # apmācības modulis: kolektors un reģistrs jākonfigurē pirms kameru starta
            from .training.collector import COLLECTOR
            from .training.jobs import JOBS
            from .training.registry import REGISTRY
            COLLECTOR.configure(self.cfg, base)
            REGISTRY.configure(base)
            JOBS.configure(base, self.cfg, training_cfg_fn=lambda: dict(COLLECTOR.cfg))
        except Exception:
            log.exception("Apmācības modulis nav pieejams")
        if (self.cfg.get("go2rtc") or {}).get("autostart"):
            threading.Thread(target=self._go2rtc_autostart, daemon=True, name="go2rtc-autostart").start()
        self._ensure_admin()
        attr_hooks.warmup(self)   # OpenCV paralēlā izpilde pirms torch, ReID indekss no DB, CNN svari fonā
        threading.Thread(target=self._init_anpr, daemon=True).start()
        for cid, cam in self.cams.items():
            if cam.get("enabled", True):
                self.start(cid)

    def _init_anpr(self):
        from .vision.models import PlateReader
        a = self.cfg.get("anpr", {})
        self.svc.plate_reader = PlateReader(a.get("detector_model", "yolo-v9-t-384-license-plate-end2end"),
                                            a.get("ocr_model", "cct-s-v2-global-model"))

    def _go2rtc_autostart(self):
        try:
            from . import go2rtc
            g = go2rtc.manager(C.data_dir(self.cfg), self.cfg.get("go2rtc") or {})
            if g.installed and not g.start():
                log.warning("go2rtc: %s", g.last_error)
        except Exception as e:
            log.warning("go2rtc autostart: %s", e)

    def _ensure_admin(self):
        if self.svc.db.user_count() == 0:
            pw = secrets.token_urlsafe(10)
            self.svc.db.create_user("admin", pw, "admin", "Sistēmas administrators")
            p = C.data_dir(self.cfg) / "INITIAL_ADMIN_PASSWORD.txt"
            p.write_text(f"Lietotājs: admin\nParole: {pw}\n(Nomainiet pēc pirmās pieteikšanās)\n",
                         encoding="utf-8")
            log.warning("Izveidots administrators. Parole saglabāta: %s", p)

    def start(self, cid: str):
        self.stop(cid)
        w = CameraWorker(self.cams[cid], self.svc)
        self.workers[cid] = w
        w.start()

    def stop(self, cid: str):
        w = self.workers.pop(cid, None)
        if w:
            w.stop()


M: Manager | None = None
app = FastAPI(title="AI RADAR Latvija", version="1.0")


@app.on_event("startup")
def _startup():
    global M
    M = Manager()


@app.on_event("shutdown")
def _shutdown():
    if M:
        api_autosetup.stop_all()     # ātrās iestatīšanas mācīšanās sesijas
        for cid in list(M.workers):
            M.stop(cid)
        try:
            from .training.collector import COLLECTOR
            from .training.jobs import JOBS
            COLLECTOR.shutdown(5)
            JOBS.shutdown()          # aptur tikai plānotāju; darba apakšprocess pabeidzas pats
        except Exception:
            pass
        M.svc.stop()
    try:
        from . import go2rtc
        if go2rtc._G is not None:
            go2rtc._G.stop()
    except Exception:
        pass


# ---------------------------------------------------------------- autentifikācija
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


def _same_origin(headers) -> bool:
    """CSRF/CSWSH aizsardzība sīkdatnes autentifikācijai: Origin (vai Referer) jāsakrīt ar Host.
    SameSite=Strict neaizsargā pret citu portu/apakšdomēnu tajā pašā vietnē ("same-site")."""
    from urllib.parse import urlsplit
    o = headers.get("origin") or headers.get("referer")
    if not o:
        return True                       # ne-pārlūka klients (pārlūks maiņas pieprasījumiem sūta Origin)
    hosts = {h.strip().lower() for h in (headers.get("host"), headers.get("x-forwarded-host")) if h}
    return (urlsplit(o).netloc or "").lower() in hosts


def user(request: Request, authorization: str = Header(None), token: str = Query(None)) -> dict:
    hdr = (authorization or "").removeprefix("Bearer ").strip() or token
    tok = hdr or request.cookies.get("radar_token")
    u = M.svc.db.session_user(tok) if tok else None
    if not u:
        raise HTTPException(401, "Nepieciešama autentifikācija")
    if not hdr and request.method not in SAFE_METHODS and not _same_origin(request.headers):
        raise HTTPException(403, "Pieprasījums no citas izcelsmes (CSRF)")
    u["ip"] = request.client.host if request.client else ""
    return u


def need(role: str):
    def dep(request: Request, u: dict = Depends(user)):
        # Auditors ir tikai lasītājs (DPIA A12): tā līmenis 2 nedrīkst atļaut supervisor/operator darbības
        if ROLES.get(u["role"], 0) < ROLES[role] or \
                (u["role"] == "auditor" and role != "auditor" and request.method not in SAFE_METHODS):
            raise HTTPException(403, "Nepietiekamas tiesības")
        return u
    return dep


# ---------------------------------------------------------------- moduļu maršrutētāji
def _deps_audit(u: dict, action: str, target: str = "", details=None):
    M.svc.db.audit(u.get("username", "?"), action, str(target or ""), ip=u.get("ip", ""), details=details)


DEPS = SimpleNamespace(manager=lambda: M, user=user, need=need, audit=_deps_audit)
for _mod in (api_sources, api_calib, api_training, api_attributes, api_legal, api_metrology, api_autosetup):
    app.include_router(_mod.make_router(DEPS))


class Login(BaseModel):
    username: str
    password: str


_LOGIN_FAILS: dict[str, list[float]] = {}
_LOGIN_LOCK = threading.Lock()
LOGIN_WINDOW_S, LOGIN_MAX_USER, LOGIN_MAX_IP = 900.0, 10, 50


def _login_blocked(keys: tuple[str, str], add: bool = False) -> bool:
    """Paroļu minēšanas ierobežojums: ≤10 kļūdas uz IP+lietotāju un ≤50 uz IP 15 minūtēs."""
    now = time.time()
    with _LOGIN_LOCK:
        if len(_LOGIN_FAILS) > 10000:
            _LOGIN_FAILS.clear()
        out = False
        for k, lim in zip(keys, (LOGIN_MAX_USER, LOGIN_MAX_IP)):
            f = [t for t in _LOGIN_FAILS.get(k, []) if now - t < LOGIN_WINDOW_S]
            if add:
                f.append(now)
            _LOGIN_FAILS[k] = f
            out |= len(f) >= lim
        return out


@app.post("/api/login")
def login(b: Login, request: Request):
    ip = request.client.host if request.client else ""
    keys = (f"{ip}|{b.username.strip().lower()[:64]}", f"ip|{ip}")
    if _login_blocked(keys):
        M.svc.db.audit(b.username[:64], "login_blocked", ip=ip)
        raise HTTPException(429, "Pārāk daudz neveiksmīgu mēģinājumu – mēģiniet vēlāk")
    u = M.svc.db.check_user(b.username, b.password)
    if not u:
        _login_blocked(keys, add=True)
        M.svc.db.audit(b.username[:64], "login_failed", ip=ip)
        time.sleep(0.5)
        raise HTTPException(401, "Nepareizs lietotājvārds vai parole")
    with _LOGIN_LOCK:
        _LOGIN_FAILS.pop(keys[0], None)
    tok = M.svc.db.new_session(u["username"])
    M.svc.db.audit(u["username"], "login", ip=ip)
    r = JSONResponse({"token": tok, "user": u})
    r.set_cookie("radar_token", tok, httponly=True, samesite="strict", max_age=12 * 3600,
                 secure=request.url.scheme == "https")
    return r


@app.post("/api/logout")
def logout(u=Depends(user), authorization: str = Header(None), request: Request = None):
    tok = (authorization or "").removeprefix("Bearer ").strip() or request.cookies.get("radar_token")
    M.svc.db.drop_session(tok)
    return {"ok": True}


@app.get("/api/me")
def me(u=Depends(user)):
    return u


class NewUser(BaseModel):
    username: str
    password: str
    role: str
    full_name: str = ""


@app.get("/api/users")
def users(u=Depends(need("admin"))):
    return M.svc.db.q("SELECT username,role,full_name,created_at FROM users")


@app.post("/api/users")
def add_user(b: NewUser, u=Depends(need("admin"))):
    if b.role not in ROLES or len(b.password) < 8:
        raise HTTPException(400, "Nederīga loma vai parole (min. 8 simboli)")
    prev = M.svc.db.q("SELECT role FROM users WHERE username=?", (b.username,))
    if prev and b.username == u["username"] and b.role != "admin":
        raise HTTPException(409, "Administrators nevar pats sev noņemt administratora lomu")
    M.svc.db.create_user(b.username, b.password, b.role, b.full_name)
    # Esoša konta paroles atiestatīšana: kompromitētās sesijas tiek atsauktas
    M.svc.db.x("DELETE FROM sessions WHERE username=?", (b.username,))
    M.svc.db.audit(u["username"], "user_reset" if prev else "user_create", b.username, u["ip"],
                   {"role": b.role, "prev_role": prev[0]["role"] if prev else None})
    return {"ok": True}


class PwChange(BaseModel):
    old: str
    new: str


@app.post("/api/password")
def change_pw(b: PwChange, request: Request, u=Depends(user), authorization: str = Header(None)):
    if not M.svc.db.check_user(u["username"], b.old) or len(b.new) < 8:
        raise HTTPException(400, "Nepareiza parole vai jaunā parole par īsu")
    M.svc.db.create_user(u["username"], b.new, u["role"], u.get("full_name", ""))
    # Pārējās (iespējams, nozagtās) sesijas pēc paroles maiņas vairs nav derīgas
    cur = (authorization or "").removeprefix("Bearer ").strip() or request.query_params.get("token") \
        or request.cookies.get("radar_token") or ""
    M.svc.db.x("DELETE FROM sessions WHERE username=? AND token!=?", (u["username"], cur))
    M.svc.db.audit(u["username"], "password_change", ip=u["ip"])
    return {"ok": True}


# ---------------------------------------------------------------- sistēma
@app.get("/api/system")
def system(u=Depends(user)):
    import torch
    s = M.cfg["system"]
    return {"name": s.get("name"), "device_id": M.svc.device_id,
            "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None,
            "anpr": bool(M.svc.plate_reader and M.svc.plate_reader.ok),
            "anpr_min_confidence": M.cfg.get("anpr", {}).get("min_confidence", 0.6),
            "registry": M.svc.registry.inner.name, "sections": M.svc.sections,
            "privacy": M.cfg.get("privacy", {}), "review": M.cfg.get("review", {}),
            "legal_revision": law.legal()["meta"]["revision"], "time": time.time(),
            "https_port": int(s.get("https_port", 8443) or 0), "models_version": _models_version()}


def _models_version() -> int:
    try:
        from .training.registry import REGISTRY
        return REGISTRY.version if REGISTRY.base else 0
    except Exception:
        return 0


@app.get("/api/legal")
def legal(u=Depends(user)):
    return law.legal()


# ---------------------------------------------------------------- kameras
@app.get("/api/cameras")
def cameras(u=Depends(user)):
    out = []
    for cid, cam in M.cams.items():
        w = M.workers.get(cid)
        info = w.info() if w else {"id": cid, "name": cam.get("name", cid), "status": "disabled",
                                   "location": cam.get("location", {}), "zone": cam.get("zone", {})}
        out.append(info)
    return out


@app.get("/api/cameras/{cid}/config")
def camera_cfg(cid: str, u=Depends(user)):
    if cid not in M.cams:
        raise HTTPException(404)
    from . import sources as SRC
    cam = M.cams[cid]
    # Paroles/atslēgas avotā nekad neatgriežam pārlūkam (arī ne operatoram/auditoram)
    return {**cam, "source": SRC.mask_spec(cam["source"])} if "source" in cam else cam


@app.put("/api/cameras/{cid}/config")
def camera_save(cid: str, cam: dict, u=Depends(need("admin"))):
    # Tāds pats ID formāts kā kalibrācijai/avotiem (faila vārdi, eksporti, sadursmes "a.b" ↔ "a_b")
    if not re.fullmatch(r"[A-Za-z0-9_\-]{1,64}", cid):
        raise HTTPException(400, "Nederīgs kameras ID (A-Z, a-z, 0-9, _ un -; līdz 64 simboliem)")
    cam["id"] = cid
    old = M.cams.get(cid, {})
    if "source" in cam:
        from . import sources as SRC
        # Maskētās paroles atjaunojam tikai nemainītam galapunktam (jaunam hostam – jāievada no jauna)
        cam["source"] = SRC.restore_secrets(cam["source"], old.get("source"))
    M.cams[cid] = cam
    C.save_camera(cam)
    M.svc.db.audit(u["username"], "camera_config", cid, u["ip"])
    w = M.workers.get(cid)
    if not cam.get("enabled", True):
        M.stop(cid)
    elif w is None or old.get("source") != cam.get("source") or w.status in ("error", "ended"):
        M.start(cid)
    else:
        w.reconfigure(cam)
    return {"ok": True}


@app.delete("/api/cameras/{cid}")
def camera_delete(cid: str, u=Depends(need("admin"))):
    M.stop(cid)
    M.cams.pop(cid, None)
    C.delete_camera(cid)
    M.svc.db.audit(u["username"], "camera_delete", cid, u["ip"])
    return {"ok": True}


@app.post("/api/cameras/{cid}/restart")
def camera_restart(cid: str, u=Depends(need("supervisor"))):
    if cid not in M.cams:
        raise HTTPException(404)
    M.start(cid)
    M.svc.db.audit(u["username"], "camera_restart", cid, u["ip"])
    return {"ok": True}


@app.get("/api/cameras/{cid}/snapshot")
def snapshot(cid: str, u=Depends(user)):
    import cv2
    w = M.workers.get(cid)
    if not w or w.latest_raw is None:
        raise HTTPException(404, "Nav kadra")
    ok, jpg = cv2.imencode(".jpg", w.latest_raw, [cv2.IMWRITE_JPEG_QUALITY, 90])
    return Response(jpg.tobytes(), media_type="image/jpeg")


@app.get("/api/cameras/{cid}/stream")
async def stream(cid: str, raw: int = Query(0, ge=0, le=1), u=Depends(user)):
    w = M.workers.get(cid)
    if not w:
        raise HTTPException(404)

    def raw_jpeg(img):
        import cv2
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 85])
        return buf.tobytes() if ok else None

    async def gen():
        last = None
        while True:
            src = w.latest_raw if raw else w.latest_jpeg   # raw=1: bez pārklājumiem (kalibrācijas studija)
            jpg = None
            if src is not None and src is not last:
                last = src
                jpg = await asyncio.to_thread(raw_jpeg, src) if raw else src
            if jpg:
                yield b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " + \
                      str(len(jpg)).encode() + b"\r\n\r\n" + jpg + b"\r\n"
            await asyncio.sleep(0.06)
    return StreamingResponse(gen(), media_type="multipart/x-mixed-replace; boundary=frame")


@app.get("/api/discover")
def onvif_discover(u=Depends(need("admin"))):
    """ONVIF WS-Discovery: IP kameru meklēšana lokālajā tīklā."""
    msg = ('<?xml version="1.0" encoding="UTF-8"?><e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope" '
           'xmlns:w="http://schemas.xmlsoap.org/ws/2004/08/addressing" '
           'xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery" '
           'xmlns:dn="http://www.onvif.org/ver10/network/wsdl"><e:Header>'
           f'<w:MessageID>uuid:{secrets.token_hex(16)}</w:MessageID>'
           '<w:To e:mustUnderstand="true">urn:schemas-xmlsoap-org:ws:2005:04:discovery</w:To>'
           '<w:Action e:mustUnderstand="true">http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</w:Action>'
           '</e:Header><e:Body><d:Probe><d:Types>dn:NetworkVideoTransmitter</d:Types></d:Probe></e:Body></e:Envelope>')
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
    s.settimeout(2.5)
    found = {}
    try:
        s.sendto(msg.encode(), ("239.255.255.250", 3702))
        while True:
            data, addr = s.recvfrom(65535)
            import re
            xa = re.findall(rb"XAddrs>([^<]+)<", data)
            found[addr[0]] = {"ip": addr[0], "xaddrs": xa[0].decode(errors="ignore") if xa else ""}
    except socket.timeout:
        pass
    finally:
        s.close()
    return list(found.values())


# ---------------------------------------------------------------- pārkāpumi
@app.get("/api/violations")
def violations(status: str = None, type: str = None, camera: str = None, plate: str = None,
               since: float = None, limit: int = 100, offset: int = 0, u=Depends(user)):
    rows = M.svc.db.violations(status, type, camera, plate, since, min(limit, 500), offset)
    for r in rows:
        r.pop("registry", None)  # personas dati tikai detalizētā skatā (audits)
    return rows


@app.get("/api/violations/{vid}")
def violation(vid: int, u=Depends(user)):
    v = M.svc.db.violation(vid)
    if not v:
        raise HTTPException(404)
    M.svc.db.audit(u["username"], "violation_view", v["uid"], u["ip"])
    d = Path(v["evidence_dir"])
    v["files"] = sorted(p.name for p in d.glob("*") if p.suffix in (".jpg", ".mp4", ".webm")) if d.exists() else []
    v["integrity"] = evidence.verify_violation(v, M.svc.sign_key) if v["status"] != "purged" else None
    return v


@app.get("/api/violations/{vid}/files/{name}")
def violation_file(vid: int, name: str, u=Depends(user)):
    v = M.svc.db.violation(vid)
    # Tikai vienkāršs faila vārds (Windows: arī "D:x", "x:ads", "\\" nedrīkst izkļūt no lietas mapes)
    if not v or ".." in name or not re.fullmatch(r"[A-Za-z0-9_\-][A-Za-z0-9_.\-]{0,120}", name):
        raise HTTPException(404)
    p = Path(v["evidence_dir"]) / name
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(p)


@app.get("/api/violations/{vid}/report.pdf")
def violation_pdf(vid: int, u=Depends(user)):
    v = M.svc.db.violation(vid)
    if not v:
        raise HTTPException(404)
    out = Path(v["evidence_dir"]) / f"{v['uid']}.pdf"
    evidence.render_pdf(v, out, M.cfg["system"].get("name", "AI RADAR"))
    M.svc.db.audit(u["username"], "violation_pdf", v["uid"], u["ip"])
    return FileResponse(out, media_type="application/pdf", filename=out.name)


class Review(BaseModel):
    action: str  # approve | reject | send
    note: str = ""
    plate: str | None = None


_REVIEW_LOCKS = [threading.Lock() for _ in range(64)]


@app.post("/api/violations/{vid}/review")
def review(vid: int, b: Review, u=Depends(user)):
    if u["role"] not in ("operator", "supervisor", "admin"):     # auditors tikai skatās (DPIA A12)
        raise HTTPException(403, "Nepietiekamas tiesības")
    # Viena lieta vienlaikus: četru acu stāvokļa un dubultas lēmuma nosūtīšanas sacensība
    with _REVIEW_LOCKS[vid % len(_REVIEW_LOCKS)]:
        return _review(vid, b, u)


def _review(vid: int, b: Review, u: dict):
    v = M.svc.db.violation(vid)
    if not v:
        raise HTTPException(404)
    now = time.time()
    upd = {}
    plate_fix = None
    if b.plate:
        from .legal import plates
        p = plates.parse(b.plate)
        if not p.valid:
            raise HTTPException(400, "Nederīgs Latvijas numura formāts")
        if v["status"] not in ("review", "approved"):
            raise HTTPException(409, "Numuru var labot tikai lietai, kas vēl nav nosūtīta vai noraidīta")
        upd.update(plate=p.text, plate_display=p.display, plate_conf=1.0, plate_kind=p.kind)
        plate_fix = {"old": v["plate"], "new": p.text}
        if p.text != v["plate"] and (v["reviewer"] or v["status"] == "approved"):
            # Iepriekšējais apstiprinājums attiecās uz citu numuru – pārbaude (arī četru acu) sākas no jauna
            upd.update(status="review", reviewer=None, reviewed_at=None, review_note=None,
                       reviewer2=None, reviewed2_at=None)
            v = {**v, "status": "review", "reviewer": None, "reviewer2": None}
    if b.action in ("approve", "send"):
        # Lēmumu drīkst pieņemt/nosūtīt tikai par neskartiem, parakstītiem pierādījumiem
        integ = evidence.verify_violation(v, M.svc.sign_key)
        if not integ["ok"]:
            raise HTTPException(409, "Pierādījumu integritāte bojāta: " + "; ".join(integ["problems"]))
    if b.action == "approve":
        if v["status"] != "review":
            raise HTTPException(409, "Apstiprināt var tikai lietu, kas gaida pārbaudi")
        min_conf = M.cfg.get("anpr", {}).get("min_confidence", 0.6)
        if not b.plate and (v.get("plate_conf") or 0) < min_conf:
            raise HTTPException(409, "Numura atpazīšanas ticamība zema – ievadiet numuru no attēla, "
                                     "lai to apstiprinātu")
        fine = (v.get("sanction") or {}).get("fine_applied") or 0
        four = M.cfg.get("review", {}).get("four_eyes_above_eur", 300)
        if fine >= four and v["reviewer"] and v["reviewer"] != u["username"] and v["status"] == "review":
            upd.update(status="approved", reviewer2=u["username"], reviewed2_at=now)
        elif fine >= four and not v["reviewer"]:
            upd.update(reviewer=u["username"], reviewed_at=now, review_note=b.note)  # gaida otro
        elif fine >= four and v["reviewer"] == u["username"]:
            raise HTTPException(409, "Četru acu princips: nepieciešams cits pārbaudītājs")
        else:
            upd.update(status="approved", reviewer=u["username"], reviewed_at=now, review_note=b.note)
    elif b.action == "reject":
        if v["status"] not in ("review", "approved"):
            raise HTTPException(409, "Šo lietu vairs nevar noraidīt")
        if not b.note:
            raise HTTPException(400, "Norādiet noraidīšanas iemeslu")
        upd.update(status="rejected", reviewer=u["username"], reviewed_at=now, review_note=b.note)
    elif b.action == "send":
        if v["status"] != "approved":
            raise HTTPException(409, "Nosūtīt var tikai apstiprinātu lēmumu")
        pdf = Path(v["evidence_dir"]) / f"{v['uid']}.pdf"
        evidence.render_pdf(v, pdf, M.cfg["system"].get("name", "AI RADAR"))
        res = M.svc.notifier.send_decision(v, str(pdf), user=u["username"])
        upd.update(status="sent", sent_at=now)
        M.svc.db.audit(u["username"], "decision_sent", v["uid"], u["ip"], res)
    elif b.action != "correct":
        raise HTTPException(400)
    if plate_fix:
        M.svc.db.audit(u["username"], "plate_corrected", v["uid"], u["ip"], plate_fix)
    if upd:
        M.svc.db.update_violation(vid, **upd)
    M.svc.db.audit(u["username"], f"review_{b.action}", v["uid"], u["ip"], {"note": b.note})
    M.svc.bus.publish({"kind": "review", "id": vid, "action": b.action})
    return M.svc.db.violation(vid)


# ---------------------------------------------------------------- trauksmes
@app.get("/api/alerts")
def alerts(limit: int = 100, unacked: bool = False, u=Depends(user)):
    return M.svc.db.alerts(max(1, min(limit, 1000)), unacked)


@app.post("/api/alerts/{aid}/ack")
def ack(aid: int, u=Depends(need("operator"))):      # auditors (tikai lasa) trauksmes neapstiprina
    M.svc.db.x("UPDATE alerts SET acknowledged_by=?, acknowledged_at=? WHERE id=?",
               (u["username"], time.time(), aid))
    return {"ok": True}


@app.get("/api/alerts/{aid}/snapshot")
def alert_snapshot(aid: int, u=Depends(user)):
    r = M.svc.db.q("SELECT snapshot FROM alerts WHERE id=?", (aid,))
    if not r or not r[0]["snapshot"] or not Path(r[0]["snapshot"]).exists():
        raise HTTPException(404)
    return FileResponse(r[0]["snapshot"])


# ---------------------------------------------------------------- statistika
@app.get("/api/stats/summary")
def summary(hours: float = 24, u=Depends(user)):
    since = time.time() - hours * 3600
    db = M.svc.db
    by_type = db.q("SELECT type, COUNT(*) n, SUM(json_extract(sanction,'$.fine_applied')) eur "
                   "FROM violations WHERE ts>=? GROUP BY type", (since,))
    by_status = db.q("SELECT status, COUNT(*) n FROM violations GROUP BY status")
    stats = db.stats(since)
    total = sum(sum(r["counts"].values()) for r in stats)
    n_sp = sum(r["n_speed"] for r in stats)
    s_sp = sum(r["sum_speed"] for r in stats)
    over = sum(r["over_limit"] for r in stats)
    hist: dict[int, int] = {}
    classes: dict[str, int] = {}
    for r in stats:
        for k, n in r["hist"].items():
            hist[int(k)] = hist.get(int(k), 0) + n
        for k, n in r["counts"].items():
            classes[k] = classes.get(k, 0) + n
    v85 = None
    if n_sp:
        acc, target = 0, 0.85 * n_sp
        for k in sorted(hist):
            acc += hist[k]
            if acc >= target:
                v85 = k + 5
                break
    alerts_n = db.q("SELECT COUNT(*) n FROM alerts WHERE ts>=?", (since,))[0]["n"]
    return {"vehicles": total, "avg_speed": round(s_sp / n_sp, 1) if n_sp else None, "v85": v85,
            "over_limit": over, "compliance": round(100 * (1 - over / n_sp), 1) if n_sp else None,
            "by_type": by_type, "by_status": by_status, "classes": classes,
            "speed_hist": sorted(hist.items()), "alerts": alerts_n}


@app.get("/api/stats/traffic")
def traffic(hours: float = 24, camera: str = None, u=Depends(user)):
    rows = M.svc.db.stats(time.time() - hours * 3600, camera)
    out: dict[float, dict] = {}
    for r in rows:
        b = out.setdefault(r["bucket"], {"bucket": r["bucket"], "count": 0, "n_speed": 0, "sum_speed": 0.0,
                                         "over": 0})
        b["count"] += sum(r["counts"].values())
        b["n_speed"] += r["n_speed"]
        b["sum_speed"] += r["sum_speed"]
        b["over"] += r["over_limit"]
    res = []
    for b in sorted(out.values(), key=lambda x: x["bucket"]):
        b["avg_speed"] = round(b["sum_speed"] / b["n_speed"], 1) if b["n_speed"] else None
        res.append(b)
    return res


# ---------------------------------------------------------------- integritāte un audits
@app.get("/api/integrity/verify")
def integrity(u=Depends(need("supervisor"))):
    rows = M.svc.db.q("SELECT * FROM violations ORDER BY id")
    res = evidence.verify_chain(rows, M.svc.sign_key)
    M.svc.db.audit(u["username"], "integrity_verify", ip=u["ip"], details={"ok": res["ok"]})
    return res


@app.get("/api/audit")
def audit(limit: int = 300, u=Depends(need("auditor"))):
    return M.svc.db.q("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (max(1, min(limit, 5000)),))


# ---------------------------------------------------------------- WebSocket
@app.websocket("/ws")
async def ws(sock: WebSocket):
    qtok = sock.query_params.get("token")
    tok = qtok or sock.cookies.get("radar_token")
    # Sīkdatnes autentifikācijai – Origin pārbaude (cross-site WebSocket hijacking)
    if not tok or not M.svc.db.session_user(tok) or (not qtok and not _same_origin(sock.headers)):
        await sock.close(code=4401)
        return
    await sock.accept()
    loop = asyncio.get_running_loop()
    q: asyncio.Queue = asyncio.Queue(maxsize=500)

    def on_ev(ev):
        try:
            loop.call_soon_threadsafe(q.put_nowait, ev)
        except Exception:
            pass
    M.svc.bus.subscribe(on_ev)
    try:
        while True:
            ev = await q.get()
            await sock.send_text(json.dumps(ev, ensure_ascii=False, default=str))
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        M.svc.bus.unsubscribe(on_ev)


# ---------------------------------------------------------------- tīmekļa saskarne
@app.get("/")
def index():
    return FileResponse(WEB / "index.html")


app.mount("/static", StaticFiles(directory=str(WEB)), name="static")
