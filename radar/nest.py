"""Google Nest (Smart Device Management API) klients.

Lietotājs pats savā pārlūkā: (1) reģistrējas Device Access konsolē (console.nest.google.com/
device-access, vienreizēja 5 USD maksa), (2) Google Cloud konsolē izveido OAuth klientu (Web
application) un ieslēdz Smart Device Management API, (3) piekrīt piekļuvei. Radars glabā
client_id/client_secret/project_id/refresh_token failā <data_dir>/integrations/nest.json
(noslēpumi API netiek atgriezti), ģenerē RTSP straumes un pagarina tās ik ~4 min. Kamerām, kas
atbalsta tikai WEB_RTC, straumi nodrošina go2rtc (nest: avots).
"""
from __future__ import annotations

import json
import logging
import re
import secrets
import threading
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

log = logging.getLogger("radar.nest")
TOKEN_URL = "https://www.googleapis.com/oauth2/v4/token"
AUTH_URL = "https://nestservices.google.com/partnerconnections/{project_id}/auth"
SDM = "https://smartdevicemanagement.googleapis.com/v1"
SCOPE = "https://www.googleapis.com/auth/sdm.service"
GOOGLE_REDIRECT = "https://www.google.com"
DEVICE_RE = re.compile(r"^enterprises/[A-Za-z0-9_\-]+/devices/[A-Za-z0-9_\-]+$")
PROJECT_RE = re.compile(r"^[A-Za-z0-9_\-]{8,80}$")
EXTEND_EVERY_S = 240


class NestError(RuntimeError):
    pass


def _mask(s: str | None, keep: int = 6) -> str:
    if not s:
        return ""
    return s[:keep] + "…" + (s.split(".apps.googleusercontent.com")[0][-4:] if len(s) > keep + 4 else "")


