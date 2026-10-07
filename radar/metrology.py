"""Metroloģiskā lauka pārbaude: ātruma mērījumu salīdzināšana ar atsauces ierīci.

Darba plūsma
------------
1. Izveido pārbaudes sesiju kamerai (atsauces ierīce, sērijas Nr., sertifikāts, laika logs).
2. Veic kontrolbraucienus; atsauces mērījumus (GNSS/Doplera atsauces ierīce, LIDAR u.c.) importē
   CSV (timestamp, speed_kmh, [lane], [plate], [note]) vai ievada manuāli.
3. Sistēma katram braucienam atrod sistēmas izmērīto caurbraucienu (tuvākais laikā logā ±match_window_s,
   ar pulksteņu nobīdes korekciju; ja abos ir josla/numurs – tie jāsakrīt). Neviennozīmīgas atbilstības
   (divi kandidāti tuvu laikā bez numura) tiek IZSLĒGTAS un parādītas – izvēle "pēc labākā" radītu
   atlases nobīdi.
4. Aprēķina kļūdu (mērītais − atsauce), vidējo nobīdi, standartnovirzi, max |kļūdu|, RMSE, daļu
   pieļaujamās kļūdas robežās (±3 km/h līdz 100 km/h, ±3 % virs – OIML R 91 pieņēmums, konfigurējams)
   un "nepārsoda" kritēriju: inkriminējamais ātrums (pēc atskaitījumiem) NEDRĪKST pārsniegt atsauces ātrumu.
5. Protokols (PDF latviešu val. + JSON) tiek saglabāts <data_dir>/metrology/<protocol_id>/, parakstīts ar
   ierīces HMAC atslēgu un tā jaucējvērtības ierakstītas audita žurnālā.

Normatīvās atsauces (tikai atsaucēm): likums "Par mērījumu vienotību"; Latvijas Nacionālais metroloģijas
centrs (LNMC); OIML R 91. Šis protokols NEAIZSTĀJ tipa apstiprināšanu un verificēšanu (LNMC).

Datu avots: tabula `metrology_passages`, ko aizpilda āķis `record_passage()` no CameraWorker._finalize
(sk. integrācijas piezīmi). Ja āķis nav pieslēgts – tiek izmantota `passages` tabula (24 h glabāšana,
bez derīguma pazīmes un metodes).
"""
from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import logging
import math
import re
import secrets
import statistics
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

log = logging.getLogger("radar.metrology")
RIGA = ZoneInfo("Europe/Riga")

SCHEMA = """
CREATE TABLE IF NOT EXISTS metrology_passages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  camera_id TEXT NOT NULL, track_id INTEGER, ts REAL NOT NULL,
  speed_kmh REAL, sigma_kmh REAL, method TEXT, valid INTEGER, reason TEXT,
  verify_kmh REAL, lane TEXT, vclass TEXT, plate_hash TEXT,
  samples INTEGER, path_m REAL, duration_s REAL, calib_hash TEXT,
  expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_mp_cam_ts ON metrology_passages(camera_id, ts);
CREATE INDEX IF NOT EXISTS ix_mp_exp ON metrology_passages(expires_at);

CREATE TABLE IF NOT EXISTS metrology_sessions (
  id TEXT PRIMARY KEY, camera_id TEXT NOT NULL, created_at REAL NOT NULL, created_by TEXT,
  title TEXT, location TEXT, reference_device TEXT, reference_serial TEXT, reference_cert TEXT,
  operator TEXT, conditions TEXT, notes TEXT, t_from REAL, t_to REAL,
  clock_offset_s REAL DEFAULT 0, match_window_s REAL DEFAULT 2.0, criteria TEXT,
  status TEXT NOT NULL DEFAULT 'open', protocol_id TEXT, locked_at REAL
);
CREATE INDEX IF NOT EXISTS ix_ms_cam ON metrology_sessions(camera_id, created_at);

CREATE TABLE IF NOT EXISTS metrology_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, ts REAL NOT NULL,
  ref_kmh REAL NOT NULL, lane TEXT, plate_hash TEXT, source TEXT, note TEXT,
  created_by TEXT, created_at REAL
);
CREATE INDEX IF NOT EXISTS ix_mr_sess ON metrology_runs(session_id, ts);

CREATE TABLE IF NOT EXISTS metrology_protocols (
  id TEXT PRIMARY KEY, session_id TEXT NOT NULL, camera_id TEXT NOT NULL, created_at REAL NOT NULL,
  created_by TEXT, passed INTEGER, summary TEXT, pdf_path TEXT, json_path TEXT,
  pdf_sha256 TEXT, json_sha256 TEXT, signature TEXT
);
CREATE INDEX IF NOT EXISTS ix_mpr_cam ON metrology_protocols(camera_id, created_at);

CREATE TABLE IF NOT EXISTS metrology_settings (key TEXT PRIMARY KEY, value TEXT, updated_at REAL, updated_by TEXT);
"""

DEFAULT_CRITERIA: dict = {
    "tol_abs_kmh": 3.0,          # pieļaujamā kļūda līdz tol_switch_kmh (OIML R 91 pieņēmums)
    "tol_pct": 3.0,              # pieļaujamā kļūda virs tol_switch_kmh, %
    "tol_switch_kmh": 100.0,
    "min_runs": 30,              # minimālais izmantoto braucienu skaits
    "min_match_rate": 0.90,      # sasaistīto braucienu daļa no visiem
    "share_within_min": 1.0,     # daļa braucienu pieļaujamās kļūdas robežās (1.0 = visi)
    "mean_bias_max_kmh": 1.0,    # |vidējā nobīde| ne lielāka
    "max_abs_error_max_kmh": None,  # ja None – izmanto tikai pieļaujamo kļūdu katram braucienam
    "overcharge_max": 0,         # braucieni, kuros inkriminējamais ātrums > atsauces (jābūt 0)
    "require_valid": True,       # izmanto tikai mērījumus, kas izgājuši ticamības pārbaudes
}
CRITERIA_LIMITS = {"tol_abs_kmh": (0.1, 20), "tol_pct": (0.1, 20), "tol_switch_kmh": (10, 300),
                   "min_runs": (1, 10000), "min_match_rate": (0.0, 1.0), "share_within_min": (0.0, 1.0),
                   "mean_bias_max_kmh": (0.0, 20), "max_abs_error_max_kmh": (0.0, 50), "overcharge_max": (0, 1000)}

DEFAULTS: dict = {"enabled": True, "capture": "session", "passage_retention_hours": 72,
                  "match_window_s": 2.0, "ambiguity_s": 1.0, "validity_days": 365,
                  "max_csv_bytes": 2_000_000, "max_runs": 5000}

PID_RE = re.compile(r"^MP-[A-Z0-9_\-]{1,40}-\d{8}-\d{6}-[0-9A-F]{4}$")
SID_RE = re.compile(r"^MS-[0-9a-f]{12}$")
CAM_RE = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")

_schema_lock = threading.Lock()


def settings(cfg: dict | None) -> dict:
    out = dict(DEFAULTS)
    out.update({k: v for k, v in ((cfg or {}).get("metrology") or {}).items() if k != "criteria"})
    return out


