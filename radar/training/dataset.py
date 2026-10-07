"""Apmācības datu kopa: indekss (SQLite), iezīmēšanas rinda pēc nenoteiktības, pārbaužu ieraksti,
glabāšanas termiņi/kvota un eksports uz Ultralytics YOLO (transportlīdzekļi; numura zīmes) un
OCR datu kopu. Sadale train/val notiek pa kamera+laika blokiem, lai blakus kadri nenonāktu abās
pusēs (noplūdes aizsardzība).

CLI (eksports apakšprocesā):  python -m radar.training.dataset --job <dir> --data-dir <dir>
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import threading
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import cv2
import numpy as np

from ..legal import plates as lvplates
from .common import (JOB_EXPORT_DIRS, TRAINING_DEFAULTS, VEHICLE_CLASSES, datasets_dir, detector_names,
                     hash_parts, is_safe_id, label_classes, read_json, safe_id, safe_join, training_dir,
                     write_json_atomic)

log = logging.getLogger("radar.training.dataset")
RIGA = ZoneInfo("Europe/Riga")

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,                 -- frame | plate
  camera TEXT NOT NULL, ts REAL NOT NULL, day TEXT NOT NULL,
  block TEXT NOT NULL, split TEXT NOT NULL,   -- train | val | gap
  path TEXT NOT NULL,                 -- attēls, relatīvi pret datasets/
  bytes INTEGER NOT NULL DEFAULT 0,
  w INTEGER, h INTEGER,
  priority REAL NOT NULL DEFAULT 0,   -- nenoteiktība 0..1 (iezīmēšanas rindas secība)
  reasons TEXT,                       -- JSON saraksts: low_conf, class_flip, ocr_disagree, night, rare...
  classes TEXT,                       -- JSON {klase: skaits} (pārbaudītās, ja ir, citādi pseido)
  plate_text TEXT, plate_conf REAL,
  phash TEXT, source TEXT,
  status TEXT NOT NULL DEFAULT 'new', -- new | skipped | accepted | corrected | rejected
  labels TEXT,                        -- pārbaudītās iezīmes (JSON)
  verified_by TEXT, verified_at REAL,
  lock_user TEXT, lock_until REAL,
  created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_i_queue ON items(kind, status, priority);
CREATE INDEX IF NOT EXISTS ix_i_cam ON items(camera, ts);
CREATE INDEX IF NOT EXISTS ix_i_ts ON items(ts);
CREATE TABLE IF NOT EXISTS verifications (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  item_id INTEGER NOT NULL, ts REAL NOT NULL, username TEXT, action TEXT, labels TEXT, note TEXT
);
CREATE INDEX IF NOT EXISTS ix_ver_item ON verifications(item_id);
"""

VERIFIED = ("accepted", "corrected")
ACTIONS = ("accept", "correct", "reject")
_PLATE_TEXT = re.compile(r"^[A-Z0-9]{1,10}$")


