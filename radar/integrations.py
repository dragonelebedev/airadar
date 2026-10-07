"""Ārējo valsts sistēmu adapteri (CSDD, LTAB OCTA, tehniskā apskate, meklēšana, EUCARIS, e-adrese).

Arhitektūra
-----------
• `Adapter` – kopīgā bāze: HTTP transports ar mTLS (klienta sertifikāts + CA saišķis), OAuth2
  client-credentials vai bearer autentifikācija, taimauti, atkārtojumi ar eksponenciālu atkāpi un
  nejaušību (tikai tīkla kļūdām, 429 un 5xx), ķēdes pārtraucējs (circuit breaker), TTL kešatmiņa.
• `ProcessingLog` – katra vaicājuma apstrādes nolūka žurnāls (kas, kāpēc, lietas numurs, pamatojums;
  VDAR 30. pants, Direktīvas (ES) 2016/680 25. pants – žurnalēšana). Datu subjekts (numura zīme)
  žurnālā glabājas tikai kā HMAC pseidonīms (tā pati atslēga kā caurbraucieniem).
• `RegistryFacade` – saderīga ar veco `registry.lookup(plate)` saskarni: apvieno CSDD TL datus,
  OCTA, tehnisko apskati un meklēšanas pārbaudi vienā vārdnīcā (MockRegistry formātā).
• `Notifier` – lēmuma nosūtīšana uz e-adresi (VDAA) un webhook uz VMS.

Konfigurācija: system.yaml → `integrations` (sk. docs/INTEGRATIONS_LV.md). Noslēpumi NEKAD netiek
glabāti YAML – tikai vides mainīgā nosaukums (`*_env`) vai faila ceļš (`*_file`).
Ja reāls (http) adapteris nav pieejams, sistēma NEKAD neizmanto mock datus – pārbaude tiek
atzīmēta kā neizdevusies un sankcija netiek piemērota (piem. OCTA kļūda ≠ "nav OCTA").
"""
from __future__ import annotations

import base64
import contextlib
import contextvars
import hashlib
import hmac
import json
import logging
import os
import queue
import random
import sqlite3
import ssl
import threading
import time
import urllib.request
from collections import OrderedDict, deque
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote, urlsplit

from .legal import plates

log = logging.getLogger("radar.integrations")

# ====================================================================== mock dati
_MAKES = [("Volkswagen", "Golf", "car"), ("Toyota", "RAV4", "car"), ("Škoda", "Octavia", "car"),
          ("Audi", "A6", "car"), ("BMW", "520d", "car"), ("Volvo", "XC60", "car"),
          ("Tesla", "Model Y", "car"), ("Ford", "Transit", "car"), ("Renault", "Clio", "car"),
          ("Mercedes-Benz", "Actros", "truck"), ("Scania", "R450", "truck"),
          ("Solaris", "Urbino 18", "bus"), ("Yamaha", "MT-07", "motorcycle")]
_COLORS = ["balta", "melna", "pelēka", "sudraba", "zila", "sarkana", "zaļa"]
MOCK_SOURCE = "MOCK (testa dati, nav CSDD)"


class MockRegistry:
    """Deterministisks testa reģistrs (dati atkarīgi no numura jaucējvērtības).
    Ap 6% bez OCTA, 8% ar nokavētu tehnisko apskati – lai demonstrētu pārbaudes."""

    name = "mock"

    def lookup(self, plate: str) -> dict | None:
        if not plate:
            return None
        h = int(hashlib.sha256(plate.encode()).hexdigest(), 16)
        info = plates.parse(plate)
        # Īstais reģistrs ārvalstu vai kļūdaini nolasītus numurus neatrod; personalizētie – reti
        if not info.valid or (info.kind == "personalized" and h % 100 >= 3):
            return None
        # Reālistisks sadalījums: ~90% vieglie, 6% kravas, 2% autobusi, 2% motocikli
        pct = (h >> 64) % 100
        pool = [m for m in _MAKES if m[2] == ("car" if pct < 90 else "truck" if pct < 96
                                              else "bus" if pct < 98 else "motorcycle")]
        make, model, cls = pool[h % len(pool)]
        today = date.today()
        ta_ok = (h >> 8) % 100 >= 8
        octa_ok = (h >> 16) % 100 >= 6
        mass = {"car": 1900, "truck": 18000, "bus": 28000, "motorcycle": 400}[cls]
        return {
            "source": MOCK_SOURCE,
            "plate": plate,
            "make": make, "model": model, "vclass": cls,
            "category": {"car": "M1", "truck": "N3", "bus": "M3", "motorcycle": "L3e"}[cls],
            "mass_kg": mass,
            "color": _COLORS[(h >> 24) % len(_COLORS)],
            "year": 2005 + (h >> 32) % 20,
            "registered": (h >> 40) % 100 >= 2,
            "stolen": (h >> 48) % 1000 == 7,
            "inspection_valid_until": (today + timedelta(
                days=((h >> 56) % 700) + 1 if ta_ok else -((h >> 56) % 90) - 1)).isoformat(),
            "inspection_valid": ta_ok,
            "insurance": {"valid": octa_ok, "insurer": "Testa apdrošinātājs" if octa_ok else None,
                          "policy": f"LV-T-{h % 10**8:08d}" if octa_ok else None},
            "owner": {"type": "fiziska persona", "name": "Testa Īpašnieks", "e_address": True},
        }


_MOCK = MockRegistry()

