"""Modeļu reģistrs: <data>/models/registry.json.

Ieraksts: {id, kind, path, created, metrics, eval_hash, dataset_hash, parent, notes, status, evals}.
`kind` ∈ vehicle_detector | plate_detector | plate_ocr; `status` ∈ candidate | active | retired.
`evals` = {eval_hash: metrikas} – katrs modelis var būt novērtēts uz vairākām kopām; salīdzināšana
notiek TIKAI uz vienas un tās pašas atlikušās (held-out) kopas.

Aktivizēšana (`promote`) atļauta tikai tad, ja kandidāts pārspēj aktīvo modeli galvenajā metrikā
uz tās pašas novērtēšanas kopas; administrators var piespiest ar pamatojumu (auditēts). `rollback`
atjauno iepriekšējo aktīvo modeli. `version` pieaug pie katras aktīvā modeļa maiņas – darba
pavedieni to lēti pārbauda un pārlādē modeļus (karstā nomaiņa).
"""
from __future__ import annotations

import logging
import math
import os
import shutil
import threading
import time
import uuid
from pathlib import Path

from .common import (ROOT, StateFileError, file_lock, models_dir, read_state_json, safe_id, sha256_file,
                     write_json_atomic)

log = logging.getLogger("radar.training.registry")

KINDS = ("vehicle_detector", "plate_detector", "plate_ocr")
PRIMARY = {"vehicle_detector": "map50_95", "plate_detector": "map50_95", "plate_ocr": "seq_acc"}
MIN_DELTA = {"vehicle_detector": 0.002, "plate_detector": 0.002, "plate_ocr": 0.002}
BUILTINS = {
    "vehicle_detector": {"id": "builtin-yolo11s", "path": "yolo11s.pt",
                         "notes": "Ultralytics YOLO11s (COCO) – sākotnējais detektors"},
    "plate_detector": {"id": "builtin-fastalpr-det", "path": "fast-alpr:yolo-v9-t-384-license-plate-end2end",
                       "notes": "fast-alpr / open-image-models numuru detektors"},
    "plate_ocr": {"id": "builtin-fastalpr-ocr", "path": "fast-alpr:cct-s-v2-global-model",
                  "notes": "fast-plate-ocr globālais CCT-S modelis"},
}
MAX_EVENTS = 300


class PromotionError(Exception):
    pass


