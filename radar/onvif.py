"""ONVIF klients ar tīru SOAP (bez onvif-zeep): ierīces laiks, iespējas, profili, straumes un
momentuzņēmuma URI. Autentifikācija: WS-UsernameToken PasswordDigest (ONVIF Core 5.12)."""
from __future__ import annotations

import base64
import hashlib
import logging
import os
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import httpx

log = logging.getLogger("radar.onvif")

NS = {"s": "http://www.w3.org/2003/05/soap-envelope",
      "tds": "http://www.onvif.org/ver10/device/wsdl",
      "trt": "http://www.onvif.org/ver10/media/wsdl",
      "tr2": "http://www.onvif.org/ver20/media/wsdl",
      "tt": "http://www.onvif.org/ver10/schema"}
WSSE = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd"
WSU = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd"
PW_DIGEST = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0#PasswordDigest"
B64 = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-soap-message-security-1.0#Base64Binary"


class OnvifError(RuntimeError):
    pass


def password_digest(nonce: bytes, created: str, password: str) -> str:
    """Base64(SHA1(nonce + created + password)) – WS-Security UsernameToken Profile 1.0."""
    return base64.b64encode(hashlib.sha1(nonce + created.encode() + password.encode()).digest()).decode()


def security_header(username: str, password: str, now: datetime | None = None,
                    nonce: bytes | None = None) -> str:
    nonce = nonce if nonce is not None else os.urandom(16)
    created = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    dig = password_digest(nonce, created, password)
    esc = lambda s: s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return (f'<wsse:Security xmlns:wsse="{WSSE}" xmlns:wsu="{WSU}" s:mustUnderstand="1"><wsse:UsernameToken>'
            f'<wsse:Username>{esc(username)}</wsse:Username>'
            f'<wsse:Password Type="{PW_DIGEST}">{dig}</wsse:Password>'
            f'<wsse:Nonce EncodingType="{B64}">{base64.b64encode(nonce).decode()}</wsse:Nonce>'
            f'<wsu:Created>{created}</wsu:Created></wsse:UsernameToken></wsse:Security>')


def envelope(body: str, header: str = "") -> str:
    ns = " ".join(f'xmlns:{k}="{v}"' for k, v in NS.items() if k != "s")
    return (f'<?xml version="1.0" encoding="UTF-8"?><s:Envelope xmlns:s="{NS["s"]}" {ns}>'
            f'<s:Header>{header}</s:Header><s:Body>{body}</s:Body></s:Envelope>')


def _find(el, path):
    r = el.find(path, NS)
    return r.text.strip() if r is not None and r.text else None