# ====================================================================== apstrādes nolūki
PURPOSES: dict[str, dict] = {
    "violation_detection": {
        "lv": "Pārkāpuma fiksēšana ar tehnisko līdzekli un TL identificēšana",
        "ru": "Фиксация нарушения техническим средством и идентификация ТС",
        "en": "Recording an offence with a technical means and identifying the vehicle",
        "basis": "CSL 43.6 un 43.7 pants; likums \"Par fizisko personu datu apstrādi kriminālprocesā "
                 "un administratīvā pārkāpuma procesā\""},
    "violation_review": {
        "lv": "Lietas pārbaude pirms lēmuma (četru acu princips)",
        "ru": "Проверка дела перед решением (принцип четырёх глаз)",
        "en": "Case review before decision (four-eyes principle)",
        "basis": "Administratīvās atbildības likums; CSL 43.6 pants"},
    "decision_delivery": {
        "lv": "Lēmuma paziņošana transportlīdzekļa īpašniekam (turētājam)",
        "ru": "Уведомление владельца (держателя) ТС о решении",
        "en": "Serving the decision on the vehicle owner (keeper)",
        "basis": "Oficiālās elektroniskās adreses likums; Administratīvās atbildības likums"},
    "foreign_owner": {
        "lv": "Ārvalstī reģistrēta TL īpašnieka noskaidrošana",
        "ru": "Установление владельца ТС, зарегистрированного за рубежом",
        "en": "Identifying the owner of a vehicle registered abroad",
        "basis": "Direktīva (ES) 2015/413 (pārrobežu informācijas apmaiņa, EUCARIS); CSL 43.6 pants"},
    "wanted_check": {
        "lv": "Meklēšanā esoša transportlīdzekļa pārbaude",
        "ru": "Проверка ТС, находящегося в розыске",
        "en": "Wanted / stolen vehicle check",
        "basis": "Likums \"Par policiju\"; Iekšlietu ministrijas Informācijas centra reģistri (pieņēmums)"},
    "system_test": {
        "lv": "Savienojuma pārbaude (administrators, testa numurs)",
        "ru": "Проверка соединения (администратор, тестовый номер)",
        "en": "Connection test (administrator, test plate)",
        "basis": "Informācijas sistēmas drošības uzturēšana (VDAR 32. pants)"},
}

_CTX: contextvars.ContextVar[dict | None] = contextvars.ContextVar("radar_integration_ctx", default=None)


@contextlib.contextmanager
def query_context(purpose: str, case_id: str | None = None, user: str = "system",
                  legal_basis: str | None = None):
    """Apstrādes nolūka konteksts visiem šī pavediena vaicājumiem:

        with integrations.query_context("violation_review", case_id=v["uid"], user=u["username"]):
            reg = svc.registry.lookup(plate)
    """
    if purpose not in PURPOSES:
        raise ValueError(f"nezināms apstrādes nolūks: {purpose}")
    tok = _CTX.set({"purpose": purpose, "case_id": case_id, "user": user or "system",
                    "legal_basis": legal_basis or PURPOSES[purpose]["basis"]})
    try:
        yield
    finally:
        _CTX.reset(tok)


def current_context() -> dict:
    c = _CTX.get()
    if c:
        return dict(c)
    return {"purpose": "violation_detection", "case_id": None, "user": "system:camera",
            "legal_basis": PURPOSES["violation_detection"]["basis"]}


# ====================================================================== kļūdas
class AdapterError(Exception):
    """Neatkārtojama kļūda (konfigurācija, 4xx, nederīga atbilde)."""


class RetryableError(AdapterError):
    def __init__(self, msg: str, retry_after: float | None = None):
        super().__init__(msg)
        self.retry_after = retry_after


class NotFound(AdapterError):
    pass


class CircuitOpenError(AdapterError):
    pass


class AdapterDisabled(AdapterError):
    pass


# ====================================================================== palīgklases
class TTLCache:
    """LRU kešatmiņa ar derīguma termiņu; negatīvie rezultāti (None) – īsāku termiņu."""

    _MISS = object()

    def __init__(self, ttl_s: float = 3600, negative_ttl_s: float = 300, maxsize: int = 50_000):
        self.ttl, self.neg_ttl, self.maxsize = float(ttl_s), float(negative_ttl_s), int(maxsize)
        self._d: OrderedDict[Any, tuple[float, Any]] = OrderedDict()
        self._lock = threading.Lock()
        self.hits = self.misses = 0

    def get(self, key):
        now = time.monotonic()
        with self._lock:
            it = self._d.get(key)
            if it is None or it[0] < now:
                if it is not None:
                    del self._d[key]
                self.misses += 1
                return self._MISS
            self._d.move_to_end(key)
            self.hits += 1
            return it[1]

    def put(self, key, value):
        if self.ttl <= 0:
            return
        exp = time.monotonic() + (self.neg_ttl if value is None else self.ttl)
        with self._lock:
            self._d[key] = (exp, value)
            self._d.move_to_end(key)
            while len(self._d) > self.maxsize:
                self._d.popitem(last=False)

    def clear(self):
        with self._lock:
            self._d.clear()

    def __len__(self):
        return len(self._d)


class CircuitBreaker:
    """closed → (N kļūdas pēc kārtas) → open → (reset_s) → half_open → 1 veiksmīgs → closed."""

    def __init__(self, failures: int = 5, reset_s: float = 30.0, clock: Callable[[], float] = time.monotonic):
        self.threshold, self.reset_s, self.clock = max(1, int(failures)), float(reset_s), clock
        self.state, self.fails, self.opened_at = "closed", 0, 0.0
        self._lock = threading.Lock()
        self._trial = False

    def allow(self) -> bool:
        with self._lock:
            if self.state == "closed":
                return True
            if self.state == "open" and self.clock() - self.opened_at >= self.reset_s:
                self.state, self._trial = "half_open", False
            if self.state == "half_open" and not self._trial:
                self._trial = True
                return True
            return False

    def success(self):
        with self._lock:
            self.state, self.fails, self._trial = "closed", 0, False

    def failure(self):
        with self._lock:
            self.fails += 1
            if self.state == "half_open" or self.fails >= self.threshold:
                self.state, self.opened_at, self._trial = "open", self.clock(), False

    def as_dict(self) -> dict:
        return {"state": self.state, "consecutive_failures": self.fails,
                "retry_in_s": max(0.0, round(self.reset_s - (self.clock() - self.opened_at), 1))
                if self.state == "open" else 0.0}


def _read_secret(cfg: dict, base: str) -> str | None:
    """Noslēpums no vides mainīgā (`<base>_env`) vai faila (`<base>_file`). Vērtība netiek žurnalēta."""
    env = cfg.get(f"{base}_env")
    if env:
        v = os.environ.get(str(env))
        if v:
            return v.strip()
    fp = cfg.get(f"{base}_file")
    if fp:
        try:
            return Path(str(fp)).read_text(encoding="utf-8").strip()
        except OSError as e:
            log.warning("noslēpuma fails %s nav nolasāms: %s", base, type(e).__name__)
    if cfg.get(base):  # mantota konfigurācija (token: ...) – atbalstīta, bet nav ieteicama
        log.warning("noslēpums '%s' glabājas YAML – pārvietojiet uz %s_env / %s_file", base, base, base)
        return str(cfg[base])
    return None


