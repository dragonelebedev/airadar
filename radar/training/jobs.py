"""Apmācības darbu izpildītājs: katrs darbs – atsevišķs apakšprocess (python -m radar.training.<modulis>).

<data>/training/jobs/<id>/
  job.json       – izpildītāja stāvoklis (tips, parametri, statuss, pid, laiki, rezultāts)
  progress.json  – darba skripta progress (fāze, %, epoha, metriku vēsture grafikam)
  result.json    – gala rezultāts (raksta skripts), error.json – kļūda
  log.txt        – stdout+stderr, cancel – atcelšanas karodziņš

Vienlaikus izpildās ne vairāk kā viens GPU darbs (starpprocesu slēdzene <data>/training/gpu.lock),
pārējie gaida rindā. Apakšprocesi darbojas ar pazeminātu prioritāti, lai netraucētu tiešraides
apstrādei uz tā paša GPU. Atcelšana: karodziņš → skripts beidz pēc kārtējā soļa; pēc 45 s – koka nogalināšana.

CLI (izmanto arī testos un sākotnējai apmācībai):
  python -m radar.training.jobs run train_ocr --data-dir D --param steps=12000 --wait
"""
from __future__ import annotations

import argparse
import contextlib
import json
import logging
import os
import subprocess
import sys
import threading
import time
import traceback
import uuid
from pathlib import Path

from .common import (ROOT, is_safe_id, models_dir, read_json, remove_job_exports, training_dir,
                     write_json_atomic)

log = logging.getLogger("radar.training.jobs")

# tips → (modulis, vai GPU, papildu argumenti, atļautie parametri {nosaukums: (tips, min, max) | (izvēles...)})
_P_DEVICE = {"device": ("0", "cpu", "auto")}
JOB_TYPES: dict[str, dict] = {
    "train_ocr": {"module": "radar.training.ocr_train", "gpu": True, "params": {
        "synth_samples": (int, 2000, 400000), "steps": (int, 50, 100000), "batch": (int, 16, 1024),
        "lr": (float, 1e-5, 0.05), "real_oversample": (int, 0, 20), "eval_samples": (int, 200, 20000),
        "workers": (int, 1, 16), "auto_promote": (bool,), "seed": (int, 0, 2**31 - 1), "notes": (str, 0, 500),
        "include_real": (bool,), "init": (str, 1, 80), **_P_DEVICE}},
    "train_vehicle_detector": {"module": "radar.training.det_train", "gpu": True, "args": ["--kind", "vehicle"], "params": {
        "epochs": (int, 1, 300), "imgsz": (int, 320, 1920), "batch": (int, 1, 64), "freeze": (int, 0, 22),
        "lr0": (float, 1e-5, 0.1), "include_unverified": (bool,), "auto_promote": (bool,), "base": (str, 0, 200),
        "workers": (int, 0, 8), "fraction": (float, 0.05, 1.0), "notes": (str, 0, 500),
        "promote_on_pseudo": (bool,), **_P_DEVICE}},
    "train_plate_detector": {"module": "radar.training.det_train", "gpu": True, "args": ["--kind", "plate"], "params": {
        "epochs": (int, 1, 300), "imgsz": (int, 160, 1280), "batch": (int, 1, 128), "freeze": (int, 0, 22),
        "lr0": (float, 1e-5, 0.1), "include_unverified": (bool,), "auto_promote": (bool,), "base": (str, 0, 200),
        "synth_composites": (int, 0, 20000), "workers": (int, 0, 8), "notes": (str, 0, 500),
        "promote_on_pseudo": (bool,), **_P_DEVICE}},
    "evaluate": {"module": "radar.training.evaluate", "gpu": True, "params": {
        "model_id": (str, 1, 80), "kind": ("vehicle_detector", "plate_detector", "plate_ocr"), **_P_DEVICE}},
    "relabel": {"module": "radar.training.relabel", "gpu": True, "params": {
        "teacher": (str, 1, 100), "imgsz": (int, 320, 1920), "conf": (float, 0.05, 0.9), "tta": (bool,), **_P_DEVICE}},
    "export_dataset": {"module": "radar.training.dataset", "gpu": False, "params": {
        "include_unverified": (bool,), "synth_composites": (int, 0, 20000)}},
    "gpu_check": {"module": "radar.training.jobs", "gpu": True, "args": ["selftest"], "params": {
        "seconds": (float, 0, 600), "fail": (bool,), **_P_DEVICE}},
}
ACTIVE_STATES = ("queued", "running", "cancelling")
FINAL_STATES = ("done", "failed", "cancelled")
CANCEL_GRACE_S = 45.0
_BELOW_NORMAL = 0x00004000
_NO_WINDOW = 0x08000000