def ensure_schema(db) -> None:
    """Tabulas tiek izveidotas vienreiz katram DB objektam (atzīme uz paša objekta, nevis id())."""
    if getattr(db, "_metrology_schema", False):
        return
    with _schema_lock, db.lock:
        db.conn.executescript(SCHEMA)
        db.conn.commit()
        try:
            db._metrology_schema = True
        except AttributeError:
            pass


# ====================================================================== tīrās funkcijas
def tolerance_kmh(ref_kmh: float, crit: dict | None = None) -> float:
    c = {**DEFAULT_CRITERIA, **(crit or {})}
    if ref_kmh <= float(c["tol_switch_kmh"]):
        return float(c["tol_abs_kmh"])
    return ref_kmh * float(c["tol_pct"]) / 100.0


def t95(df: int) -> float:
    """Stjūdenta t sadalījuma 97,5 % kvantile (divpusējs 95 % TI)."""
    table = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365, 8: 2.306, 9: 2.262,
             10: 2.228, 12: 2.179, 15: 2.131, 20: 2.086, 25: 2.060, 30: 2.042, 40: 2.021, 60: 2.000,
             120: 1.980}
    if df <= 0:
        return float("nan")
    if df in table:
        return table[df]
    keys = sorted(table)
    if df > keys[-1]:
        return 1.960 + 2.4 / df
    lo = max(k for k in keys if k < df)
    hi = min(k for k in keys if k > df)
    # interpolācija pēc 1/df
    w = (1 / lo - 1 / df) / (1 / lo - 1 / hi)
    return table[lo] + w * (table[hi] - table[lo])


_TS_FORMATS = ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S",
               "%d.%m.%Y %H:%M:%S.%f", "%d.%m.%Y %H:%M:%S", "%d.%m.%Y. %H:%M:%S", "%Y/%m/%d %H:%M:%S")


def parse_ts(s: str, tz: ZoneInfo = RIGA) -> float:
    """Laiks → Unix sekundes. ISO 8601 (ar/bez zonas), 'dd.mm.yyyy HH:MM:SS[.fff]' (Rīgas laiks) vai epoch."""
    s = str(s or "").strip()
    if not s:
        raise ValueError("tukšs laiks")
    if re.fullmatch(r"\d{9,11}(\.\d+)?", s):
        return float(s)
    if re.fullmatch(r"\d{12,14}(\.\d+)?", s):  # milisekundes
        return float(s) / 1000.0
    iso = s.replace("Z", "+00:00")
    try:
        d = datetime.fromisoformat(iso)
        if d.tzinfo is None:
            d = d.replace(tzinfo=tz)
        return d.timestamp()
    except ValueError:
        pass
    for f in _TS_FORMATS:
        try:
            return datetime.strptime(s, f).replace(tzinfo=tz).timestamp()
        except ValueError:
            continue
    raise ValueError(f"neatpazīts laika formāts: {s[:40]!r}")


def _num(s) -> float:
    v = float(str(s).strip().replace(",", ".").replace(" ", "").replace(" ", ""))
    if not math.isfinite(v):
        raise ValueError("nav skaitlis")
    return v


_COLS = {"timestamp": ("timestamp", "time", "ts", "laiks", "datetime", "время", "date_time"),
         "speed_kmh": ("speed_kmh", "speed", "ref_kmh", "ātrums", "atrums", "v", "скорость", "reference_kmh"),
         "lane": ("lane", "josla", "полоса"),
         "plate": ("plate", "numurs", "номер", "registration"),
         "note": ("note", "piezīme", "piezime", "comment", "примечание")}


def parse_csv(text: str, max_rows: int = 5000) -> tuple[list[dict], list[str]]:
    """Atsauces mērījumu CSV → [{ts, ref_kmh, lane, plate, note}], kļūdu saraksts (ar rindas Nr.).
    Atdalītājs: , ; vai TAB (noteikts automātiski). Decimālais komats atļauts, ja atdalītājs nav komats."""
    text = (text or "").lstrip("﻿")
    if not text.strip():
        return [], ["CSV ir tukšs"]
    sample = text[:4096]
    delim = max((";", "\t", ","), key=lambda d: sample.count(d))
    rows = list(csv.reader(io.StringIO(text), delimiter=delim))
    if not rows:
        return [], ["CSV ir tukšs"]
    head = [h.strip().lower() for h in rows[0]]
    idx: dict[str, int] = {}
    for key, names in _COLS.items():
        for i, h in enumerate(head):
            if h in names:
                idx[key] = i
                break
    start = 1
    if "timestamp" not in idx or "speed_kmh" not in idx:
        # bez galvenes: 1. kolonna laiks, 2. ātrums
        try:
            parse_ts(rows[0][0])
            _num(rows[0][1])
            idx, start = {"timestamp": 0, "speed_kmh": 1}, 0
            if len(rows[0]) > 2:
                idx["lane"] = 2
            if len(rows[0]) > 3:
                idx["plate"] = 3
        except (ValueError, IndexError):
            return [], ["Nav atrastas kolonnas 'timestamp' un 'speed_kmh'"]
    out, errs = [], []
    for n, r in enumerate(rows[start:], start=start + 1):
        if not r or all(not c.strip() for c in r):
            continue
        if len(out) >= max_rows:
            errs.append(f"Pārsniegts maksimālais rindu skaits ({max_rows})")
            break
        try:
            ts = parse_ts(r[idx["timestamp"]])
            v = _num(r[idx["speed_kmh"]])
            if not 1.0 <= v <= 350.0:
                raise ValueError(f"ātrums ārpus diapazona: {v}")
            item = {"ts": ts, "ref_kmh": round(v, 3)}
            for k in ("lane", "plate", "note"):
                if k in idx and idx[k] < len(r) and r[idx[k]].strip():
                    item[k] = r[idx[k]].strip()[:200]
            out.append(item)
        except (ValueError, IndexError) as e:
            errs.append(f"Rinda {n}: {e}")
    return out, errs