def _validate_url(url: str, allow_http: bool = False) -> str:
    u = urlsplit(str(url or ""))
    if u.scheme not in (("https", "http") if allow_http else ("https",)):
        raise AdapterError("URL jābūt https:// (http – tikai ar allow_insecure_http testa vidē)")
    if not u.hostname or u.username or u.password:
        raise AdapterError("nederīgs URL (nav resursdatora vai satur akreditācijas datus)")
    return str(url).rstrip("/")


def _redact_url(url: str | None) -> str | None:
    if not url:
        return None
    u = urlsplit(url)
    return f"{u.scheme}://{u.hostname}{':' + str(u.port) if u.port else ''}{u.path}"


# ====================================================================== autentifikācija
class NoAuth:
    kind = "none"
    can_refresh = False

    def headers(self, transport: "HttpTransport") -> dict:
        return {}

    def invalidate(self):
        pass


class BearerAuth(NoAuth):
    kind = "bearer"

    def __init__(self, cfg: dict):
        self.cfg = cfg

    def headers(self, transport):
        tok = _read_secret(self.cfg, "token")
        if not tok:
            raise AdapterError("bearer marķieris nav konfigurēts (token_env / token_file)")
        return {"Authorization": f"Bearer {tok}"}


class OAuth2ClientCredentials(NoAuth):
    """OAuth 2.0 client credentials (RFC 6749 4.4) ar marķiera kešošanu.
    auth_method: client_secret_post | client_secret_basic | tls_client_auth (RFC 8705, mTLS)."""

    kind = "oauth2"
    can_refresh = True

    def __init__(self, cfg: dict, allow_http: bool = False):
        self.cfg = cfg
        self.token_url = _validate_url(cfg.get("token_url", ""), allow_http)
        self.client_id = str(cfg.get("client_id") or "")
        if not self.client_id:
            raise AdapterError("oauth2: nav client_id")
        self.method = cfg.get("auth_method", "client_secret_post")
        self.scope, self.audience = cfg.get("scope"), cfg.get("audience")
        self._tok: str | None = None
        self._exp = 0.0
        self._lock = threading.Lock()

    def invalidate(self):
        with self._lock:
            self._tok, self._exp = None, 0.0

    def headers(self, transport):
        with self._lock:
            if not self._tok or time.time() >= self._exp:
                self._fetch(transport)
            return {"Authorization": f"Bearer {self._tok}"}

    def _fetch(self, transport: "HttpTransport"):
        data = {"grant_type": "client_credentials"}
        if self.scope:
            data["scope"] = str(self.scope)
        if self.audience:
            data["audience"] = str(self.audience)
        hdrs = {"Accept": "application/json"}
        if self.method == "tls_client_auth":
            data["client_id"] = self.client_id
        else:
            sec = _read_secret(self.cfg, "client_secret")
            if not sec:
                raise AdapterError("oauth2: client_secret nav konfigurēts (client_secret_env / _file)")
            if self.method == "client_secret_basic":
                raw = f"{quote(self.client_id, safe='')}:{quote(sec, safe='')}".encode()
                hdrs["Authorization"] = "Basic " + base64.b64encode(raw).decode()
            else:
                data.update(client_id=self.client_id, client_secret=sec)
        try:
            r = transport.client.post(self.token_url, data=data, headers=hdrs)
        except Exception as e:  # tīkla kļūda
            raise RetryableError(f"oauth2 marķiera pieprasījums: {type(e).__name__}") from None
        if r.status_code >= 500 or r.status_code == 429:
            raise RetryableError(f"oauth2 marķiera serveris HTTP {r.status_code}")
        if r.status_code != 200:
            raise AdapterError(f"oauth2 marķieris atteikts (HTTP {r.status_code})")
        try:
            js = r.json()
            self._tok = str(js["access_token"])
            self._exp = time.time() + max(30.0, float(js.get("expires_in", 300)) - 60.0)
        except Exception:
            raise AdapterError("oauth2: nederīga marķiera atbilde") from None


# ====================================================================== transports
class HttpTransport:
    """httpx klients ar mTLS. Pāradresācijas netiek sekotas (SSRF aizsardzība)."""

    def __init__(self, base_url: str, tls: dict | None, auth_cfg: dict | None, timeout: float,
                 connect_timeout: float = 3.0, allow_http: bool = False, user_agent: str = "AI-RADAR"):
        import httpx  # lēna imports tikai reālajiem adapteriem

        self.base_url = _validate_url(base_url, allow_http)
        tls = tls or {}
        ctx = ssl.create_default_context(cafile=tls.get("ca_bundle") or None)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        if tls.get("client_cert"):
            pw = _read_secret(tls, "key_password")
            try:
                ctx.load_cert_chain(tls["client_cert"], tls.get("client_key") or None, password=pw)
            except (OSError, ssl.SSLError) as e:
                raise AdapterError(f"mTLS sertifikāts nav ielādējams: {type(e).__name__}") from None
        self.mtls = bool(tls.get("client_cert"))
        a = auth_cfg or {}
        kind = a.get("type", "none")
        self.auth = (OAuth2ClientCredentials(a, allow_http) if kind == "oauth2" else
                     BearerAuth(a) if kind == "bearer" else NoAuth())
        self.client = httpx.Client(verify=ctx, follow_redirects=False,
                                   timeout=httpx.Timeout(timeout, connect=min(timeout, connect_timeout)),
                                   headers={"User-Agent": user_agent, "Accept": "application/json"})
        self._httpx = httpx

    def request(self, method: str, path: str, *, params=None, json_body=None, headers=None):
        url = self.base_url + path
        for attempt in (0, 1):
            hdrs = dict(headers or {})
            hdrs.update(self.auth.headers(self))
            try:
                r = self.client.request(method, url, params=params, json=json_body, headers=hdrs)
            except self._httpx.TimeoutException:
                raise RetryableError("taimauts") from None
            except self._httpx.TransportError as e:
                raise RetryableError(f"tīkla kļūda: {type(e).__name__}") from None
            if r.status_code == 401 and self.auth.can_refresh and attempt == 0:
                self.auth.invalidate()
                continue
            break
        if r.status_code in (429, 500, 502, 503, 504):
            ra = r.headers.get("Retry-After")
            raise RetryableError(f"HTTP {r.status_code}",
                                 float(ra) if ra and ra.replace(".", "", 1).isdigit() else None)
        if r.status_code == 404:
            raise NotFound("nav atrasts")
        if 300 <= r.status_code < 400:
            raise AdapterError(f"negaidīta pāradresācija HTTP {r.status_code}")
        if r.status_code >= 400:
            raise AdapterError(f"HTTP {r.status_code}")
        return r

    def close(self):
        with contextlib.suppress(Exception):
            self.client.close()