def _num(v) -> float | None:
    """Metrikas vērtība salīdzināšanai: tikai galīgs skaitlis, citādi None (= "nav labāks")."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v) if math.isfinite(v) else None


class Registry:
    def __init__(self):
        self.base: Path | None = None
        self._data: dict = {"version": 0, "models": [], "history": {}, "events": []}
        self._mtime = 0.0
        self._checked = 0.0
        self._lock = threading.RLock()

    # ---------------------------------------------------------------- ielāde / saglabāšana
    @property
    def path(self) -> Path:
        if self.base is None:
            raise RuntimeError("reģistrs nav konfigurēts")
        return models_dir(self.base) / "registry.json"

    def configure(self, data_dir) -> "Registry":
        with self._lock:
            self.base = Path(data_dir)
            models_dir(self.base).mkdir(parents=True, exist_ok=True)
            with file_lock(self.path):
                d = self._read()
                changed = False
                for kind, b in BUILTINS.items():
                    if not any(m["id"] == b["id"] for m in d["models"]):
                        d["models"].append({"id": b["id"], "kind": kind, "path": b["path"], "builtin": True,
                                            "created": time.time(), "metrics": {}, "evals": {}, "eval_hash": "",
                                            "dataset_hash": "", "parent": None, "notes": b["notes"],
                                            "status": "candidate"})
                        changed = True
                    if not any(m["kind"] == kind and m["status"] == "active" for m in d["models"]):
                        for m in d["models"]:
                            if m["id"] == b["id"]:
                                m["status"] = "active"
                                changed = True
                if changed:
                    self._write(d)
            self._load()
        return self

    def _read(self) -> dict:
        """Nav faila → tukšs reģistrs; bojāts → StateFileError (NEKAD nepārrakstām ar tikai iebūvētajiem)."""
        d = read_state_json(self.path, None)
        if d is None:
            d = {}
        if not isinstance(d, dict) or not isinstance(d.get("models", []), list):
            raise StateFileError("registry.json: negaidīta struktūra")
        d.setdefault("version", 0)
        d.setdefault("models", [])
        d.setdefault("history", {})
        d.setdefault("events", [])
        return d

    def _write(self, d: dict) -> None:
        write_json_atomic(self.path, d)

    def _load(self) -> None:
        try:
            mt = self.path.stat().st_mtime
        except OSError:
            mt = 0.0
        try:
            self._data = self._read()
        except StateFileError as e:   # paturam pēdējos derīgos datus; atkārtojam tikai pēc faila maiņas
            log.error("%s – paturu pēdējo derīgo reģistra stāvokli", e)
        self._mtime = mt
        self._checked = time.monotonic()

    def _maybe_reload(self, max_age: float = 2.0) -> None:
        if self.base is None:
            return
        now = time.monotonic()
        if now - self._checked < max_age:
            return
        self._checked = now
        try:
            mt = self.path.stat().st_mtime
        except OSError:
            return
        if mt != self._mtime:
            with self._lock:
                self._load()

    def _mutate(self, fn):
        """Atomiska lasīšana-maiņa-rakstīšana zem starpprocesu slēdzenes."""
        with self._lock, file_lock(self.path):
            d = self._read()
            res = fn(d)
            self._write(d)
            self._load()
            return res

    # ---------------------------------------------------------------- lasīšana
    @property
    def version(self) -> int:
        """Lēts (≤1 stat ik 2 s) – drīkst izsaukt katrā kadru cikla iterācijā."""
        self._maybe_reload()
        return int(self._data.get("version", 0))

    def entries(self, kind: str | None = None) -> list[dict]:
        self._maybe_reload()
        return [dict(m) for m in self._data["models"] if kind is None or m["kind"] == kind]

    def get(self, mid: str) -> dict | None:
        self._maybe_reload()
        for m in self._data["models"]:
            if m["id"] == mid:
                return dict(m)
        return None

    def active(self, kind: str) -> dict | None:
        self._maybe_reload()
        for m in self._data["models"]:
            if m["kind"] == kind and m["status"] == "active":
                return dict(m)
        return None

    def resolve_path(self, m: dict | None) -> str | None:
        if not m:
            return None
        p = str(m.get("path") or "")
        if p.startswith("fast-alpr:"):
            return p
        pp = Path(p)
        if not pp.is_absolute():
            for c in (models_dir(self.base) / p, ROOT / p):
                if c.exists():
                    return str(c)
            return str(ROOT / p)
        return str(pp)

    def active_path(self, kind: str) -> str | None:
        """Aktīvā modeļa ceļš (.pt / .onnx) vai 'fast-alpr:<modelis>' iebūvētajiem."""
        return self.resolve_path(self.active(kind))

    def events(self, limit: int = 50) -> list[dict]:
        self._maybe_reload()
        return list(self._data.get("events", []))[-limit:][::-1]

    # ---------------------------------------------------------------- reģistrēšana
    def register(self, kind: str, src_path, metrics: dict | None = None, eval_hash: str = "",
                 dataset_hash: str = "", parent: str | None = None, notes: str = "",
                 extra_files: list | None = None, user: str = "system") -> dict:
        """Kopē artefaktu uz <data>/models/<kind>/<id>/ un pievieno kā kandidātu."""
        if kind not in KINDS:
            raise ValueError(f"nezināms modeļa veids: {kind}")
        src = Path(src_path)
        if not src.is_file():
            raise FileNotFoundError(str(src))
        mid = f"{kind.split('_')[0]}-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
        dst_dir = models_dir(self.base) / kind / mid
        dst_dir.mkdir(parents=True, exist_ok=True)
        dst = dst_dir / src.name
        shutil.copy2(src, dst)
        for f in extra_files or []:
            f = Path(f)
            if f.is_file():
                shutil.copy2(f, dst_dir / f.name)
        rel = dst.relative_to(models_dir(self.base)).as_posix()
        entry = {"id": mid, "kind": kind, "path": rel, "created": time.time(), "sha256": sha256_file(dst),
                 "metrics": dict(metrics or {}), "eval_hash": eval_hash, "dataset_hash": dataset_hash,
                 "parent": parent, "notes": str(notes)[:2000], "status": "candidate",
                 "evals": {eval_hash: dict(metrics or {})} if eval_hash else {}}

        def fn(d):
            d["models"].append(entry)
            self._event(d, "register", mid, user, {"kind": kind, "metrics": metrics, "eval_hash": eval_hash})
        self._mutate(fn)
        log.info("Reģistrēts kandidāts %s (%s): %s", mid, kind, metrics)
        return dict(entry)

    def record_eval(self, mid: str, eval_hash: str, metrics: dict) -> None:
        """Saglabā modeļa (arī iebūvētā) novērtējumu konkrētajā novērtēšanas kopā."""
        def fn(d):
            for m in d["models"]:
                if m["id"] == mid:
                    key = PRIMARY.get(m["kind"])
                    if key and _num((metrics or {}).get(key)) is None:   # piem. kontroles kopā nav patieso iezīmju
                        raise ValueError(f"novērtējumam nav derīgas galvenās metrikas ({key}) – netiek saglabāts")
                    m.setdefault("evals", {})[eval_hash] = dict(metrics)
                    if m.get("builtin") and not m.get("eval_hash"):
                        m["metrics"], m["eval_hash"] = dict(metrics), eval_hash
                    return
            raise KeyError(mid)
        self._mutate(fn)

    def set_notes(self, mid: str, notes: str) -> None:
        def fn(d):
            for m in d["models"]:
                if m["id"] == mid:
                    m["notes"] = str(notes)[:2000]
                    return
            raise KeyError(mid)
        self._mutate(fn)

    # ---------------------------------------------------------------- salīdzināšana / aktivizēšana
    def compare(self, mid: str, eval_hash: str | None = None) -> dict:
        """Kandidāts pret aktīvo uz tās pašas novērtēšanas kopas (galvenā metrika)."""
        c = self.get(mid)
        if c is None:
            raise KeyError(mid)
        a = self.active(c["kind"])
        key = PRIMARY[c["kind"]]
        eh = eval_hash or c.get("eval_hash") or ""
        cm = (c.get("evals") or {}).get(eh) or (c["metrics"] if c.get("eval_hash") == eh else {})
        cv = _num(cm.get(key))   # None/NaN/inf → "nav metriku" (fail-closed)
        res = {"candidate": mid, "active": a["id"] if a else None, "metric": key, "eval_hash": eh,
               "candidate_value": cv, "active_value": None, "delta": None, "better": False, "reason": ""}
        if a is None:
            res["better"] = cv is not None
            res["reason"] = "nav aktīva modeļa" if res["better"] else "kandidātam nav metriku"
            return res
        if a["id"] == mid:
            res["reason"] = "jau aktīvs"
            return res
        am = (a.get("evals") or {}).get(eh)
        if cv is None:
            res["reason"] = "kandidātam nav metriku šajā novērtēšanas kopā"
            return res
        av = _num((am or {}).get(key))
        if av is None:
            res["reason"] = "aktīvais modelis nav novērtēts šajā novērtēšanas kopā"
            return res
        res["active_value"] = av
        res["delta"] = round(cv - av, 5)
        res["better"] = res["delta"] >= MIN_DELTA[c["kind"]]
        res["reason"] = "kandidāts labāks" if res["better"] else "kandidāts nav labāks par aktīvo"
        return res

    def promote(self, mid: str, user: str = "system", force: bool = False, reason: str = "",
                audit=None) -> dict:
        cmp = self.compare(mid)
        if cmp["reason"] == "jau aktīvs":
            raise PromotionError("modelis jau ir aktīvs")
        if not cmp["better"]:
            if not force:
                raise PromotionError(cmp["reason"])
            if len((reason or "").strip()) < 5:
                raise PromotionError("piespiedu aktivizēšanai jānorāda pamatojums (≥5 simboli)")
        c = self.get(mid)
        if c["status"] == "retired" and not force:
            raise PromotionError("atsaukts modelis – aktivizēšanai jāizmanto piespiedu režīms")
        if not c.get("builtin"):
            p = self.resolve_path(c)
            if not p or not Path(p).exists():
                raise PromotionError("modeļa fails nav atrasts")

        def fn(d):
            prev = None
            for m in d["models"]:
                if m["kind"] == c["kind"] and m["status"] == "active":
                    m["status"] = "retired"
                    prev = m["id"]
            for m in d["models"]:
                if m["id"] == mid:
                    m["status"] = "active"
                    m["promoted"] = time.time()
                    m["promoted_by"] = user
                    if force and not cmp["better"]:
                        m["forced_reason"] = reason
            if prev:
                d["history"].setdefault(c["kind"], []).append(prev)
                d["history"][c["kind"]] = d["history"][c["kind"]][-20:]
            d["version"] = int(d.get("version", 0)) + 1
            self._event(d, "promote", mid, user, {"previous": prev, "forced": bool(force and not cmp["better"]),
                                                   "reason": reason, "compare": cmp})
            return prev
        prev = self._mutate(fn)
        if audit:
            try:
                audit(user, "model.promote", mid, {"kind": c["kind"], "previous": prev, "forced": bool(force and not cmp["better"]),
                                                    "reason": reason, "delta": cmp.get("delta")})
            except Exception:  # pragma: no cover
                log.exception("audits neizdevās")
        log.info("Aktivizēts %s (%s), iepriekšējais %s", mid, c["kind"], prev)
        return {"active": mid, "previous": prev, "compare": cmp, "version": self.version}

    def rollback(self, kind: str, user: str = "system", audit=None) -> dict:
        if kind not in KINDS:
            raise ValueError("nezināms modeļa veids")

        def fn(d):
            hist = d["history"].get(kind) or []
            ids = {m["id"]: m for m in d["models"]}
            while hist and hist[-1] not in ids:
                hist.pop()
            if not hist:
                raise PromotionError("nav iepriekšējā modeļa, uz kuru atgriezties")
            prev = hist.pop()
            cur = None
            for m in d["models"]:
                if m["kind"] == kind and m["status"] == "active":
                    m["status"] = "retired"
                    m["rolled_back"] = time.time()
                    cur = m["id"]
            ids[prev]["status"] = "active"
            d["version"] = int(d.get("version", 0)) + 1
            self._event(d, "rollback", prev, user, {"from": cur})
            return cur, prev
        cur, prev = self._mutate(fn)
        if audit:
            try:
                audit(user, "model.rollback", prev, {"kind": kind, "from": cur})
            except Exception:  # pragma: no cover
                log.exception("audits neizdevās")
        return {"active": prev, "previous": cur, "version": self.version}

    def retire(self, mid: str, user: str = "system") -> None:
        def fn(d):
            for m in d["models"]:
                if m["id"] == mid:
                    if m["status"] == "active":
                        raise PromotionError("aktīvu modeli nevar atsaukt – izmantojiet atgriešanu (rollback)")
                    m["status"] = "retired"
                    self._event(d, "retire", mid, user, {})
                    return
            raise KeyError(mid)
        self._mutate(fn)

    @staticmethod
    def _event(d: dict, action: str, mid: str, user: str, details: dict) -> None:
        d["events"].append({"ts": time.time(), "action": action, "model": mid, "user": user, "details": details})
        d["events"] = d["events"][-MAX_EVENTS:]

    def public(self) -> dict:
        self._maybe_reload()
        return {"version": self._data.get("version", 0), "models": self.entries(),
                "active": {k: (self.active(k) or {}).get("id") for k in KINDS}, "primary_metric": PRIMARY}


def is_model_id(s: str) -> bool:
    try:
        return safe_id(s) == s
    except ValueError:
        return False


REGISTRY = Registry()


def configure_from_env() -> Registry:
    """Apakšprocesiem: datu direktorija no AIRADAR_DATA vai system.yaml."""
    if REGISTRY.base is None:
        base = os.environ.get("AIRADAR_DATA")
        if not base:
            from ..config import load_system
            base = load_system()["system"]["data_dir"]
        REGISTRY.configure(base)
    return REGISTRY