def match_runs(runs: list[dict], passages: list[dict], window_s: float = 2.0, clock_offset_s: float = 0.0,
               ambiguity_s: float = 1.0) -> list[dict]:
    """Katram atsauces braucienam piekārto vienu caurbraucienu.

    runs: {id?, ts, ref_kmh, lane?, plate_hash?}; passages: {id, ts, speed_kmh, lane?, plate_hash?, ...}.
    Laiks: passage.ts ≈ run.ts + clock_offset_s. Ja abiem ir plate_hash – jāsakrīt (tad laika
    neviennozīmība nav problēma); ja abiem ir josla – jāsakrīt. Ja bez numura logā ir vēl kāds
    kandidāts, kura laika attālums atšķiras mazāk par ambiguity_s – statuss 'ambiguous' (izslēgts).
    Viens caurbrauciens tiek piekārtots ne vairāk kā vienam braucienam (alkatīgi pēc laika attāluma)."""
    window_s, ambiguity_s = abs(float(window_s)), abs(float(ambiguity_s))
    cands: list[tuple[float, int, int, bool]] = []
    per_run: dict[int, list[tuple[float, int, bool]]] = {}
    for ri, r in enumerate(runs):
        t = float(r["ts"]) + float(clock_offset_s)
        lst = []
        for pi, p in enumerate(passages):
            if p.get("speed_kmh") is None:
                continue
            dt = abs(float(p["ts"]) - t)
            if dt > window_s:
                continue
            if r.get("lane") and p.get("lane") and str(r["lane"]) != str(p["lane"]):
                continue
            plate_ok = bool(r.get("plate_hash") and p.get("plate_hash") and r["plate_hash"] == p["plate_hash"])
            if r.get("plate_hash") and p.get("plate_hash") and not plate_ok:
                continue
            lst.append((dt, pi, plate_ok))
            cands.append((0.0 if plate_ok else dt, ri, pi, plate_ok))
        per_run[ri] = sorted(lst)
    out: list[dict] = [{"run": r, "status": "no_match", "passage": None, "dt_s": None} for r in runs]
    ambiguous = set()
    for ri, lst in per_run.items():
        if len(lst) >= 2 and not lst[0][2] and (lst[1][0] - lst[0][0]) < ambiguity_s:
            ambiguous.add(ri)
            out[ri].update(status="ambiguous", candidates=len(lst))
    used_p: set[int] = set()
    used_r: set[int] = set(ambiguous)
    for key, ri, pi, plate_ok in sorted(cands):
        if ri in used_r or pi in used_p:
            continue
        used_r.add(ri)
        used_p.add(pi)
        p = passages[pi]
        out[ri].update(status="matched", passage=p, dt_s=round(abs(float(p["ts"]) - float(runs[ri]["ts"])
                                                                    - float(clock_offset_s)), 3),
                       by_plate=plate_ok)
    return out


def _chargeable(measured: float, sigma: float) -> int | None:
    try:
        from .legal import law
        return law.chargeable_speed(measured, sigma)
    except Exception:
        return None


def evaluate(matches: list[dict], crit: dict | None = None) -> dict:
    """Statistika un atbilstības lēmums."""
    c = {**DEFAULT_CRITERIA, **(crit or {})}
    rows, errs, rel = [], [], []
    n_runs = len(matches)
    n_matched = sum(1 for m in matches if m["status"] == "matched")
    n_amb = sum(1 for m in matches if m["status"] == "ambiguous")
    n_rejected = 0
    overcharge = 0
    within = 0
    for m in matches:
        r = m["run"]
        row = {"run_id": r.get("id"), "ts": r["ts"], "ref_kmh": float(r["ref_kmh"]), "lane": r.get("lane"),
               "status": m["status"], "dt_s": m.get("dt_s"), "by_plate": m.get("by_plate", False)}
        p = m.get("passage")
        if p is not None:
            meas = float(p["speed_kmh"])
            sig = float(p.get("sigma_kmh") or 0.0)
            valid = p.get("valid")
            err = meas - row["ref_kmh"]
            tol = tolerance_kmh(row["ref_kmh"], c)
            ch = _chargeable(meas, sig)
            row.update(measured_kmh=round(meas, 3), sigma_kmh=round(sig, 3), error_kmh=round(err, 3),
                       error_pct=round(100 * err / row["ref_kmh"], 3), tol_kmh=round(tol, 3),
                       within=abs(err) <= tol + 1e-9, chargeable_kmh=ch,
                       overcharge=(ch is not None and ch > row["ref_kmh"]), valid=valid,
                       reason=p.get("reason"), method=p.get("method"), passage_id=p.get("id"),
                       source=p.get("source"))
            if c.get("require_valid", True) and valid is not None and not valid:
                row["status"] = "rejected_by_device"
                n_rejected += 1
            else:
                errs.append(err)
                rel.append(100 * err / row["ref_kmh"])
                within += int(row["within"])
                overcharge += int(row["overcharge"])
        rows.append(row)
    n = len(errs)
    stats: dict = {"n_runs": n_runs, "n_matched": n_matched, "n_ambiguous": n_amb,
                   "n_unmatched": n_runs - n_matched - n_amb, "n_rejected_by_device": n_rejected, "n_used": n,
                   "match_rate": round(n_matched / n_runs, 4) if n_runs else 0.0}
    if n:
        mean = statistics.fmean(errs)
        sd = statistics.stdev(errs) if n > 1 else 0.0
        stats.update(
            mean_error_kmh=round(mean, 3), std_error_kmh=round(sd, 3),
            max_abs_error_kmh=round(max(abs(e) for e in errs), 3),
            rmse_kmh=round(math.sqrt(sum(e * e for e in errs) / n), 3),
            mean_error_pct=round(statistics.fmean(rel), 3),
            ci95_mean_kmh=[round(mean - t95(n - 1) * sd / math.sqrt(n), 3),
                           round(mean + t95(n - 1) * sd / math.sqrt(n), 3)] if n > 1 else None,
            share_within=round(within / n, 4), n_within=within, n_overcharge=overcharge,
            min_ref_kmh=round(min(float(m["run"]["ref_kmh"]) for m in matches if m.get("passage")), 1),
            max_ref_kmh=round(max(float(m["run"]["ref_kmh"]) for m in matches if m.get("passage")), 1))
    checks = []

    def chk(code: str, ok: bool, value, limit):
        checks.append({"code": code, "ok": bool(ok), "value": value, "limit": limit})

    chk("min_runs", n >= int(c["min_runs"]), n, int(c["min_runs"]))
    chk("min_match_rate", stats["match_rate"] >= float(c["min_match_rate"]), stats["match_rate"],
        float(c["min_match_rate"]))
    if n:
        chk("share_within_min", stats["share_within"] >= float(c["share_within_min"]) - 1e-12,
            stats["share_within"], float(c["share_within_min"]))
        chk("mean_bias_max_kmh", abs(stats["mean_error_kmh"]) <= float(c["mean_bias_max_kmh"]),
            stats["mean_error_kmh"], float(c["mean_bias_max_kmh"]))
        if c.get("max_abs_error_max_kmh") is not None:
            chk("max_abs_error_max_kmh", stats["max_abs_error_kmh"] <= float(c["max_abs_error_max_kmh"]),
                stats["max_abs_error_kmh"], float(c["max_abs_error_max_kmh"]))
        chk("overcharge_max", overcharge <= int(c["overcharge_max"]), overcharge, int(c["overcharge_max"]))
    passed = bool(n) and all(x["ok"] for x in checks)
    return {"stats": stats, "checks": checks, "passed": passed, "criteria": c, "rows": rows}


def sanitize_criteria(d: dict | None) -> dict:
    """Tikai zināmas atslēgas, skaitļi saprātīgās robežās."""
    out = {}
    for k, v in (d or {}).items():
        if k not in DEFAULT_CRITERIA:
            continue
        if k == "require_valid":
            out[k] = bool(v)
            continue
        if v is None and k == "max_abs_error_max_kmh":
            out[k] = None
            continue
        try:
            x = float(v)
        except (TypeError, ValueError):
            raise ValueError(f"kritērijs {k}: nav skaitlis") from None
        lo, hi = CRITERIA_LIMITS[k]
        if not (lo <= x <= hi) or not math.isfinite(x):
            raise ValueError(f"kritērijs {k}: ārpus robežām [{lo}; {hi}]")
        out[k] = int(x) if k in ("min_runs", "overcharge_max") else x
    return out


