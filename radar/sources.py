"""Universāli video avoti: "pieslēdz jebkuru kameru minūtes laikā".

open_source(spec) aizstāj camera.Source. spec var būt vecā tipa virkne (rtsp://…, http(s)://…,
faila ceļš, cipars = USB indekss) vai vārdnīca {type: …}. Visi avoti atgriež (kadrs BGR,
media_t sekundēs) – media_t ir monotons un derīgs ātruma mērīšanai:
  file          – faila PTS (realtime/loop/kadru izlaišana tieši kā vecajā Source)
  rtsp/http/hls – straumes PTS, piesaistīts lokālajam monotoniskajam laikam (ClockMapper),
                  rezerves variants – saņemšanas laiks
  usb           – uztveršanas brīdis (DirectShow/MSMF)
  phone         – telefona uzņemšanas laiks, piesaistīts ar minimālās aizkaves filtru
  screen/window – attēlošanas laiks (NAV paredzēts sodu ātruma mērījumiem, tikai apmācībai/pārraudzībai)
Akreditācijas dati URL un laukos tiek maskēti describe()/žurnālos/API atbildēs.
"""
from __future__ import annotations

import base64
import concurrent.futures as cf
import copy
import hashlib
import logging
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

import cv2
import numpy as np

from .pushhub import PUSH, ClockMapper

log = logging.getLogger("radar.sources")

TYPES = ("file", "rtsp", "http", "hls", "mjpeg", "http_snapshot", "usb", "screen", "window", "phone",
         "nest", "go2rtc", "onvif")
VIDEO_EXT = {".mp4", ".mkv", ".avi", ".mov", ".ts", ".m4v", ".webm", ".mpg", ".mpeg", ".wmv", ".flv",
             ".h264", ".h265", ".hevc", ".mjpeg", ".mjpg", ".3gp", ".mts", ".m2ts"}
_SECRET_KEYS = {"password", "pass", "passwd", "pwd", "secret", "client_secret", "key", "token", "auth",
                "refresh_token", "access_token", "sig", "signature", "api_key", "apikey", "code", "user_pass"}
_URL_CRED = re.compile(r"(?i)\b([a-z][a-z0-9+.\-]*://)([^/@\s:?#]*):([^\s/?#]*)@")
_Q_SECRET = re.compile(r"(?i)([?&;](?:" + "|".join(sorted(_SECRET_KEYS)) + r")=)([^&\s#\"']+)")
_FF_LOCK = threading.Lock()
_CTX: dict = {}


def configure(data_dir: str | Path | None = None, cfg: dict | None = None):
    """Izsauc Manager startējot (datu direktorija Nest/go2rtc failiem)."""
    if data_dir:
        _CTX["data_dir"] = str(data_dir)
    if cfg is not None:
        _CTX["cfg"] = cfg


def _data_dir() -> str:
    if "data_dir" not in _CTX:
        from . import config as C
        sysc = C.load_system()
        _CTX.setdefault("cfg", sysc)
        _CTX["data_dir"] = str(C.data_dir(sysc))
    return _CTX["data_dir"]


def _tls_verify(url: str, spec: dict) -> bool:
    """HTTPS sertifikātu pārbauda vienmēr, izņemot privātā tīkla kameras (tām gandrīz vienmēr ir
    pašparakstīts sertifikāts) vai ja spec.insecure_tls=true ir norādīts apzināti."""
    import ipaddress
    if spec.get("insecure_tls") is True:
        return False
    if spec.get("insecure_tls") is False:
        return True
    host = urlsplit(url).hostname or ""
    try:
        a = ipaddress.ip_address(host)
        return not (a.is_private or a.is_loopback or a.is_link_local)
    except ValueError:
        return not (host == "localhost" or host.endswith((".local", ".lan", ".home.arpa")))


# ============================================================================ maskēšana
def mask_text(s) -> str:
    """Maskē paroles URL (user:***@) un slepenus vaicājuma parametrus (?auth=***)."""
    s = str(s if s is not None else "")
    s = _URL_CRED.sub(lambda m: f"{m.group(1)}{m.group(2)}:***@" if m.group(3) else m.group(0), s)
    return _Q_SECRET.sub(lambda m: m.group(1) + "***", s)


def mask_url(url: str) -> str:
    return mask_text(url)


def mask_spec(spec):
    """Kopija bez noslēpumiem (droši rādīt API atbildēs un žurnālos)."""
    if isinstance(spec, dict):
        out = {}
        for k, v in spec.items():
            if k.lower() in _SECRET_KEYS or k.lower().endswith(("_secret", "_token", "password")):
                out[k] = "***" if v else v
            else:
                out[k] = mask_spec(v)
        return out
    if isinstance(spec, list):
        return [mask_spec(x) for x in spec]
    if isinstance(spec, str):
        return mask_text(spec)
    return spec


def _endpoint(d: dict) -> tuple:
    """Galapunkts, kuram piesaistīti saglabātie noslēpumi: URL (bez paroles), resursdators, ports."""
    return tuple(mask_text(d.get(k) or "") if k == "url" else str(d.get(k) if d.get(k) is not None else "")
                 for k in ("url", "host", "port"))


def restore_secrets(new, old, _same: bool = True):
    """Atjauno maskētās vērtības ("***", "rtsp://u:***@h/…") no iepriekšējās konfigurācijas.

    Pārlūks saņem tikai maskētu avotu (mask_spec); saglabājot nemainītu lauku, tas atsūta masku
    atpakaļ. Vērtība tiek atjaunota tikai tad, ja vecās vērtības maska sakrīt ar atsūtīto, un
    atsevišķi lauki ("password": "***") – tikai nemainītam galapunktam (url/host/port): mainot
    kameras adresi, parole jāievada no jauna, tā netiek nodota citam resursdatoram."""
    if isinstance(new, dict) and isinstance(old, dict):
        same = _same and _endpoint(new) == _endpoint(old)
        out = {}
        for k, v in new.items():
            o = old.get(k)
            if same and v == "***" and o is not None and mask_spec({k: o}).get(k) == "***":
                out[k] = o
            elif isinstance(v, str) and "***" in v and isinstance(o, str) and mask_text(o) == v:
                out[k] = o
            else:
                out[k] = restore_secrets(v, o, same)
        return out
    if isinstance(new, str) and "***" in new and isinstance(old, str) and mask_text(old) == new:
        return old
    return new


def inject_credentials(url: str, username: str | None, password: str | None) -> str:
    """Ievieto lietotāju/paroli URL (URL-kodēti), ja URL tos vēl nesatur."""
    if not username:
        return url
    u = urlsplit(url)
    if "@" in u.netloc:
        return url
    auth = quote(username, safe="") + (":" + quote(password or "", safe="") if password is not None else "")
    return urlunsplit(u._replace(netloc=f"{auth}@{u.netloc}"))