class OnvifClient:
    def __init__(self, host: str, port: int = 80, username: str = "", password: str = "",
                 timeout: float = 5.0, scheme: str = "http"):
        if not re.fullmatch(r"[A-Za-z0-9.\-:\[\]]{1,253}", host or ""):
            raise OnvifError("Nederīgs resursdators")
        self.host, self.port, self.username, self.password = host, int(port), username, password
        self.device_url = f"{scheme}://{host}:{self.port}/onvif/device_service"
        self.timeout = timeout
        self.clock_offset = timedelta(0)
        self.media_url: str | None = None
        self.media2_url: str | None = None

    # ------------------------------------------------------------------
    def _post(self, url: str, body: str, auth: bool = True) -> ET.Element:
        hdr = security_header(self.username, self.password, datetime.now(timezone.utc) + self.clock_offset) \
            if auth and self.username else ""
        data = envelope(body, hdr).encode()
        try:
            r = httpx.post(url, content=data, timeout=self.timeout,
                           headers={"Content-Type": "application/soap+xml; charset=utf-8"})
        except httpx.HTTPError as e:
            raise OnvifError(f"Savienojuma kļūda: {type(e).__name__}") from None
        # Baitu meklēšana der tikai ASCII saderīgam kodējumam: UTF-16/32/EBCDIC atbildes noraidām
        if r.content[:2] in (b"\xff\xfe", b"\xfe\xff") or b"\x00" in r.content[:256] or re.search(
                rb"<\?xml[^>]*encoding\s*=\s*[\"'](?!utf-?8[\"']|us-ascii[\"'])", r.content[:256], re.I):
            raise OnvifError("Atbilde nav UTF-8 – noraidīta (XXE aizsardzība)")
        if b"<!DOCTYPE" in r.content[:4096].upper() or b"<!ENTITY" in r.content.upper():
            raise OnvifError("Atbilde satur DTD/ENTITY – noraidīta (XXE aizsardzība)")
        try:
            root = ET.fromstring(r.content)
        except ET.ParseError:
            raise OnvifError(f"Nederīga atbilde (HTTP {r.status_code})") from None
        fault = root.find(".//s:Fault", NS)
        if fault is not None or r.status_code >= 400:
            txt = " ".join(t.strip() for t in (fault.itertext() if fault is not None else []) if t.strip())
            if r.status_code in (400, 401) or "NotAuthorized" in txt or "Sender" in txt and "auth" in txt.lower():
                raise OnvifError("Autentifikācija neizdevās (lietotājs/parole vai kameras pulkstenis)")
            raise OnvifError(f"SOAP kļūda: {txt[:200] or r.status_code}")
        return root

    def _rebase(self, xaddr: str | None) -> str | None:
        """Kameras bieži atgriež iekšējo IP/portu (NAT) – izmantojam lietotāja norādīto adresi."""
        if not xaddr:
            return None
        u = urlsplit(xaddr)
        return f"{u.scheme or 'http'}://{self.host}:{self.port}{u.path or '/onvif/device_service'}"

    def sync_time(self):
        """GetSystemDateAndTime (bez autentifikācijas) – digest prasa kameras pulksteni ±5 s."""
        try:
            root = self._post(self.device_url, "<tds:GetSystemDateAndTime/>", auth=False)
        except OnvifError:
            return
        u = root.find(".//tt:UTCDateTime", NS)
        if u is None:
            return
        try:
            dt = datetime(int(_find(u, "tt:Date/tt:Year")), int(_find(u, "tt:Date/tt:Month")),
                          int(_find(u, "tt:Date/tt:Day")), int(_find(u, "tt:Time/tt:Hour")),
                          int(_find(u, "tt:Time/tt:Minute")), int(_find(u, "tt:Time/tt:Second")), tzinfo=timezone.utc)
            self.clock_offset = dt - datetime.now(timezone.utc)
        except (TypeError, ValueError):
            pass

    def device_info(self) -> dict:
        try:
            root = self._post(self.device_url, "<tds:GetDeviceInformation/>")
        except OnvifError:
            return {}
        el = root.find(".//tds:GetDeviceInformationResponse", NS)
        if el is None:
            return {}
        return {k: _find(el, f"tds:{k}") for k in ("Manufacturer", "Model", "FirmwareVersion", "SerialNumber")}

    def capabilities(self):
        root = self._post(self.device_url, '<tds:GetCapabilities><tds:Category>All</tds:Category></tds:GetCapabilities>')
        self.media_url = self._rebase(_find(root, ".//tt:Media/tt:XAddr"))
        try:
            root2 = self._post(self.device_url, "<tds:GetServices><tds:IncludeCapability>false</tds:IncludeCapability></tds:GetServices>")
            for s in root2.findall(".//tds:Service", NS):
                if _find(s, "tds:Namespace") == NS["tr2"]:
                    self.media2_url = self._rebase(_find(s, "tds:XAddr"))
        except OnvifError:
            pass
        if not self.media_url and not self.media2_url:
            raise OnvifError("Kamera nepiedāvā ONVIF Media servisu")

    def profiles(self) -> list[dict]:
        if not self.media_url:
            self.capabilities()
        out = []
        if self.media_url:
            root = self._post(self.media_url, "<trt:GetProfiles/>")
            for p in root.findall(".//trt:Profiles", NS):
                vec = p.find("tt:VideoEncoderConfiguration", NS)
                d = {"token": p.get("token"), "name": _find(p, "tt:Name") or p.get("token"),
                     "encoding": _find(vec, "tt:Encoding") if vec is not None else None,
                     "width": int(_find(vec, "tt:Resolution/tt:Width") or 0) if vec is not None else 0,
                     "height": int(_find(vec, "tt:Resolution/tt:Height") or 0) if vec is not None else 0,
                     "fps": float(_find(vec, "tt:RateControl/tt:FrameRateLimit") or 0) if vec is not None else 0}
                out.append(d)
        elif self.media2_url:
            root = self._post(self.media2_url, "<tr2:GetProfiles><tr2:Type>All</tr2:Type></tr2:GetProfiles>")
            for p in root.findall(".//tr2:Profiles", NS):
                enc = p.find(".//tr2:Configurations/tr2:VideoEncoder", NS)
                enc = enc if enc is not None else p.find(".//tt:VideoEncoder", NS)
                out.append({"token": p.get("token"), "name": _find(p, "tr2:Name") or _find(p, "tt:Name") or p.get("token"),
                            "encoding": (_find(enc, "tt:Encoding") or enc.get("Encoding")) if enc is not None else None,
                            "width": int(_find(enc, "tt:Resolution/tt:Width") or 0) if enc is not None else 0,
                            "height": int(_find(enc, "tt:Resolution/tt:Height") or 0) if enc is not None else 0,
                            "fps": float(_find(enc, "tt:RateControl/tt:FrameRateLimit") or 0) if enc is not None else 0})
        return out

    def stream_uri(self, token: str) -> str | None:
        if self.media_url:
            body = (f'<trt:GetStreamUri><trt:StreamSetup><tt:Stream>RTP-Unicast</tt:Stream><tt:Transport>'
                    f'<tt:Protocol>RTSP</tt:Protocol></tt:Transport></trt:StreamSetup>'
                    f'<trt:ProfileToken>{_x(token)}</trt:ProfileToken></trt:GetStreamUri>')
            return _find(self._post(self.media_url, body), ".//tt:Uri")
        body = (f'<tr2:GetStreamUri><tr2:Protocol>RTSP</tr2:Protocol>'
                f'<tr2:ProfileToken>{_x(token)}</tr2:ProfileToken></tr2:GetStreamUri>')
        return _find(self._post(self.media2_url, body), ".//tr2:Uri")

    def snapshot_uri(self, token: str) -> str | None:
        try:
            if self.media_url:
                return _find(self._post(self.media_url, f'<trt:GetSnapshotUri><trt:ProfileToken>{_x(token)}'
                                                        f'</trt:ProfileToken></trt:GetSnapshotUri>'), ".//tt:Uri")
            return _find(self._post(self.media2_url, f'<tr2:GetSnapshotUri><tr2:ProfileToken>{_x(token)}'
                                                     f'</tr2:ProfileToken></tr2:GetSnapshotUri>'), ".//tr2:Uri")
        except OnvifError:
            return None

    def query(self) -> dict:
        """Pilns pieprasījums vednim: ierīce + profili ar URI (bez akreditācijas datiem)."""
        t0 = time.monotonic()
        self.sync_time()
        self.capabilities()
        info = self.device_info()
        profs = self.profiles()
        for p in profs:
            try:
                p["stream_uri"] = self._fix_uri(self.stream_uri(p["token"]))
            except OnvifError as e:
                p["stream_uri"], p["error"] = None, str(e)
            p["snapshot_uri"] = self._fix_uri(self.snapshot_uri(p["token"]))
        return {"device": info, "profiles": profs, "clock_offset_s": round(self.clock_offset.total_seconds(), 1),
                "elapsed_ms": round((time.monotonic() - t0) * 1000)}

    def _fix_uri(self, uri: str | None) -> str | None:
        """Aizstāj kameras iekšējo IP ar lietotāja norādīto (portu saglabā)."""
        if not uri:
            return None
        u = urlsplit(uri)
        if u.hostname and u.hostname != self.host and _private(u.hostname):
            netloc = self.host + (f":{u.port}" if u.port else "")
            uri = u._replace(netloc=netloc).geturl()
        return uri


def _x(s: str) -> str:
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _private(h: str) -> bool:
    return bool(re.match(r"^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|169\.254\.)", h))