# ====================================================================== apstrādes žurnāls
LOG_SCHEMA = """
CREATE TABLE IF NOT EXISTS integration_queries (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL NOT NULL, adapter TEXT NOT NULL, operation TEXT NOT NULL,
  subject TEXT, purpose TEXT NOT NULL, legal_basis TEXT, case_id TEXT, username TEXT,
  outcome TEXT NOT NULL, latency_ms REAL, cache_hit INTEGER DEFAULT 0, details TEXT
);
CREATE INDEX IF NOT EXISTS ix_iq_ts ON integration_queries(ts);
CREATE INDEX IF NOT EXISTS ix_iq_subject ON integration_queries(subject);
CREATE INDEX IF NOT EXISTS ix_iq_case ON integration_queries(case_id);
"""


class ProcessingLog:
    """Vaicājumu žurnāls: kas (lietotājs/sistēma), kāpēc (nolūks + juridiskais pamats), kura lieta,
    kurš reģistrs, rezultāts. Raksta fonā (neaizkavē kameras pavedienu) tajā pašā SQLite bāzē."""

    def __init__(self, db_path: Path | None, key: bytes | None, retention_days: int = 730,
                 log_cache_hits: bool = False):
        self.db_path, self.key = db_path, key or b""
        self.retention_s = max(1, int(retention_days)) * 86400
        self.log_cache_hits = bool(log_cache_hits)
        self.ring: deque[dict] = deque(maxlen=500)
        self._q: queue.Queue = queue.Queue(maxsize=100_000)
        self._conn: sqlite3.Connection | None = None
        self._lock = threading.Lock()
        self._last_purge = 0.0
        self._idle = threading.Event()
        self._idle.set()
        self.dropped = 0
        if db_path is not None:
            threading.Thread(target=self._writer, daemon=True, name="integration-log").start()

    def pseudonym(self, subject: str | None) -> str | None:
        if not subject:
            return None
        return hmac.new(self.key, str(subject).encode(), hashlib.sha256).hexdigest()

    def record(self, *, adapter: str, operation: str, subject: str | None, ctx: dict, outcome: str,
               latency_ms: float = 0.0, cache_hit: bool = False, details: dict | None = None):
        if cache_hit and not self.log_cache_hits:
            return
        row = {"ts": time.time(), "adapter": adapter, "operation": operation,
               "subject": self.pseudonym(subject), "purpose": ctx.get("purpose"),
               "legal_basis": ctx.get("legal_basis"), "case_id": ctx.get("case_id"),
               "username": ctx.get("user"), "outcome": outcome, "latency_ms": round(latency_ms, 1),
               "cache_hit": int(bool(cache_hit)),
               "details": json.dumps(details, ensure_ascii=False, default=str) if details else None}
        self.ring.append(row)
        if self.db_path is None:
            return
        self._idle.clear()
        try:
            self._q.put_nowait(row)
        except queue.Full:
            self.dropped += 1
            log.error("integrāciju žurnāla rinda pilna – ieraksts zaudēts (%d)", self.dropped)

    def _connect(self) -> sqlite3.Connection:
        if self._conn is None:
            self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False, timeout=30)
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.executescript(LOG_SCHEMA)
        return self._conn

    def _writer(self):
        while True:
            try:
                first = self._q.get(timeout=1.0)
            except queue.Empty:
                self._idle.set()
                continue
            batch = [first]
            with contextlib.suppress(queue.Empty):
                while len(batch) < 500:
                    batch.append(self._q.get_nowait())
            try:
                with self._lock:
                    c = self._connect()
                    c.executemany(
                        "INSERT INTO integration_queries (ts,adapter,operation,subject,purpose,legal_basis,"
                        "case_id,username,outcome,latency_ms,cache_hit,details) VALUES "
                        "(:ts,:adapter,:operation,:subject,:purpose,:legal_basis,:case_id,:username,"
                        ":outcome,:latency_ms,:cache_hit,:details)", batch)
                    if time.time() - self._last_purge > 3600:
                        c.execute("DELETE FROM integration_queries WHERE ts < ?",
                                  (time.time() - self.retention_s,))
                        self._last_purge = time.time()
                    c.commit()
            except Exception:
                log.exception("integrāciju žurnāla ieraksts neizdevās")
            if self._q.empty():
                self._idle.set()

    def flush(self, timeout: float = 5.0) -> bool:
        if self.db_path is None:
            return True
        end = time.time() + timeout
        while time.time() < end:
            if self._q.empty() and self._idle.wait(0.05) and self._q.empty():
                return True
        return False

    def query(self, limit: int = 200, adapter: str | None = None, case_id: str | None = None,
              subject: str | None = None, since: float | None = None) -> list[dict]:
        limit = max(1, min(int(limit), 5000))
        if self.db_path is None:
            rows = list(self.ring)[::-1]
            sh = self.pseudonym(subject) if subject else None
            return [r for r in rows if (not adapter or r["adapter"] == adapter)
                    and (not case_id or r["case_id"] == case_id) and (not sh or r["subject"] == sh)
                    and (since is None or r["ts"] >= since)][:limit]
        self.flush(2.0)
        sql, args = "SELECT * FROM integration_queries WHERE 1=1", []
        if adapter:
            sql += " AND adapter=?"
            args.append(adapter)
        if case_id:
            sql += " AND case_id=?"
            args.append(case_id)
        if subject:
            sql += " AND subject=?"
            args.append(self.pseudonym(subject))
        if since is not None:
            sql += " AND ts>=?"
            args.append(float(since))
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        with self._lock:
            return [dict(r) for r in self._connect().execute(sql, args).fetchall()]


# ====================================================================== adapteru bāze
@dataclass
class Common:
    timeout_s: float = 3.0
    connect_timeout_s: float = 2.0
    retries: int = 2
    backoff_s: float = 0.2
    backoff_max_s: float = 2.0
    deadline_s: float = 6.0
    breaker_failures: int = 5
    breaker_reset_s: float = 30.0
    cache_ttl_s: float = 3600.0
    negative_cache_ttl_s: float = 300.0
    cache_max: int = 50_000
    allow_insecure_http: bool = False
    user_agent: str = "AI-RADAR"

    @classmethod
    def from_cfg(cls, c: dict | None, device_id: str = "") -> "Common":
        c = c or {}
        out = cls(**{k: type(getattr(cls, k))(v) for k, v in c.items()
                     if k in cls.__dataclass_fields__ and k != "user_agent"})
        out.user_agent = f"AI-RADAR/2 ({device_id})" if device_id else "AI-RADAR/2"
        return out