def validate_params(jtype: str, params: dict | None) -> dict:
    spec = JOB_TYPES.get(jtype)
    if spec is None:
        raise ValueError(f"nezināms darba tips: {jtype}")
    out = {}
    for k, v in (params or {}).items():
        s = spec["params"].get(k)
        if s is None:
            raise ValueError(f"nezināms parametrs: {k}")
        if s[0] is bool:
            if isinstance(v, str):
                v = v.lower() in ("1", "true", "yes", "jā")
            if not isinstance(v, bool):
                raise ValueError(f"{k}: jābūt true/false")
        elif s[0] is str:
            v = str(v)
            if not (s[1] <= len(v) <= s[2]):
                raise ValueError(f"{k}: garums {s[1]}–{s[2]}")
            if k in ("model_id", "base", "teacher", "init") and not _safe_name(v):
                raise ValueError(f"{k}: nederīgs nosaukums")
        elif s[0] in (int, float):
            try:
                v = s[0](v)
            except (TypeError, ValueError):
                raise ValueError(f"{k}: nederīga vērtība") from None
            if not (s[1] <= v <= s[2]):
                raise ValueError(f"{k}: robežās {s[1]}–{s[2]}")
        else:
            if v not in s:
                raise ValueError(f"{k}: atļauts {', '.join(map(str, s))}")
        out[k] = v
    return out


def _safe_name(v: str) -> bool:
    """Modeļa/svaru nosaukums: tikai faila vārds (bez ceļa)."""
    return bool(v) and "/" not in v and "\\" not in v and ".." not in v and ":" not in v and \
        all(c.isalnum() or c in "._-" for c in v)


# ---------------------------------------------------------------- procesu palīgi (Windows drošs)
def pid_alive(pid: int | None) -> bool:
    if not pid:
        return False
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = wintypes.HANDLE
        h = k32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        try:
            code = wintypes.DWORD()
            if not k32.GetExitCodeProcess(h, ctypes.byref(code)):
                return False
            return code.value == 259  # STILL_ACTIVE
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False


def proc_start_time(pid: int | None) -> float | None:
    """Procesa izveides laiks (s kopš epohas) vai None – aizsardzība pret PID atkārtotu izmantošanu."""
    if not pid:
        return None
    try:
        import psutil
        return round(float(psutil.Process(int(pid)).create_time()), 3)
    except Exception:
        return None


def job_proc_alive(j: dict) -> bool:
    """Vai job.json `pid` joprojām ir TAS PATS darba process (PID + izveides laiks). Vecs job.json bez
    `pid_ctime` nav pārbaudāms → neuzskatām par savu (negaidām uz to un nekad nenogalinām)."""
    pid, want = j.get("pid"), j.get("pid_ctime")
    if not pid or want is None or not pid_alive(pid):
        return False
    got = proc_start_time(pid)
    return got is not None and abs(got - float(want)) < 1.0


def kill_tree(pid: int) -> None:
    if not pid:
        return
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(int(pid))], capture_output=True,
                       creationflags=_NO_WINDOW, timeout=30)
    else:  # pragma: no cover
        import signal
        with contextlib.suppress(OSError):
            os.killpg(os.getpgid(pid), signal.SIGKILL)


