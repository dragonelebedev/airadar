"""go2rtc vārteja: universāls adapteris eksotiskiem avotiem (Google Nest WebRTC, HomeKit, Tapo,
Ring, WebRTC, …). Radars tos lasa kā lokālu RTSP: rtsp://127.0.0.1:8554/<nosaukums>.

<data_dir>/tools/go2rtc.exe  – oficiālais Windows amd64 laidiens (github.com/AlexxIT/go2rtc)
<data_dir>/tools/go2rtc.yaml – ģenerēta konfigurācija (tikai 127.0.0.1)
<data_dir>/tools/go2rtc_streams.json – pastāvīgie straumju avoti (var saturēt noslēpumus)
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path
from urllib.parse import quote

import httpx
import yaml

log = logging.getLogger("radar.go2rtc")
REPO_API = "https://api.github.com/repos/AlexxIT/go2rtc/releases/latest"
ASSET = "go2rtc_win64.zip" if sys.platform == "win32" else "go2rtc_linux_amd64"
ALLOWED_HOSTS = ("github.com", "api.github.com", "objects.githubusercontent.com",
                 "release-assets.githubusercontent.com", "github-releases.githubusercontent.com")
NAME_RE = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")


def restrict_file(p: Path):
    """Noslēpumu failiem – piekļuve tikai pašreizējam lietotājam (cik iespējams)."""
    try:
        if os.name == "nt":
            user = os.environ.get("USERNAME")
            if user:
                subprocess.run(["icacls", str(p), "/inheritance:r", "/grant:r", f"{user}:F"],
                               capture_output=True, timeout=10,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        else:
            os.chmod(p, 0o600)
    except Exception as e:  # pragma: no cover
        log.debug("restrict_file: %s", e)


def _kill_on_parent_exit(proc: subprocess.Popen):
    """Windows Job Object: go2rtc tiek apturēts kopā ar radara procesu (nepaliek bāreņi)."""
    if os.name != "nt":
        return
    try:
        import ctypes
        from ctypes import wintypes

        class IOC(ctypes.Structure):
            _fields_ = [(n, ctypes.c_ulonglong) for n in ("r", "w", "o", "rt", "wt", "ot")]

        class BASIC(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class EXT(ctypes.Structure):
            _fields_ = [("Basic", BASIC), ("Io", IOC), ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        job = k32.CreateJobObjectW(None, None)
        info = EXT()
        info.Basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
        k32.AssignProcessToJobObject(job, wintypes.HANDLE(int(proc._handle)))
        proc._radar_job = job  # rokturis dzīvo, kamēr dzīvo process objekts / radara process
    except Exception as e:  # pragma: no cover
        log.debug("job object: %s", e)


def _check_host(url: str):
    h = httpx.URL(url).host
    if h not in ALLOWED_HOSTS:
        raise RuntimeError(f"Neatļauts lejupielādes resursdators: {h}")


class Go2rtc:
    def __init__(self, data_dir: str | Path, api_port: int = 1984, rtsp_port: int = 8554,
                 webrtc_port: int = 8555):
        self.dir = Path(data_dir) / "tools"
        self.exe = self.dir / ("go2rtc.exe" if sys.platform == "win32" else "go2rtc")
        self.yaml = self.dir / "go2rtc.yaml"
        self.streams_file = self.dir / "go2rtc_streams.json"
        self.version_file = self.dir / "go2rtc.version.json"
        self.log_file = self.dir / "go2rtc.log"
        self.secret_file = self.dir / "go2rtc.secret"
        self.api_port, self.rtsp_port, self.webrtc_port = int(api_port), int(rtsp_port), int(webrtc_port)
        self.proc: subprocess.Popen | None = None
        self.install_state = {"state": "idle", "progress": 0.0, "error": ""}
        self.last_error = ""
        self._lock = threading.RLock()

    # ------------------------------------------------------------------ uzstādīšana
    @property
    def installed(self) -> bool:
        return self.exe.exists()

    def version_info(self) -> dict:
        try:
            return json.loads(self.version_file.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def install(self, timeout: float = 120.0) -> dict:
        """Lejupielādē jaunāko oficiālo laidienu (GitHub), pārbauda izmēru un SHA-256 (ja GitHub to
        publicē), izpako go2rtc.exe. Bloķējošs – API to palaiž fona pavedienā."""
        st = self.install_state
        st.update(state="downloading", progress=0.0, error="")
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            with httpx.Client(timeout=timeout, follow_redirects=False,
                              headers={"User-Agent": "AI-RADAR-Latvija", "Accept": "application/vnd.github+json"}) as c:
                rel = c.get(REPO_API)
                rel.raise_for_status()
                rel = rel.json()
                asset = next((a for a in rel.get("assets", []) if a.get("name") == ASSET), None)
                if not asset:
                    raise RuntimeError(f"Laidienā {rel.get('tag_name')} nav {ASSET}")
                url, size = asset["browser_download_url"], int(asset["size"])
                digest = (asset.get("digest") or "").removeprefix("sha256:").lower() or None
                buf = io.BytesIO()
                for _ in range(5):  # sekojam pāradresācijām tikai uz GitHub resursdatoriem
                    _check_host(url)
                    with c.stream("GET", url, headers={"Accept": "application/octet-stream"}) as r:
                        if r.status_code in (301, 302, 303, 307, 308):
                            url = r.headers["location"]
                            continue
                        r.raise_for_status()
                        for chunk in r.iter_bytes(1 << 16):
                            buf.write(chunk)
                            if buf.tell() > size + 1024:
                                raise RuntimeError("Lejupielāde lielāka par paziņoto izmēru")
                            st["progress"] = round(buf.tell() / max(size, 1), 3)
                        break
                else:
                    raise RuntimeError("Pārāk daudz pāradresāciju")
            data = buf.getvalue()
            if len(data) != size:
                raise RuntimeError(f"Izmērs nesakrīt: {len(data)} != {size}")
            sha = hashlib.sha256(data).hexdigest()
            if digest and digest != sha:
                raise RuntimeError("SHA-256 nesakrīt ar GitHub publicēto")
            st["state"] = "installing"
            was_running = self.running()
            if was_running:
                self.stop()
            if ASSET.endswith(".zip"):
                with zipfile.ZipFile(io.BytesIO(data)) as z:
                    name = next(n for n in z.namelist() if n.lower().endswith("go2rtc.exe"))
                    exe = z.read(name)
            else:
                exe = data
            tmp = self.exe.with_suffix(".new")
            tmp.write_bytes(exe)
            os.replace(tmp, self.exe)
            if os.name != "nt":
                os.chmod(self.exe, 0o755)
            info = {"version": rel.get("tag_name"), "asset": ASSET, "size": size, "sha256": sha,
                    "sha256_verified_by_github": bool(digest), "exe_sha256": hashlib.sha256(exe).hexdigest(),
                    "installed_at": time.time(), "source": url.split("?")[0]}
            self.version_file.write_text(json.dumps(info, indent=1), encoding="utf-8")
            st.update(state="done", progress=1.0)
            log.info("go2rtc %s uzstādīts", info["version"])
            if was_running:
                self.start()
            return info
        except Exception as e:
            st.update(state="error", error=str(e)[:300])
            log.warning("go2rtc uzstādīšana neizdevās: %s", e)
            raise

    # ------------------------------------------------------------------ straumes
    def streams(self) -> dict[str, str]:
        try:
            return json.loads(self.streams_file.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _save_streams(self, s: dict):
        self.dir.mkdir(parents=True, exist_ok=True)
        self.streams_file.write_text(json.dumps(s, indent=1), encoding="utf-8")
        restrict_file(self.streams_file)

    def _auth(self) -> tuple[str, str]:
        """Nejauša API parole (cits lokāls lietotājs nevar pievienot straumes caur go2rtc API)."""
        try:
            pw = self.secret_file.read_text(encoding="utf-8").strip()
        except OSError:
            pw = ""
        if len(pw) < 16:
            import secrets
            pw = secrets.token_urlsafe(18)
            self.dir.mkdir(parents=True, exist_ok=True)
            self.secret_file.write_text(pw, encoding="utf-8")
            restrict_file(self.secret_file)
        return "airadar", pw

    def write_config(self):
        un, pw = self._auth()
        cfg = {"api": {"listen": f"127.0.0.1:{self.api_port}", "username": un, "password": pw, "local_auth": True},
               "rtsp": {"listen": f"127.0.0.1:{self.rtsp_port}"},
               "webrtc": {"listen": f"127.0.0.1:{self.webrtc_port}"},
               "srtp": {"listen": ""}, "rtmp": {"listen": ""},
               "log": {"level": "info"},
               "streams": self.streams()}
        self.dir.mkdir(parents=True, exist_ok=True)
        self.yaml.write_text("# Ģenerē AI RADAR – nerediģējiet ar roku\n" + yaml.safe_dump(cfg, sort_keys=False),
                             encoding="utf-8")
        restrict_file(self.yaml)

    def add_stream(self, name: str, src: str) -> None:
        if not NAME_RE.match(name or ""):
            raise ValueError("Nederīgs straumes nosaukums")
        with self._lock:
            s = self.streams()
            s[name] = src
            self._save_streams(s)
            self.write_config()
            if self.running():
                try:
                    httpx.put(self.api_url("/api/streams"), params={"name": name, "src": src}, timeout=5,
                              auth=self._auth())
                except httpx.HTTPError as e:
                    self.last_error = f"API: {type(e).__name__}"

    def remove_stream(self, name: str) -> None:
        with self._lock:
            s = self.streams()
            s.pop(name, None)
            self._save_streams(s)
            self.write_config()
            if self.running():
                try:
                    httpx.delete(self.api_url("/api/streams"), params={"src": name}, timeout=5, auth=self._auth())
                except httpx.HTTPError:
                    pass

    def rtsp_url(self, name: str, credentials: bool = True) -> str:
        """Lokālā RTSP adrese (tikai 127.0.0.1; go2rtc RTSP paroli lokāliem klientiem nepārbauda)."""
        return f"rtsp://127.0.0.1:{self.rtsp_port}/{quote(name)}"

    def api_url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.api_port}{path}"

    # ------------------------------------------------------------------ process
    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self) -> bool:
        with self._lock:
            if self.running():
                return True
            if not self.installed:
                self.last_error = "go2rtc nav uzstādīts"
                return False
            if self.health().get("ok"):
                self.last_error = (f"Ports 127.0.0.1:{self.api_port} jau aizņemts ar citu go2rtc – "
                                   "apturiet to vai mainiet go2rtc.api_port")
                return False
            self.write_config()
            logf = open(self.log_file, "ab")
            try:
                self.proc = subprocess.Popen([str(self.exe), "-config", str(self.yaml)], cwd=str(self.dir),
                                             stdout=logf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            finally:
                logf.close()
            _kill_on_parent_exit(self.proc)
            for _ in range(50):
                if not self.running():
                    self.last_error = f"go2rtc beidza darbu (kods {self.proc.returncode}); skat. {self.log_file.name}"
                    return False
                if self.health().get("ok"):
                    self.last_error = ""
                    log.info("go2rtc palaists (API 127.0.0.1:%d, RTSP 127.0.0.1:%d)", self.api_port, self.rtsp_port)
                    return True
                time.sleep(0.1)
            self.last_error = "go2rtc API neatbild (ports aizņemts?)"
            return self.running()

    def stop(self):
        with self._lock:
            p, self.proc = self.proc, None
            if p and p.poll() is None:
                p.terminate()
                try:
                    p.wait(5)
                except subprocess.TimeoutExpired:
                    p.kill()

    def restart(self) -> bool:
        self.stop()
        return self.start()

    def health(self) -> dict:
        try:
            r = httpx.get(self.api_url("/api"), timeout=1.5, auth=self._auth())
            if r.status_code == 200:
                d = r.json() if "json" in r.headers.get("content-type", "") else {}
                return {"ok": True, "version": d.get("version")}
            return {"ok": False, "error": f"HTTP {r.status_code}"}
        except Exception as e:
            return {"ok": False, "error": type(e).__name__}

    def live_streams(self) -> dict:
        try:
            r = httpx.get(self.api_url("/api/streams"), timeout=2, auth=self._auth())
            return r.json() if r.status_code == 200 else {}
        except Exception:
            return {}

    def status(self) -> dict:
        h = self.health() if self.running() else {"ok": False}
        live = self.live_streams() if h.get("ok") else {}
        return {"installed": self.installed, "running": self.running(), "healthy": bool(h.get("ok")),
                "version": h.get("version") or self.version_info().get("version"),
                "install": dict(self.install_state), "last_error": self.last_error,
                "api": f"127.0.0.1:{self.api_port}", "rtsp": f"127.0.0.1:{self.rtsp_port}",
                "streams": [{"name": k, "consumers": len((live.get(k) or {}).get("consumers") or []),
                             "producers": len((live.get(k) or {}).get("producers") or [])}
                            for k in self.streams()]}


_G: Go2rtc | None = None
_GL = threading.Lock()


def manager(data_dir: str | Path | None = None, cfg: dict | None = None) -> Go2rtc:
    """Procesa vienīgā instance. Pirmais izsaukums nosaka datu direktoriju un portus."""
    global _G
    with _GL:
        if _G is None:
            if data_dir is None:
                from . import config as C
                sysc = C.load_system()
                data_dir, cfg = C.data_dir(sysc), cfg or sysc.get("go2rtc") or {}
            cfg = cfg or {}
            _G = Go2rtc(data_dir, cfg.get("api_port", 1984), cfg.get("rtsp_port", 8554), cfg.get("webrtc_port", 8555))
        return _G