class Adapter:
    """Kopīgā adaptera loģika: mock | http | disabled, kešatmiņa, atkārtojumi, pārtraucējs, žurnāls."""

    key = "base"
    title = {"lv": "", "ru": "", "en": ""}
    institution = ""

    def __init__(self, acfg: dict | None, common: Common, plog: ProcessingLog,
                 sleep: Callable[[float], None] = time.sleep):
        acfg = dict(acfg or {})
        self.cfg = acfg
        self.type = str(acfg.get("type", "mock"))
        if self.type not in ("mock", "http", "disabled"):
            log.error("%s: nezināms tips %r – adapteris atslēgts", self.key, self.type)
            self.type = "disabled"
        self.common, self.plog, self._sleep = common, plog, sleep
        g = lambda k: acfg.get(k, getattr(common, k))  # noqa: E731
        self.timeout, self.retries = float(g("timeout_s")), max(0, int(g("retries")))
        self.backoff, self.backoff_max = float(g("backoff_s")), float(g("backoff_max_s"))
        self.deadline = float(g("deadline_s"))
        self.breaker = CircuitBreaker(int(g("breaker_failures")), float(g("breaker_reset_s")))
        self.cache = TTLCache(float(g("cache_ttl_s")), float(g("negative_cache_ttl_s")), int(g("cache_max")))
        self.transport: HttpTransport | None = None
        self.config_error: str | None = None
        self.stats = {"calls": 0, "remote": 0, "errors": 0, "cache_hits": 0, "last_error": None,
                      "last_ok_ts": None, "last_latency_ms": None}
        if self.type == "http":
            try:
                self.transport = HttpTransport(acfg.get("base_url", ""), acfg.get("tls"), acfg.get("auth"),
                                               self.timeout, float(g("connect_timeout_s")),
                                               bool(acfg.get("allow_insecure_http", common.allow_insecure_http)),
                                               common.user_agent)
            except Exception as e:
                self.config_error = str(e) if isinstance(e, AdapterError) else type(e).__name__
                log.error("%s: konfigurācijas kļūda: %s", self.key, self.config_error)

    # ------------------------------------------------------------------
    def _path(self, name: str, default: str, **kw) -> str:
        tpl = str((self.cfg.get("paths") or {}).get(name, default))
        return tpl.format(**{k: quote(str(v), safe="") for k, v in kw.items()})

    def _call(self, operation: str, subject: str | None, remote: Callable[[], Any],
              mock: Callable[[], Any], cache_key=None, ctx: dict | None = None) -> Any:
        ctx = ctx or current_context()
        self.stats["calls"] += 1
        if self.type == "disabled":
            raise AdapterDisabled(f"{self.key} atslēgts")
        if cache_key is not None:
            hit = self.cache.get(cache_key)
            if hit is not TTLCache._MISS:
                self.stats["cache_hits"] += 1
                self.plog.record(adapter=self.key, operation=operation, subject=subject, ctx=ctx,
                                 outcome="ok" if hit is not None else "not_found", cache_hit=True)
                return hit
        t0 = time.monotonic()
        outcome, err, res = "ok", None, None
        try:
            if self.type == "mock":
                res = mock()
            else:
                res = self._remote(remote, t0)
            if res is None:
                outcome = "not_found"
        except NotFound:
            outcome, res = "not_found", None
        except CircuitOpenError as e:
            outcome, err = "circuit_open", e
        except AdapterError as e:
            outcome, err = "error", e
        except Exception as e:  # neparedzēta atbildes struktūra u.c.
            outcome, err = "error", AdapterError(f"{type(e).__name__}")
        lat = (time.monotonic() - t0) * 1000.0
        self.stats["last_latency_ms"] = round(lat, 1)
        if self.type == "http":
            self.stats["remote"] += 1
        self.plog.record(adapter=self.key, operation=operation, subject=subject, ctx=ctx, outcome=outcome,
                         latency_ms=lat, details={"mode": self.type, "error": str(err)} if err else
                         {"mode": self.type})
        if err is not None:
            self.stats["errors"] += 1
            self.stats["last_error"] = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {err}"
            raise err
        self.stats["last_ok_ts"] = time.time()
        if cache_key is not None:
            self.cache.put(cache_key, res)
        return res

    def _remote(self, fn: Callable[[], Any], t0: float) -> Any:
        if self.transport is None:
            raise AdapterError(f"{self.key}: nav konfigurēts ({self.config_error or 'base_url'})")
        if not self.breaker.allow():
            raise CircuitOpenError(f"{self.key}: ķēdes pārtraucējs atvērts")
        attempt = 0
        while True:
            try:
                res = fn()
                self.breaker.success()
                return res
            except NotFound:
                self.breaker.success()
                raise
            except RetryableError as e:
                attempt += 1
                delay = min(self.backoff_max, self.backoff * (2 ** (attempt - 1)))
                delay = delay * (0.5 + random.random() / 2)
                if e.retry_after is not None:
                    delay = max(delay, min(e.retry_after, self.backoff_max))
                if attempt > self.retries or (time.monotonic() - t0) + delay > self.deadline:
                    self.breaker.failure()
                    raise
                log.info("%s: %s – atkārtojums %d pēc %.2f s", self.key, e, attempt, delay)
                self._sleep(delay)
            except AdapterError:
                self.breaker.failure()
                raise
            except Exception:
                # Neparedzēta kļūda (ValueError/OSError u.c.) arī ir kļūme: citādi half_open izmēģinājums
                # paliek "aizņemts" un ķēde netiek atvērta/aizvērta līdz restartam
                self.breaker.failure()
                raise

    def _get_json(self, path: str, params: dict | None = None) -> Any:
        r = self.transport.request("GET", path, params=params)
        try:
            return r.json()
        except ValueError:
            raise AdapterError("atbilde nav JSON") from None

    def status(self) -> dict:
        return {"key": self.key, "title": self.title, "institution": self.institution, "type": self.type,
                "base_url": _redact_url(self.cfg.get("base_url")) if self.type == "http" else None,
                "mtls": bool(self.transport and self.transport.mtls),
                "auth": self.transport.auth.kind if self.transport else None,
                "config_error": self.config_error, "breaker": self.breaker.as_dict(),
                "cache": {"size": len(self.cache), "hits": self.cache.hits, "misses": self.cache.misses},
                **{k: v for k, v in self.stats.items()}}

    def close(self):
        if self.transport:
            self.transport.close()