def assign_split(group: str, ts: float, block_s: float, val_fraction: float, guard_s: float) -> tuple[str, str]:
    """Bloku sadale: katrs round(1/val_fraction)-ais bloks ir val (fāze atkarīga no kameras), tāpēc val
    aptver visas diennakts stundas; val kadri bloka malās (guard_s) → 'gap' (netiek izmantoti)."""
    block_s = max(1.0, float(block_s))
    bi = int(ts // block_s)
    block = f"{group}:{bi}"
    period = max(2, int(round(1.0 / max(0.01, min(0.5, float(val_fraction))))))
    phase = int(hashlib.sha1(group.encode()).hexdigest()[:8], 16) % period
    split = "val" if (bi + phase) % period == 0 else "train"
    pos = ts - bi * block_s
    if split == "val" and (pos < guard_s or pos > block_s - guard_s):
        split = "gap"
    return block, split


def norm_box(b, w, h) -> list[float]:
    x1, y1, x2, y2 = [float(v) for v in b]
    return [max(0.0, min(1.0, x1 / w)), max(0.0, min(1.0, y1 / h)),
            max(0.0, min(1.0, x2 / w)), max(0.0, min(1.0, y2 / h))]


def validate_boxes(boxes, allowed: list[str]) -> list[dict]:
    """Pārbauda iezīmētāja iesniegtos rāmjus: [{cls, box:[x1,y1,x2,y2] normalizēti}]."""
    if not isinstance(boxes, list) or len(boxes) > 500:
        raise ValueError("nederīgs rāmju saraksts")
    out = []
    for b in boxes:
        if not isinstance(b, dict):
            raise ValueError("nederīgs rāmis")
        cls = str(b.get("cls", ""))
        if cls not in allowed:
            raise ValueError(f"nezināma klase: {cls[:20]}")
        bx = b.get("box")
        if not isinstance(bx, (list, tuple)) or len(bx) != 4:
            raise ValueError("rāmim vajag 4 koordinātas")
        x1, y1, x2, y2 = [float(v) for v in bx]
        if not all(np.isfinite([x1, y1, x2, y2])):
            raise ValueError("nederīgas koordinātas")
        x1, x2 = sorted((max(0.0, min(1.0, x1)), max(0.0, min(1.0, x2))))
        y1, y2 = sorted((max(0.0, min(1.0, y1)), max(0.0, min(1.0, y2))))
        if x2 - x1 < 1e-3 or y2 - y1 < 1e-3:
            continue  # nulles laukuma rāmji tiek ignorēti
        out.append({"cls": cls, "box": [round(x1, 5), round(y1, 5), round(x2, 5), round(y2, 5)]})
    return out


def clean_text(t: str) -> str:
    return lvplates.clean(t or "")


class DatasetStore:
    """Datu kopas indekss. Viens objekts uz procesu; metodes ir pavedienu drošas."""

    def __init__(self, base, tcfg: dict | None = None):
        self.base = Path(base)
        self.root = datasets_dir(base)
        self.root.mkdir(parents=True, exist_ok=True)
        self.tcfg = {**TRAINING_DEFAULTS, **(tcfg or {})}
        self.conn = sqlite3.connect(str(self.root / "dataset.db"), check_same_thread=False, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.execute("PRAGMA secure_delete=ON")   # dzēstie personas dati tiek pārrakstīti ar nullēm
        self.conn.executescript(SCHEMA)
        self.lock = threading.RLock()

    def close(self):
        with self.lock:
            self.conn.close()

    # ---------------- zemā līmeņa
    def q(self, sql: str, args=()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def x(self, sql: str, args=()) -> sqlite3.Cursor:
        with self.lock:
            cur = self.conn.execute(sql, args)
            self.conn.commit()
            return cur

    @staticmethod
    def _decode(r: dict | None) -> dict | None:
        if r is None:
            return None
        for k in ("reasons", "classes", "labels"):
            if r.get(k):
                try:
                    r[k] = json.loads(r[k])
                except ValueError:
                    r[k] = None
        return r

    # ---------------- ieraksti
    def group_of(self, camera: str) -> str:
        return str((self.tcfg.get("camera_groups") or {}).get(camera, camera))

    def add_item(self, *, kind: str, camera: str, ts: float, path: str, nbytes: int, w: int, h: int,
                 priority: float = 0.0, reasons=None, classes=None, plate_text: str | None = None,
                 plate_conf: float | None = None, phash: str | None = None, source: str = "live",
                 split_cfg: dict | None = None) -> int:
        sc = {**self.tcfg, **(split_cfg or {})}
        block, split = assign_split(self.group_of(camera), ts, sc["split_block_s"], sc["val_fraction"],
                                    sc["split_guard_s"])
        day = datetime.fromtimestamp(ts, RIGA).strftime("%Y-%m-%d")
        cur = self.x("INSERT INTO items (kind,camera,ts,day,block,split,path,bytes,w,h,priority,reasons,classes,"
                     "plate_text,plate_conf,phash,source,status,created) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (kind, camera, ts, day, block, split, path, int(nbytes), w, h, float(priority),
                      json.dumps(reasons or []), json.dumps(classes or {}), plate_text, plate_conf, phash,
                      source, "new", time.time()))
        return int(cur.lastrowid)

    def item(self, iid: int) -> dict | None:
        r = self.q("SELECT * FROM items WHERE id=?", (int(iid),))
        return self._decode(r[0]) if r else None

    def abs_path(self, rel: str) -> Path:
        return safe_join(self.root, rel)

    def meta(self, it: dict) -> dict:
        return read_json(self.abs_path(it["path"]).with_suffix(".json"), {}) or {}

    def plate_crop_path(self, it: dict) -> Path:
        p = self.abs_path(it["path"])
        return p.with_name(p.stem + "_plate.png")

    def view(self, it: dict) -> dict:
        """Ieraksts saskarnei: pseidoiezīmes un pārbaudītās iezīmes normalizētās koordinātās."""
        m = self.meta(it)
        w, h = it.get("w") or m.get("w") or 1, it.get("h") or m.get("h") or 1
        out = {k: it.get(k) for k in ("id", "kind", "camera", "ts", "day", "split", "w", "h", "priority",
                                      "reasons", "status", "labels", "verified_by", "verified_at",
                                      "plate_text", "plate_conf", "source")}
        if it["kind"] == "frame":
            out["pseudo"] = {"boxes": [{"cls": b["cls"], "conf": round(float(b.get("conf", 0)), 3),
                                        "track_id": b.get("track_id"), "box": norm_box(b["xyxy"], w, h)}
                                       for b in m.get("boxes", [])]}
        else:
            pb = m.get("plate_box")
            out["pseudo"] = {"text": m.get("pseudo_text") or it.get("plate_text") or "",
                             "conf": it.get("plate_conf"),
                             "box": norm_box(pb, w, h) if pb else None,
                             "reads": m.get("reads", []), "voted": m.get("voted")}
        return out

    # ---------------- iezīmēšanas rinda
    def next_item(self, user: str, kind: str = "frame", camera: str | None = None, lock_s: float = 300.0,
                  exclude: list[int] | None = None) -> dict | None:
        now = time.time()
        with self.lock:
            nval = self.q("SELECT COUNT(*) n FROM items WHERE kind=? AND split='val' AND status IN ('accepted','corrected')",
                          (kind,))[0]["n"]
            prefer_val = 1 if nval < int(self.tcfg.get("eval_min_verified", 50)) else 0
            sql = ("SELECT * FROM items WHERE kind=? AND status IN ('new','skipped') "
                   "AND (lock_until IS NULL OR lock_until<? OR lock_user=?)")
            args: list = [kind, now, user]
            if camera:
                sql += " AND camera=?"
                args.append(camera)
            ex = [int(i) for i in (exclude or [])][:200]
            if ex:
                sql += f" AND id NOT IN ({','.join('?' * len(ex))})"
                args += ex
            sql += (" ORDER BY CASE WHEN status='skipped' THEN 1 ELSE 0 END, "
                    "CASE WHEN ?=1 AND split='val' THEN 0 ELSE 1 END, priority DESC, ts DESC LIMIT 1")
            args.append(prefer_val)
            r = self.q(sql, tuple(args))
            if not r:
                return None
            it = self._decode(r[0])
            self.x("UPDATE items SET lock_user=?, lock_until=? WHERE id=?", (user, now + lock_s, it["id"]))
            return it

    def submit(self, iid: int, user: str, action: str, boxes=None, plate_text: str | None = None,
               plate_box=None, foreign: bool = False, note: str = "") -> dict:
        if action not in ACTIONS:
            raise ValueError("nederīga darbība")
        with self.lock:
            it = self.item(iid)
            if it is None:
                raise KeyError(iid)
            if it.get("lock_user") and it["lock_user"] != user and (it.get("lock_until") or 0) > time.time():
                raise PermissionError("ierakstu pašlaik pārbauda cits lietotājs")
            labels = None
            classes = it.get("classes") or {}
            plate_txt = it.get("plate_text")
            m = self.meta(it)
            if action == "reject":
                status = "rejected"
            elif it["kind"] == "frame":
                allowed = label_classes(self.tcfg)
                if action == "accept":
                    w, h = it["w"] or 1, it["h"] or 1
                    bx = [{"cls": b["cls"], "box": norm_box(b["xyxy"], w, h)} for b in m.get("boxes", [])
                          if b["cls"] in allowed]
                    labels = {"boxes": validate_boxes(bx, allowed)}
                    status = "accepted"
                else:
                    labels = {"boxes": validate_boxes(boxes or [], allowed)}
                    status = "corrected"
                classes = dict(Counter(b["cls"] for b in labels["boxes"]))
            else:  # plate
                pb = None
                if plate_box is not None:
                    pb = validate_boxes([{"cls": "plate", "box": plate_box}], ["plate"])
                    pb = pb[0]["box"] if pb else None
                elif m.get("plate_box"):
                    pb = norm_box(m["plate_box"], it["w"] or 1, it["h"] or 1)
                if action == "accept":
                    txt = clean_text(m.get("pseudo_text") or it.get("plate_text") or "")
                    status = "accepted"
                else:
                    txt = clean_text(plate_text or "")
                    status = "corrected"
                if not _PLATE_TEXT.match(txt):
                    raise ValueError("numura tekstam jābūt 1–10 simboliem A–Z, 0–9")
                p = lvplates.parse(txt)
                if not foreign and not p.valid:
                    raise ValueError("teksts neatbilst Latvijas numura formātam (atzīmējiet 'ārvalstu')")
                labels = {"text": txt, "box": pb, "foreign": bool(foreign), "lv_kind": p.kind if p.valid else None}
                plate_txt = txt
            now = time.time()
            self.x("UPDATE items SET status=?, labels=?, classes=?, plate_text=?, verified_by=?, verified_at=?, "
                   "lock_user=NULL, lock_until=NULL WHERE id=?",
                   (status, json.dumps(labels) if labels is not None else None, json.dumps(classes), plate_txt,
                    user, now, int(iid)))
            self.x("INSERT INTO verifications (item_id,ts,username,action,labels,note) VALUES (?,?,?,?,?,?)",
                   (int(iid), now, user, action, json.dumps(labels) if labels is not None else None,
                    (note or "")[:500]))
            return self.item(iid)

    def skip(self, iid: int, user: str) -> None:
        self.x("UPDATE items SET status=CASE WHEN status IN ('new','skipped') THEN 'skipped' ELSE status END, "
               "lock_user=NULL, lock_until=NULL WHERE id=?", (int(iid),))
        self.x("INSERT INTO verifications (item_id,ts,username,action) VALUES (?,?,?,?)",
               (int(iid), time.time(), user, "skip"))

    def history(self, iid: int) -> list[dict]:
        return self.q("SELECT ts,username,action,labels,note FROM verifications WHERE item_id=? ORDER BY id",
                      (int(iid),))

    def list_items(self, kind: str | None = None, status: str | None = None, camera: str | None = None,
                   split: str | None = None, limit: int = 100, offset: int = 0) -> list[dict]:
        sql, args = "SELECT * FROM items WHERE 1=1", []
        for col, v in (("kind", kind), ("status", status), ("camera", camera), ("split", split)):
            if v:
                sql += f" AND {col}=?"
                args.append(v)
        sql += " ORDER BY ts DESC LIMIT ? OFFSET ?"
        args += [max(1, min(int(limit), 500)), max(0, int(offset))]
        return [self._decode(r) for r in self.q(sql, tuple(args))]

    # ---------------- statistika
    def class_counts(self) -> Counter:
        c: Counter = Counter()
        for r in self.q("SELECT classes FROM items WHERE kind='frame' AND status!='rejected'"):
            try:
                c.update(json.loads(r["classes"] or "{}"))
            except ValueError:
                pass
        return c

    def total_bytes(self) -> int:
        return int(self.q("SELECT COALESCE(SUM(bytes),0) b FROM items")[0]["b"])

    def stats(self) -> dict:
        by_cam: dict = defaultdict(lambda: {"frames": 0, "plates": 0, "verified": 0, "rejected": 0,
                                            "bytes": 0, "last_ts": None})
        for r in self.q("SELECT camera, kind, status, COUNT(*) n, SUM(bytes) b, MAX(ts) t FROM items "
                        "GROUP BY camera, kind, status"):
            c = by_cam[r["camera"]]
            c["frames" if r["kind"] == "frame" else "plates"] += r["n"]
            if r["status"] in VERIFIED:
                c["verified"] += r["n"]
            if r["status"] == "rejected":
                c["rejected"] += r["n"]
            c["bytes"] += r["b"] or 0
            c["last_ts"] = max(c["last_ts"] or 0, r["t"] or 0)
        by_status = {f'{r["kind"]}:{r["status"]}': r["n"] for r in
                     self.q("SELECT kind, status, COUNT(*) n FROM items GROUP BY kind, status")}
        by_day = self.q("SELECT day, kind, COUNT(*) n FROM items GROUP BY day, kind ORDER BY day DESC LIMIT 120")
        by_split = {f'{r["kind"]}:{r["split"]}': r["n"] for r in
                    self.q("SELECT kind, split, COUNT(*) n FROM items WHERE status!='rejected' GROUP BY kind, split")}
        ver_val = {r["kind"]: r["n"] for r in self.q(
            "SELECT kind, COUNT(*) n FROM items WHERE split='val' AND status IN ('accepted','corrected') GROUP BY kind")}
        reasons: Counter = Counter()
        for r in self.q("SELECT reasons FROM items WHERE status IN ('new','skipped')"):
            try:
                reasons.update(json.loads(r["reasons"] or "[]"))
            except ValueError:
                pass
        total = self.total_bytes()
        try:
            du = shutil.disk_usage(self.root)
            free = du.free
        except OSError:
            free = None
        return {"cameras": dict(by_cam), "classes": dict(self.class_counts()), "by_status": by_status,
                "by_day": by_day, "by_split": by_split, "verified_val": ver_val,
                "queue_reasons": dict(reasons), "bytes": total,
                "quota_bytes": int(float(self.tcfg.get("quota_gb", 20)) * 1e9), "disk_free": free}

    # ---------------- glabāšana
    def delete_item(self, it: dict) -> None:
        try:
            p = self.abs_path(it["path"])
            for f in (p, p.with_suffix(".json"), p.with_name(p.stem + "_plate.png")):
                try:
                    f.unlink()
                except FileNotFoundError:
                    pass
        except ValueError:
            pass
        with self.lock, self.conn:   # viena transakcija: arī pārbaužu vēsture (numura teksts, lietotājs, piezīme)
            self.conn.execute("DELETE FROM verifications WHERE item_id=?", (it["id"],))
            self.conn.execute("DELETE FROM items WHERE id=?", (it["id"],))

    def evict_to_quota(self, quota_bytes: int) -> int:
        """Pārsniedzot kvotu, dzēš vecākos ierakstus: vispirms nepārbaudītos, tad pārbaudītos."""
        total = self.total_bytes()
        n = 0
        if total <= quota_bytes:
            return 0
        for cond in ("status NOT IN ('accepted','corrected')", "status IN ('accepted','corrected')"):
            while total > quota_bytes:
                rows = self.q(f"SELECT id, path, bytes FROM items WHERE {cond} ORDER BY ts ASC LIMIT 200")
                if not rows:
                    break
                for r in rows:
                    self.delete_item(r)
                    total -= r["bytes"] or 0
                    n += 1
                    if total <= quota_bytes:
                        break
        return n

    def purge_retention(self, days_unverified: float, days_verified: float, now: float | None = None) -> int:
        now = now or time.time()
        n = 0
        for cond, days in (("status NOT IN ('accepted','corrected')", days_unverified),
                           ("status IN ('accepted','corrected')", days_verified)):
            if not days or days <= 0:
                continue
            for r in self.q(f"SELECT id, path, bytes FROM items WHERE {cond} AND ts<?", (now - days * 86400,)):
                self.delete_item(r)
                n += 1
        # agrākās versijas atstāja pārbaužu ierakstus bez ieraksta – tos arī dzēšam
        self.x("DELETE FROM verifications WHERE item_id NOT IN (SELECT id FROM items)")
        if n:
            self._prune_empty_dirs()
        return n

    def purge_exports(self, days: float, now: float | None = None) -> int:
        """Eksporti (training/exports/<id>, darbu dataset|export|ocr_export) satur attēlu kopijas/cietās
        saites un numuru tekstus – pēc termiņa dzēšam. Aktīvu darbu eksportus neaiztiekam."""
        if not days or days <= 0:
            return 0
        now = now or time.time()
        tdir = training_dir(self.base)
        cands = []
        if (tdir / "exports").is_dir():
            cands += [(p, p.name) for p in (tdir / "exports").iterdir() if p.is_dir()]
        if (tdir / "jobs").is_dir():
            for jd in (tdir / "jobs").iterdir():
                cands += [(jd / n, jd.name) for n in JOB_EXPORT_DIRS if (jd / n).is_dir()]
        n = 0
        for p, jid in cands:
            try:
                if now - p.stat().st_mtime < days * 86400:
                    continue
            except OSError:
                continue
            j = read_json(tdir / "jobs" / jid / "job.json", None) if is_safe_id(jid) else None
            if isinstance(j, dict) and j.get("status") in ("queued", "running", "cancelling"):
                continue
            shutil.rmtree(p, ignore_errors=True)
            n += 1
        return n

    def _prune_empty_dirs(self):
        raw = self.root / "raw"
        if not raw.exists():
            return
        for d in sorted(raw.glob("*/*"), reverse=True):
            try:
                if d.is_dir() and not any(d.iterdir()):
                    d.rmdir()
            except OSError:
                pass

    # ================================================================ eksports
    def _frame_labels(self, it: dict, min_conf: float, names_idx: dict) -> tuple[list, list, str]:
        """→ (YOLO rindas [cls cx cy w h], maskējamie neskaidrie rāmji px, iezīmju avots)."""
        w, h = it["w"] or 1, it["h"] or 1
        lines, mask = [], []
        allowed = set(label_classes(self.tcfg))
        if it["status"] in VERIFIED and it.get("labels"):
            src = "verified"
            boxes = [(b["cls"], b["box"]) for b in it["labels"].get("boxes", [])]
        else:
            src = "pseudo"
            boxes = []
            for b in self.meta(it).get("boxes", []):
                nb = norm_box(b["xyxy"], w, h)
                if b["cls"] not in allowed:
                    continue
                if float(b.get("conf", 0)) >= min_conf:
                    boxes.append((b["cls"], nb))
                else:
                    mask.append(b["xyxy"])
        for cls, (x1, y1, x2, y2) in boxes:
            if cls not in names_idx or x2 - x1 <= 0 or y2 - y1 <= 0:
                continue
            lines.append(f"{names_idx[cls]} {(x1 + x2) / 2:.6f} {(y1 + y2) / 2:.6f} {x2 - x1:.6f} {y2 - y1:.6f}")
        return lines, mask, src

    @staticmethod
    def _place(src: Path, dst: Path, img: np.ndarray | None = None) -> None:
        dst.parent.mkdir(parents=True, exist_ok=True)
        if img is not None:
            cv2.imwrite(str(dst), img, [cv2.IMWRITE_JPEG_QUALITY, 95])
            return
        try:
            if dst.exists():
                dst.unlink()
            os.link(src, dst)
        except OSError:
            shutil.copy2(src, dst)

    def _eval_items(self, kind: str) -> tuple[list[dict], str]:
        """Kontroles kopa: pārbaudītie val ieraksti, ja to ir pietiekami; citādi visi val (pseido)."""
        val = [self._decode(r) for r in self.q(
            "SELECT * FROM items WHERE kind=? AND split='val' AND status!='rejected' ORDER BY id", (kind,))]
        ver = [r for r in val if r["status"] in VERIFIED]
        if len(ver) >= int(self.tcfg.get("eval_min_verified", 50)):
            return ver, "verified"
        return val, "pseudo"

    def export_detector(self, out_dir, include_unverified: bool = True, min_conf: float | None = None,
                        mask_ambiguous: bool = True) -> dict:
        """Transportlīdzekļu detektora datu kopa (COCO-80 indeksācija + papildu klases)."""
        out = Path(out_dir)
        if out.exists():
            shutil.rmtree(out)
        min_conf = float(self.tcfg["pseudo_min_conf"] if min_conf is None else min_conf)
        names = detector_names(self.tcfg)
        idx = {n: i for i, n in enumerate(names)}
        train = [self._decode(r) for r in self.q(
            "SELECT * FROM items WHERE kind='frame' AND split='train' AND status!='rejected' ORDER BY id")]
        if not include_unverified:
            train = [r for r in train if r["status"] in VERIFIED]
        val, eval_kind = self._eval_items("frame")
        stats = {"train": 0, "val": 0, "boxes": Counter(), "verified": 0, "pseudo": 0, "masked": 0}
        hparts, eparts = [], []
        for split, rows in (("train", train), ("val", val)):
            for it in rows:
                src = self.abs_path(it["path"])
                if not src.exists():
                    continue
                lines, mask, lsrc = self._frame_labels(it, min_conf, idx)
                img = None
                if mask and mask_ambiguous and split == "train":
                    img = cv2.imread(str(src))
                    if img is not None:
                        for x1, y1, x2, y2 in mask:  # neskaidri apgabali → neitrāli pelēks (nav ne + ne −)
                            img[max(0, int(y1)):int(y2), max(0, int(x1)):int(x2)] = 114
                        stats["masked"] += len(mask)
                name = f"{safe_id(it['camera'])}_{it['id']}"   # kameras ID nav uzticams faila vārds
                self._place(src, out / "images" / split / f"{name}.jpg", img)
                lab = "\n".join(lines)
                (out / "labels" / split).mkdir(parents=True, exist_ok=True)
                (out / "labels" / split / f"{name}.txt").write_text(lab + ("\n" if lab else ""), encoding="utf-8")
                stats[split] += 1
                stats[lsrc] += 1
                for ln in lines:
                    stats["boxes"][names[int(ln.split()[0])]] += 1
                part = (it["id"], split, hashlib.sha1(lab.encode()).hexdigest())
                hparts.append(part)
                if split == "val":
                    eparts.append(part)
        yaml_path = out / "data.yaml"
        import yaml
        with open(yaml_path, "w", encoding="utf-8") as f:
            yaml.safe_dump({"path": str(out), "train": "images/train", "val": "images/val",
                            "names": {i: n for i, n in enumerate(names)}}, f, allow_unicode=True, sort_keys=False)
        res = {"yaml": str(yaml_path), "dir": str(out), "train": stats["train"], "val": stats["val"],
               "boxes": dict(stats["boxes"]), "verified": stats["verified"], "pseudo": stats["pseudo"],
               "masked_ambiguous": stats["masked"], "eval_kind": eval_kind,
               "dataset_hash": hash_parts(sorted(hparts))[:16], "eval_hash": "veh-" + hash_parts(sorted(eparts))[:16],
               "classes": [n for n in names if n in label_classes(self.tcfg)]}
        write_json_atomic(out / "export.json", res)
        return res

    def _plate_rows(self, split: str, include_unverified: bool) -> list[dict]:
        rows = [self._decode(r) for r in self.q(
            "SELECT * FROM items WHERE kind='plate' AND split=? AND status!='rejected' ORDER BY id", (split,))]
        if not include_unverified:
            rows = [r for r in rows if r["status"] in VERIFIED]
        return rows

    def _plate_box_px(self, it: dict) -> list[float] | None:
        w, h = it["w"] or 1, it["h"] or 1
        lab = it.get("labels") or {}
        if it["status"] in VERIFIED and lab.get("box"):
            x1, y1, x2, y2 = lab["box"]
            return [x1 * w, y1 * h, x2 * w, y2 * h]
        pb = self.meta(it).get("plate_box")
        return [float(v) for v in pb] if pb else None

    def export_plates(self, out_dir, include_unverified: bool = True, synth_composites: int = 0,
                      seed: int = 0) -> dict:
        """Numura zīmju detektora datu kopa (1 klase 'plate') no transportlīdzekļu izgriezumiem.
        Pēc izvēles pievieno sintētiskus LV numurus, ievietotus reālos izgriezumos (tikai train)."""
        out = Path(out_dir)
        if out.exists():
            shutil.rmtree(out)
        stats = Counter()
        hparts, eparts = [], []
        train_rows = self._plate_rows("train", include_unverified)
        val_rows, eval_kind = self._eval_items("plate")
        for split, rows in (("train", train_rows), ("val", val_rows)):
            for it in rows:
                src = self.abs_path(it["path"])
                pb = self._plate_box_px(it)
                if not src.exists() or not pb:
                    continue
                w, h = it["w"] or 1, it["h"] or 1
                x1, y1, x2, y2 = pb
                lab = f"0 {(x1 + x2) / 2 / w:.6f} {(y1 + y2) / 2 / h:.6f} {(x2 - x1) / w:.6f} {(y2 - y1) / h:.6f}"
                name = f"{safe_id(it['camera'])}_{it['id']}"
                self._place(src, out / "images" / split / f"{name}.jpg")
                (out / "labels" / split).mkdir(parents=True, exist_ok=True)
                (out / "labels" / split / f"{name}.txt").write_text(lab + "\n", encoding="utf-8")
                stats[split] += 1
                part = (it["id"], split, lab)
                hparts.append(part)
                if split == "val":
                    eparts.append(part)
        if synth_composites and train_rows:
            from . import synth
            rng = np.random.default_rng(seed)
            gen = synth.PlateGenerator(seed=seed)
            n = 0
            for k in range(int(synth_composites) * 3):
                if n >= synth_composites:
                    break
                it = train_rows[int(rng.integers(len(train_rows)))]
                pb = self._plate_box_px(it)
                img = cv2.imread(str(self.abs_path(it["path"])))
                if img is None or not pb:
                    continue
                text, kind = gen.random_text()
                comp, box = synth.composite(img, pb, gen.render(text, kind), rng)
                if comp is None:
                    continue
                hh, ww = comp.shape[:2]
                x1, y1, x2, y2 = box
                lab = f"0 {(x1 + x2) / 2 / ww:.6f} {(y1 + y2) / 2 / hh:.6f} {(x2 - x1) / ww:.6f} {(y2 - y1) / hh:.6f}"
                name = f"synth_{k:05d}"
                self._place(Path(), out / "images" / "train" / f"{name}.jpg", comp)
                (out / "labels" / "train" / f"{name}.txt").write_text(lab + "\n", encoding="utf-8")
                stats["synth"] += 1
                n += 1
            hparts.append(("synth", synth_composites, seed, synth.GENERATOR_VERSION))
        import yaml
        with open(out / "data.yaml", "w", encoding="utf-8") as f:
            yaml.safe_dump({"path": str(out), "train": "images/train", "val": "images/val", "names": {0: "plate"}},
                           f, sort_keys=False)
        res = {"yaml": str(out / "data.yaml"), "dir": str(out), "train": stats["train"] + stats["synth"],
               "real_train": stats["train"], "synth_train": stats["synth"], "val": stats["val"],
               "eval_kind": eval_kind, "dataset_hash": hash_parts(sorted(map(str, hparts)))[:16],
               "eval_hash": "pld-" + hash_parts(sorted(map(str, eparts)))[:16]}
        write_json_atomic(out / "export.json", res)
        return res

    def ocr_text(self, it: dict) -> tuple[str | None, str]:
        """OCR mērķa teksts: pārbaudīts vai uzticama pseidoiezīme (lasījums sakrīt ar balsojumu)."""
        if it["status"] in VERIFIED and it.get("labels"):
            return clean_text(it["labels"].get("text") or "") or None, "verified"
        m = self.meta(it)
        txt = clean_text(m.get("pseudo_text") or "")
        conf = float(m.get("pseudo_conf") or 0)
        if txt and conf >= float(self.tcfg["ocr_pseudo_min_conf"]) and 2 <= len(txt) <= 10:
            return txt, "pseudo"
        return None, "none"

    def export_ocr(self, out_dir, include_unverified: bool = True) -> dict:
        """OCR datu kopa: numura izgriezumi + teksts (labels.tsv: fails, teksts, avots, kamera)."""
        out = Path(out_dir)
        if out.exists():
            shutil.rmtree(out)
        stats = Counter()
        eparts = []
        for split in ("train", "val"):
            (out / split).mkdir(parents=True, exist_ok=True)
            lines = []
            for it in self._plate_rows(split, include_unverified):
                txt, src = self.ocr_text(it)
                pc = self.plate_crop_path(it)
                if not txt or not pc.exists():
                    continue
                cam = safe_id(it["camera"])   # arī TSV kolonnā (bez tabulācijām/rindu beigām)
                name = f"{cam}_{it['id']}.png"
                self._place(pc, out / split / name)
                lines.append(f"{name}\t{txt}\t{src}\t{cam}")
                stats[f"{split}_{src}"] += 1
                if split == "val":
                    eparts.append((it["id"], txt))
            (out / split / "labels.tsv").write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
            stats[split] = len(lines)
        res = {"dir": str(out), **dict(stats), "eval_hash": "ocr-real-" + hash_parts(sorted(map(str, eparts)))[:16]}
        write_json_atomic(out / "export.json", res)
        return res


def read_ocr_split(d) -> list[tuple[Path, str, str]]:
    """labels.tsv → [(attēla ceļš, teksts, avots)]."""
    d = Path(d)
    out = []
    p = d / "labels.tsv"
    if not p.exists():
        return out
    for ln in p.read_text(encoding="utf-8").splitlines():
        parts = ln.split("\t")
        if len(parts) >= 2 and parts[1]:
            out.append((d / parts[0], parts[1], parts[2] if len(parts) > 2 else ""))
    return out


# ---------------------------------------------------------------- CLI (darbs export_dataset)
def main(argv=None):
    from .jobs import JobContext
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    ap.add_argument("--data-dir", required=True)
    a = ap.parse_args(argv)
    ctx = JobContext(a.job)
    try:
        p = ctx.params
        store = DatasetStore(a.data_dir, ctx.training_cfg())
        base = Path(a.data_dir) / "training" / "exports" / ctx.job_id
        ctx.progress(phase="export", pct=5)
        res = {"vehicles": store.export_detector(base / "vehicles", bool(p.get("include_unverified", True)))}
        ctx.progress(phase="export", pct=40)
        res["plates"] = store.export_plates(base / "plates", bool(p.get("include_unverified", True)),
                                            int(p.get("synth_composites", 0)))
        ctx.progress(phase="export", pct=80)
        res["ocr"] = store.export_ocr(base / "ocr", bool(p.get("include_unverified", True)))
        ctx.done(res)
    except Exception as e:  # pragma: no cover
        ctx.fail(e)
        raise


if __name__ == "__main__":
    main()
