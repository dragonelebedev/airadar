"""Kameru pieslēgšanas API: avotu tipi, USB/logu/monitoru saraksti, ražotāju veidnes, avota tests
(probe), ONVIF vaicājums, telefona savienošana (QR) un WebSocket kadru pieņemšana, Google Nest
(Device Access) un go2rtc pārvaldība.

Reģistrācija (server.py):  app.include_router(api_sources.make_router(deps))
`deps`: manager() → Manager, user, need(role), audit(u, action, target="", details=None).
Visi konfigurācijas galapunkti – tikai admin, ar auditu. Atbildēs noslēpumi vienmēr maskēti.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import html
import json
import logging
import re
import secrets
import struct
import sys
import threading
import time
from pathlib import Path

import cv2
from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, Response

from . import config as C
from . import sources as S
from .pushhub import PUSH, clean_info

log = logging.getLogger("radar.api_sources")
WEB = C.ROOT / "web"
CID_RE = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")
HOST_RE = re.compile(r"^(?:[A-Za-z0-9](?:[A-Za-z0-9\-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9\-]{0,61}"
                     r"[A-Za-z0-9])?)*|\[[0-9A-Fa-f:.]+\])$")
SENSITIVE_TITLE = re.compile(r"passw|parol|парол|keepass|bitwarden|1password|lastpass|dashlane|credential|"
                             r"secret|token|\.pem\b|\.key\b|authenticator|wallet|bank|banka|банк", re.I)
MAX_MSG = 4 << 20            # 4 MB uz kadru
MAX_FPS = 60.0
PAIR_TTL = 1800.0            # nesaglabātas kameras savienošanas atslēga derīga 30 min

_I18N = {
    "ok": {"lv": "Google konts savienots. Šo cilni var aizvērt un atgriezties AI RADAR vednī.",
           "ru": "Аккаунт Google подключён. Эту вкладку можно закрыть и вернуться в мастер AI RADAR.",
           "en": "Google account connected. You can close this tab and return to the AI RADAR wizard."},
    "fail": {"lv": "Savienošana neizdevās", "ru": "Не удалось подключить", "en": "Connection failed"},
}


def _cid(cid: str) -> str:
    if not CID_RE.match(cid or ""):
        raise HTTPException(400, "Nederīgs kameras ID")
    return cid


def _sha(k: str) -> str:
    return hashlib.sha256(k.encode("utf-8")).hexdigest()


class _Ingest:
    """Telefona atslēgas, mēģinājumu ierobežotājs un aktīvie sūtītāji (viens uz kanālu)."""

    def __init__(self):
        self.pending: dict[str, tuple[str, float]] = {}     # cid -> (key_sha256, derīga līdz)
        self.fails: dict[str, list[float]] = {}
        self.active: dict[str, WebSocket] = {}
        self.lock = threading.Lock()

    def blocked(self, ip: str) -> bool:
        now = time.time()
        with self.lock:
            f = [t for t in self.fails.get(ip, []) if now - t < 300]
            self.fails[ip] = f
            return len(f) >= 10

    def fail(self, ip: str):
        with self.lock:
            self.fails.setdefault(ip, []).append(time.time())
            if len(self.fails) > 5000:
                self.fails.clear()

    def check(self, cid: str, key: str, cams: dict) -> bool:
        if not key or len(key) > 200:
            return False
        h = _sha(key)
        ok = False
        for cam in list(cams.values()):      # kanāls = spec.channel (vai kameras ID)
            src = cam.get("source") if isinstance(cam, dict) else None
            if isinstance(src, dict) and src.get("type") == "phone" and src.get("key_sha256") \
                    and (src.get("channel") or cam.get("id")) == cid:
                ok |= hmac.compare_digest(h, str(src["key_sha256"]))
        p = self.pending.get(cid)
        if p and p[1] > time.time():
            ok |= hmac.compare_digest(h, p[0])
        return ok


def make_router(deps) -> APIRouter:
    r = APIRouter(tags=["sources"])
    ING = _Ingest()
    probe_sem = threading.BoundedSemaphore(3)
    admin = deps.need("admin")

    def mgr():
        m = deps.manager()
        if m is None:
            raise HTTPException(503, "Sistēma startē")
        return m

    def ctx():
        m = mgr()
        S.configure(C.data_dir(m.cfg), m.cfg)
        return m

    def audit(u, action, target="", details=None):
        try:
            deps.audit(u, action, target, S.mask_spec(details) if details else None)
        except Exception:
            log.exception("audita ieraksts neizdevās: %s", action)

    def https_port(m) -> int:
        return int((m.cfg.get("system") or {}).get("https_port") or 8443)

    def g2r():
        from . import go2rtc
        m = ctx()
        return go2rtc.manager(C.data_dir(m.cfg), m.cfg.get("go2rtc") or {})

    def nest_client():
        from . import nest
        m = ctx()
        return nest.client(C.data_dir(m.cfg))

    # ================================================================ katalogs un saraksti
    @r.get("/api/sources/types")
    def types(u=Depends(deps.user)):
        m = mgr()
        return {"types": S.catalogue(), "https_port": https_port(m),
                "platform": "windows" if sys.platform == "win32" else "other"}

    @r.get("/api/sources/templates")
    def templates(u=Depends(deps.user)):
        return [{"id": t["id"], "brand": t["brand"], "port": t["port"], "user": t["user"],
                 "notes": t.get("notes", ""), "variants": [{"id": v["id"], "type": v.get("type", "rtsp")}
                                                         for v in t["variants"]]} for t in S.TEMPLATES]

    @r.post("/api/sources/template")
    def template_fill(b: dict = Body(...), u=Depends(admin)):
        """URL bez akreditācijas datiem – lietotājs/parole glabājas atsevišķos spec laukos."""
        try:
            f = S.fill_template(str(b.get("id", "")), b.get("variant"), str(b.get("host", "")).strip(),
                                int(b["port"]) if b.get("port") else None, channel=int(b.get("channel") or 1),
                                token=str(b.get("token") or ""), camera_id=str(b.get("camera_id") or ""),
                                embed_credentials=False)
        except (ValueError, TypeError) as e:
            raise HTTPException(400, str(e))
        return {"url": f["url"], "type": f["type"]}

    @r.get("/api/sources/usb")
    def usb(u=Depends(admin)):
        return S.list_usb_cameras()

    @r.get("/api/sources/monitors")
    def monitors(u=Depends(admin)):
        from . import wincap
        return wincap.list_monitors()

    @r.get("/api/sources/windows")
    def windows(u=Depends(admin)):
        from . import wincap
        out = []
        for w in wincap.list_windows():
            w["sensitive"] = bool(SENSITIVE_TITLE.search(w["title"]))
            out.append(w)
        audit(u, "sources_list_windows", "", {"n": len(out)})
        return out

    @r.get("/api/sources/windows/{hwnd}/thumb.jpg")
    def window_thumb(hwnd: int, w: int = Query(320, ge=64, le=640), u=Depends(admin)):
        """Loga sīktēls. Logi ar sensitīvu virsrakstu (paroles, bankas u.tml.) netiek uzņemti."""
        from . import wincap
        info = next((x for x in wincap.list_windows(1, 1) if x["hwnd"] == hwnd), None)
        if info is None:
            raise HTTPException(404, "Logs nav atrasts")
        if SENSITIVE_TITLE.search(info["title"]):
            raise HTTPException(403, "Privātuma dēļ šī loga sīktēls netiek rādīts")
        try:
            fr = wincap.capture_window(hwnd)
        except Exception as e:
            raise HTTPException(409, str(e))
        fr = S.shrink(fr, w)
        ok, jpg = cv2.imencode(".jpg", fr, [cv2.IMWRITE_JPEG_QUALITY, 70])
        return Response(jpg.tobytes(), media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    # ================================================================ probe
    def _validate(spec) -> dict:
        try:
            d = S.parse_spec(spec)
        except ValueError as e:
            raise HTTPException(400, str(e))
        t = d["type"]
        if t == "file":
            p = Path(str(d["path"])).expanduser()
            if p.suffix.lower() not in S.VIDEO_EXT:
                raise HTTPException(400, "Atļauti tikai video faili")
            try:
                p = p.resolve(strict=True)
            except (OSError, RuntimeError):
                raise HTTPException(400, "Fails nav atrasts")
            if not p.is_file():
                raise HTTPException(400, "Fails nav atrasts")
            d["path"] = str(p)
        if t in ("rtsp", "http", "hls", "mjpeg", "http_snapshot"):
            sch = d["url"].split(":", 1)[0].lower()
            if sch not in ("rtsp", "rtsps", "http", "https", "rtmp", "rtmps", "srt"):
                raise HTTPException(400, "Neatbalstīta URL shēma")
        if t == "onvif" and not HOST_RE.match(str(d.get("host", ""))):
            raise HTTPException(400, "Nederīgs ONVIF resursdators")
        if t == "phone":
            d["channel"] = _cid(str(d.get("channel") or ""))
        if t == "go2rtc":
            if not CID_RE.match(str(d.get("stream") or "")):
                raise HTTPException(400, "Nederīgs go2rtc straumes nosaukums")
            src = d.get("src")
            if src is not None:
                _g2r_src_ok(str(src))
        if t == "nest":
            from .nest import DEVICE_RE
            if not DEVICE_RE.match(str(d.get("device") or "")):
                raise HTTPException(400, "Nederīgs Nest ierīces nosaukums")
            if str(d.get("protocol", "auto")).lower() not in ("auto", "rtsp", "webrtc"):
                raise HTTPException(400, "Nederīgs Nest protokols")
        return d

    @r.post("/api/sources/probe")
    def probe(b: dict = Body(...), u=Depends(admin)):
        m = ctx()
        src = b.get("source")
        cid = b.get("cam_id")
        if isinstance(cid, str) and isinstance(src, dict):   # rediģēšana: maskētās paroles no saglabātās konfig.
            old = (getattr(m, "cams", {}).get(cid) or {}).get("source")
            try:
                old = S.parse_spec(old) if old not in (None, "") else None
            except ValueError:
                old = None
            if isinstance(old, dict):
                src = S.restore_secrets(src, old)
        spec = _validate(src)
        timeout = max(2.0, min(float(b.get("timeout_s") or 8), 20.0))
        if not probe_sem.acquire(timeout=1):
            raise HTTPException(429, "Notiek citi avotu testi – mēģiniet pēc brīža")
        try:
            res = S.probe(spec, timeout_s=timeout, cam_id=b.get("cam_id"))
        finally:
            probe_sem.release()
        audit(u, "source_probe", str(b.get("cam_id") or ""), {"source": spec, "ok": res.get("ok")})
        res["error"] = S.mask_text(res.get("error")) if res.get("error") else None
        if res.get("describe"):
            res["describe"] = S.mask_spec(res["describe"])
        res["source_masked"] = S.mask_spec(spec)
        res["label"] = S.describe_spec(spec)
        return res

    @r.post("/api/sources/onvif")
    def onvif_query(b: dict = Body(...), u=Depends(admin)):
        from .onvif import OnvifClient, OnvifError
        host = str(b.get("host", "")).strip()
        if not HOST_RE.match(host):
            raise HTTPException(400, "Nederīgs resursdators")
        try:
            port = int(b.get("port") or 80)
            assert 0 < port < 65536
        except (ValueError, AssertionError):
            raise HTTPException(400, "Nederīgs ports")
        cli = OnvifClient(host, port, str(b.get("username") or ""), str(b.get("password") or ""), timeout=6)
        try:
            res = cli.query()
        except OnvifError as e:
            audit(u, "onvif_query", host, {"ok": False})
            raise HTTPException(502, S.mask_text(str(e)))
        except Exception as e:
            audit(u, "onvif_query", host, {"ok": False})
            raise HTTPException(502, f"ONVIF: {type(e).__name__}: {S.mask_text(str(e))[:200]}")
        audit(u, "onvif_query", host, {"ok": True, "profiles": len(res.get("profiles", []))})
        # Profila "token" ir ONVIF identifikators, nevis noslēpums – maskē tikai URI un kļūdu tekstus.
        profs = [{**p, **{k: S.mask_text(p[k]) if p.get(k) else None for k in ("stream_uri", "snapshot_uri", "error")}}
                 for p in res.get("profiles", [])]
        return {**{k: S.mask_spec(v) for k, v in res.items() if k != "profiles"}, "profiles": profs}

    # ================================================================ telefons
    @r.post("/api/sources/phone/{cid}/pair")
    def phone_pair(cid: str, request: Request, u=Depends(admin)):
        from . import tls
        import segno
        m = ctx()
        _cid(cid)
        key = secrets.token_urlsafe(24)
        h = _sha(key)
        with ING.lock:
            now = time.time()
            for k in [k for k, v in ING.pending.items() if v[1] < now]:
                ING.pending.pop(k, None)
            ING.pending[cid] = (h, now + PAIR_TTL)
        port = https_port(m)
        cands = [c for c in tls.lan_candidates() if not c.get("virtual")] or tls.lan_candidates()
        ips = [c["ip"] for c in cands] or ["127.0.0.1"]
        urls = [f"https://{ip}:{port}/ingest?cam={cid}#k={key}" for ip in ips]
        qr = segno.make(urls[0], error="m").svg_inline(scale=1, border=2, omitsize=True, dark="#111", light="#fff")
        fp = ""
        try:  # pasniegtais sertifikāts (run.py to pārģenerē startējot); jaunu veido tikai, ja tā vēl nav
            d = C.data_dir(m.cfg)
            fp = tls.fingerprint(tls.current_cert(d) or tls.ensure_cert(d)[0])
        except Exception as e:
            log.warning("TLS sertifikāts: %s", e)
        ready = _listening(port, ips[:1])
        audit(u, "phone_pair", cid, {"ips": ips})
        return {"url": urls[0], "urls": urls, "qr_svg": qr, "https_port": port, "cert_sha256": fp,
                "expires_in": int(PAIR_TTL), "source": {"type": "phone", "channel": cid, "key_sha256": h},
                "https_ready": bool(fp) and ready}

    @r.get("/api/sources/phone/{cid}/status")
    def phone_status(cid: str, u=Depends(admin)):
        ch = PUSH.get(_cid(cid))
        return ch.stats() if ch else {"connected": False, "frames": 0}

    @r.get("/api/sources/phone/{cid}/frame.jpg")
    def phone_frame(cid: str, u=Depends(admin)):
        ch = PUSH.get(_cid(cid))
        if not ch or ch.jpeg is None:
            raise HTTPException(404, "Nav kadra")
        return Response(ch.jpeg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    @r.get("/ingest")
    def ingest_page():
        return FileResponse(WEB / "ingest.html", media_type="text/html", headers={
            "Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff",
            "Permissions-Policy": "camera=(self), microphone=()",
            "Content-Security-Policy": "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' "
                                       "'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob: mediastream:; "
                                       "connect-src 'self' ws: wss:; frame-ancestors 'none'; base-uri 'none'"})

    @r.websocket("/ws/ingest/{cid}")
    async def ingest(sock: WebSocket, cid: str):
        ip = sock.client.host if sock.client else "?"
        if not CID_RE.match(cid or "") or ING.blocked(ip):
            await sock.close(code=4429)
            return
        m = deps.manager()
        if m is None:
            await sock.close(code=1013)
            return
        await sock.accept()
        key = sock.query_params.get("key") or ""
        info: dict = {}
        if not key:
            try:
                msg = await asyncio.wait_for(sock.receive_text(), timeout=10)
                hello = json.loads(msg)
                key = str(hello.get("key") or "")
                info = {k: hello.get(k) for k in ("w", "h", "fps", "ua", "label") if k in hello}
            except Exception:
                key = ""
        if not ING.check(cid, key, m.cams):
            ING.fail(ip)
            log.warning("ingest: nederīga atslēga kamerai %s no %s", cid, ip)
            try:
                await sock.send_text(json.dumps({"type": "error", "code": "auth"}))
                await sock.close(code=4401)
            except Exception:
                pass
            return
        old = ING.active.get(cid)
        ING.active[cid] = sock
        if old is not None:
            try:
                await old.send_text(json.dumps({"type": "replaced"}))
                await old.close(code=4000)
            except Exception:
                pass
        ch = PUSH.channel(cid)
        sid = ch.begin_session(ip, {**info, "ua": str(info.get("ua") or "")[:160]})
        log.info("ingest: telefons pieslēdzās kamerai %s (%s)", cid, ip)
        await sock.send_text(json.dumps({"type": "welcome", "cam": cid, "max_fps": MAX_FPS, "max_bytes": MAX_MSG,
                                         "server_ms": time.time() * 1000}))
        tokens, last_fill, last_ack = MAX_FPS, time.monotonic(), 0.0
        try:
            while True:
                msg = await sock.receive()
                if msg["type"] == "websocket.disconnect":
                    break
                data = msg.get("bytes")
                if data is not None:
                    now = time.monotonic()
                    tokens = min(MAX_FPS, tokens + (now - last_fill) * MAX_FPS)
                    last_fill = now
                    if len(data) > MAX_MSG or len(data) < 12:
                        await sock.close(code=1009)
                        break
                    if tokens < 1:
                        ch.dropped += 1
                        continue
                    tokens -= 1
                    (cap_ms,) = struct.unpack("<d", data[:8])
                    jpg = data[8:]
                    if jpg[:2] != b"\xff\xd8" or not (cap_ms == cap_ms) or abs(cap_ms) > 1e15:
                        continue
                    ch.push(bytes(jpg), cap_ms, now)
                    if now - last_ack > 1.0:
                        last_ack = now
                        st = ch.stats()
                        await sock.send_text(json.dumps({"type": "ack", "fps": st["fps"], "kbps": st["kbps"],
                                                         "delay_ms": st["delay_ms"], "frames": st["frames"],
                                                         "dropped": st["dropped"],
                                                         "consumer": bool(_has_consumer(m, cid))}))
                    continue
                txt = msg.get("text")
                if txt:
                    try:
                        d = json.loads(txt[:4096])
                    except ValueError:
                        continue
                    if d.get("type") == "ping":
                        await sock.send_text(json.dumps({"type": "pong", "t": d.get("t"),
                                                         "server_ms": time.time() * 1000}))
                    elif d.get("type") == "rtt" and isinstance(d.get("ms"), (int, float)) and \
                            0 <= d["ms"] <= 60000:          # NaN/Infinity neiziet cauri salīdzinājumam
                        ch.rtt_ms = round(float(d["ms"]), 1)
                    elif d.get("type") == "info":
                        ch.info.update(clean_info({k: d.get(k) for k in ("w", "h", "fps", "label") if k in d}))
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            ch.end_session(sid)
            if ING.active.get(cid) is sock:
                ING.active.pop(cid, None)
            log.info("ingest: telefons atvienojās no %s", cid)

    def _has_consumer(m, cid) -> bool:
        return cid in getattr(m, "workers", {})

    # ================================================================ Google Nest
    @r.get("/api/nest/config")
    def nest_cfg(u=Depends(admin)):
        return nest_client().public()

    @r.put("/api/nest/config")
    def nest_put(b: dict = Body(...), u=Depends(admin)):
        from .nest import NestError
        try:
            res = nest_client().update(b)
        except NestError as e:
            raise HTTPException(400, str(e))
        audit(u, "nest_config", "", {"project_id": res.get("project_id"), "client_id_set": res["has_client_id"],
                                     "secret_set": res["has_client_secret"]})
        return res

    @r.post("/api/nest/forget")
    def nest_forget(u=Depends(admin)):
        nest_client().forget()
        audit(u, "nest_forget")
        return {"ok": True}

    @r.get("/api/nest/auth_url")
    def nest_auth(request: Request, mode: str = "google", u=Depends(admin)):
        from .nest import NestError
        redirect = None
        if mode == "callback":
            host = request.url.hostname or ""
            if host not in ("localhost", "127.0.0.1"):
                raise HTTPException(400, "Atzvanīšana iespējama tikai, atverot AI RADAR kā http://localhost")
            port = request.url.port or (443 if request.url.scheme == "https" else 80)
            redirect = f"{request.url.scheme}://localhost:{port}/api/nest/callback"
        try:
            res = nest_client().auth_url(u["username"], redirect)
        except NestError as e:
            raise HTTPException(400, str(e))
        audit(u, "nest_auth_start", "", {"redirect_uri": res["redirect_uri"]})
        return {"url": res["url"], "redirect_uri": res["redirect_uri"], "expires_in": res["expires_in"]}

    @r.get("/api/nest/callback", response_class=HTMLResponse)
    def nest_callback(request: Request, code: str = "", state: str = "", error: str = ""):
        """Google novirza šeit (sīkdatne SameSite=Strict netiek nosūtīta) – autentifikācija ar vienreizēju
        `state`, kas piesaistīts administratoram, kurš sāka plūsmu."""
        from .nest import NestError
        ip = request.client.host if request.client else ""
        if error:
            return _page(False, html.escape(error[:120]))
        try:
            who = nest_client().complete(code, state, require_state=True)
        except NestError as e:
            return _page(False, html.escape(str(e)))
        audit({"username": who, "ip": ip, "role": "admin"}, "nest_authorized", "", {"via": "callback"})
        return _page(True)

    @r.post("/api/nest/code")
    def nest_code(b: dict = Body(...), u=Depends(admin)):
        from .nest import NestError
        cli = nest_client()
        code, state = cli.parse_code(str(b.get("code") or b.get("url") or ""))
        try:
            cli.complete(code, state, username=u["username"])
        except NestError as e:
            raise HTTPException(400, str(e))
        audit(u, "nest_authorized", "", {"via": "paste"})
        return cli.public()

    @r.get("/api/nest/devices")
    def nest_devices(u=Depends(admin)):
        from .nest import NestError
        try:
            return nest_client().devices()
        except NestError as e:
            raise HTTPException(502, str(e))

    @r.get("/api/nest/status")
    def nest_status(u=Depends(admin)):
        return nest_client().status()

    # ================================================================ go2rtc
    @r.get("/api/go2rtc/status")
    def g_status(u=Depends(admin)):
        return g2r().status()

    @r.post("/api/go2rtc/install")
    def g_install(u=Depends(admin)):
        g = g2r()
        if g.install_state.get("state") in ("downloading", "verifying", "extracting", "installing"):
            return g.install_state
        threading.Thread(target=g.install, daemon=True, name="go2rtc-install").start()
        audit(u, "go2rtc_install")
        time.sleep(0.2)
        return g.install_state

    @r.post("/api/go2rtc/start")
    def g_start(u=Depends(admin)):
        g = g2r()
        ok = g.start()
        audit(u, "go2rtc_start", "", {"ok": ok})
        if not ok:
            raise HTTPException(409, g.last_error or "go2rtc neizdevās palaist")
        return g.status()

    @r.post("/api/go2rtc/stop")
    def g_stop(u=Depends(admin)):
        g = g2r()
        g.stop()
        audit(u, "go2rtc_stop")
        return g.status()

    @r.get("/api/go2rtc/streams")
    def g_streams(u=Depends(admin)):
        return {k: S.mask_text(v) for k, v in g2r().streams().items()}

    @r.post("/api/go2rtc/streams")
    def g_add(b: dict = Body(...), u=Depends(admin)):
        name, src = str(b.get("name") or ""), str(b.get("src") or "")
        _g2r_src_ok(src)
        try:
            g2r().add_stream(name, src)
        except ValueError as e:
            raise HTTPException(400, str(e))
        audit(u, "go2rtc_stream_add", name, {"src": src})
        return {"ok": True, "rtsp": g2r().rtsp_url(name, credentials=False)}

    @r.delete("/api/go2rtc/streams/{name}")
    def g_del(name: str, u=Depends(admin)):
        try:
            g2r().remove_stream(name)
        except ValueError as e:
            raise HTTPException(400, str(e))
        audit(u, "go2rtc_stream_remove", name)
        return {"ok": True}

    r.ingest_state = ING   # testiem
    return r


def _listening(port: int, hosts=()) -> bool:
    """Vai HTTPS ports tiešām klausās (run.py otrais serveris)? Tikai lokāla TCP pārbaude."""
    import socket
    for h in ("127.0.0.1", *hosts):
        try:
            with socket.create_connection((h, int(port)), timeout=0.3):
                return True
        except OSError:
            continue
    return False


def _g2r_src_ok(src: str):
    """go2rtc avots no saskarnes: bez komandu izpildes (exec/echo/expr, ffmpeg #raw=) un rindu pārnesumiem (YAML)."""
    try:
        S.check_go2rtc_src(src, required=True)
    except ValueError as e:
        raise HTTPException(400, str(e))


def _page(ok: bool, err: str = "") -> HTMLResponse:
    msg = _I18N["ok"] if ok else {k: f"{v}: {err}" for k, v in _I18N["fail"].items()}
    body = "".join(f'<p lang="{k}"><b>{k.upper()}</b> — {html.escape(v) if ok else v}</p>' for k, v in msg.items())
    color = "#1b7f3b" if ok else "#b3261e"
    return HTMLResponse(
        f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>"
        f"<title>AI RADAR — Google Nest</title><body style='font:16px system-ui;margin:2rem;max-width:40rem'>"
        f"<h2 style='color:{color}'>{'✔' if ok else '✖'} Google Nest</h2>{body}</body>",
        status_code=200 if ok else 400, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