# ====================================================================== konkrētie adapteri
def _mock_part(plate: str, fields: tuple[str, ...]) -> dict | None:
    d = _MOCK.lookup(plate)
    if d is None:
        return None
    return {k: d.get(k) for k in fields}


class CsddVehicleRegistry(Adapter):
    """CSDD Transportlīdzekļu un to vadītāju valsts reģistrs: TL dati un īpašnieks (turētājs)."""

    key = "csdd_vehicles"
    title = {"lv": "CSDD transportlīdzekļu reģistrs", "ru": "Регистр ТС CSDD", "en": "CSDD vehicle register"}
    institution = "Ceļu satiksmes drošības direkcija (CSDD)"
    FIELDS = ("source", "plate", "make", "model", "vclass", "category", "mass_kg", "color", "year",
              "registered", "owner")

    def vehicle(self, plate: str, ctx: dict | None = None) -> dict | None:
        def remote():
            js = self._get_json(self._path("vehicle", "/vehicles/{plate}", plate=plate))
            return self.normalize(js, plate)
        return self._call("vehicle", plate, remote, lambda: _mock_part(plate, self.FIELDS),
                          cache_key=("vehicle", plate), ctx=ctx)

    @staticmethod
    def normalize(js: Any, plate: str) -> dict | None:
        """Pieņemtā atbildes shēma (jāprecizē ar CSDD): sk. docs/INTEGRATIONS_LV.md."""
        if not isinstance(js, dict) or not js:
            return None
        cat = str(js.get("category") or "")
        vclass = js.get("vclass") or ("bus" if cat.startswith(("M2", "M3")) else
                                      "truck" if cat.startswith(("N2", "N3")) else
                                      "motorcycle" if cat.startswith("L") else "car")
        mass = js.get("mass_kg", js.get("max_mass_kg"))
        return {"source": "CSDD", "plate": plate, "make": js.get("make"), "model": js.get("model"),
                "vclass": vclass, "category": cat or None,
                "mass_kg": int(mass) if isinstance(mass, (int, float, str)) and str(mass).isdigit() else None,
                "color": js.get("color"), "year": js.get("year"),
                "registered": bool(js.get("registered", True)),
                "owner": js.get("owner") if isinstance(js.get("owner"), dict) else None}


class OctaRegistry(Adapter):
    """LTAB OCTA polišu datu bāze: vai TL konkrētajā datumā ir spēkā esoša OCTA."""

    key = "octa"
    title = {"lv": "OCTA (LTAB)", "ru": "ОСАГО (LTAB)", "en": "MTPL insurance (LTAB)"}
    institution = "Latvijas Transportlīdzekļu apdrošinātāju birojs (LTAB)"

    def policy(self, plate: str, on: date | None = None, ctx: dict | None = None) -> dict | None:
        on = on or date.today()

        def remote():
            js = self._get_json(self._path("policy", "/policies", plate=plate), {"plate": plate,
                                                                              "date": on.isoformat()})
            if not isinstance(js, dict) or not isinstance(js.get("valid"), bool):
                # bez skaidra true/false negatīvs secinājums nav pieļaujams
                raise AdapterError("nederīga OCTA atbilde (nav lauka valid: true|false)")
            return {"valid": js["valid"], "insurer": js.get("insurer"),
                    "policy": js.get("policy"), "valid_to": js.get("valid_to")}

        def mock():
            d = _MOCK.lookup(plate)
            return dict(d["insurance"]) if d else None
        return self._call("policy", plate, remote, mock, cache_key=("policy", plate, on.isoformat()), ctx=ctx)


class InspectionRegistry(Adapter):
    """CSDD valsts tehniskās apskates dati."""

    key = "inspection"
    title = {"lv": "Tehniskā apskate (CSDD)", "ru": "Техосмотр (CSDD)", "en": "Roadworthiness test (CSDD)"}
    institution = "Ceļu satiksmes drošības direkcija (CSDD)"

    def inspection(self, plate: str, ctx: dict | None = None) -> dict | None:
        def remote():
            js = self._get_json(self._path("inspection", "/inspections/{plate}", plate=plate))
            if not isinstance(js, dict):
                raise AdapterError("nederīga TA atbilde")
            until = js.get("valid_until")
            valid = js.get("valid")
            if valid is None and until:
                try:
                    valid = date.fromisoformat(str(until)[:10]) >= date.today()
                except ValueError:
                    raise AdapterError("nederīgs TA datums") from None
            if not isinstance(valid, bool):
                raise AdapterError("nederīga TA atbilde (nav valid vai valid_until)")
            return {"valid": valid, "valid_until": until}

        def mock():
            d = _MOCK.lookup(plate)
            return {"valid": d["inspection_valid"], "valid_until": d["inspection_valid_until"]} if d else None
        return self._call("inspection", plate, remote, mock, cache_key=("inspection", plate), ctx=ctx)


class WantedVehicles(Adapter):
    """Meklēšanā esošie TL (IeM Informācijas centrs / SIS II caur Valsts policiju) – pieņēmums."""

    key = "wanted"
    title = {"lv": "Meklēšanā esošie TL", "ru": "ТС в розыске", "en": "Wanted vehicles"}
    institution = "Iekšlietu ministrijas Informācijas centrs / Valsts policija"

    def check(self, plate: str, ctx: dict | None = None) -> dict:
        def remote():
            js = self._get_json(self._path("check", "/wanted/{plate}", plate=plate))
            if not isinstance(js, dict):
                raise AdapterError("nederīga meklēšanas atbilde")
            return {"wanted": bool(js.get("wanted")), "reference": js.get("reference")}

        def mock():
            d = _MOCK.lookup(plate)
            return {"wanted": bool(d and d.get("stolen")), "reference": None}
        try:
            r = self._call("check", plate, remote, mock, cache_key=("wanted", plate), ctx=ctx)
        except NotFound:
            r = None
        return r or {"wanted": False, "reference": None}