# ============================================================================ spec
def parse_spec(spec) -> dict:
    """Normalizē avota aprakstu par vārdnīcu ar 'type'. Izmet ValueError, ja nederīgs."""
    if spec is None or spec == "":
        raise ValueError("Avots nav norādīts")
    if isinstance(spec, bool):
        raise ValueError("Nederīgs avots")
    if isinstance(spec, int):
        return {"type": "usb", "index": int(spec)}
    if isinstance(spec, dict):
        d = dict(spec)
        t = str(d.get("type") or "").lower()
        if not t:
            if d.get("url"):
                d2 = parse_spec(str(d["url"]))
                d2.update({k: v for k, v in d.items() if k != "url"})
                d2["url"] = d2.get("url", d["url"])
                return d2
            raise ValueError("Avotam trūkst 'type'")
        if t not in TYPES:
            raise ValueError(f"Nezināms avota tips: {t}")
        d["type"] = t
        if t in ("rtsp", "http", "hls", "mjpeg", "http_snapshot") and not d.get("url"):
            raise ValueError("Avotam trūkst 'url'")
        if t == "file" and not d.get("path"):
            raise ValueError("Avotam trūkst 'path'")
        return d
    s = str(spec).strip()
    low = s.lower()
    if s.isdigit():
        return {"type": "usb", "index": int(s)}
    if low.startswith(("rtsp://", "rtsps://")):
        return {"type": "rtsp", "url": s}
    if low.startswith(("rtmp://", "rtmps://", "srt://", "udp://", "tcp://")):
        return {"type": "http", "url": s}
    if low.startswith(("http://", "https://")):
        path = urlsplit(s).path.lower()
        if path.endswith(".m3u8"):
            return {"type": "hls", "url": s}
        if re.search(r"mjpe?g|video\.cgi|faststream|/video$|action=stream|nphmotionjpeg", low):
            return {"type": "mjpeg", "url": s}
        if re.search(r"\.(jpe?g|png)$|snapshot|snap\.|/image|onvif-http/snapshot|getimage", low):
            return {"type": "http_snapshot", "url": s}
        return {"type": "http", "url": s}
    for pfx, t, key in (("usb:", "usb", "name"), ("window:", "window", "title"), ("phone:", "phone", "channel"),
                        ("go2rtc:", "go2rtc", "stream"), ("nest:", "nest", "device")):
        if low.startswith(pfx):
            v = s[len(pfx):].strip()
            if t == "usb" and v.isdigit():
                return {"type": "usb", "index": int(v)}
            return {"type": t, key: v}
    if low == "screen" or low.startswith("screen:"):
        v = s[7:].strip()
        return {"type": "screen", "monitor": int(v) if v.isdigit() else 1}
    if low.startswith("file://"):
        s = s[7:]
    return {"type": "file", "path": s}


def describe_spec(spec) -> str:
    """Īss cilvēkam saprotams apraksts (bez noslēpumiem)."""
    try:
        d = parse_spec(spec)
    except ValueError as e:
        return str(e)
    t = d["type"]
    if t == "file":
        return f"Fails: {Path(d['path']).name}"
    if t == "usb":
        return f"USB: {d.get('name') or '#' + str(d.get('index', 0))}"
    if t in ("rtsp", "http", "hls", "mjpeg", "http_snapshot"):
        u = urlsplit(d["url"])
        return f"{t.upper()}: {u.hostname or ''}{':' + str(u.port) if u.port else ''}{u.path[:40]}"
    if t == "onvif":
        return f"ONVIF: {d.get('host')}:{d.get('port', 80)} ({d.get('profile', '')})"
    if t == "screen":
        return f"Ekrāns {d.get('monitor', 1)}"
    if t == "window":
        return f"Logs: {d.get('title', '')}"
    if t == "phone":
        return "Telefona kamera"
    if t == "nest":
        return f"Google Nest: {d.get('name') or str(d.get('device', '')).split('/')[-1][:10]}"
    if t == "go2rtc":
        return f"go2rtc: {d.get('stream')}"
    return t


# ============================================================================ bāzes klases
class _CapShim:
    """Saderība ar veco kodu: source.cap.isOpened()."""

    def __init__(self, src):
        self._src = src

    def isOpened(self):
        return bool(self._src.opened)


class VideoSource:
    kind = "base"
    is_live = True
    timing = "arrival"         # media | pts | capture | sender_clock | display | arrival
    speed_grade = True         # vai laika zīmes der sodu ātruma mērījumiem

    def __init__(self, spec: dict):
        self.spec = spec
        self.fps = 25.0
        self.opened = False
        self.last_error = ""
        self.reconnects = 0
        self.__dict__.setdefault("backend", "")
        self.size = (0, 0)
        self.frames = 0
        self.latency_ms: float | None = None
        self.timing_settled = True  # False: laika piesaiste vēl iesildās (kadri netiek nodoti mērījumiem)
        # settle=False (tikai probe/priekšskatījumam): nodot arī iesildīšanās kadrus
        self.settle = bool(spec.get("settle", True)) if isinstance(spec, dict) else True
        self.cap = _CapShim(self)
        self._closed = False

    def read(self):  # -> (np.ndarray | None, float | None)
        raise NotImplementedError

    def close(self):
        self._closed = True

    def describe(self) -> dict:
        return {"type": self.kind, "label": describe_spec(self.spec), "resolution": list(self.size),
                "fps": round(float(self.fps), 2), "backend": self.backend, "latency_ms": self.latency_ms,
                "last_error": mask_text(self.last_error), "reconnects": self.reconnects, "opened": bool(self.opened),
                "is_live": self.is_live, "timing": self.timing, "speed_grade": self.speed_grade,
                "timing_settled": self.timing_settled, "frames": self.frames}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


class ThreadedSource(VideoSource):
    """Fona pavediens: savienojums → kadri → atkārtota pieslēgšanās ar eksponenciālu aizturi.
    Patērētājs vienmēr saņem jaunāko kadru; vecāki kadri tiek izmesti (bez rindas uzkrāšanās)."""
    read_timeout = 1.0
    decode_on_demand = True     # retrieve() tikai pieprasītajiem kadriem (ietaupa CPU 4K straumēm)

    def __init__(self, spec: dict):
        super().__init__(spec)
        self._cond = threading.Condition()
        self._item = None
        self._seq = 0
        self._got = 0
        self._last_t = None
        self._want = threading.Event()
        self._want.set()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name=f"src-{self.kind}", daemon=True)
        self._thread.start()

    # --- apakšklasēm
    def _connect(self):
        raise NotImplementedError

    def _grab(self):
        """(kadrs, t) | (None, None) = jauna kadra nav | None = savienojums zudis."""
        raise NotImplementedError

    def _disconnect(self):
        pass

    # ---
    def _loop(self):
        backoff = 0.5
        while not self._stop.is_set():
            t_conn = time.monotonic()
            try:
                self._connect()
                self.opened = True
                self.last_error = ""
            except Exception as e:
                self.opened = False
                self.last_error = mask_text(str(e) or type(e).__name__)
                log.info("[%s] %s – nākamais mēģinājums pēc %.1f s", self.kind, self.last_error, backoff)
                self._safe_disconnect()
                if self._stop.wait(backoff):
                    break
                backoff = min(backoff * 2, 30.0)
                self.reconnects += 1
                continue
            while not self._stop.is_set():
                try:
                    r = self._grab()
                except Exception as e:
                    self.last_error = mask_text(str(e) or type(e).__name__)
                    r = None
                if r is None:
                    break
                fr, t = r
                if fr is not None:
                    self._publish(fr, t)
            self.opened = False
            self._safe_disconnect()
            if self._stop.is_set():
                break
            if time.monotonic() - t_conn > 10:
                backoff = 0.5
            self.last_error = self.last_error or "Savienojums pārtrūka"
            log.info("[%s] savienojums pārtrūka (%s); atkārtoti pēc %.1f s", self.kind, self.last_error, backoff)
            if self._stop.wait(backoff):
                break
            backoff = min(backoff * 2, 30.0)
            self.reconnects += 1
        self._safe_disconnect()

    def _safe_disconnect(self):
        try:
            self._disconnect()
        except Exception:
            pass

    def _publish(self, fr: np.ndarray, t: float):
        with self._cond:
            if self._last_t is not None and t <= self._last_t:
                t = self._last_t + 1e-6
            self._last_t = t
            self._item = (fr, t)
            self._seq += 1
            self.frames += 1
            self.size = (int(fr.shape[1]), int(fr.shape[0]))
            self._want.clear()
            self._cond.notify_all()

    def read(self):
        self._want.set()
        end = time.monotonic() + self.read_timeout
        with self._cond:
            while self._seq == self._got:
                rem = end - time.monotonic()
                if rem <= 0 or self._closed:
                    return None, None
                self._cond.wait(rem)
            self._got = self._seq
            fr, t = self._item
        self.latency_ms = round((time.monotonic() - t) * 1000, 1)
        return fr, t

    def close(self):
        super().close()
        self._stop.set()
        with self._cond:
            self._cond.notify_all()
        self._thread.join(timeout=0.5)