# ====================================================================== datu bāze
def _rows(db, sql, args=()) -> list[dict]:
    return db.q(sql, args)


def criteria(db, cfg: dict | None) -> dict:
    """Noklusējums ← system.yaml metrology.criteria ← administratora iestatījums (DB)."""
    ensure_schema(db)
    c = dict(DEFAULT_CRITERIA)
    try:
        c.update(sanitize_criteria(((cfg or {}).get("metrology") or {}).get("criteria")))
    except ValueError as e:
        log.warning("system.yaml metrology.criteria: %s", e)
    r = db.q("SELECT value FROM metrology_settings WHERE key='criteria'")
    if r:
        try:
            c.update(sanitize_criteria(json.loads(r[0]["value"])))
        except (ValueError, TypeError) as e:
            log.warning("metrology_settings.criteria: %s", e)
    return c


def save_criteria(db, crit: dict, user: str) -> dict:
    ensure_schema(db)
    clean = sanitize_criteria(crit)
    db.x("INSERT OR REPLACE INTO metrology_settings (key,value,updated_at,updated_by) VALUES ('criteria',?,?,?)",
         (json.dumps(clean), time.time(), user))
    return clean


_last_purge = {"t": 0.0}
_open_cache: dict[str, tuple[float, bool]] = {}


def _capture_active(db, cfg: dict, camera_id: str, now: float) -> bool:
    mode = settings(cfg).get("capture", "session")
    if mode == "always":
        return True
    if mode in ("off", False, None):
        return False
    hit = _open_cache.get(camera_id)
    if hit and now - hit[0] < 10:
        return hit[1]
    ensure_schema(db)
    r = db.q("SELECT 1 FROM metrology_sessions WHERE camera_id=? AND status='open' AND "
             "(t_to IS NULL OR t_to + 600 >= ?) LIMIT 1", (camera_id, now))
    _open_cache[camera_id] = (now, bool(r))
    return bool(r)


def record_passage(svc, cam: dict, tr, speed, verify=None, cls: str | None = None, wall: float | None = None,
                   plate=None) -> bool:
    """Āķis no CameraWorker._finalize: saglabā mērījumu metroloģiskai salīdzināšanai.
    Raksta tikai, ja kamerai ir atvērta pārbaudes sesija (capture: session) vai capture: always.
    Numurs tiek glabāts tikai kā HMAC pseidonīms; glabāšanas termiņš passage_retention_hours."""
    try:
        if speed is None:
            return False
        cfg = svc.cfg
        st = settings(cfg)
        if not st.get("enabled", True):
            return False
        cid = str(cam.get("id") or "")
        now = float(wall if wall is not None else time.time())
        if not cid or not _capture_active(svc.db, cfg, cid, now):
            return False
        ph = None
        if plate is not None and getattr(plate, "valid", False):
            ph = svc.plate_hash(plate.text)
        calib = cam.get("calibration") if isinstance(cam.get("calibration"), dict) else {}
        ch = calib.get("hash")
        if not ch and calib:
            ch = hashlib.sha256(json.dumps(calib, sort_keys=True, default=str).encode()).hexdigest()
        exp = now + float(st.get("passage_retention_hours", 72)) * 3600
        svc.db.x("INSERT INTO metrology_passages (camera_id,track_id,ts,speed_kmh,sigma_kmh,method,valid,reason,"
                 "verify_kmh,lane,vclass,plate_hash,samples,path_m,duration_s,calib_hash,expires_at) "
                 "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (cid, getattr(tr, "id", None), now, round(float(speed.kmh), 3),
                  round(float(getattr(speed, "sigma_kmh", 0.0) or 0.0), 4), getattr(speed, "method", None),
                  int(bool(getattr(speed, "valid", True))), getattr(speed, "reason", "") or None,
                  round(float(verify.kmh), 3) if verify is not None else None,
                  getattr(tr, "lane", None), cls, ph, getattr(speed, "samples", None),
                  round(float(getattr(speed, "path_m", 0.0) or 0.0), 2),
                  round(float(getattr(speed, "duration_s", 0.0) or 0.0), 3), ch, exp))
        if now - _last_purge["t"] > 600:
            _last_purge["t"] = now
            purge(svc.db, now)
        return True
    except Exception:
        log.exception("metroloģijas caurbrauciena ieraksts")
        return False


def purge(db, now: float | None = None) -> int:
    ensure_schema(db)
    return db.x("DELETE FROM metrology_passages WHERE expires_at < ?", (now or time.time(),))


def get_passages(db, camera_id: str, t_from: float, t_to: float) -> list[dict]:
    ensure_schema(db)
    rows = db.q("SELECT id,camera_id,track_id,ts,speed_kmh,sigma_kmh,method,valid,reason,verify_kmh,lane,vclass,"
                "plate_hash,samples,path_m,duration_s,calib_hash FROM metrology_passages "
                "WHERE camera_id=? AND ts BETWEEN ? AND ? ORDER BY ts", (camera_id, t_from, t_to))
    for r in rows:
        r["source"] = "metrology_passages"
        r["valid"] = None if r["valid"] is None else bool(r["valid"])
    if rows:
        return rows
    rows = db.q("SELECT id,camera_id,track_id,ts,speed_kmh,speed_sigma AS sigma_kmh,lane,vclass,plate_hash "
                "FROM passages WHERE camera_id=? AND ts BETWEEN ? AND ? AND speed_kmh IS NOT NULL ORDER BY ts",
                (camera_id, t_from, t_to))
    for r in rows:
        r.update(source="passages", valid=None, method=None)
    return rows


def _sid() -> str:
    return "MS-" + secrets.token_hex(6)


SESSION_FIELDS = ("title", "location", "reference_device", "reference_serial", "reference_cert", "operator",
                  "conditions", "notes")


def create_session(db, camera_id: str, meta: dict, user: str, cfg: dict | None = None) -> dict:
    ensure_schema(db)
    if not CAM_RE.match(camera_id or ""):
        raise ValueError("nederīgs kameras ID")
    st = settings(cfg)
    sid = _sid()
    vals = {k: (str(meta.get(k))[:500] if meta.get(k) is not None else None) for k in SESSION_FIELDS}
    crit = sanitize_criteria(meta.get("criteria")) if meta.get("criteria") else None
    t_from = float(meta["t_from"]) if meta.get("t_from") is not None else None
    t_to = float(meta["t_to"]) if meta.get("t_to") is not None else None
    win = float(meta.get("match_window_s") or st["match_window_s"])
    off = float(meta.get("clock_offset_s") or 0.0)
    if not (0.1 <= win <= 30) or not (-3600 <= off <= 3600):
        raise ValueError("match_window_s 0,1–30 s; clock_offset_s ±3600 s")
    db.x("INSERT INTO metrology_sessions (id,camera_id,created_at,created_by,title,location,reference_device,"
         "reference_serial,reference_cert,operator,conditions,notes,t_from,t_to,clock_offset_s,match_window_s,"
         "criteria,status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'open')",
         (sid, camera_id, time.time(), user, *[vals[k] for k in SESSION_FIELDS], t_from, t_to, off, win,
          json.dumps(crit) if crit else None))
    _open_cache.pop(camera_id, None)
    return get_session(db, sid)


