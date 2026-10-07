"""Datu glabātuve (SQLite WAL). Pārkāpumi, caurbraucieni (pseidonimizēti), trauksmes,
satiksmes statistika, audita žurnāls, lietotāji."""
from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS violations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  uid TEXT UNIQUE NOT NULL,
  camera_id TEXT NOT NULL,
  type TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'review',
  ts REAL NOT NULL,
  plate TEXT, plate_display TEXT, plate_conf REAL, plate_kind TEXT,
  vclass TEXT, color TEXT,
  measured TEXT, sanction TEXT, registry TEXT, flags TEXT,
  evidence_dir TEXT, manifest_hash TEXT, prev_hash TEXT, record_hash TEXT, signature TEXT,
  reviewer TEXT, reviewed_at REAL, review_note TEXT,
  reviewer2 TEXT, reviewed2_at REAL,
  sent_at REAL, created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_v_ts ON violations(ts);
CREATE INDEX IF NOT EXISTS ix_v_status ON violations(status);
CREATE INDEX IF NOT EXISTS ix_v_plate ON violations(plate);

CREATE TABLE IF NOT EXISTS passages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  camera_id TEXT NOT NULL, track_id INTEGER, ts REAL NOT NULL,
  plate_hash TEXT, plate_conf REAL, vclass TEXT, color TEXT,
  speed_kmh REAL, speed_sigma REAL, lane TEXT, evidence TEXT,
  expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_p_hash ON passages(plate_hash, camera_id, ts);
CREATE INDEX IF NOT EXISTS ix_p_exp ON passages(expires_at);

CREATE TABLE IF NOT EXISTS alerts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  camera_id TEXT, type TEXT, ts REAL, severity TEXT, data TEXT, snapshot TEXT,
  acknowledged_by TEXT, acknowledged_at REAL
);
CREATE INDEX IF NOT EXISTS ix_a_ts ON alerts(ts);

CREATE TABLE IF NOT EXISTS traffic_stats (
  camera_id TEXT, bucket REAL, counts TEXT, hist TEXT, n_speed INTEGER, sum_speed REAL,
  over_limit INTEGER,
  PRIMARY KEY (camera_id, bucket)
);

CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL, username TEXT, action TEXT, target TEXT, ip TEXT, details TEXT
);