# ============================================================================ fails
class FileSource(VideoSource):
    """Video fails. Loģika identiska vecajam camera.Source (ātruma testi no tās atkarīgi)."""
    kind = "file"
    is_live = False
    timing = "media"

    def __init__(self, spec: dict, loop: bool = True, realtime: bool = True):
        super().__init__(spec)
        self.src = spec["path"]
        self.loop = bool(spec.get("loop", loop))
        self.realtime = bool(spec.get("realtime", realtime))
        self.offset = 0.0
        self.last_media_t = 0.0
        self.backend = "FFMPEG"
        self.open()

    def open(self):
        p = str(self.src)
        if "%" not in p and "://" not in p and not os.path.exists(p):
            # Neesošs fails: neļaujam OpenCV izmēģināt visas aizmugursistēmas (MSMF pavedienā neesošam
            # failam var avarēt viss process – novērots pilnajā testu komplektā). Neatvērts objekts.
            self.cap = cv2.VideoCapture()
        else:
            with _FF_LOCK:   # lai cits pavediens neiestata FFMPEG opcijas atvēršanas brīdī
                self.cap = cv2.VideoCapture(self.src)
        if self.cap.isOpened():
            f = self.cap.get(cv2.CAP_PROP_FPS)
            self.fps = f if f and 1 < f < 240 else 25.0
            self.size = (int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))
            try:
                self.backend = self.cap.getBackendName()
            except Exception:
                pass
        else:
            self.last_error = f"Nevar atvērt failu: {Path(str(self.src)).name}"
        self.opened = self.cap.isOpened()
        self.t0_wall = time.monotonic()

    def read(self):
        if self.realtime and self.last_media_t:
            behind = time.monotonic() - (self.t0_wall + self.last_media_t)
            skip = min(int(behind * self.fps) - 1, int(self.fps))
            for _ in range(max(skip, 0)):
                if not self.cap.grab():
                    break
        ok, fr = self.cap.read()
        if not ok:
            if not self.loop:
                return None, None
            self.offset = self.last_media_t + 1.0 / self.fps
            self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, fr = self.cap.read()
            if not ok:
                return None, None
            self.t0_wall = time.monotonic() - self.offset
        t = self.cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0 + self.offset
        if t <= self.last_media_t:
            t = self.last_media_t + 1.0 / self.fps
        self.last_media_t = t
        if self.realtime:
            lag = (self.t0_wall + t) - time.monotonic()
            if lag > 0:
                time.sleep(min(lag, 0.5))
        self.frames += 1
        return fr, t

    def close(self):
        super().close()
        try:
            self.cap.release()
        except Exception:
            pass


# ============================================================================ FFmpeg straumes
def _ff_options(spec: dict, url: str) -> str:
    o = {"fflags": "nobuffer", "flags": "low_delay", "max_delay": "500000"}
    if url.lower().startswith(("rtsp://", "rtsps://")):
        o["rtsp_transport"] = str(spec.get("transport") or "tcp").lower()
        if o["rtsp_transport"] not in ("tcp", "udp", "udp_multicast", "http", "https"):
            o["rtsp_transport"] = "tcp"
        o["timeout"] = "10000000"          # µs (soketa noildze)
        o["reorder_queue_size"] = "0"
    elif url.lower().startswith(("http://", "https://")):
        o["timeout"] = "10000000"
        o["reconnect"] = "1"
        if spec.get("type") == "hls":
            o.pop("fflags", None)
    return "|".join(f"{k};{v}" for k, v in o.items())


def _open_ffmpeg(url: str, options: str, open_ms: int, read_ms: int):
    """cv2.VideoCapture ar avotam specifiskām FFMPEG opcijām. OpenCV tās nolasa no vides mainīgā
    atvēršanas sākumā (pirms tīkla darbībām), tāpēc mainīgais tiek turēts tikai īsu brīdi."""
    res: dict = {}
    started = threading.Event()

    def worker():
        started.set()
        try:
            res["cap"] = cv2.VideoCapture(url, cv2.CAP_FFMPEG, [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, open_ms,
                                                                 cv2.CAP_PROP_READ_TIMEOUT_MSEC, read_ms])
        except Exception as e:
            res["err"] = e

    with _FF_LOCK:
        old = os.environ.get("OPENCV_FFMPEG_CAPTURE_OPTIONS")
        os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = options
        th = threading.Thread(target=worker, daemon=True)
        th.start()
        started.wait(1.0)
        th.join(0.25)
        if old is None:
            os.environ.pop("OPENCV_FFMPEG_CAPTURE_OPTIONS", None)
        else:
            os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = old
    th.join(open_ms / 1000.0 + 5.0)
    if th.is_alive():
        raise TimeoutError("Straumes atvēršana pārsniedza laika limitu")
    if "err" in res:
        raise res["err"]
    return res["cap"]


class FfmpegSource(ThreadedSource):
    """RTSP / HTTP / HLS / RTMP caur FFMPEG; vienmēr jaunākais kadrs; PTS → monotoniskais laiks."""
    timing = "pts"

    def __init__(self, spec: dict, url_provider=None, kind: str | None = None):
        self.kind = kind or spec.get("type", "rtsp")
        self._url_provider = url_provider or (lambda: inject_credentials(spec["url"], spec.get("username"),
                                                                         spec.get("password")))
        self._mapper = ClockMapper(warmup_s=float(spec.get("warmup_s", 2.0)))
        self._pts_bad = 0
        self._arrival_mode = False
        self._last_pts = None
        self.url_masked = ""
        self.backend = "FFMPEG"
        self.capture = None
        super().__init__(spec)

    def _connect(self):
        url = self._url_provider()
        self.url_masked = mask_url(url)
        cap = _open_ffmpeg(url, _ff_options(self.spec, url), int(self.spec.get("open_timeout_ms", 10000)),
                           int(self.spec.get("read_timeout_ms", 10000)))
        if not cap.isOpened():
            cap.release()
            raise RuntimeError(f"Nevar atvērt straumi {self.url_masked}")
        f = cap.get(cv2.CAP_PROP_FPS)
        self.fps = f if f and 1 < f < 240 else 25.0
        self.capture = cap
        self._mapper.reset()
        self._pts_bad, self._last_pts, self._arrival_mode = 0, None, False
        self.timing, self.speed_grade, self.timing_settled = "pts", type(self).speed_grade, False

    def _stamp(self, pts_ms: float, arrival: float) -> tuple[float, bool]:
        """(laiks, derīgs_mērījumiem). PTS → monotoniskais laiks; iesildīšanās laikā (pirmās ~2 s pēc
        savienojuma vai PTS pārtraukuma) laiks nav derīgs: savienojuma sākumā FFmpeg atdod buferētus
        kadrus vienā paketē, un nobīdes novērtējums vēl lec."""
        if self._arrival_mode:
            return arrival, True
        last = self._last_pts
        if pts_ms is None or pts_ms != pts_ms or pts_ms < 0 or (last is not None and pts_ms == last):
            self._pts_bad += 1            # nav PTS vai dublikāts (tas pats PTS)
            if self._pts_bad >= 30:       # straumei nav lietojamu PTS – saņemšanas laiks (tikai pārraudzībai)
                self._arrival_mode = True
                self.timing = "arrival"
                self.speed_grade = False  # bez PTS laika zīmes neder sodu ātruma mērījumiem
                return arrival, True
            return arrival, False
        if last is not None and not (0 < pts_ms - last < 10000):
            self._mapper.reset()          # PTS pārtraukums (kamera pārstartējās u.tml.)
        self._last_pts = pts_ms
        self._pts_bad = 0
        t = self._mapper.map(pts_ms / 1000.0, arrival)
        return t, self._mapper.settled

    def _grab(self):
        cap = self.capture
        if not cap.grab():
            self.last_error = "Kadrs netika saņemts (straume apstājās)"
            return None
        arrival = time.monotonic()
        t, ok = self._stamp(cap.get(cv2.CAP_PROP_POS_MSEC), arrival)
        self.timing_settled = ok
        if not ok and self.settle:
            return None, None             # iesildīšanās kadrs – netiek nodots mērījumiem
        if self.decode_on_demand and not self._want.is_set():
            return None, None
        ok, fr = cap.retrieve()
        if not ok or fr is None:
            return None, None
        return fr, t

    def _disconnect(self):
        cap, self.capture = self.capture, None
        if cap is not None:
            cap.release()

    def describe(self) -> dict:
        d = super().describe()
        d["url"] = self.url_masked
        d["jitter_ms"] = None
        if self._mapper.offset is not None:
            d["clock_drift_ppm"] = self._mapper.drift_ppm()
        return d