# ---------------------------------------------------------------- izpildītājs (servera pusē)
class JobRunner:
    def __init__(self):
        self.base: Path | None = None
        self.system_cfg: dict = {}
        self._lock = threading.RLock()
        self._procs: dict[str, subprocess.Popen] = {}
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._wake = threading.Event()
        self.training_cfg_fn = None

    @property
    def jobs_dir(self) -> Path:
        return training_dir(self.base) / "jobs"

    def configure(self, data_dir, system_cfg: dict | None = None, training_cfg_fn=None,
                  start_thread: bool = True) -> "JobRunner":
        with self._lock:
            self.base = Path(data_dir)
            self.system_cfg = system_cfg or {}
            self.training_cfg_fn = training_cfg_fn
            self.jobs_dir.mkdir(parents=True, exist_ok=True)
            self._recover()
            if start_thread and (self._thread is None or not self._thread.is_alive()):
                self._stop.clear()
                self._thread = threading.Thread(target=self._loop, name="train-jobs", daemon=True)
                self._thread.start()
        return self

    def shutdown(self) -> None:
        self._stop.set()
        self._wake.set()

    # ---------------------------------------------------------------- stāvoklis
    def _jdir(self, jid: str) -> Path:
        if not is_safe_id(jid):
            raise ValueError("nederīgs darba ID")
        return self.jobs_dir / jid

    def _job(self, jid: str) -> dict | None:
        return read_json(self._jdir(jid) / "job.json", None)

    def _save(self, job: dict) -> None:
        write_json_atomic(self._jdir(job["id"]) / "job.json", job)

    def _recover(self) -> None:
        """Pēc servera pārstartēšanas: dzīvus darbus pieņem, mirušus atzīmē kā pārtrauktus."""
        for d in self.jobs_dir.iterdir() if self.jobs_dir.exists() else []:
            j = read_json(d / "job.json", None)
            if not j or j.get("status") not in ("running", "cancelling"):
                continue
            if not job_proc_alive(j):
                if pid_alive(j.get("pid")):   # PID dzīvs, bet nav pierādāmi mūsu process – neaiztiekam
                    log.warning("Darbs %s: PID %s nav identificējams kā darba process – atzīmēju kā pārtrauktu",
                                j.get("id"), j.get("pid"))
                    j["orphaned"] = True
                self._finish(j, None)

    def list(self, limit: int = 50) -> list[dict]:
        out = []
        if self.base is None or not self.jobs_dir.exists():
            return out
        for d in sorted(self.jobs_dir.iterdir(), key=lambda p: p.name, reverse=True)[:max(1, limit)]:
            j = read_json(d / "job.json", None)
            if j:
                j["progress"] = _progress_summary(read_json(d / "progress.json", {}) or {})
                out.append(_public(j))
        return out

    def status(self, jid: str) -> dict | None:
        j = self._job(jid)
        if not j:
            return None
        d = self._jdir(jid)
        j["progress"] = read_json(d / "progress.json", {}) or {}
        j["result"] = read_json(d / "result.json", None)
        err = read_json(d / "error.json", None)
        if err:
            j["error"] = err.get("error")
        q = [x["id"] for x in self._queued()]
        if jid in q:
            j["queue_position"] = q.index(jid) + 1
        return _public(j)

    def log_tail(self, jid: str, max_bytes: int = 16000) -> str:
        p = self._jdir(jid) / "log.txt"
        if not p.exists():
            return ""
        max_bytes = max(1000, min(int(max_bytes), 200_000))
        with open(p, "rb") as f:
            f.seek(0, 2)
            n = f.tell()
            f.seek(max(0, n - max_bytes))
            data = f.read()
        txt = data.decode("utf-8", "replace").replace("\r\n", "\n")   # Windows teksta režīma stderr
        # progresa joslas (\r) → tikai pēdējais stāvoklis katrā rindā
        lines = [ln.rsplit("\r", 1)[-1] for ln in txt.split("\n")]
        return "\n".join(lines)

    # ---------------------------------------------------------------- iesniegšana / atcelšana
    def submit(self, jtype: str, params: dict | None = None, user: str = "system") -> dict:
        if self.base is None:
            raise RuntimeError("darbu izpildītājs nav konfigurēts")
        p = validate_params(jtype, params)
        jid = f"{time.strftime('%Y%m%d-%H%M%S')}-{jtype.replace('_', '')[:12]}-{uuid.uuid4().hex[:4]}"
        d = self._jdir(jid)
        d.mkdir(parents=True, exist_ok=False)
        tcfg = self.training_cfg_fn() if self.training_cfg_fn else None
        job = {"id": jid, "type": jtype, "params": p, "user": user, "status": "queued", "created": time.time(),
               "started": None, "finished": None, "pid": None, "exit_code": None, "gpu": JOB_TYPES[jtype]["gpu"],
               "data_dir": str(self.base), "training_cfg": tcfg}
        self._save(job)
        log.info("Darbs %s iesniegts (%s) – %s", jid, jtype, user)
        self._wake.set()
        return _public(job)

    def cancel(self, jid: str, user: str = "system") -> dict:
        with self._lock:
            j = self._job(jid)
            if not j:
                raise KeyError(jid)
            if j["status"] in FINAL_STATES:
                return _public(j)
            if j["status"] == "queued":
                j["status"] = "cancelled"
                j["finished"] = time.time()
                j["cancelled_by"] = user
                self._save(j)
                return _public(j)
            (self._jdir(jid) / "cancel").write_text(user, encoding="utf-8")
            j["status"] = "cancelling"
            j["cancelled_by"] = user
            j["cancel_requested"] = time.time()
            self._save(j)
            self._wake.set()
            return _public(j)

    # ---------------------------------------------------------------- plānotājs
    def _queued(self) -> list[dict]:
        out = []
        if not self.jobs_dir.exists():
            return out
        for d in sorted(self.jobs_dir.iterdir(), key=lambda p: p.name):
            j = read_json(d / "job.json", None)
            if j and j.get("status") == "queued":
                out.append(j)
        out.sort(key=lambda j: j.get("created", 0))
        return out

    def _running(self) -> list[dict]:
        out = []
        for d in self.jobs_dir.iterdir() if self.jobs_dir.exists() else []:
            j = read_json(d / "job.json", None)
            if j and j.get("status") in ("running", "cancelling"):
                out.append(j)
        return out

    def _gpu_lock_path(self) -> Path:
        return training_dir(self.base) / "gpu.lock"

    def _gpu_lock_valid(self, cur: dict) -> bool:
        """Vai slēdzenes īpašnieks (cits darbs) joprojām aizņem GPU."""
        ojid = str(cur.get("job") or "")
        if not is_safe_id(ojid):
            return False
        other = read_json(self.jobs_dir / ojid / "job.json", None)
        if not other:
            return False
        if other.get("status") == "queued":  # tikko iegūta, process vēl tiek palaists
            return pid_alive(cur.get("runner_pid")) and time.time() - float(cur.get("since") or 0) < 30
        return other.get("status") in ("running", "cancelling") and job_proc_alive(other)

    def _gpu_acquire(self, jid: str) -> bool:
        p = self._gpu_lock_path()
        cur = read_json(p, None)
        if cur and cur.get("job") != jid and self._gpu_lock_valid(cur):
            return False
        write_json_atomic(p, {"job": jid, "runner_pid": os.getpid(), "since": time.time()})
        return True

    def _gpu_release(self, jid: str) -> None:
        p = self._gpu_lock_path()
        cur = read_json(p, None)
        if cur and cur.get("job") == jid:
            with contextlib.suppress(OSError):
                p.unlink()

    def tick(self) -> None:
        """Viens plānotāja solis (publisks testiem)."""
        with self._lock:
            # 1) uzraudzīt darbojošos
            for j in self._running():
                jid = j["id"]
                proc = self._procs.get(jid)
                code = proc.poll() if proc else None
                # bez Popen roktura (pēc pārstartēšanas) – tikai PID + izveides laiks (PID var būt atkārtoti izmantots)
                alive = (code is None) if proc else job_proc_alive(j)
                if not alive:
                    self._finish(j, code)
                    continue
                if j["status"] == "cancelling" and time.time() - float(j.get("cancel_requested") or 0) > CANCEL_GRACE_S:
                    log.warning("Darbs %s neapstājās – pārtraucu procesu koku", jid)
                    kill_tree(proc.pid if proc else j.get("pid"))
            # 2) palaist nākamo
            running = self._running()
            for j in self._queued():
                gpu = JOB_TYPES.get(j["type"], {}).get("gpu", True)
                if any(r.get("gpu", True) == gpu for r in running):
                    continue
                if gpu and not self._gpu_acquire(j["id"]):
                    continue
                self._start(j)
                running.append(j)

    def _start(self, j: dict) -> None:
        spec = JOB_TYPES[j["type"]]
        d = self._jdir(j["id"])
        cmd = [sys.executable, "-u", "-m", spec["module"], *spec.get("args", []), "--job", str(d),
               "--data-dir", str(self.base)]
        env = dict(os.environ)
        env["PYTHONPATH"] = str(ROOT) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        env["PYTHONIOENCODING"] = "utf-8"
        env["AIRADAR_DATA"] = str(self.base)
        env.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
        cwd = models_dir(self.base) / "base"   # Ultralytics automātiskās lejupielādes nonāk šeit
        cwd.mkdir(parents=True, exist_ok=True)
        # prioritāte: pazemināta (tiešraides apstrāde svarīgāka); "normal" – ja CPU ir pārslogots un
        # zemas prioritātes darbs badotos (AIRADAR_JOB_PRIORITY vai training.job_priority)
        prio = os.environ.get("AIRADAR_JOB_PRIORITY") or (j.get("training_cfg") or {}).get("job_priority") or "below_normal"
        flags = ((0 if prio == "normal" else _BELOW_NORMAL) | _NO_WINDOW) if sys.platform == "win32" else 0
        logf = open(d / "log.txt", "ab")
        try:
            proc = subprocess.Popen(cmd, cwd=str(cwd), env=env, stdout=logf, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, creationflags=flags,
                                    start_new_session=(sys.platform != "win32"))
        except Exception as e:
            logf.close()
            j.update(status="failed", finished=time.time(), error=f"neizdevās palaist: {e}")
            self._save(j)
            self._gpu_release(j["id"])
            return
        finally:
            with contextlib.suppress(Exception):
                logf.close()
        self._procs[j["id"]] = proc
        j.update(status="running", started=time.time(), pid=proc.pid, pid_ctime=proc_start_time(proc.pid))
        self._save(j)
        log.info("Darbs %s palaists (pid %s)", j["id"], proc.pid)

    def _finish(self, j: dict, code: int | None) -> None:
        d = self._jdir(j["id"])
        res = read_json(d / "result.json", None)
        err = read_json(d / "error.json", None)
        cancelled = (d / "cancel").exists()
        if cancelled:
            status = "cancelled"
        elif res is not None and (code in (0, None)):
            status = "done"
        else:
            status = "failed"
        j.update(status=status, finished=time.time(), exit_code=code)
        if status == "failed" and not err:
            j["error"] = ("darba process pēc pārstartēšanas nav identificējams (PID netiek aiztikts)"
                          if j.get("orphaned") else
                          "process beidzās negaidīti" + (f" (kods {code})" if code is not None else ""))
        elif err:
            j["error"] = err.get("error")
        self._save(j)
        self._procs.pop(j["id"], None)
        self._gpu_release(j["id"])
        remove_job_exports(d)   # arī pēc nogalināšanas/avārijas: datu kopas kopijas nedrīkst palikt (VDAR)
        log.info("Darbs %s: %s", j["id"], status)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:  # pragma: no cover
                log.exception("darbu plānotāja kļūda")
            self._wake.wait(1.0)
            self._wake.clear()

    def wait(self, jid: str, timeout: float | None = None, on_progress=None) -> dict:
        t0 = time.monotonic()
        last = None
        while True:
            if self._thread is None or not self._thread.is_alive():
                self.tick()
            st = self.status(jid)
            if on_progress:
                pr = _progress_summary(st.get("progress") or {})
                if pr != last:
                    on_progress(st, pr)
                    last = pr
            if st["status"] in FINAL_STATES:
                return st
            if timeout is not None and time.monotonic() - t0 > timeout:
                return st
            time.sleep(1.0)