CREATE TABLE IF NOT EXISTS users (
  username TEXT PRIMARY KEY, pw_hash TEXT, salt TEXT, role TEXT, full_name TEXT,
  created_at REAL
);
CREATE TABLE IF NOT EXISTS sessions (
  token TEXT PRIMARY KEY, username TEXT, expires_at REAL
);
"""

BUCKET_S = 900  # 15 min


def _hash_pw(pw: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 200_000).hex()


class DB:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(path), check_same_thread=False, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.executescript(SCHEMA)
        self.lock = threading.RLock()

    def q(self, sql: str, args=()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def x(self, sql: str, args=()) -> int:
        with self.lock:
            cur = self.conn.execute(sql, args)
            self.conn.commit()
            return cur.lastrowid

    # ---------------- pārkāpumi
    def last_record_hash(self) -> str:
        r = self.q("SELECT record_hash FROM violations ORDER BY id DESC LIMIT 1")
        return r[0]["record_hash"] if r else "0" * 64

    def recent_violation(self, plate: str, vtype: str, since: float, camera_id: str | None = None) -> bool:
        sql = "SELECT 1 FROM violations WHERE plate=? AND type=? AND ts>=? AND status!='purged'"
        args = [plate, vtype, since]
        if camera_id:
            sql += " AND camera_id=?"
            args.append(camera_id)
        return bool(self.q(sql + " LIMIT 1", args))

    def recent_plates(self, vtype: str, since: float, camera_id: str) -> list[str]:
        return [r["plate"] for r in self.q(
            "SELECT plate FROM violations WHERE type=? AND ts>=? AND camera_id=? AND plate IS NOT NULL",
            [vtype, since, camera_id])]

    def insert_violation(self, v: dict) -> int:
        cols = ",".join(v)
        ph = ",".join("?" * len(v))
        vals = [json.dumps(x, ensure_ascii=False) if isinstance(x, (dict, list)) else x
                for x in v.values()]
        return self.x(f"INSERT INTO violations ({cols}) VALUES ({ph})", vals)

    @staticmethod
    def _decode(row: dict) -> dict:
        for k in ("measured", "sanction", "registry", "flags"):
            if row.get(k):
                try:
                    row[k] = json.loads(row[k])
                except Exception:
                    pass
        return row

    def violations(self, status=None, vtype=None, camera=None, plate=None, since=None,
                   limit=200, offset=0) -> list[dict]:
        sql, a = "SELECT * FROM violations WHERE 1=1", []
        for col, val in (("status", status), ("type", vtype), ("camera_id", camera)):
            if val:
                sql += f" AND {col}=?"
                a.append(val)
        if plate:
            sql += " AND plate LIKE ?"
            a.append(f"%{plate.upper().replace('-', '')}%")
        if since:
            sql += " AND ts>=?"
            a.append(since)
        sql += " ORDER BY ts DESC LIMIT ? OFFSET ?"
        a += [limit, offset]
        return [self._decode(r) for r in self.q(sql, a)]

    def violation(self, vid: int) -> dict | None:
        r = self.q("SELECT * FROM violations WHERE id=?", (vid,))
        return self._decode(r[0]) if r else None

    def update_violation(self, vid: int, **kw):
        sets = ",".join(f"{k}=?" for k in kw)
        self.x(f"UPDATE violations SET {sets} WHERE id=?", [*kw.values(), vid])

    # ---------------- caurbraucieni (sekciju kontrolei; tikai jaucējvērtības)
    def insert_passage(self, p: dict) -> int:
        cols = ",".join(p)
        return self.x(f"INSERT INTO passages ({cols}) VALUES ({','.join('?' * len(p))})",
                      list(p.values()))

    def find_entry(self, plate_hash: str, camera_id: str, t_from: float, t_to: float):
        r = self.q("SELECT * FROM passages WHERE plate_hash=? AND camera_id=? AND ts BETWEEN ? AND ? "
                   "ORDER BY ts DESC LIMIT 1", (plate_hash, camera_id, t_from, t_to))
        return r[0] if r else None

    def purge_expired(self, now: float | None = None) -> list[str]:
        now = now or time.time()
        rows = self.q("SELECT evidence FROM passages WHERE expires_at<? AND evidence IS NOT NULL", (now,))
        self.x("DELETE FROM passages WHERE expires_at<?", (now,))
        self.x("DELETE FROM sessions WHERE expires_at<?", (now,))
        return [r["evidence"] for r in rows]

    # ---------------- statistika (anonīma, glabājas ilgtermiņā)
    def add_stat(self, camera_id: str, ts: float, vclass: str, speed: float | None, over: bool):
        b = ts - ts % BUCKET_S
        with self.lock:
            r = self.conn.execute("SELECT counts,hist,n_speed,sum_speed,over_limit FROM traffic_stats "
                                  "WHERE camera_id=? AND bucket=?", (camera_id, b)).fetchone()
            counts = json.loads(r["counts"]) if r else {}
            hist = json.loads(r["hist"]) if r else {}
            n, s, o = (r["n_speed"], r["sum_speed"], r["over_limit"]) if r else (0, 0.0, 0)
            counts[vclass] = counts.get(vclass, 0) + 1
            if speed is not None and speed > 0:
                k = str(int(speed // 5) * 5)
                hist[k] = hist.get(k, 0) + 1
                n, s = n + 1, s + speed
            o += int(over)
            self.conn.execute("INSERT OR REPLACE INTO traffic_stats VALUES (?,?,?,?,?,?,?)",
                              (camera_id, b, json.dumps(counts), json.dumps(hist), n, s, o))
            self.conn.commit()

    def stats(self, since: float, camera: str | None = None) -> list[dict]:
        sql, a = "SELECT * FROM traffic_stats WHERE bucket>=?", [since]
        if camera:
            sql += " AND camera_id=?"
            a.append(camera)
        rows = self.q(sql + " ORDER BY bucket", a)
        for r in rows:
            r["counts"] = json.loads(r["counts"])
            r["hist"] = json.loads(r["hist"])
        return rows

    # ---------------- trauksmes
    def insert_alert(self, a: dict) -> int:
        a = {k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v)
             for k, v in a.items()}
        return self.x(f"INSERT INTO alerts ({','.join(a)}) VALUES ({','.join('?' * len(a))})",
                      list(a.values()))

    def alerts(self, limit=100, unacked=False) -> list[dict]:
        sql = "SELECT * FROM alerts" + (" WHERE acknowledged_at IS NULL" if unacked else "")
        rows = self.q(sql + " ORDER BY ts DESC LIMIT ?", (limit,))
        for r in rows:
            r["data"] = json.loads(r["data"]) if r.get("data") else {}
        return rows

    # ---------------- audits
    def audit(self, username: str, action: str, target: str = "", ip: str = "", details=None):
        self.x("INSERT INTO audit (ts,username,action,target,ip,details) VALUES (?,?,?,?,?,?)",
               (time.time(), username, action, target, ip,
                json.dumps(details, ensure_ascii=False) if details else None))

    # ---------------- lietotāji un sesijas
    def create_user(self, username: str, password: str, role: str, full_name: str = ""):
        salt = secrets.token_hex(16)
        self.x("INSERT OR REPLACE INTO users VALUES (?,?,?,?,?,?)",
               (username, _hash_pw(password, salt), salt, role, full_name, time.time()))

    def check_user(self, username: str, password: str) -> dict | None:
        r = self.q("SELECT * FROM users WHERE username=?", (username,))
        if not r:
            return None
        u = r[0]
        if secrets.compare_digest(u["pw_hash"], _hash_pw(password, u["salt"])):
            return {"username": u["username"], "role": u["role"], "full_name": u["full_name"]}
        return None

    def new_session(self, username: str, ttl_s: int = 12 * 3600) -> str:
        tok = secrets.token_urlsafe(32)
        self.x("INSERT INTO sessions VALUES (?,?,?)", (tok, username, time.time() + ttl_s))
        return tok

    def session_user(self, token: str) -> dict | None:
        r = self.q("SELECT u.username,u.role,u.full_name FROM sessions s JOIN users u "
                   "ON s.username=u.username WHERE s.token=? AND s.expires_at>?", (token, time.time()))
        return r[0] if r else None

    def drop_session(self, token: str):
        self.x("DELETE FROM sessions WHERE token=?", (token,))

    def user_count(self) -> int:
        return self.q("SELECT COUNT(*) c FROM users")[0]["c"]