# ============================================================================ HTTP: MJPEG un momentuzņēmumi
def _httpx_auth(spec: dict):
    import httpx
    u, p = spec.get("username"), spec.get("password")
    if not u:
        return None
    return httpx.DigestAuth(u, p or "") if str(spec.get("auth", "basic")).lower() == "digest" else httpx.BasicAuth(u, p or "")


def _auto_auth(client, url: str, spec: dict):
    """auth: auto → ja serveris prasa Digest, izmanto Digest, citādi Basic."""
    import httpx
    if not spec.get("username") or str(spec.get("auth", "auto")).lower() != "auto":
        return _httpx_auth(spec)
    try:
        r = client.head(url, timeout=5)
        if r.status_code == 401 and "digest" in r.headers.get("www-authenticate", "").lower():
            return httpx.DigestAuth(spec["username"], spec.get("password") or "")
    except Exception:
        pass
    return httpx.BasicAuth(spec["username"], spec.get("password") or "")


class MjpegSource(ThreadedSource):
    """multipart/x-mixed-replace MJPEG (IP kameras, Android "IP Webcam", ESP32-CAM)."""
    kind = "mjpeg"
    timing = "arrival"
    speed_grade = False

    def __init__(self, spec: dict):
        self.backend = "httpx-mjpeg"
        self._client = None
        self._resp = None
        self._it = None
        self._buf = b""
        self._t_last = None
        super().__init__(spec)
        self.backend = "httpx-mjpeg"

    def _connect(self):
        import httpx
        url = self.spec["url"]
        self._client = httpx.Client(timeout=httpx.Timeout(10.0, read=10.0), follow_redirects=False,
                                    verify=_tls_verify(url, self.spec))
        auth = _auto_auth(self._client, url, self.spec)
        req = self._client.build_request("GET", url)
        self._resp = self._client.send(req, auth=auth, stream=True)
        if self._resp.status_code != 200:
            raise RuntimeError(f"HTTP {self._resp.status_code} no {mask_url(url)}")
        ct = self._resp.headers.get("content-type", "").lower()
        if "multipart" not in ct and "jpeg" not in ct:
            raise RuntimeError(f"Nav MJPEG straume (Content-Type: {ct[:60]})")
        self._it = self._resp.iter_bytes()     # bez chunk_size: dati tiek atdoti, tiklīdz pienāk
        self._buf = b""

    def _grab(self):
        while True:
            a = self._buf.find(b"\xff\xd8")
            if a >= 0:
                b = self._buf.find(b"\xff\xd9", a + 2)
                if b >= 0:
                    jpg, self._buf = self._buf[a:b + 2], self._buf[b + 2:]
                    t = time.monotonic()
                    if self._t_last:
                        dt = t - self._t_last
                        if 0 < dt < 2:
                            self.fps = 0.9 * self.fps + 0.1 / dt if self.frames > 3 else 1 / dt
                    self._t_last = t
                    if self.decode_on_demand and not self._want.is_set():
                        return None, None
                    fr = cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR)
                    return (fr, t) if fr is not None else (None, None)
                if len(self._buf) > 16 << 20:
                    raise RuntimeError("MJPEG kadrs pārāk liels")
            elif len(self._buf) > 1 << 20:
                self._buf = self._buf[-2:]
            try:
                chunk = next(self._it)
            except StopIteration:
                return None
            self._buf += chunk

    def _disconnect(self):
        for o in (self._resp, self._client):
            try:
                o and o.close()
            except Exception:
                pass
        self._resp = self._client = None


class HttpSnapshotSource(ThreadedSource):
    """JPEG momentuzņēmuma URL aptauja ar N kadriem/s (Basic/Digest)."""
    kind = "http_snapshot"
    timing = "arrival"
    speed_grade = False

    def __init__(self, spec: dict):
        self._client = None
        self._auth = None
        self._last_hash = None
        self._next = 0.0
        super().__init__(spec)
        self.backend = "httpx"
        self.fps = float(spec.get("fps", 2.0))

    def _connect(self):
        import httpx
        self._client = httpx.Client(timeout=10.0, follow_redirects=False,
                                    verify=_tls_verify(self.spec["url"], self.spec))
        self._auth = _auto_auth(self._client, self.spec["url"], self.spec)
        self._next = 0.0

    def _grab(self):
        fps = max(0.1, min(float(self.spec.get("fps", 2.0)), 15.0))
        w = self._next - time.monotonic()
        if w > 0 and self._stop.wait(w):
            return None
        self._next = max(self._next, time.monotonic() - 1.0) + 1.0 / fps
        t0 = time.monotonic()
        r = self._client.get(self.spec["url"], auth=self._auth)
        t1 = time.monotonic()
        if r.status_code != 200:
            raise RuntimeError(f"HTTP {r.status_code}")
        h = hashlib.blake2b(r.content, digest_size=16).digest()
        if h == self._last_hash:
            return None, None          # kamera vēl nav atjaunojusi attēlu
        self._last_hash = h
        fr = cv2.imdecode(np.frombuffer(r.content, np.uint8), cv2.IMREAD_COLOR)
        if fr is None:
            raise RuntimeError("Atbilde nav attēls")
        self.latency_ms = round((t1 - t0) * 1000, 1)
        return fr, (t0 + t1) / 2

    def _disconnect(self):
        if self._client is not None:
            self._client.close()
            self._client = None


# ============================================================================ USB
_COM_POOL: cf.ThreadPoolExecutor | None = None


def _com_init():
    try:
        import comtypes
        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
    except Exception:
        try:
            ctypes = __import__("ctypes")
            ctypes.windll.ole32.CoInitializeEx(None, 0)
        except Exception:
            pass


def _dshow_names() -> list[str] | None:
    try:
        from pygrabber.dshow_graph import FilterGraph
    except Exception:
        return None
    return list(FilterGraph().get_input_devices())


def _pnp_names() -> list[str]:
    cmd = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-PnpDevice -Class Camera,Image -PresentOnly "
           "-ErrorAction SilentlyContinue | Where-Object Status -eq 'OK' | Select-Object -ExpandProperty FriendlyName")
    r = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, timeout=10,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return [x.strip() for x in r.stdout.decode("utf-8", "replace").splitlines() if x.strip()]


def list_usb_cameras() -> list[dict]:
    """[{index, name, backend}] – DirectShow nosaukumi indeksu secībā (pygrabber), rezerves variants
    PowerShell Get-PnpDevice (secība var nesakrist ar indeksiem)."""
    global _COM_POOL
    if sys.platform != "win32":
        out = []
        for i in range(6):
            if os.path.exists(f"/dev/video{i}"):
                out.append({"index": i, "name": f"/dev/video{i}", "backend": "v4l2"})
        return out
    if _COM_POOL is None:
        _COM_POOL = cf.ThreadPoolExecutor(1, thread_name_prefix="com", initializer=_com_init)
    try:
        names = _COM_POOL.submit(_dshow_names).result(timeout=15)
    except Exception as e:
        log.debug("DirectShow uzskaitījums: %s", e)
        names = None
    if names is not None:
        return [{"index": i, "name": n, "backend": "dshow"} for i, n in enumerate(names)]
    try:
        return [{"index": i, "name": n, "backend": "pnp"} for i, n in enumerate(_pnp_names())]
    except Exception:
        return []