def _progress_summary(p: dict) -> dict:
    return {k: p.get(k) for k in ("phase", "pct", "epoch", "epochs", "step", "steps", "eta_s", "message") if k in p}


def _public(j: dict) -> dict:
    j = dict(j)
    j.pop("training_cfg", None)
    j.pop("data_dir", None)
    return j


JOBS = JobRunner()


# ---------------------------------------------------------------- konteksts darba skriptā (apakšprocess)
class JobContext:
    def __init__(self, job_dir):
        self.dir = Path(job_dir)
        self.job = read_json(self.dir / "job.json", None) or {}
        if not self.job:
            raise FileNotFoundError(f"job.json nav atrasts: {self.dir}")
        self.job_id = self.job["id"]
        self.params = dict(self.job.get("params") or {})
        self.data_dir = Path(self.job.get("data_dir") or os.environ.get("AIRADAR_DATA") or ".")
        self._prog = read_json(self.dir / "progress.json", {}) or {}
        self._prog.setdefault("history", [])
        self._last_write = 0.0
        self._cancel_checked = 0.0
        self._cancelled = False
        self._t0 = time.time()
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                            stream=sys.stdout, force=True)

    def training_cfg(self) -> dict:
        if self.job.get("training_cfg"):
            return dict(self.job["training_cfg"])
        from .collector import merge_config
        from .common import datasets_dir
        try:
            from ..config import load_system
            sysc = load_system()
        except Exception:
            sysc = {}
        return merge_config(sysc, read_json(datasets_dir(self.data_dir) / "collector.json", {}) or {})

    def device(self) -> str:
        dev = str(self.params.get("device", "auto"))
        if dev in ("auto", ""):
            try:
                import torch
                return "0" if torch.cuda.is_available() else "cpu"
            except Exception:
                return "cpu"
        return dev

    def progress(self, force: bool = False, history: dict | None = None, **kw) -> None:
        self._prog.update({k: v for k, v in kw.items() if v is not None})
        if "pct" in kw and kw["pct"] is not None:
            pct = max(0.0, min(100.0, float(kw["pct"])))
            self._prog["pct"] = round(pct, 2)
            el = time.time() - self._t0
            if 1.0 < pct < 100:
                self._prog["eta_s"] = round(el * (100 - pct) / pct)
        if history:
            self._prog["history"].append({k: (round(v, 5) if isinstance(v, float) else v) for k, v in history.items()})
            self._prog["history"] = self._prog["history"][-2000:]
            force = True
        self._prog["updated"] = time.time()
        now = time.monotonic()
        if force or now - self._last_write > 0.5:
            write_json_atomic(self.dir / "progress.json", self._prog)
            self._last_write = now

    def cancelled(self) -> bool:
        now = time.monotonic()
        if not self._cancelled and now - self._cancel_checked > 1.0:
            self._cancel_checked = now
            self._cancelled = (self.dir / "cancel").exists()
        return self._cancelled

    def done(self, result: dict) -> None:
        write_json_atomic(self.dir / "result.json", result)
        self.progress(force=True, phase="done", pct=100, eta_s=0)
        print("REZULTĀTS " + json.dumps(result, ensure_ascii=False, default=str)[:4000], flush=True)

    def fail(self, e: BaseException) -> None:
        msg = f"{type(e).__name__}: {e}"[:1000]
        traceback.print_exc()
        write_json_atomic(self.dir / "error.json", {"error": msg, "ts": time.time()})
        self.progress(force=True, phase="failed")

    def out_dir(self, name: str) -> Path:
        p = self.dir / name
        p.mkdir(parents=True, exist_ok=True)
        return p