def _ts(rfc3339: str | None) -> float:
    if not rfc3339:
        return time.time() + 300
    try:
        return datetime.fromisoformat(rfc3339.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return time.time() + 300


def _err(r: httpx.Response) -> str:
    try:
        d = r.json()
        e = d.get("error")
        if isinstance(e, dict):
            return f"{r.status_code} {e.get('status', '')}: {e.get('message', '')}"[:300]
        return f"{r.status_code} {e}: {d.get('error_description', '')}"[:300]
    except Exception:
        return f"HTTP {r.status_code}"


class NestClient:
    def __init__(self, data_dir: str | Path):
        self.path = Path(data_dir) / "integrations" / "nest.json"
        self._lock = threading.RLock()
        self._access: str | None = None
        self._access_exp = 0.0
        self._states: dict[str, tuple[str, str, float]] = {}
        self.last_error = ""
        self._devices_cache: tuple[float, list] = (0.0, [])

    # ------------------------------------------------------------------ konfigurācija
    def load(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _save(self, cfg: dict):
        from .go2rtc import restrict_file
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(cfg, indent=1), encoding="utf-8")
        restrict_file(tmp)
        tmp.replace(self.path)
        restrict_file(self.path)

    def public(self) -> dict:
        c = self.load()
        return {"client_id": _mask(c.get("client_id"), 12), "project_id": c.get("project_id", ""),
                "has_client_id": bool(c.get("client_id")), "has_client_secret": bool(c.get("client_secret")),
                "authorized": bool(c.get("refresh_token")), "redirect_uri": c.get("redirect_uri") or GOOGLE_REDIRECT,
                "authorized_at": c.get("authorized_at"), "authorized_by": c.get("authorized_by"),
                "configured": self.configured(), "last_error": self.last_error}

    def configured(self) -> bool:
        c = self.load()
        return bool(c.get("client_id") and c.get("client_secret") and c.get("project_id"))

    def update(self, d: dict) -> dict:
        """client_secret ir tikai rakstāms: tukša vērtība saglabā esošo."""
        with self._lock:
            c = self.load()
            old = (c.get("client_id"), c.get("project_id"))
            for k in ("client_id", "project_id", "redirect_uri"):
                v = (d.get(k) or "").strip()
                if v and "…" not in v:   # maskētā vērtība (atgriezta no GET) = nemainīt
                    c[k] = v
            if (d.get("client_secret") or "").strip():
                c["client_secret"] = d["client_secret"].strip()
            if c.get("project_id") and not PROJECT_RE.match(c["project_id"]):
                raise NestError("Nederīgs Device Access projekta ID")
            if c.get("client_id") and not c["client_id"].endswith(".apps.googleusercontent.com"):
                raise NestError("OAuth klienta ID jābeidzas ar .apps.googleusercontent.com")
            ru = c.get("redirect_uri")
            if ru and not re.match(r"^https?://[^\s]+$", ru):
                raise NestError("Nederīgs redirect URI")
            if (c.get("client_id"), c.get("project_id")) != old and c.get("refresh_token"):
                c.pop("refresh_token", None)   # cits klients/projekts – vecā atļauja nederīga
                self._access = None
            self._save(c)
            return self.public()

    def forget(self):
        with self._lock:
            c = self.load()
            c.pop("refresh_token", None)
            self._access = None
            self._save(c)

    # ------------------------------------------------------------------ OAuth
    def auth_url(self, username: str, redirect_uri: str | None = None) -> dict:
        c = self.load()
        if not self.configured():
            raise NestError("Vispirms saglabājiet client ID, client secret un projekta ID")
        ru = redirect_uri or c.get("redirect_uri") or GOOGLE_REDIRECT
        state = secrets.token_urlsafe(24)
        now = time.time()
        self._states = {k: v for k, v in self._states.items() if v[2] > now}
        self._states[state] = (username, ru, now + 900)
        q = {"redirect_uri": ru, "access_type": "offline", "prompt": "consent", "client_id": c["client_id"],
             "response_type": "code", "scope": SCOPE, "state": state}
        return {"url": AUTH_URL.format(project_id=c["project_id"]) + "?" + urlencode(q),
                "redirect_uri": ru, "state": state, "expires_in": 900}

    @staticmethod
    def parse_code(text: str) -> tuple[str | None, str | None]:
        """Pieņem gan tīru kodu, gan visu pārlūka adresi (https://www.google.com/?code=…&state=…)."""
        text = (text or "").strip()
        if "code=" in text:
            q = parse_qs(urlsplit(text).query if "://" in text else text.lstrip("?"))
            return (q.get("code") or [None])[0], (q.get("state") or [None])[0]
        return (text or None), None

    def complete(self, code: str, state: str | None, username: str | None = None,
                 require_state: bool = False) -> str:
        """Apmaina autorizācijas kodu pret refresh token. Atgriež lietotāju, kurš sāka plūsmu."""
        if not code or len(code) > 512 or not re.match(r"^[A-Za-z0-9/_\-.~%]+$", code):
            raise NestError("Nederīgs autorizācijas kods")
        st = self._states.pop(state, None) if state else None
        if state and (st is None or st[2] < time.time()):
            raise NestError("Novecojis vai nederīgs 'state' – sāciet savienošanu vēlreiz")
        if require_state and st is None:
            raise NestError("Trūkst 'state'")
        c = self.load()
        ru = st[1] if st else (c.get("redirect_uri") or GOOGLE_REDIRECT)
        try:
            r = httpx.post(TOKEN_URL, data={"client_id": c.get("client_id"), "client_secret": c.get("client_secret"),
                                            "code": code, "grant_type": "authorization_code", "redirect_uri": ru},
                           timeout=15)
        except httpx.HTTPError as e:
            raise NestError(f"Google nav sasniedzams: {type(e).__name__}") from None
        if r.status_code != 200:
            self.last_error = _err(r)
            raise NestError(f"Koda apmaiņa neizdevās: {self.last_error}")
        d = r.json()
        if not d.get("refresh_token"):
            raise NestError("Google neatgrieza refresh token (vajag access_type=offline un prompt=consent)")
        with self._lock:
            c = self.load()
            c["refresh_token"] = d["refresh_token"]
            c["authorized_at"] = time.time()
            c["authorized_by"] = (st[0] if st else username) or ""
            self._save(c)
            self._access, self._access_exp = d.get("access_token"), time.time() + float(d.get("expires_in", 3600)) - 60
        self.last_error = ""
        return (st[0] if st else username) or ""

    def token(self) -> str:
        with self._lock:
            if self._access and time.time() < self._access_exp:
                return self._access
            c = self.load()
            if not c.get("refresh_token"):
                raise NestError("Google konts nav savienots")
            try:
                r = httpx.post(TOKEN_URL, data={"client_id": c.get("client_id"), "client_secret": c.get("client_secret"),
                                                "refresh_token": c["refresh_token"], "grant_type": "refresh_token"},
                               timeout=15)
            except httpx.HTTPError as e:
                raise NestError(f"Google nav sasniedzams: {type(e).__name__}") from None
            if r.status_code != 200:
                self.last_error = _err(r)
                raise NestError(f"Piekļuves pilnvara netika atjaunota: {self.last_error}")
            d = r.json()
            self._access, self._access_exp = d["access_token"], time.time() + float(d.get("expires_in", 3600)) - 60
            return self._access

    # ------------------------------------------------------------------ SDM
    def _sdm(self, method: str, path: str, body: dict | None = None) -> dict:
        try:
            r = httpx.request(method, f"{SDM}/{path}", json=body, timeout=15,
                              headers={"Authorization": f"Bearer {self.token()}"})
        except httpx.HTTPError as e:
            raise NestError(f"SDM API nav sasniedzams: {type(e).__name__}") from None
        if r.status_code == 401:
            self._access = None
        if r.status_code >= 400:
            self.last_error = _err(r)
            raise NestError(f"SDM API: {self.last_error}")
        return r.json() if r.content else {}

    def devices(self, cache_s: float = 10.0) -> list[dict]:
        if time.monotonic() - self._devices_cache[0] < cache_s:
            return self._devices_cache[1]
        c = self.load()
        d = self._sdm("GET", f"enterprises/{c['project_id']}/devices")
        out = []
        for dev in d.get("devices", []):
            tr = dev.get("traits", {})
            live = tr.get("sdm.devices.traits.CameraLiveStream")
            info = tr.get("sdm.devices.traits.Info", {})
            rel = (dev.get("parentRelations") or [{}])[0]
            out.append({"name": dev.get("name"), "type": (dev.get("type") or "").split(".")[-1],
                        "display_name": info.get("customName") or rel.get("displayName") or dev.get("name", "").split("/")[-1][:8],
                        "room": rel.get("displayName", ""), "camera": live is not None,
                        "protocols": (live or {}).get("supportedProtocols", ["RTSP"] if live else []),
                        "max_resolution": (tr.get("sdm.devices.traits.CameraImage") or {}).get("maxImageResolution")})
        self._devices_cache = (time.monotonic(), out)
        return out

    def device(self, name: str) -> dict:
        if not DEVICE_RE.match(name or ""):
            raise NestError("Nederīgs ierīces nosaukums")
        for d in self.devices(cache_s=60):
            if d["name"] == name:
                return d
        raise NestError("Ierīce nav atrasta šajā Device Access projektā")

    def _cmd(self, device: str, command: str, params: dict | None = None) -> dict:
        if not DEVICE_RE.match(device or ""):
            raise NestError("Nederīgs ierīces nosaukums")
        return self._sdm("POST", f"{device}:executeCommand",
                         {"command": f"sdm.devices.commands.CameraLiveStream.{command}", "params": params or {}}
                         ).get("results", {})

    def generate_rtsp(self, device: str) -> dict:
        r = self._cmd(device, "GenerateRtspStream")
        return {"url": r["streamUrls"]["rtspUrl"], "token": r.get("streamToken"),
                "extension_token": r.get("streamExtensionToken"), "expires_at": _ts(r.get("expiresAt"))}

    def extend_rtsp(self, device: str, extension_token: str) -> dict:
        r = self._cmd(device, "ExtendRtspStream", {"streamExtensionToken": extension_token})
        return {"token": r.get("streamToken"), "extension_token": r.get("streamExtensionToken"),
                "expires_at": _ts(r.get("expiresAt"))}

    def stop_rtsp(self, device: str, extension_token: str):
        try:
            self._cmd(device, "StopRtspStream", {"streamExtensionToken": extension_token})
        except NestError:
            pass

    def go2rtc_src(self, device: str) -> str:
        """go2rtc avots WEB_RTC kamerām (satur noslēpumus – glabājas tikai go2rtc failos)."""
        c = self.load()
        if not c.get("refresh_token"):
            raise NestError("Google konts nav savienots")
        q = {"client_id": c["client_id"], "client_secret": c["client_secret"], "refresh_token": c["refresh_token"],
             "project_id": c["project_id"], "device_id": device.split("/")[-1]}
        return "nest:?" + urlencode(q)

    def status(self) -> dict:
        p = self.public()
        p["sessions"] = len(_SESSIONS)
        return p


_SESSIONS: set = set()


class NestRtspSession:
    """Viena RTSP straume: ģenerē pēc pieprasījuma, pagarina ik 4 min fona pavedienā."""

    tick_s = 10.0                    # cik bieži pārbauda, vai jāpagarina

    def __init__(self, client: NestClient, device: str):
        self.client, self.device = client, device
        self.cur: dict | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self.extensions = 0
        self.last_error = ""
        self._th = threading.Thread(target=self._loop, name="nest-extend", daemon=True)
        self._th.start()
        _SESSIONS.add(self)

    def url(self) -> str:
        with self._lock:
            if self.cur is None or self.cur["expires_at"] - time.time() < 30:
                self.cur = self.client.generate_rtsp(self.device)
                self.cur["extended_at"] = time.time()
            return self.cur["url"]

    def _loop(self):
        while not self._stop.wait(self.tick_s):
            self.extend_if_due()

    def extend_if_due(self, every_s: float | None = None) -> bool:
        """Pagarina straumi, ja kopš pēdējās pagarināšanas pagājis ≥ every_s (noklusējums EXTEND_EVERY_S)."""
        every_s = EXTEND_EVERY_S if every_s is None else every_s
        with self._lock:
            cur = self.cur
            if cur is None or time.time() - cur["extended_at"] < every_s:
                return False
            try:
                r = self.client.extend_rtsp(self.device, cur["extension_token"])
                u = urlsplit(cur["url"])
                q = parse_qs(u.query)
                if r.get("token"):
                    q["auth"] = [r["token"]]
                cur.update(url=u._replace(query=urlencode({k: v[0] for k, v in q.items()})).geturl(),
                           token=r.get("token") or cur.get("token"),
                           extension_token=r.get("extension_token") or cur["extension_token"],
                           expires_at=r["expires_at"], extended_at=time.time())
                self.extensions += 1
                self.last_error = ""
                return True
            except Exception as e:
                self.last_error = str(e)[:200]
                log.warning("Nest straumes pagarināšana neizdevās: %s", self.last_error)
                self.cur = None   # nākamā pārslēgšanās ģenerēs jaunu
                return False

    def close(self):
        self._stop.set()
        _SESSIONS.discard(self)
        cur, self.cur = self.cur, None
        if cur and cur.get("extension_token"):
            threading.Thread(target=self.client.stop_rtsp, args=(self.device, cur["extension_token"]),
                             daemon=True).start()


_CLIENT: NestClient | None = None


def client(data_dir: str | Path | None = None) -> NestClient:
    global _CLIENT
    if _CLIENT is None:
        if data_dir is None:
            from . import config as C
            data_dir = C.data_dir(C.load_system())
        _CLIENT = NestClient(data_dir)
    return _CLIENT