def resolve_usb(spec: dict) -> int:
    name = (spec.get("name") or "").strip()
    if name:
        cams = list_usb_cameras()
        for c in cams:
            if c["name"] == name:
                return c["index"]
        for c in cams:
            if name.casefold() in c["name"].casefold():
                return c["index"]
        raise RuntimeError(f"USB kamera '{name}' nav pievienota")
    return int(spec.get("index", 0))


class UsbSource(ThreadedSource):
    kind = "usb"
    timing = "capture"

    def __init__(self, spec: dict):
        self.capture = None
        super().__init__(spec)

    def _connect(self):
        idx = resolve_usb(self.spec)
        want = str(self.spec.get("backend", "auto")).lower()
        order = {"dshow": [cv2.CAP_DSHOW], "msmf": [cv2.CAP_MSMF], "v4l2": [cv2.CAP_V4L2]}.get(want) or \
            ([cv2.CAP_DSHOW, cv2.CAP_MSMF] if sys.platform == "win32" else [cv2.CAP_ANY])
        err = "nav atvērts"
        for api in order:
            cap = cv2.VideoCapture(idx, api)
            if not cap.isOpened():
                cap.release()
                continue
            fcc = self.spec.get("fourcc", "MJPG")
            if fcc:
                cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*str(fcc)[:4].ljust(4)))
            if self.spec.get("width"):
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, int(self.spec["width"]))
            if self.spec.get("height"):
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, int(self.spec["height"]))
            if self.spec.get("fps"):
                cap.set(cv2.CAP_PROP_FPS, float(self.spec["fps"]))
            ok, fr = cap.read()
            if ok and fr is not None:
                f = cap.get(cv2.CAP_PROP_FPS)
                self.fps = f if f and 1 < f < 240 else float(self.spec.get("fps") or 30)
                self.capture = cap
                self.backend = cap.getBackendName()
                self.size = (fr.shape[1], fr.shape[0])
                return
            err = "kamera neatgriež kadrus (aizņemta citā programmā?)"
            cap.release()
        raise RuntimeError(f"USB kamera #{idx}: {err}")

    def _grab(self):
        cap = self.capture
        if not cap.grab():
            self.last_error = "USB kamera atvienota"
            return None
        t = time.monotonic()
        if self.decode_on_demand and not self._want.is_set():
            return None, None
        ok, fr = cap.retrieve()
        return (fr, t) if ok and fr is not None else (None, None)

    def _disconnect(self):
        cap, self.capture = self.capture, None
        if cap is not None:
            cap.release()


# ============================================================================ ekrāns un logs
def shrink(img: np.ndarray, width: int) -> np.ndarray:
    """Samazina līdz `width` (priekšskatījumiem). cv2.resize ar rezerves variantu: ja OpenCV paralēlā
    izpilde nav pieejama (torch ielādēts pirms ultralytics → "Unknown C++ exception"), ņem katru k-to pikseli."""
    h, w = img.shape[:2]
    sc = min(1.0, width / float(w))
    if sc >= 1:
        return img
    try:
        return cv2.resize(img, (max(2, int(w * sc)), max(2, int(h * sc))), interpolation=cv2.INTER_AREA)
    except cv2.error:
        k = max(1, int(round(1 / sc)))
        return np.ascontiguousarray(img[::k, ::k])


def _crop(fr: np.ndarray, crop) -> np.ndarray:
    """crop: [x, y, w, h] daļās (0..1) vai pikseļos (ja kāda vērtība > 1)."""
    if not crop:
        return fr
    H, W = fr.shape[:2]
    x, y, w, h = [float(v) for v in crop]
    if max(x, y, w, h) <= 1.0:
        x, y, w, h = x * W, y * H, w * W, h * H
    x1, y1 = int(max(0, min(W - 2, x))), int(max(0, min(H - 2, y)))
    x2, y2 = int(max(x1 + 2, min(W, x + w))), int(max(y1 + 2, min(H, y + h)))
    return np.ascontiguousarray(fr[y1:y2, x1:x2])


class _PacedCapture(ThreadedSource):
    """Kopīgs ekrānam/logam: fiksēts kadru ātrums, dublikātu izmešana (pārlūks vēl nav pārzīmējis –
    dublikāts ar jaunu laiku sabojātu ātruma aprēķinu), sirdspuksts ik 0,5 s nekustīgai ainai."""
    timing = "display"
    speed_grade = False
    decode_on_demand = False

    def __init__(self, spec: dict):
        self._next = 0.0
        self._prev = None
        self._prev_pub = 0.0
        self.duplicates = 0
        super().__init__(spec)
        self.fps = float(spec.get("fps", 10))

    def _pace(self) -> bool:
        fps = max(0.5, min(float(self.spec.get("fps", 10)), 30.0))
        w = self._next - time.monotonic()
        if w > 0 and self._stop.wait(w):
            return False
        self._next = max(self._next, time.monotonic() - 0.5) + 1.0 / fps
        return True

    def _dedupe(self, fr: np.ndarray, t: float):
        if self._prev is not None and self._prev.shape == fr.shape and np.array_equal(self._prev, fr) \
                and t - self._prev_pub < 0.5:
            self.duplicates += 1
            return None, None
        self._prev, self._prev_pub = fr, t
        return fr, t

    def describe(self) -> dict:
        d = super().describe()
        d["duplicates"] = self.duplicates
        return d


class ScreenSource(_PacedCapture):
    kind = "screen"

    def __init__(self, spec: dict):
        self._mss = None
        self._mon = None
        super().__init__(spec)

    def _connect(self):
        from . import wincap
        wincap.ensure_dpi_aware()
        mons = wincap.list_monitors()
        idx = int(self.spec.get("monitor", 1))
        if idx == 0:
            xs = [m["x"] for m in mons] + [m["x"] + m["w"] for m in mons]
            ys = [m["y"] for m in mons] + [m["y"] + m["h"] for m in mons]
            mon = {"x": min(xs), "y": min(ys), "w": max(xs) - min(xs), "h": max(ys) - min(ys)}
        else:
            mon = next((m for m in mons if m["index"] == idx), None)
            if mon is None:
                raise RuntimeError(f"Monitors {idx} nav atrasts")
        reg = self.spec.get("region")
        if reg:
            x, y, w, h = [int(v) for v in reg]
            mon = {"x": mon["x"] + x, "y": mon["y"] + y, "w": w, "h": h}
        self._mon = mon
        self._mss = None
        self.backend = "gdi"
        if sys.platform != "win32":
            # Windows: tikai GDI BitBlt. mss 10.x, lietots ne-galvenajā pavedienā, pēc pavediena
            # beigām izraisa piekļuves pārkāpumu (visa procesa avārija) – reproducēts testos.
            try:
                import mss
                self._mss = (getattr(mss, "MSS", None) or mss.mss)()
                self.backend = "mss"
            except Exception:
                self._mss = None

    def _grab(self):
        if not self._pace():
            return None
        m = self._mon
        t0 = time.monotonic()
        if self._mss is not None:
            shot = self._mss.grab({"left": m["x"], "top": m["y"], "width": m["w"], "height": m["h"]})
            fr = np.ascontiguousarray(np.asarray(shot)[:, :, :3])
        else:
            from . import wincap
            fr = wincap.capture_screen_gdi(m["x"], m["y"], m["w"], m["h"])
        t = (t0 + time.monotonic()) / 2
        return self._dedupe(_crop(fr, self.spec.get("crop")), t)

    def _disconnect(self):
        if self._mss is not None:
            try:
                self._mss.close()
            except Exception:
                pass
            self._mss = None