def is_oom(e: BaseException) -> bool:
    s = str(e).lower()
    return type(e).__name__ in ("OutOfMemoryError",) or "out of memory" in s or "cudnn_status_alloc_failed" in s \
        or "cublas_status_alloc_failed" in s


def free_cuda() -> None:
    import gc
    gc.collect()
    with contextlib.suppress(Exception):
        import torch
        torch.cuda.empty_cache()


# ---------------------------------------------------------------- pašpārbaudes darbs + CLI
def _selftest(argv) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    ap.add_argument("--data-dir", required=True)
    a = ap.parse_args(argv)
    ctx = JobContext(a.job)
    try:
        secs = float(ctx.params.get("seconds", 0))
        info = {"python": sys.version.split()[0]}
        try:
            import torch
            info["cuda"] = bool(torch.cuda.is_available())
            if info["cuda"]:
                info["gpu"] = torch.cuda.get_device_name(0)
                free, total = torch.cuda.mem_get_info()
                info["gpu_free_mb"] = round(free / 2**20)
        except Exception as e:  # pragma: no cover
            info["torch_error"] = str(e)
        steps = max(1, int(secs * 4))
        for i in range(steps):
            if ctx.cancelled():
                print("atcelts", flush=True)
                return
            ctx.progress(phase="selftest", step=i + 1, steps=steps, pct=100 * (i + 1) / steps,
                         history={"step": i + 1, "value": float(i)} if i % 4 == 0 else None)
            if secs:
                time.sleep(secs / steps)
        if ctx.params.get("fail"):
            raise RuntimeError("pieprasīta kļūda (tests)")
        ctx.done(info)
    except Exception as e:
        ctx.fail(e)
        sys.exit(1)


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "selftest":
        return _selftest(argv[1:])
    ap = argparse.ArgumentParser(description="AI RADAR apmācības darbi")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="iesniegt darbu un (pēc izvēles) gaidīt")
    r.add_argument("type", choices=sorted(JOB_TYPES))
    r.add_argument("--data-dir", required=True)
    r.add_argument("--param", action="append", default=[], help="k=v")
    r.add_argument("--wait", action="store_true")
    r.add_argument("--user", default="cli")
    ls = sub.add_parser("list")
    ls.add_argument("--data-dir", required=True)
    cn = sub.add_parser("cancel", help="atcelt darbu (rindā – uzreiz, darbojošos – ar atcelšanas karogu)")
    cn.add_argument("job_id")
    cn.add_argument("--data-dir", required=True)
    cn.add_argument("--user", default="cli")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    runner = JobRunner()
    if a.cmd == "list":
        runner.configure(a.data_dir, start_thread=False)
        print(json.dumps(runner.list(), ensure_ascii=False, indent=1, default=str))
        return
    if a.cmd == "cancel":
        runner.configure(a.data_dir, start_thread=False)
        print(json.dumps(runner.cancel(a.job_id, a.user), ensure_ascii=False, indent=1, default=str))
        return
    params = {}
    for kv in a.param:
        k, _, v = kv.partition("=")
        params[k.strip()] = v.strip()
    spec = JOB_TYPES[a.type]["params"]
    for k, v in list(params.items()):
        if k in spec and spec[k][0] in (int, float, str):
            params[k] = spec[k][0](v)
    runner.configure(a.data_dir, start_thread=False)
    job = runner.submit(a.type, params, a.user)
    print(f"Darbs {job['id']} iesniegts", flush=True)
    if a.wait:
        st = runner.wait(job["id"], on_progress=lambda s, p: print(f"[{s['status']}] {json.dumps(p, ensure_ascii=False)}", flush=True))
        print(json.dumps({k: st.get(k) for k in ("id", "status", "error", "result", "exit_code")}, ensure_ascii=False,
                         indent=1, default=str))
        if st["status"] != "done":
            sys.exit(1)


if __name__ == "__main__":
    main()