def get_session(db, sid: str) -> dict | None:
    ensure_schema(db)
    if not SID_RE.match(sid or ""):
        return None
    r = db.q("SELECT * FROM metrology_sessions WHERE id=?", (sid,))
    if not r:
        return None
    s = r[0]
    s["criteria"] = json.loads(s["criteria"]) if s.get("criteria") else None
    s["runs"] = db.q("SELECT id,ts,ref_kmh,lane,source,note,created_by,created_at,"
                     "plate_hash IS NOT NULL AS has_plate FROM metrology_runs WHERE session_id=? ORDER BY ts", (sid,))
    return s


def list_sessions(db, camera_id: str | None = None, limit: int = 100) -> list[dict]:
    ensure_schema(db)
    sql = ("SELECT s.id,s.camera_id,s.created_at,s.created_by,s.title,s.status,s.protocol_id,s.t_from,s.t_to,"
           "(SELECT COUNT(*) FROM metrology_runs r WHERE r.session_id=s.id) AS n_runs FROM metrology_sessions s")
    args: tuple = ()
    if camera_id:
        sql += " WHERE s.camera_id=?"
        args = (camera_id,)
    sql += " ORDER BY s.created_at DESC LIMIT ?"
    return db.q(sql, args + (max(1, min(int(limit), 500)),))


def update_session(db, sid: str, meta: dict) -> dict:
    s = get_session(db, sid)
    if not s:
        raise KeyError(sid)
    if s["status"] != "open":
        raise PermissionError("sesija ir slēgta (protokols izveidots)")
    sets, args = [], []
    for k in SESSION_FIELDS:
        if k in meta:
            sets.append(f"{k}=?")
            args.append(str(meta[k])[:500] if meta[k] is not None else None)
    for k, lo, hi in (("clock_offset_s", -3600, 3600), ("match_window_s", 0.1, 30)):
        if meta.get(k) is not None:
            x = float(meta[k])
            if not lo <= x <= hi:
                raise ValueError(f"{k} ārpus robežām")
            sets.append(f"{k}=?")
            args.append(x)
    for k in ("t_from", "t_to"):
        if k in meta:
            sets.append(f"{k}=?")
            args.append(float(meta[k]) if meta[k] is not None else None)
    if "criteria" in meta:
        sets.append("criteria=?")
        args.append(json.dumps(sanitize_criteria(meta["criteria"])) if meta["criteria"] else None)
    if sets:
        db.x(f"UPDATE metrology_sessions SET {','.join(sets)} WHERE id=?", (*args, sid))
    return get_session(db, sid)


def _plate_text(raw: str) -> str | None:
    """Numura normalizācija tāpat kā kamerā (plates.parse().text), lai HMAC pseidonīmi sakristu."""
    try:
        from .legal import plates
        p = plates.parse(str(raw))
        return p.text if p.valid else None
    except Exception:
        return None


def add_runs(db, sid: str, runs: list[dict], user: str, source: str, plate_hash=None, max_runs: int = 5000) -> int:
    s = get_session(db, sid)
    if not s:
        raise KeyError(sid)
    if s["status"] != "open":
        raise PermissionError("sesija ir slēgta (protokols izveidots)")
    if len(s["runs"]) + len(runs) > max_runs:
        raise ValueError(f"pārsniegts maksimālais braucienu skaits ({max_runs})")
    now = time.time()
    with db.lock:
        for r in runs:
            ph = plate_hash(_plate_text(r["plate"])) if (plate_hash and r.get("plate") and
                                                        _plate_text(r["plate"])) else None
            db.conn.execute("INSERT INTO metrology_runs (session_id,ts,ref_kmh,lane,plate_hash,source,note,"
                            "created_by,created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                            (sid, float(r["ts"]), float(r["ref_kmh"]), r.get("lane"), ph, source,
                             r.get("note"), user, now))
        db.conn.commit()
    return len(runs)


def delete_run(db, sid: str, run_id: int) -> bool:
    s = get_session(db, sid)
    if not s:
        raise KeyError(sid)
    if s["status"] != "open":
        raise PermissionError("sesija ir slēgta (protokols izveidots)")
    return db.x("DELETE FROM metrology_runs WHERE id=? AND session_id=?", (int(run_id), sid)) > 0


def evaluate_session(db, sid: str, cfg: dict | None = None) -> dict:
    s = get_session(db, sid)
    if not s:
        raise KeyError(sid)
    st = settings(cfg)
    crit = {**criteria(db, cfg), **(s.get("criteria") or {})}
    runs = db.q("SELECT id,ts,ref_kmh,lane,plate_hash FROM metrology_runs WHERE session_id=? ORDER BY ts", (sid,))
    if runs:
        t0 = min(r["ts"] for r in runs) + s["clock_offset_s"] - s["match_window_s"] - 1
        t1 = max(r["ts"] for r in runs) + s["clock_offset_s"] + s["match_window_s"] + 1
        passages = get_passages(db, s["camera_id"], t0, t1)
    else:
        passages = []
    matches = match_runs(runs, passages, s["match_window_s"], s["clock_offset_s"], float(st["ambiguity_s"]))
    res = evaluate(matches, crit)
    res["session"] = {k: s[k] for k in s if k != "runs"}
    res["passage_source"] = passages[0]["source"] if passages else None
    res["n_passages_in_window"] = len(passages)
    for row in res["rows"]:   # plate_hash netiek atgriezts
        row.pop("plate_hash", None)
    return res


# ====================================================================== protokols
STATUS_LV = {"matched": "sasaistīts", "no_match": "nav atbilstoša caurbrauciena",
             "ambiguous": "neviennozīmīgs (izslēgts)", "rejected_by_device": "ierīce noraidīja mērījumu"}
CHECK_LV = {"min_runs": "Izmantoto braucienu skaits", "min_match_rate": "Sasaistīto braucienu daļa",
            "share_within_min": "Daļa pieļaujamās kļūdas robežās", "mean_bias_max_kmh": "|Vidējā nobīde|, km/h",
            "max_abs_error_max_kmh": "Maks. |kļūda|, km/h",
            "overcharge_max": "Braucieni ar inkriminējamo ātrumu > atsauces"}


def _pid(camera_id: str) -> str:
    d = datetime.now(RIGA).strftime("%Y%m%d-%H%M%S")
    cam = re.sub(r"[^A-Z0-9_\-]", "_", camera_id.upper())[:40]
    return f"MP-{cam}-{d}-{secrets.token_hex(2).upper()}"


def protocol_dir(base: Path, pid: str) -> Path:
    if not PID_RE.match(pid or ""):
        raise ValueError("nederīgs protokola ID")
    root = (Path(base) / "metrology").resolve()
    p = (root / pid).resolve()
    if root not in p.parents:
        raise ValueError("nederīgs ceļš")
    return p