class WindowSource(_PacedCapture):
    """Logs pēc virsraksta fragmenta (piem. "Nest" pārlūkā) – uztver arī aizsegtu logu."""
    kind = "window"

    def __init__(self, spec: dict):
        self._hwnd = None
        super().__init__(spec)
        self.backend = "PrintWindow"

    def _connect(self):
        from . import wincap
        hwnd = self.spec.get("hwnd")
        if hwnd and wincap.window_alive(int(hwnd)) and not self.spec.get("title"):
            self._hwnd = int(hwnd)
            return
        hwnd = wincap.find_window(self.spec.get("title", ""), self.spec.get("process"))
        if not hwnd:
            raise RuntimeError(f"Logs '{self.spec.get('title', '')}' nav atrasts (atveriet to)")
        self._hwnd = hwnd

    def _grab(self):
        from . import wincap
        if not self._pace():
            return None
        if not wincap.window_alive(self._hwnd):
            self.last_error = "Logs aizvērts"
            return None
        t0 = time.monotonic()
        try:
            fr = wincap.capture_window(self._hwnd, bool(self.spec.get("client_only", False)))
        except RuntimeError as e:
            self.last_error = str(e)
            self._stop.wait(1.0)
            return None, None
        self.last_error = ""
        t = (t0 + time.monotonic()) / 2
        return self._dedupe(_crop(fr, self.spec.get("crop")), t)


# ============================================================================ telefons (push)
PUSH_MAX_PIXELS = 4096 * 4096        # > 4K kadrs no telefona nav paredzēts


def _jpeg_size(b: bytes) -> tuple[int, int] | None:
    """(platums, augstums) no JPEG SOFn galvenes bez dekodēšanas; None – galvene nav atrasta."""
    i, n = 2, len(b)
    while i + 9 <= n:
        if b[i] != 0xFF:
            return None
        m = b[i + 1]
        if m == 0xFF:                                   # pildījuma baits
            i += 1
            continue
        if m == 0x01 or 0xD0 <= m <= 0xD8:              # marķieri bez garuma
            i += 2
            continue
        if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
            return int.from_bytes(b[i + 7:i + 9], "big"), int.from_bytes(b[i + 5:i + 7], "big")
        i += 2 + int.from_bytes(b[i + 2:i + 4], "big")
    return None


class PushSource(VideoSource):
    """Kadri no PushHub (WebSocket ingest). Laiks – telefona uzņemšanas laiks, piesaistīts."""
    kind = "phone"
    timing = "sender_clock"

    def __init__(self, spec: dict, cam_id: str | None = None):
        super().__init__(spec)
        self.channel_id = spec.get("channel") or cam_id
        if not self.channel_id:
            raise ValueError("Telefona avotam trūkst kanāla (kameras ID)")
        self.ch = PUSH.channel(self.channel_id)
        self._seq = 0
        self.backend = "websocket"

    @property
    def opened(self):
        return bool(self.ch.connected or (self.ch.last_arrival and time.monotonic() - self.ch.last_arrival < 5))

    @opened.setter
    def opened(self, v):
        pass

    def read(self):
        if self._closed:
            return None, None
        end = time.monotonic() + 1.0
        while True:
            r = self.ch.wait(self._seq, max(0.0, end - time.monotonic()))
            if r is None:
                self.last_error = "" if self.ch.connected else "Gaida telefona pieslēgšanos"
                return None, None
            jpg, t, self._seq, ok = r
            self.timing_settled = ok
            if ok or not self.settle:
                break
            self.last_error = ""          # pulksteņa piesaiste vēl iesildās (pirmās ~3 s) – kadrs izlaists
        # Mazs JPEG var deklarēt milzu izmēru (OpenCV rezervē atmiņu pirms dekodēšanas) – pārbaudām galveni
        wh = _jpeg_size(jpg)
        if not wh or wh[0] * wh[1] > PUSH_MAX_PIXELS:
            self.last_error = "Kadrs noraidīts: nederīga vai pārāk liela JPEG galvene"
            return None, None
        try:
            fr = cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR)
        except Exception:               # cv2.error (piem., atmiņa) – kadru izlaižam
            fr = None
        if fr is None:
            return None, None
        self.frames += 1
        self.size = (fr.shape[1], fr.shape[0])
        self.fps = self.ch.fps or self.fps
        self.latency_ms = round((time.monotonic() - t) * 1000, 1)
        return fr, t

    def describe(self) -> dict:
        d = super().describe()
        d["push"] = self.ch.stats()
        return d


# ============================================================================ Nest / go2rtc / ONVIF
_G2R_CMD = ("exec", "echo", "expr")


def check_go2rtc_src(src, required: bool = False) -> None:
    """go2rtc avots, kas nāk no AI RADAR (saskarne vai saglabāta kameras konfigurācija): bez komandu
    izpildes (exec/echo/expr), bez ffmpeg "#raw=" argumentiem un bez rindu pārnesumiem (YAML).
    Šādus avotus var ierakstīt tikai pašā go2rtc konfigurācijā ārpus AI RADAR. Kļūda → ValueError."""
    if src is None or src == "":
        if required:
            raise ValueError("Nederīgs go2rtc avots")
        return
    s = str(src)
    if len(s) > 2000 or any(c in s for c in "\r\n\x00"):
        raise ValueError("Nederīgs go2rtc avots")
    if s.split(":", 1)[0].strip().lower() in _G2R_CMD or "#raw=" in s.lower():
        raise ValueError("Šis go2rtc avota tips nav atļauts no saskarnes (komandu izpilde)")


def _go2rtc_url(name: str, src: str | None) -> str:
    from . import go2rtc
    g = go2rtc.manager(_data_dir(), (_CTX.get("cfg") or {}).get("go2rtc"))
    if src and g.streams().get(name) != src:
        g.add_stream(name, src)
    if not g.running() and not g.start():
        raise RuntimeError(g.last_error or "go2rtc nedarbojas")
    if name not in g.streams():
        raise RuntimeError(f"go2rtc straume '{name}' nav konfigurēta")
    return g.rtsp_url(name)


def _nest_provider(spec: dict):
    from . import nest
    cli = nest.client(_data_dir())
    state: dict = {}

    def provider():
        proto = str(spec.get("protocol", "auto")).lower()
        if proto == "auto":
            dev = cli.device(spec["device"])
            proto = "rtsp" if "RTSP" in dev["protocols"] else "webrtc"
        if proto == "rtsp":
            if "session" not in state:
                state["session"] = nest.NestRtspSession(cli, spec["device"])
            return state["session"].url()
        name = "nest_" + re.sub(r"[^A-Za-z0-9]", "", spec["device"].split("/")[-1])[-16:]
        return _go2rtc_url(name, cli.go2rtc_src(spec["device"]))

    def close():
        s = state.pop("session", None)
        if s:
            s.close()
    return provider, close


def _onvif_provider(spec: dict):
    from .onvif import OnvifClient

    def provider():
        try:
            c = OnvifClient(spec["host"], int(spec.get("port", 80)), spec.get("username", ""),
                            spec.get("password", ""), timeout=6)
            c.sync_time()
            c.capabilities()
            tok = spec.get("profile")
            if not tok:
                profs = c.profiles()
                if not profs:
                    raise RuntimeError("ONVIF: nav profilu")
                tok = profs[0]["token"]
            uri = c._fix_uri(c.stream_uri(tok))
            if uri:
                # Kameras (HTTP, bez TLS) atbildei neuzticamies: paroli pievienojam tikai RTSP adresei
                # uz konfigurēto hostu, nevis uz jebkuru atbildē norādīto serveri
                pu = urlsplit(uri)
                if pu.scheme.lower() not in ("rtsp", "rtsps") or \
                        (pu.hostname or "").lower() != str(spec["host"]).strip("[]").lower():
                    raise RuntimeError("ONVIF: straumes adrese norāda uz citu hostu/shēmu – noraidīta")
                spec["url"] = uri   # kešs atmiņā, ja ONVIF vēlāk neatbild
        except Exception as e:
            if not spec.get("url"):
                raise
            log.info("ONVIF %s: %s – izmanto saglabāto URI", spec.get("host"), mask_text(e))
        return inject_credentials(spec["url"], spec.get("username"), spec.get("password"))
    return provider