class EucarisClient(Adapter):
    """EUCARIS pārrobežu vaicājums par ārvalstī reģistrētu TL īpašnieku (Direktīva (ES) 2015/413).
    Vaicājumu veic Latvijas nacionālais kontaktpunkts (CSDD) – AI RADAR izsauc tā starpniekservisu."""

    key = "eucaris"
    title = {"lv": "EUCARIS (ārvalstu TL)", "ru": "EUCARIS (иностранные ТС)", "en": "EUCARIS (foreign vehicles)"}
    institution = "CSDD kā nacionālais kontaktpunkts (Direktīva (ES) 2015/413)"
    COUNTRIES = {"AT", "BE", "BG", "CY", "CZ", "DE", "DK", "EE", "ES", "FI", "FR", "GR", "HR", "HU", "IE", "IT",
                 "LT", "LU", "MT", "NL", "PL", "PT", "RO", "SE", "SI", "SK"}

    def owner(self, country: str, plate: str, when: datetime | None = None, ctx: dict | None = None) -> dict | None:
        country = str(country or "").upper()
        if country not in self.COUNTRIES:
            raise AdapterError("valsts nav Direktīvas (ES) 2015/413 dalībvalsts (vai nav norādīta)")
        plate = plates.clean(plate)
        if not 1 <= len(plate) <= 12:
            raise AdapterError("nederīgs numurs")
        when = when or datetime.now()

        def remote():
            r = self.transport.request("POST", self._path("owner", "/vehicle-owner-inquiries"),
                                       json_body={"country": country, "plate": plate,
                                                  "reference_time": when.isoformat(),
                                                  "offence": "speeding"})
            js = r.json()
            return js if isinstance(js, dict) else None

        def mock():
            return {"source": "MOCK EUCARIS", "country": country, "plate": plate, "found": False,
                    "note": "Testa režīms – reāls vaicājums iespējams tikai caur CSDD nacionālo kontaktpunktu"}
        return self._call("owner", f"{country}:{plate}", remote, mock,
                          cache_key=("owner", country, plate, when.date().isoformat()), ctx=ctx)


class EAdreseClient(Adapter):
    """Oficiālā elektroniskā adrese (VDAA e-adrese): lēmuma nosūtīšana adresātam."""

    key = "eadrese"
    title = {"lv": "e-adrese (VDAA)", "ru": "э-адрес (VDAA)", "en": "e-address (VDAA)"}
    institution = "Valsts digitālās attīstības aģentūra (VDAA)"

    def send(self, recipient: dict, pdf_path: str, meta: dict, ctx: dict | None = None) -> dict:
        rid = str(recipient.get("e_address_id") or recipient.get("id") or "")
        pdf = Path(pdf_path)

        def remote():
            if not rid:
                raise AdapterError("adresātam nav e-adreses identifikatora")
            data = pdf.read_bytes()
            if len(data) > 20 * 1024 * 1024:
                raise AdapterError("dokuments pārsniedz 20 MB")
            r = self.transport.request("POST", self._path("send", "/messages"), json_body={
                "recipient": rid, "subject": meta.get("subject"), "reference": meta.get("uid"),
                "attachments": [{"name": pdf.name, "content_type": "application/pdf",
                                 "sha256": hashlib.sha256(data).hexdigest(),
                                 "content_base64": base64.b64encode(data).decode()}]})
            js = r.json() if r.content else {}
            return {"channel": "e-adrese", "ok": True, "message_id": (js or {}).get("message_id"),
                    "ts": time.time()}

        def mock():
            log.info("[MOCK e-adrese] Lēmums %s nosūtīts", meta.get("uid"))
            return {"channel": "e-adrese (mock)", "ok": True, "ts": time.time()}
        return self._call("send", meta.get("plate"), remote, mock, ctx=ctx)


ADAPTERS: dict[str, type[Adapter]] = {c.key: c for c in (CsddVehicleRegistry, OctaRegistry, InspectionRegistry,
                                                         WantedVehicles, EucarisClient, EAdreseClient)}