def generate_protocol(svc, sid: str, user: str, system_name: str = "AI RADAR Latvija", cam: dict | None = None,
                      audit=None) -> dict:
    """Novērtē sesiju, izveido PDF + JSON, paraksta (HMAC), slēdz sesiju, atjauno kameras atsauci.
    audit(action, target, details) – ja nav dots, raksta svc.db.audit(user, ...)."""
    db = svc.db
    s = get_session(db, sid)
    if not s:
        raise KeyError(sid)
    if s["status"] != "open":
        raise PermissionError("protokols šai sesijai jau izveidots")
    res = evaluate_session(db, sid, svc.cfg)
    if not res["stats"]["n_runs"]:
        raise ValueError("sesijā nav braucienu")
    pid = _pid(s["camera_id"])
    d = protocol_dir(svc.base, pid)
    d.mkdir(parents=True, exist_ok=False)
    now = time.time()
    st = settings(svc.cfg)
    if cam is None:
        try:
            from .config import load_cameras
            cam = load_cameras().get(s["camera_id"]) or {}
        except Exception:
            cam = {}
    try:
        from .evidence import calibration_fingerprint, software_info
        calib, sw = calibration_fingerprint(cam), software_info()
    except Exception:
        calib, sw = {}, {}
    doc = {
        "protocol_id": pid, "type": "metrology_field_verification", "schema": 1,
        "created_at": datetime.fromtimestamp(now, RIGA).isoformat(timespec="seconds"), "created_ts": now,
        "created_by": user, "device_id": getattr(svc, "device_id", None), "camera_id": s["camera_id"],
        "camera_name": cam.get("name"), "session": res["session"], "criteria": res["criteria"],
        "stats": res["stats"], "checks": res["checks"], "passed": res["passed"], "rows": res["rows"],
        "passage_source": res["passage_source"], "calibration": calib, "software": sw,
        "valid_until": datetime.fromtimestamp(now + float(st["validity_days"]) * 86400, RIGA).date().isoformat()
        if res["passed"] else None,
        "references": [
            "Likums \"Par mērījumu vienotību\" (https://likumi.lv/ta/id/42562) – tikai atsaucei",
            "Latvijas Nacionālais metroloģijas centrs (LNMC) – tipa apstiprināšana un verificēšana",
            "OIML R 91 \"Radar equipment for the measurement of the speed of vehicles\" – pieļaujamās kļūdas pieņēmums"],
    }
    jbytes = json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=True, default=str).encode("utf-8")
    jpath = d / "protocol.json"
    jpath.write_bytes(jbytes)
    jsha = hashlib.sha256(jbytes).hexdigest()
    ppath = d / "protocol.pdf"
    render_protocol_pdf(doc, ppath, system_name, jsha)
    psha = hashlib.sha256(ppath.read_bytes()).hexdigest()
    sig = hmac.new(svc.sign_key, f"{pid}\n{jsha}\n{psha}".encode(), hashlib.sha256).hexdigest()
    (d / "signature.txt").write_text(f"{pid}\njson_sha256={jsha}\npdf_sha256={psha}\nhmac_sha256={sig}\n",
                                     encoding="utf-8")
    summary = {"passed": res["passed"], **{k: res["stats"].get(k) for k in
                                            ("n_runs", "n_used", "mean_error_kmh", "std_error_kmh",
                                             "max_abs_error_kmh", "share_within", "n_overcharge")}}
    db.x("INSERT INTO metrology_protocols (id,session_id,camera_id,created_at,created_by,passed,summary,pdf_path,"
         "json_path,pdf_sha256,json_sha256,signature) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
         (pid, sid, s["camera_id"], now, user, int(res["passed"]), json.dumps(summary), str(ppath), str(jpath),
          psha, jsha, sig))
    db.x("UPDATE metrology_sessions SET status='closed', protocol_id=?, locked_at=? WHERE id=?", (pid, now, sid))
    _open_cache.pop(s["camera_id"], None)
    latest = {"protocol_id": pid, "created_at": doc["created_at"], "passed": res["passed"], "pdf_sha256": psha,
              "json_sha256": jsha, "runs": res["stats"]["n_used"],
              "max_abs_error_kmh": res["stats"].get("max_abs_error_kmh"), "valid_until": doc["valid_until"]}
    (Path(svc.base) / "metrology" / f"latest_{s['camera_id']}.json").write_text(
        json.dumps(latest, ensure_ascii=False), encoding="utf-8")
    details = {"session_id": sid, "camera_id": s["camera_id"], "passed": res["passed"], "pdf_sha256": psha,
               "json_sha256": jsha, "hmac_sha256": sig, "n_used": res["stats"]["n_used"]}
    try:
        if audit is not None:
            audit("metrology_protocol", pid, details)
        else:
            svc.db.audit(user, "metrology_protocol", pid, details=details)
    except Exception:
        log.exception("audita ieraksts metroloģijas protokolam %s", pid)
    return {"protocol_id": pid, "passed": res["passed"], "pdf_sha256": psha, "json_sha256": jsha,
            "signature": sig, "summary": summary}


def list_protocols(db, camera_id: str | None = None, limit: int = 100) -> list[dict]:
    ensure_schema(db)
    sql = "SELECT id,session_id,camera_id,created_at,created_by,passed,summary,pdf_sha256,json_sha256 FROM metrology_protocols"
    args: tuple = ()
    if camera_id:
        sql += " WHERE camera_id=?"
        args = (camera_id,)
    rows = db.q(sql + " ORDER BY created_at DESC LIMIT ?", args + (max(1, min(int(limit), 500)),))
    for r in rows:
        r["summary"] = json.loads(r["summary"]) if r.get("summary") else None
        r["passed"] = bool(r["passed"])
    return rows


def verify_protocol(db, base: Path, key: bytes, pid: str) -> dict:
    ensure_schema(db)
    r = db.q("SELECT * FROM metrology_protocols WHERE id=?", (pid,))
    if not r:
        raise KeyError(pid)
    r = r[0]
    d = protocol_dir(base, pid)
    problems = []
    try:
        jsha = hashlib.sha256((d / "protocol.json").read_bytes()).hexdigest()
        psha = hashlib.sha256((d / "protocol.pdf").read_bytes()).hexdigest()
    except OSError:
        return {"ok": False, "problems": ["protokola faili nav atrasti"]}
    if jsha != r["json_sha256"]:
        problems.append("JSON ir mainīts")
    if psha != r["pdf_sha256"]:
        problems.append("PDF ir mainīts")
    sig = hmac.new(key, f"{pid}\n{r['json_sha256']}\n{r['pdf_sha256']}".encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, r["signature"] or ""):
        problems.append("Paraksts nav derīgs")
    return {"ok": not problems, "problems": problems, "json_sha256": jsha, "pdf_sha256": psha}