class _ClosingFfmpeg(FfmpegSource):
    def __init__(self, spec, provider, closer, kind):
        self._closer = closer
        super().__init__(spec, provider, kind)

    def close(self):
        super().close()
        try:
            self._closer()
        except Exception:
            pass


# ============================================================================ fabrika
def open_source(spec, loop: bool = True, realtime: bool = True, cam_id: str | None = None) -> VideoSource:
    """Atver avotu. Tiešraides avoti savienojas fonā (opened=False līdz pirmajam savienojumam,
    read() tikmēr atgriež (None, None)); faila avots atveras sinhroni kā iepriekš."""
    d = parse_spec(spec)
    t = d["type"]
    if t == "file":
        return FileSource(d, loop, realtime)
    if t in ("rtsp", "http", "hls"):
        return FfmpegSource(d, kind=t)
    if t == "mjpeg":
        return MjpegSource(d)
    if t == "http_snapshot":
        return HttpSnapshotSource(d)
    if t == "usb":
        return UsbSource(d)
    if t == "screen":
        return ScreenSource(d)
    if t == "window":
        return WindowSource(d)
    if t == "phone":
        return PushSource(d, cam_id)
    if t == "go2rtc":
        if not re.match(r"^[A-Za-z0-9_\-]{1,64}$", d.get("stream") or ""):
            raise ValueError("Nederīgs go2rtc straumes nosaukums")
        check_go2rtc_src(d.get("src"))      # arī PUT /api/cameras/{cid}/config ceļā (bez saskarnes validācijas)
        return FfmpegSource(d, lambda: _go2rtc_url(d["stream"], d.get("src")), kind="go2rtc")
    if t == "nest":
        prov, closer = _nest_provider(d)
        return _ClosingFfmpeg(d, prov, closer, "nest")
    if t == "onvif":
        return FfmpegSource(d, _onvif_provider(d), kind="onvif")
    raise ValueError(f"Nezināms avota tips: {t}")


def probe(spec, timeout_s: float = 8.0, measure_s: float = 1.0, cam_id: str | None = None,
          snapshot_width: int = 960) -> dict:
    """Ātrs avota tests vednim. Nekad nekarājas: viss notiek fona pavedienā ar cietu limitu."""
    timeout_s = max(1.0, min(float(timeout_s), 30.0))
    if isinstance(spec, (dict, str, int)):
        spec = parse_spec(spec)
        spec.setdefault("open_timeout_ms", int(timeout_s * 800))
        spec.setdefault("read_timeout_ms", int(timeout_s * 800))
        spec.setdefault("settle", False)
    res: dict = {"ok": False, "width": 0, "height": 0, "fps": None, "backend": "", "first_frame_ms": None,
                 "snapshot_jpeg_b64": None, "error": None, "timing": None, "speed_grade": None}
    done = threading.Event()
    holder: dict = {}

    def run():
        src = None
        t0 = time.monotonic()
        try:
            src = open_source(spec, loop=False, realtime=False, cam_id=cam_id)
            holder["src"] = src
            fr = None
            while fr is None and time.monotonic() - t0 < timeout_s and not done.is_set():
                fr, _ = src.read()
                if fr is None and not src.is_live:
                    break
            if fr is None:
                res["error"] = mask_text(src.last_error or ("Kadrs netika saņemts" if src.opened else
                                                            f"Savienojums netika izveidots {timeout_s:.0f} s laikā"))
                res["describe"] = src.describe()
                return
            res["first_frame_ms"] = round((time.monotonic() - t0) * 1000)
            ts = []
            t1 = time.monotonic()
            while src.is_live and time.monotonic() - t1 < measure_s and time.monotonic() - t0 < timeout_s:
                f2, t = src.read()
                if f2 is not None:
                    ts.append(t)
                    fr = f2
            if len(ts) >= 3:
                res["fps"] = round((len(ts) - 1) / max(ts[-1] - ts[0], 1e-3), 2)
            else:
                res["fps"] = round(float(src.fps), 2)
            h, w = fr.shape[:2]
            res.update(ok=True, width=int(w), height=int(h), backend=src.backend, timing=src.timing,
                       speed_grade=src.speed_grade)
            try:
                img = shrink(np.ascontiguousarray(fr), snapshot_width)
                ok, jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 82])
                if ok:
                    res["snapshot_jpeg_b64"] = base64.b64encode(jpg.tobytes()).decode()
            except Exception as e:   # priekšskatījums nav obligāts
                log.debug("probe priekšskatījums: %s", e)
            res["describe"] = src.describe()
        except Exception as e:
            res["error"] = mask_text(str(e) or type(e).__name__)
        finally:
            done.set()
            if src is not None:
                src.close()

    th = threading.Thread(target=run, name="probe", daemon=True)
    th.start()
    if not done.wait(timeout_s + 1.0):
        done.set()
        src = holder.get("src")
        if src is not None:
            threading.Thread(target=src.close, daemon=True).start()
        res["error"] = f"Noildze: {timeout_s:.0f} s bez kadra"
        res["timeout"] = True
    return res


# ============================================================================ katalogs un veidnes
CATALOGUE = [
    {"type": "usb", "live": True, "network": False, "auth": False, "timing": "capture", "speed_grade": True,
     "platform": "any", "icon": "usb"},
    {"type": "rtsp", "live": True, "network": True, "auth": True, "timing": "pts", "speed_grade": True,
     "platform": "any", "icon": "ipcam"},
    {"type": "onvif", "live": True, "network": True, "auth": True, "timing": "pts", "speed_grade": True,
     "platform": "any", "icon": "onvif", "discovery": True},
    {"type": "nest", "live": True, "network": True, "auth": True, "timing": "pts", "speed_grade": True,
     "platform": "any", "icon": "nest", "needs_account": True},
    {"type": "phone", "live": True, "network": True, "auth": True, "timing": "sender_clock", "speed_grade": True,
     "platform": "any", "icon": "phone", "needs_https": True},
    {"type": "screen", "live": True, "network": False, "auth": False, "timing": "display", "speed_grade": False,
     "platform": "any", "icon": "screen"},
    {"type": "window", "live": True, "network": False, "auth": False, "timing": "display", "speed_grade": False,
     "platform": "windows", "icon": "window"},
    {"type": "file", "live": False, "network": False, "auth": False, "timing": "media", "speed_grade": True,
     "platform": "any", "icon": "file"},
    {"type": "mjpeg", "live": True, "network": True, "auth": True, "timing": "arrival", "speed_grade": False,
     "platform": "any", "icon": "ipcam"},
    {"type": "http_snapshot", "live": True, "network": True, "auth": True, "timing": "arrival", "speed_grade": False,
     "platform": "any", "icon": "ipcam"},
    {"type": "hls", "live": True, "network": True, "auth": False, "timing": "pts", "speed_grade": True,
     "platform": "any", "icon": "ipcam"},
    {"type": "http", "live": True, "network": True, "auth": True, "timing": "pts", "speed_grade": True,
     "platform": "any", "icon": "ipcam"},
    {"type": "go2rtc", "live": True, "network": True, "auth": True, "timing": "pts", "speed_grade": True,
     "platform": "any", "icon": "go2rtc"},
]