# ====================================================================== fasāde
class RegistryFacade:
    """`lookup(plate)` → MockRegistry formāta vārdnīca (TL + OCTA + TA + meklēšana) vai None.

    Kļūdu gadījumā attiecīgā pārbaude NEtiek uzskatīta par negatīvu: atslēga netiek iestatīta
    (kamera to interpretē kā "nav pārkāpuma") un `checks` laukā ir "error"."""

    def __init__(self, adapters: dict[str, Adapter], plog: ProcessingLog):
        self.adapters, self.plog = adapters, plog

    # Saderība ar server.py: M.svc.registry.inner.name
    @property
    def inner(self):
        return self

    @property
    def name(self) -> str:
        types = {k: a.type for k, a in self.adapters.items() if k in ("csdd_vehicles", "octa", "inspection", "wanted")}
        vals = set(types.values())
        if len(vals) == 1:
            return vals.pop()
        return "mixed (" + ", ".join(f"{k}={v}" for k, v in types.items()) + ")"

    def __getitem__(self, key: str) -> Adapter:
        return self.adapters[key]

    def lookup(self, plate: str, *, purpose: str | None = None, case_id: str | None = None,
               user: str | None = None) -> dict | None:
        if not plate:
            return None
        info = plates.parse(plate)
        if not info.valid:   # datu minimizācija: nederīgus OCR rezultātus reģistrā nevaicājam
            return None
        ctx = current_context()
        if purpose:
            if purpose not in PURPOSES:
                raise ValueError(f"nezināms apstrādes nolūks: {purpose}")
            ctx.update(purpose=purpose, legal_basis=PURPOSES[purpose]["basis"])
        if case_id is not None:
            ctx["case_id"] = case_id
        if user:
            ctx["user"] = user
        checks: dict[str, str] = {}
        try:
            veh = self.adapters["csdd_vehicles"].vehicle(plate, ctx=ctx)
        except AdapterError as e:
            log.warning("CSDD reģistrs: %s", e)
            return None
        if veh is None:
            return None
        out = dict(veh)
        checks["csdd_vehicles"] = "ok"
        try:
            pol = self.adapters["octa"].policy(plate, ctx=ctx)
            if pol is not None:
                out["insurance"] = pol
                checks["octa"] = "ok"
            else:
                # 404 / tukša atbilde NAV pierādījums, ka polises nav (iespējama arī ceļa vai shēmas kļūda):
                # pārkāpums tiek fiksēts tikai pēc skaidras atbildes {"valid": false} (in dubio pro reo)
                checks["octa"] = "not_found"
        except AdapterDisabled:
            checks["octa"] = "disabled"
        except AdapterError as e:
            checks["octa"] = "error"
            log.warning("OCTA: %s", e)
        try:
            ins = self.adapters["inspection"].inspection(plate, ctx=ctx)
            if ins is not None:
                out["inspection_valid"], out["inspection_valid_until"] = ins["valid"], ins.get("valid_until")
                checks["inspection"] = "ok"
            else:
                checks["inspection"] = "not_found"
        except AdapterDisabled:
            checks["inspection"] = "disabled"
        except AdapterError as e:
            checks["inspection"] = "error"
            log.warning("TA: %s", e)
        try:
            w = self.adapters["wanted"].check(plate, ctx=ctx)
            out["stolen"] = bool(w.get("wanted"))
            checks["wanted"] = "ok"
        except AdapterDisabled:
            checks["wanted"] = "disabled"
        except AdapterError as e:
            checks["wanted"] = "error"
            log.warning("Meklēšana: %s", e)
        out["checks"] = checks
        return out

    def foreign_owner(self, country: str, plate: str, when: datetime | None = None, *,
                      case_id: str | None = None, user: str = "system") -> dict | None:
        with query_context("foreign_owner", case_id=case_id, user=user):
            return self.adapters["eucaris"].owner(country, plate, when)

    def status(self) -> dict:
        return {"name": self.name, "adapters": [a.status() for a in self.adapters.values()],
                "log": {"persistent": self.plog.db_path is not None, "dropped": self.plog.dropped,
                        "log_cache_hits": self.plog.log_cache_hits,
                        "retention_days": self.plog.retention_s // 86400}}

    def queries(self, **kw) -> list[dict]:
        return self.plog.query(**kw)

    def close(self):
        for a in self.adapters.values():
            a.close()


class CachedRegistry:
    """Mantota vienkārša TTL kešatmiņa ap jebkuru `lookup(plate)` objektu (atpakaļsaderībai)."""

    def __init__(self, inner, ttl_s: int = 3600):
        self.inner, self.ttl = inner, ttl_s
        self.cache: dict[str, tuple[float, dict | None]] = {}
        self.lock = threading.Lock()

    def lookup(self, plate: str) -> dict | None:
        now = time.time()
        with self.lock:
            hit = self.cache.get(plate)
            if hit and now - hit[0] < self.ttl:
                return hit[1]
        res = self.inner.lookup(plate)
        with self.lock:
            self.cache[plate] = (now, res)
            if len(self.cache) > 50_000:
                self.cache.clear()
        return res


# ====================================================================== paziņojumi
class Notifier:
    """Lēmuma nosūtīšana. mode: mock – tikai žurnāls; eadrese – caur EAdreseClient (VDAA)."""

    def __init__(self, mode: str = "mock", webhooks: list[str] | None = None,
                 eadrese: EAdreseClient | None = None):
        self.mode = mode
        self.webhooks = [w for w in (webhooks or []) if self._ok_hook(w)]
        self.eadrese = eadrese

    @staticmethod
    def _ok_hook(url: str) -> bool:
        u = urlsplit(str(url))
        if u.scheme not in ("http", "https") or not u.hostname:
            log.error("nederīgs webhook URL ignorēts")
            return False
        return True

    def send_decision(self, violation: dict, pdf_path: str, user: str = "system") -> dict:
        meta = {"uid": violation.get("uid"), "plate": violation.get("plate"),
                "subject": f"Lēmums administratīvā pārkāpuma lietā {violation.get('uid')}"}
        if self.mode == "mock" or self.eadrese is None:
            if self.mode != "mock":
                raise RuntimeError("e-adreses adapteris nav konfigurēts (integrations.eadrese)")
            log.info("[MOCK e-adrese] Lēmums %s nosūtīts", violation.get("uid"))
            return {"channel": "e-adrese (mock)", "ok": True, "ts": time.time()}
        owner = (violation.get("registry") or {}).get("owner") or {}
        with query_context("decision_delivery", case_id=violation.get("uid"), user=user):
            try:
                return self.eadrese.send(owner, pdf_path, meta)
            except AdapterError as e:
                # Nosūtīšana neizdevās → izņēmums, lai lieta netiktu atzīmēta kā "nosūtīta"
                raise RuntimeError(f"e-adrese: {e}") from None

    def webhook(self, event: dict):
        for url in self.webhooks:
            threading.Thread(target=self._post, args=(url, event), daemon=True).start()

    @staticmethod
    def _post(url: str, event: dict):
        try:
            data = json.dumps(event, ensure_ascii=False, default=str).encode()
            req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=3).read()
        except Exception as e:
            log.debug("Webhook: %s", type(e).__name__)


# ====================================================================== būvēšana
def _legacy(ic: dict) -> dict:
    """Vecā konfigurācija `registry: {type: http, url, token}` → `csdd_vehicles`."""
    out = dict(ic)
    reg = ic.get("registry") or {}
    if "csdd_vehicles" not in ic and reg:
        if reg.get("type") == "http":
            auth = {"type": "bearer"}
            for k in ("token", "token_env", "token_file"):
                if reg.get(k):
                    auth[k] = reg[k]
            out["csdd_vehicles"] = {"type": "http", "base_url": reg.get("url", ""), "auth": auth}
        else:
            out["csdd_vehicles"] = {"type": reg.get("type", "mock")}
    return out


def build(cfg: dict, db_path: Path | None = None, pseudo_key: bytes | None = None):
    """(RegistryFacade, Notifier) no system.yaml → integrations."""
    ic = _legacy(cfg.get("integrations", {}) or {})
    sysc = cfg.get("system", {}) or {}
    common = Common.from_cfg(ic.get("common"), str(sysc.get("device_id", "")))
    if db_path is None and sysc.get("data_dir"):
        db_path = Path(sysc["data_dir"]) / "radar.db"
    if pseudo_key is None and sysc.get("data_dir"):
        try:
            from .config import secret
            pseudo_key = secret(cfg, "plate_pseudonym")
        except Exception as e:
            log.warning("pseidonimizācijas atslēga nav pieejama: %s", type(e).__name__)
    lc = ic.get("processing_log", {}) or {}
    plog = ProcessingLog(db_path, pseudo_key, int(lc.get("retention_days", 730)),
                         bool(lc.get("log_cache_hits", False)))
    adapters = {k: cls(ic.get(k), common, plog) for k, cls in ADAPTERS.items()}
    facade = RegistryFacade(adapters, plog)
    mode = str(ic.get("notify", "mock"))
    notifier = Notifier(mode, ic.get("webhooks", []), adapters["eadrese"] if mode == "eadrese" else None)
    return facade, notifier