def render_protocol_pdf(doc: dict, out: Path, system_name: str, json_sha256: str = "") -> Path:
    """Latviešu valodas metroloģiskās lauka pārbaudes protokols (A4)."""
    from reportlab.graphics.shapes import Circle, Drawing, Line, Rect, String
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas as rl_canvas
    from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape as xesc

    from .evidence import _fonts

    F = _fonts()
    CARMINE, INK, MUTED = colors.HexColor("#9E3039"), colors.HexColor("#1D1F23"), colors.HexColor("#5B6068")
    LINE, GREEN, AMBER = colors.HexColor("#D5D8DD"), colors.HexColor("#2E7D32"), colors.HexColor("#B07A00")
    W, H = A4
    LM = RM = 16 * mm
    CW = W - LM - RM
    st = {
        "body": ParagraphStyle("b", fontName=F["regular"], fontSize=8.8, leading=11.6, textColor=INK),
        "small": ParagraphStyle("s", fontName=F["regular"], fontSize=7.6, leading=9.8, textColor=MUTED),
        "h1": ParagraphStyle("h1", fontName=F["bold"], fontSize=15, leading=19, textColor=INK),
        "h2": ParagraphStyle("h2", fontName=F["bold"], fontSize=10.5, leading=13, textColor=CARMINE,
                             spaceBefore=7, spaceAfter=3),
        "label": ParagraphStyle("l", fontName=F["regular"], fontSize=7.8, leading=10, textColor=MUTED),
        "value": ParagraphStyle("v", fontName=F["bold"], fontSize=8.8, leading=11.4, textColor=INK),
        "cell": ParagraphStyle("c", fontName=F["regular"], fontSize=7.2, leading=9, textColor=INK),
        "mono": ParagraphStyle("m", fontName=F["mono"], fontSize=7, leading=9, textColor=INK),
    }
    E = lambda x: xesc(str(x)) if x is not None and x != "" else "—"  # noqa: E731
    P = lambda t, s="body": Paragraph(t, st[s])  # noqa: E731
    stats, sess, crit = doc["stats"], doc["session"], doc["criteria"]

    def kv(rows, cols=1):
        data, line = [], []
        for lab, val in rows:
            line += [P(E(lab), "label"), P(val, "value")]
            if len(line) == 2 * cols:
                data.append(line)
                line = []
        if line:
            data.append(line + [""] * (2 * cols - len(line)))
        lw = 52 * mm if cols == 1 else 34 * mm
        t = Table(data, colWidths=[lw, (CW - cols * lw) / cols] * cols, hAlign="LEFT")
        t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE),
                               ("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 2),
                               ("BOTTOMPADDING", (0, 0), (-1, -1), 2.4)]))
        return t

    def ts(x):
        try:
            return datetime.fromtimestamp(float(x), RIGA).strftime("%d.%m.%Y %H:%M:%S")
        except (TypeError, ValueError):
            return "—"

    passed = doc["passed"]
    story = []
    verdict = (f"<font color='#2E7D32'>ATBILST</font>" if passed else "<font color='#9E3039'>NEATBILST</font>")
    story += [P("METROLOĢISKĀ LAUKA PĀRBAUDE · ĀTRUMA MĒRĪJUMU SALĪDZINĀŠANA AR ATSAUCES IERĪCI", "small"),
              Spacer(1, 1.5 * mm), P(f"Protokols {E(doc['protocol_id'])}", "h1"), Spacer(1, 1 * mm),
              P(f"Rezultāts: <b>{verdict}</b> pieņemšanas kritērijiem", "body"), Spacer(1, 2 * mm)]
    story.append(KeepTogether([P("1. Pārbaudes dati", "h2"), kv([
        ("Kamera / ierīce", (f"{E(doc.get('camera_name'))} ({E(doc.get('camera_id'))})" if doc.get("camera_name")
                             else E(doc.get("camera_id"))) + f" · ierīce {E(doc.get('device_id'))}"),
        ("Vieta", E(sess.get("location"))),
        ("Atsauces ierīce", f"{E(sess.get('reference_device'))}, sērijas Nr. {E(sess.get('reference_serial'))}"),
        ("Atsauces kalibrācijas sertifikāts", E(sess.get("reference_cert"))),
        ("Pārbaudi veica", E(sess.get("operator"))),
        ("Apstākļi", E(sess.get("conditions"))),
        ("Pulksteņu nobīde / sasaistes logs", f"{E(sess.get('clock_offset_s'))} s / ±{E(sess.get('match_window_s'))} s"),
        ("Caurbraucienu datu avots", E(doc.get("passage_source"))),
        ("Sagatavots", f"{E(doc.get('created_at'))} · {E(doc.get('created_by'))}"),
    ])]))
    cal = doc.get("calibration") or {}
    sw = doc.get("software") or {}
    story.append(KeepTogether([P("2. Kalibrācija un programmatūra", "h2"), kv([
        ("Kalibrācijas versija / SHA-256", f"{E(cal.get('calibration_version'))} · "
                                           f"<font name='{F['mono']}' size='7'>{E(cal.get('calibration_hash'))}</font>"),
        ("Programmatūras koda SHA-256", f"<font name='{F['mono']}' size='7'>{E(sw.get('code_sha256'))}</font>"),
        ("Modeļi", E(", ".join(f"{m.get('name')}" + (f" ({m['sha256'][:12]}…)" if m.get("sha256") else "")
                               for m in sw.get("models") or []))),
    ])]))
    tol_txt = (f"±{crit['tol_abs_kmh']:g} km/h līdz {crit['tol_switch_kmh']:g} km/h, ±{crit['tol_pct']:g} % virs")
    s_rows = [("Braucieni kopā / sasaistīti / izmantoti",
               f"{stats['n_runs']} / {stats['n_matched']} / {stats['n_used']}"),
              ("Nesasaistīti / neviennozīmīgi / ierīces noraidīti",
               f"{stats['n_unmatched']} / {stats['n_ambiguous']} / {stats['n_rejected_by_device']}"),
              ("Pieļaujamā kļūda", E(tol_txt))]
    if stats.get("n_used"):
        ci = stats.get("ci95_mean_kmh")
        s_rows += [("Vidējā nobīde (mērītais − atsauce)", f"{stats['mean_error_kmh']:+.2f} km/h ({stats['mean_error_pct']:+.2f} %)"
                    + (f"; 95 % TI [{ci[0]:+.2f}; {ci[1]:+.2f}]" if ci else "")),
                   ("Standartnovirze", f"{stats['std_error_kmh']:.2f} km/h"),
                   ("Maks. |kļūda| / RMSE", f"{stats['max_abs_error_kmh']:.2f} / {stats['rmse_kmh']:.2f} km/h"),
                   ("Robežās", f"{stats['n_within']} no {stats['n_used']} ({100 * stats['share_within']:.1f} %)"),
                   ("Atsauces ātrumu diapazons", f"{stats['min_ref_kmh']:g}–{stats['max_ref_kmh']:g} km/h"),
                   ("Inkriminējamais > atsauces", f"{stats['n_overcharge']}")]
    story.append(KeepTogether([P("3. Rezultāti", "h2"), kv(s_rows)]))

    crow = [[P("Kritērijs", "label"), P("Vērtība", "label"), P("Robeža", "label"), P("Rezultāts", "label")]]
    for c in doc["checks"]:
        val = c["value"]
        crow.append([P(E(CHECK_LV.get(c["code"], c["code"])), "cell"),
                     P(E(f"{val:.4g}" if isinstance(val, float) else val), "cell"),
                     P(E(f"{c['limit']:.4g}" if isinstance(c["limit"], float) else c["limit"]), "cell"),
                     P("<font color='#2E7D32'>atbilst</font>" if c["ok"] else "<font color='#9E3039'>neatbilst</font>",
                       "cell")])
    ct = Table(crow, colWidths=[CW * 0.46, CW * 0.18, CW * 0.18, CW * 0.18], hAlign="LEFT")
    ct.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                            ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story.append(KeepTogether([P("4. Pieņemšanas kritēriji", "h2"), ct]))

    # Grafiks: kļūda pret atsauces ātrumu ar pieļaujamās kļūdas joslu
    used = [r for r in doc["rows"] if r.get("error_kmh") is not None and r["status"] == "matched"]
    if used:
        gw, gh = CW, 62 * mm
        dr = Drawing(gw, gh)
        x0, y0, pw, ph = 14 * mm, 8 * mm, gw - 18 * mm, gh - 12 * mm
        vmin = min(r["ref_kmh"] for r in used)
        vmax = max(r["ref_kmh"] for r in used)
        if vmax - vmin < 10:
            vmin, vmax = vmin - 5, vmax + 5
        emax = max(max(abs(r["error_kmh"]) for r in used), max(tolerance_kmh(vmax, crit), tolerance_kmh(vmin, crit))) * 1.25
        X = lambda v: x0 + (v - vmin) / (vmax - vmin) * pw  # noqa: E731
        Y = lambda e: y0 + (e + emax) / (2 * emax) * ph  # noqa: E731
        dr.add(Rect(x0, y0, pw, ph, strokeColor=LINE, fillColor=None, strokeWidth=0.5))
        steps = 40
        pts_hi = [(vmin + (vmax - vmin) * i / steps) for i in range(steps + 1)]
        for sign in (1, -1):
            for a, b in zip(pts_hi, pts_hi[1:]):
                dr.add(Line(X(a), Y(sign * tolerance_kmh(a, crit)), X(b), Y(sign * tolerance_kmh(b, crit)),
                            strokeColor=AMBER, strokeWidth=0.8, strokeDashArray=[3, 2]))
        dr.add(Line(x0, Y(0), x0 + pw, Y(0), strokeColor=MUTED, strokeWidth=0.4))
        for r in used:
            dr.add(Circle(X(r["ref_kmh"]), Y(r["error_kmh"]), 1.6,
                          fillColor=GREEN if r.get("within") else CARMINE, strokeColor=None))
        for i in range(5):
            v = vmin + (vmax - vmin) * i / 4
            dr.add(String(X(v), 2.5 * mm, f"{v:.0f}", fontName=F["regular"], fontSize=6.5, fillColor=MUTED,
                          textAnchor="middle"))
        for e in (-emax * 0.8, 0, emax * 0.8):
            dr.add(String(x0 - 1.5 * mm, Y(e) - 2, f"{e:+.1f}", fontName=F["regular"], fontSize=6.5, fillColor=MUTED,
                          textAnchor="end"))
        dr.add(String(x0 + pw, gh - 3 * mm, "kļūda, km/h  ·  atsauces ātrums, km/h  ·  - - - pieļaujamā kļūda",
                      fontName=F["regular"], fontSize=6.5, fillColor=MUTED, textAnchor="end"))
        story.append(KeepTogether([P("5. Kļūdu sadalījums", "h2"), dr]))

    hdr = ["#", "Laiks (Rīga)", "Atsauce", "Mērīts", "Kļūda", "Robeža", "Inkrim.", "Statuss"]
    data = [[P(h, "label") for h in hdr]]
    for i, r in enumerate(doc["rows"], 1):
        data.append([P(str(i), "cell"), P(ts(r["ts"]), "cell"), P(f"{r['ref_kmh']:.1f}", "cell"),
                     P(E(f"{r['measured_kmh']:.1f}" if r.get("measured_kmh") is not None else None), "cell"),
                     P(E(f"{r['error_kmh']:+.2f}" if r.get("error_kmh") is not None else None), "cell"),
                     P(E(f"±{r['tol_kmh']:.2f}" if r.get("tol_kmh") is not None else None), "cell"),
                     P(E(r.get("chargeable_kmh")), "cell"),
                     P(E(STATUS_LV.get(r["status"], r["status"]))
                       + ("" if r.get("within", True) or r["status"] != "matched" else
                          " · <font color='#9E3039'>ārpus robežām</font>"), "cell")])
    rt = Table(data, colWidths=[8 * mm, 32 * mm, 16 * mm, 16 * mm, 16 * mm, 16 * mm, 15 * mm, CW - 119 * mm],
               repeatRows=1, hAlign="LEFT")
    rt.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.3, LINE), ("LEFTPADDING", (0, 0), (-1, -1), 1),
                            ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5)]))
    story += [P("6. Braucienu saraksts", "h2"), rt]

    refs = [P(f"•&nbsp;{E(x)}", "small") for x in doc.get("references") or []]
    story.append(KeepTogether([
        P("7. Atsauces un ierobežojumi", "h2"), *refs, Spacer(1, 1.5 * mm),
        P("Šis ir ierīces turētāja iekšējās lauka pārbaudes protokols. Tas neaizstāj mērīšanas līdzekļa tipa "
          "apstiprināšanu un verificēšanu (LNMC / akreditēta institūcija) un nav metroloģiskās verificēšanas "
          "sertifikāts.", "small"),
        Spacer(1, 2 * mm),
        P(f"JSON SHA-256: <font name='{F['mono']}'>{E(json_sha256)}</font>. PDF jaucējvērtība un ierīces HMAC "
          "paraksts – signature.txt un audita žurnālā.", "small"),
        Spacer(1, 8 * mm),
        Table([[P("Pārbaudi veica: ______________________", "body"), P("Apstiprināja: ______________________", "body")],
               [P("(vārds, uzvārds, paraksts, datums)", "small"), P("(vārds, uzvārds, paraksts, datums)", "small")]],
              colWidths=[CW / 2, CW / 2], hAlign="LEFT")]))

    class NC(rl_canvas.Canvas):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            self._pages = []

        def showPage(self):
            self._pages.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            n = len(self._pages)
            for state in self._pages:
                self.__dict__.update(state)
                self.saveState()
                self.setFillColor(CARMINE)
                self.rect(0, H - 11 * mm, W, 11 * mm, fill=1, stroke=0)
                self.setFillColor(colors.white)
                self.setFont(F["bold"], 10.5)
                self.drawString(LM, H - 7.2 * mm, system_name)
                self.setFont(F["regular"], 8.5)
                self.drawRightString(W - RM, H - 7.2 * mm, "Metroloģiskās lauka pārbaudes protokols")
                self.setStrokeColor(LINE)
                self.line(LM, 13 * mm, W - RM, 13 * mm)
                self.setFillColor(MUTED)
                self.setFont(F["regular"], 7)
                self.drawString(LM, 9.2 * mm, f"Protokols {doc['protocol_id']} · {doc.get('created_at')}")
                self.setFont(F["bold"], 7.5)
                self.drawRightString(W - RM, 9.2 * mm, f"Lapa {self._pageNumber} no {n}")
                self.restoreState()
                super().showPage()
            super().save()

    SimpleDocTemplate(str(out), pagesize=A4, leftMargin=LM, rightMargin=RM, topMargin=16 * mm, bottomMargin=17 * mm,
                      title=f"Metroloģiskās pārbaudes protokols {doc['protocol_id']}", author=system_name,
                      creator="AI RADAR Latvija").build(story, canvasmaker=NC)
    return out