_A = "{auth}{host}:{port}"
TEMPLATES = [
    {"id": "hikvision", "brand": "Hikvision", "port": 554, "user": "admin", "variants": [
        {"id": "main", "url": f"rtsp://{_A}/Streaming/Channels/{{channel}}01"},
        {"id": "sub", "url": f"rtsp://{_A}/Streaming/Channels/{{channel}}02"}],
     "notes": "Kanāls 1 = kamera; NVR – kanāla nr."},
    {"id": "dahua", "brand": "Dahua / Amcrest / Lorex", "port": 554, "user": "admin", "variants": [
        {"id": "main", "url": f"rtsp://{_A}/cam/realmonitor?channel={{channel}}&subtype=0"},
        {"id": "sub", "url": f"rtsp://{_A}/cam/realmonitor?channel={{channel}}&subtype=1"}]},
    {"id": "axis", "brand": "Axis", "port": 554, "user": "root", "variants": [
        {"id": "main", "url": f"rtsp://{_A}/axis-media/media.amp?camera={{channel}}&videocodec=h264"},
        {"id": "sub", "url": f"rtsp://{_A}/axis-media/media.amp?camera={{channel}}&videocodec=h264&resolution=640x360"}]},
    {"id": "reolink", "brand": "Reolink", "port": 554, "user": "admin", "variants": [
        {"id": "main", "url": f"rtsp://{_A}/h264Preview_{{channel:02d}}_main"},
        {"id": "main_h265", "url": f"rtsp://{_A}/Preview_{{channel:02d}}_main"},
        {"id": "sub", "url": f"rtsp://{_A}/h264Preview_{{channel:02d}}_sub"}],
     "notes": "RTSP jāieslēdz: Settings → Network → Advanced → Server settings."},
    {"id": "uniview", "brand": "Uniview (UNV)", "port": 554, "user": "admin", "variants": [
        {"id": "main", "url": f"rtsp://{_A}/unicast/c{{channel}}/s0/live"},
        {"id": "sub", "url": f"rtsp://{_A}/unicast/c{{channel}}/s1/live"}]},
    {"id": "hanwha", "brand": "Hanwha Vision / Wisenet", "port": 554, "user": "admin", "variants": [
        {"id": "main", "url": f"rtsp://{_A}/profile2/media.smp"},
        {"id": "sub", "url": f"rtsp://{_A}/profile3/media.smp"},
        {"id": "nvr", "url": f"rtsp://{_A}/{{channel0}}/profile2/media.smp"}]},
    {"id": "bosch", "brand": "Bosch", "port": 554, "user": "service", "variants": [
        {"id": "main", "url": f"rtsp://{_A}/?inst=1&h26x=4"},
        {"id": "sub", "url": f"rtsp://{_A}/?inst=2&h26x=4"}]},
    {"id": "milestone", "brand": "Milestone XProtect (RTSP Bridge / ONB)", "port": 554, "user": "", "variants": [
        {"id": "rtsp_bridge", "url": f"rtsp://{_A}/vms/{{camera_id}}"},
        {"id": "onb", "url": f"rtsp://{_A}/live/{{camera_id}}"}],
     "notes": "camera_id = kameras GUID no Management Client. Open Network Bridge noklusējuma ports 580. "
              "Pārbaudiet ar VMS administratoru."},
    {"id": "genetec", "brand": "Genetec Security Center (Media Gateway)", "port": 654, "user": "", "variants": [
        {"id": "main", "url": f"rtsp://{_A}/{{camera_id}}"}],
     "notes": "camera_id = kameras GUID; Media Gateway RTSP ports pēc noklusējuma 654. Pārbaudiet ar VMS administratoru."},
    {"id": "tapo", "brand": "TP-Link Tapo / VIGI", "port": 554, "user": "", "variants": [
        {"id": "main", "url": f"rtsp://{_A}/stream1"},
        {"id": "sub", "url": f"rtsp://{_A}/stream2"}],
     "notes": "Tapo lietotnē: Iestatījumi → Papildu → Kameras konts (nevis TP-Link mākoņa konts)."},
    {"id": "ezviz", "brand": "EZVIZ", "port": 554, "user": "admin", "variants": [
        {"id": "main", "url": f"rtsp://{_A}/h264/ch{{channel}}/main/av_stream"},
        {"id": "sub", "url": f"rtsp://{_A}/h264/ch{{channel}}/sub/av_stream"}],
     "notes": "Parole = verifikācijas kods uz kameras uzlīmes; lietotnē jāieslēdz LAN Live View/RTSP."},
    {"id": "unifi", "brand": "Ubiquiti UniFi Protect", "port": 7447, "user": "", "variants": [
        {"id": "main", "url": "rtsp://{host}:{port}/{token}"},
        {"id": "srtp", "url": "rtsps://{host}:7441/{token}?enableSrtp"}],
     "notes": "Protect → kamera → Settings → Advanced → RTSP: ieslēdziet straumi un nokopējiet tās token."},
    {"id": "mobotix", "brand": "Mobotix", "port": 554, "user": "admin", "variants": [
        {"id": "main", "url": f"rtsp://{_A}/mobotix.h264"},
        {"id": "mjpeg", "url": "http://{auth}{host}/control/faststream.jpg?stream=full&fps=10", "type": "mjpeg"}]},
    {"id": "vivotek", "brand": "Vivotek", "port": 554, "user": "root", "variants": [
        {"id": "main", "url": f"rtsp://{_A}/live1s1.sdp"},
        {"id": "sub", "url": f"rtsp://{_A}/live1s2.sdp"}]},
    {"id": "foscam", "brand": "Foscam", "port": 88, "user": "admin", "variants": [
        {"id": "main", "url": f"rtsp://{_A}/videoMain"},
        {"id": "sub", "url": f"rtsp://{_A}/videoSub"}]},
    {"id": "ipwebcam", "brand": "Android “IP Webcam” lietotne", "port": 8080, "user": "", "variants": [
        {"id": "mjpeg", "url": "http://{auth}{host}:{port}/video", "type": "mjpeg"},
        {"id": "h264", "url": f"rtsp://{_A}/h264_ulaw.sdp"}]},
    {"id": "generic", "brand": "Cits (ONVIF/RTSP)", "port": 554, "user": "admin", "variants": [
        {"id": "main", "url": f"rtsp://{_A}/"}],
     "notes": "Ja ražotājs nav zināms, izmantojiet ONVIF automātisko noteikšanu."},
]


def fill_template(template_id: str, variant: str | None = None, host: str = "", port: int | None = None,
                  username: str = "", password: str = "", channel: int = 1, token: str = "",
                  camera_id: str = "", embed_credentials: bool = True) -> dict:
    """Aizpilda ražotāja URL veidni. Atgriež {url, url_masked, type}. Parole tiek URL-kodēta."""
    tpl = next((t for t in TEMPLATES if t["id"] == template_id), None)
    if tpl is None:
        raise ValueError("Nezināma veidne")
    var = next((v for v in tpl["variants"] if v["id"] == (variant or tpl["variants"][0]["id"])), None)
    if var is None:
        raise ValueError("Nezināms veidnes variants")
    if not re.fullmatch(r"[A-Za-z0-9.\-\[\]:]{1,253}", host or ""):
        raise ValueError("Nederīgs resursdators")
    for v, n in ((token, "token"), (camera_id, "camera_id")):
        if v and not re.fullmatch(r"[A-Za-z0-9_\-{}.]{1,128}", v):
            raise ValueError(f"Nederīgs {n}")
    auth = ""
    if username and embed_credentials:
        auth = quote(username, safe="") + (":" + quote(password, safe="") if password else "") + "@"
    ch = max(1, int(channel or 1))
    url = var["url"].format(auth=auth, host=host, port=int(port or tpl["port"]), channel=ch, channel0=ch - 1,
                            token=token, camera_id=camera_id)
    return {"url": url, "url_masked": mask_url(url), "type": var.get("type", "rtsp")}


def catalogue() -> list[dict]:
    plat = "windows" if sys.platform == "win32" else "other"
    return [{**c, "available": c["platform"] in ("any", plat)} for c in copy.deepcopy(CATALOGUE)]
