"""Juridiskā loģika, valsts integrāciju adapteri, pierādījumu PDF un metroloģiskā lauka pārbaude."""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import random
import sys
import threading
import time
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from radar import evidence  # noqa: E402
from radar import integrations as I  # noqa: E402
from radar import metrology as MT  # noqa: E402
from radar.legal import law  # noqa: E402
from radar.storage import DB  # noqa: E402
from fastapi import FastAPI, Header, HTTPException, Query, Request  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from radar import api_legal, api_metrology  # noqa: E402

RUR = {"type": "rural_paved"}
URB = {"type": "urban"}
MW = {"type": "motorway"}


# ====================================================================== likums
def test_motorway_limits_and_winter_wrap():
    summer, winter = datetime(2026, 7, 1), datetime(2026, 1, 10)
    assert law.speed_limit(MW, "car", summer) == 120
    assert law.speed_limit(MW, "car", winter) == 110
    assert law.speed_limit(MW, "bus", summer) == 110
    assert law.speed_limit(MW, "bus", winter) == 100
    assert law.speed_limit(MW, "truck", winter, mass_kg=5000) == 100     # ≤ 7,5 t: 120/100
    assert law.speed_limit(MW, "truck", summer, mass_kg=5000) == 120
    assert law.speed_limit(MW, "truck", summer, mass_kg=18000) == 90     # > 7,5 t: CSN 101.2.
    # Ziemas periods pāri gadu mijai (01.12.–01.03.): robežas iekļautas, 29.02. – ziema
    assert law.speed_limit(MW, "car", datetime(2026, 12, 1)) == 110
    assert law.speed_limit(MW, "car", datetime(2028, 2, 29)) == 110
    assert law.speed_limit(MW, "car", datetime(2026, 3, 1)) == 120
    assert law.speed_limit(MW, "car", datetime(2026, 11, 30)) == 120
    info = law.speed_limit_info(MW, "car", winter)
    assert "103.4" in info["basis"] and info["category"] == "car"


def test_heavy_threshold_7_5t():
    assert law.vehicle_category("truck", 7500)[0] == "light"
    assert law.vehicle_category("truck", 7501)[0] == "heavy"
    assert law.vehicle_category("car", towing=True)[0] == "heavy"
    assert law.vehicle_category("bus")[0] == "bus"
    cat, notes = law.vehicle_category("truck")            # masa nav zināma → pēc klases + piezīme
    assert cat == "heavy" and any("7,5 t" in n for n in notes)
    assert law.speed_limit({"type": "rural_gravel"}, "truck", mass_kg=20000) == 80
    assert law.speed_limit({"type": "residential_zone"}, "truck", mass_kg=20000) == 20


def test_posted_and_posted_heavy():
    z = {"type": "rural_paved", "seasonal": {"value": 100, "from": "03-01", "to": "11-30"}, "posted_heavy": 80}
    assert law.speed_limit(z, "car", datetime(2026, 7, 1)) == 100
    assert law.speed_limit(z, "truck", datetime(2026, 7, 1), mass_kg=18000) == 80
    assert law.speed_limit(z, "truck", datetime(2026, 7, 1), mass_kg=3000) == 100   # ≤ 7,5 t – nav smagais
    assert law.speed_limit({"type": "urban", "posted": 30}, "car") == 30
    assert law.speed_limit({"type": "urban", "posted": 40, "posted_heavy": 30}, "truck", mass_kg=20000) == 30
    info = law.speed_limit_info({"type": "urban", "posted": 30}, "car")
    assert "102" in info["basis"]


def test_bus_uses_heavy_fine_table():
    bus = law.speeding_sanction(25, RUR, "bus")
    truck = law.speeding_sanction(25, RUR, "truck", mass_kg=18000)
    car = law.speeding_sanction(25, RUR, "car")
    assert bus.code.startswith("speeding.heavy_rural") and (bus.fine_min, bus.fine_max) == (truck.fine_min, truck.fine_max)
    assert car.code.startswith("speeding.light_rural")
    assert any("M2/M3" in n for n in bus.notes)
    # Kravas līdz 7,5 t – vieglo TL tabula
    assert law.speeding_sanction(25, RUR, "truck", mass_kg=3500).code.startswith("speeding.light_rural")


def test_owner_liability_fields():
    s = law.speeding_sanction(35, URB, "car")
    d = s.as_dict()
    assert d["liable"] == "owner" and d["points"] == 0 and d["owner_liability_ref"] == "CSL 43.6 pants"
    assert d["legal_ref"].startswith("CSL 55. panta") and d["fine_applied"] == d["fine_min"]
    assert d["driver_points"] >= 0 and d["verification"] in ("secondary", "unverified", "primary")
    if d["nsv"]:
        assert d["nsv"][0] * law.legal()["meta"]["nsv_eur"] == d["fine_min"]
    assert law.speeding_sanction(10, URB, "car") is None          # < 11 km/h – netiek sodīts


def test_format_ref():
    assert law.format_ref("55(7)") == "CSL 55. panta 7. daļa"
    assert law.format_ref("55(26.1)") == "CSL 55. panta 26.1 daļa"
    assert law.format_ref("43.6") == "CSL 43.6 pants"
    assert law.format_ref("71") == "CSL 71. pants"
    assert law.format_ref(None) == ""


def test_no_insurance_owner_heavy():
    light = law.other_sanction("no_insurance")
    heavy = law.other_sanction("no_insurance", mass_kg=18000, vehicle_class="truck")
    unknown = law.other_sanction("no_insurance", vehicle_class="truck")
    assert heavy.fine_min > light.fine_min
    assert (unknown.fine_min, unknown.fine_max) == (light.fine_min, light.fine_max)
    assert any("masa nav zināma" in n for n in unknown.notes)
    assert light.liable == "owner" and light.points == 0
    assert "71" in light.legal_ref


def test_chargeable_rounding_and_statement():
    assert law.chargeable_speed(53.0) == 50                       # bez epsilon kļūdām
    assert law.chargeable_speed(103.0) == 99                      # 103 − 3,09 = 99,91 → 99
    assert law.chargeable_speed(84.9, 1.0) == 79
    assert law.chargeable_speed(float("nan")) == 0
    assert law.chargeable_speed(84.9, float("nan")) == 0          # nezināma nenoteiktība → neinkriminē
    assert law.chargeable_speed(2.0) == 0
    txt = law.uncertainty_statement(84.9, 1.0)
    assert "79 km/h" in txt and "σ" in txt and "uz leju" in txt


def test_legal_yaml_provenance():
    cfg = law.legal()
    srcs = law.sources()
    for key in ("CSL", "CSN", "AAL", "parkapums"):
        assert key in srcs and str(srcs[key]["url"]).startswith("https://")
    for table, rows in cfg["speeding_fines"].items():
        for r in rows:
            assert r.get("ref") and "verification" in r and "verified" in r, (table, r)
            assert r["fine"][0] <= r["fine"][1]
    for code, r in cfg["other_fines"].items():
        assert r.get("ref") and "verification" in r, code
    summ = law.verification_summary()
    assert summ["total"] == summ["verified"] + summ["unverified"]
    assert any(i["key"] == "speed_limits" and i["verified"] for i in summ["items"])
    # Nepārbaudīts naudas sods nedrīkst būt atzīmēts kā pārbaudīts bez primārā avota
    for i in summ["items"]:
        if i["verified"]:
            assert i["verification"] in ("primary", "secondary-verbatim")


# ====================================================================== integrācijas
def _valid_mock_plate() -> str:
    for n in range(1000, 3000):
        p = f"AB{n}"
        if I.MockRegistry().lookup(p):
            return p
    raise AssertionError("nav testa numura")


def _facade(tmp_path=None, ic=None):
    cfg = {"integrations": ic or {}, "system": {"device_id": "LV-TEST"}}
    return I.build(cfg, db_path=(tmp_path / "radar.db") if tmp_path else None, pseudo_key=b"p" * 32)


def test_mock_facade_lookup():
    reg, notif = _facade()
    p = _valid_mock_plate()
    r = reg.lookup(p)
    assert r["plate"] == p and "insurance" in r and "inspection_valid" in r and "stolen" in r
    assert r["checks"] == {"csdd_vehicles": "ok", "octa": "ok", "inspection": "ok", "wanted": "ok"}
    assert reg.inner.name == "mock"
    assert reg.lookup("12345678") is None                     # nederīgs OCR – netiek vaicāts
    st = reg.status()
    assert {a["key"] for a in st["adapters"]} == set(I.ADAPTERS)


def test_error_is_not_no_insurance():
    reg, _ = _facade()
    p = _valid_mock_plate()

    def boom(*a, **k):
        raise I.AdapterError("LTAB nepieejams")
    reg.adapters["octa"].policy = boom
    reg.adapters["inspection"].inspection = boom
    r = reg.lookup(p)
    assert "insurance" not in r and "inspection_valid" not in r
    assert r["checks"]["octa"] == "error" and r["checks"]["inspection"] == "error"
    # kamera: (reg.get("insurance") or {}).get("valid", True) → True (nav pārkāpuma)
    assert (r.get("insurance") or {}).get("valid", True) is True


def test_disabled_adapter():
    reg, _ = _facade(ic={"octa": {"type": "disabled"}})
    r = reg.lookup(_valid_mock_plate())
    assert r["checks"]["octa"] == "disabled" and "insurance" not in r


def test_circuit_breaker():
    now = [0.0]
    b = I.CircuitBreaker(failures=2, reset_s=10, clock=lambda: now[0])
    assert b.allow()
    b.failure()
    assert b.allow()
    b.failure()
    assert b.state == "open" and not b.allow()
    now[0] = 11
    assert b.allow() and b.state == "half_open"
    assert not b.allow()                                       # tikai viens izmēģinājums
    b.failure()
    assert b.state == "open"
    now[0] = 22
    assert b.allow()
    b.success()
    assert b.state == "closed" and b.allow()


def test_ttl_cache(monkeypatch):
    t = [100.0]
    monkeypatch.setattr(I.time, "monotonic", lambda: t[0])
    c = I.TTLCache(ttl_s=60, negative_ttl_s=5, maxsize=2)
    c.put("a", {"x": 1})
    c.put("n", None)
    assert c.get("a") == {"x": 1} and c.get("n") is None
    t[0] += 6
    assert c.get("n") is I.TTLCache._MISS and c.get("a") == {"x": 1}
    c.put("b", 2)
    c.put("c", 3)                                              # LRU izspiež vecāko
    assert len(c) == 2
    t[0] += 61
    assert c.get("b") is I.TTLCache._MISS


def test_url_validation():
    with pytest.raises(I.AdapterError):
        I._validate_url("http://registry.example")
    with pytest.raises(I.AdapterError):
        I._validate_url("https://user:pw@registry.example")
    assert I._validate_url("http://127.0.0.1:9/", allow_http=True) == "http://127.0.0.1:9"
    assert I._redact_url("https://u:p@h.example:8443/api?x=1") == "https://h.example:8443/api"


class _Srv:
    """Lokāls HTTP serveris adapteru testiem (tikai 127.0.0.1)."""

    def __init__(self, handler):
        self.calls: list[tuple[str, str, dict]] = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _do(self, method):
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n).decode() if n else ""
                outer.calls.append((method, self.path, dict(self.headers)))
                code, js, hdrs = handler(method, self.path, dict(self.headers), body, len(outer.calls))
                data = json.dumps(js).encode() if js is not None else b""
                self.send_response(code)
                for k, v in (hdrs or {}).items():
                    self.send_header(k, v)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                self._do("GET")

            def do_POST(self):
                self._do("POST")

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def no_proxy(monkeypatch):
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")


def _plog():
    return I.ProcessingLog(None, b"k" * 32)


def test_http_retries_and_not_found(no_proxy):
    def h(method, path, hdr, body, n):
        if path.startswith("/vehicles/AB1234"):
            return (503, {"e": 1}, None) if n <= 2 else (200, {"make": "Volvo", "category": "N3", "mass_kg": 18000}, None)
        if path.startswith("/vehicles/"):
            return 404, {"e": "nav"}, None
        if path.startswith("/redir"):
            return 302, None, {"Location": "http://169.254.169.254/"}
        return 500, None, None
    srv = _Srv(h)
    try:
        sleeps = []
        a = I.CsddVehicleRegistry({"type": "http", "base_url": srv.url, "allow_insecure_http": True,
                                   "retries": 3, "backoff_s": 0.01, "deadline_s": 5},
                                  I.Common(), _plog(), sleep=sleeps.append)
        with I.query_context("violation_review", case_id="LV-T-1", user="anna"):
            r = a.vehicle("AB1234")
        assert r["vclass"] == "truck" and r["mass_kg"] == 18000 and r["source"] == "CSDD"
        assert len(srv.calls) == 3 and len(sleeps) == 2
        assert a.vehicle("AB1234") == r and len(srv.calls) == 3          # kešatmiņa
        assert a.vehicle("XY9999") is None                                # 404 → nav atrasts
        assert a.vehicle("XY9999") is None and len(srv.calls) == 4        # negatīvā kešatmiņa
        # Pāradresācijām neseko (SSRF): 3xx → kļūda
        with pytest.raises(I.AdapterError):
            a.transport.request("GET", "/redir")
        rows = a.plog.query(case_id="LV-T-1")
        assert rows and rows[0]["purpose"] == "violation_review" and rows[0]["username"] == "anna"
        assert rows[0]["subject"] != "AB1234"
    finally:
        srv.close()


def test_breaker_opens_on_server_errors(no_proxy):
    srv = _Srv(lambda m, p, h, b, n: (503, {"e": 1}, None))
    try:
        a = I.InspectionRegistry({"type": "http", "base_url": srv.url, "allow_insecure_http": True, "retries": 0,
                                  "breaker_failures": 2, "cache_ttl_s": 0}, I.Common(), _plog(), sleep=lambda s: None)
        for _ in range(2):
            with pytest.raises(I.RetryableError):
                a.inspection("AB1234")
        with pytest.raises(I.CircuitOpenError):
            a.inspection("AB1234")
        assert len(srv.calls) == 2 and a.status()["breaker"]["state"] == "open"
    finally:
        srv.close()


def test_breaker_unexpected_error_does_not_stick_half_open(no_proxy):
    """Neparedzēta kļūda (piem., ne-JSON atbilde) half_open izmēģinājumā ir kļūme, nevis mūžīgi atvērta ķēde."""
    a = I.InspectionRegistry({"type": "http", "base_url": "http://127.0.0.1:9", "allow_insecure_http": True,
                              "retries": 0, "breaker_failures": 1, "breaker_reset_s": 0, "cache_ttl_s": 0},
                             I.Common(), _plog(), sleep=lambda s: None)

    def boom():
        raise ValueError("nav JSON")
    for _ in range(3):
        with pytest.raises(ValueError):
            a._remote(boom, time.monotonic())
        assert a.breaker.state == "open" and not a.breaker._trial
    assert a._remote(lambda: {"ok": 1}, time.monotonic()) == {"ok": 1}
    assert a.breaker.state == "closed"


def test_oauth2_token_cached(no_proxy, monkeypatch):
    monkeypatch.setenv("AIRADAR_TEST_OAUTH_SECRET", "s3cr3t")
    tokens = []

    def h(method, path, hdr, body, n):
        if path == "/token":
            assert "client_secret=s3cr3t" in body and "grant_type=client_credentials" in body
            tokens.append(1)
            return 200, {"access_token": "tok-1", "expires_in": 3600}, None
        if hdr.get("Authorization") != "Bearer tok-1":
            return 401, {"e": "auth"}, None
        return 200, {"valid": True, "insurer": "X", "policy": "P1"}, None
    srv = _Srv(h)
    try:
        a = I.OctaRegistry({"type": "http", "base_url": srv.url, "allow_insecure_http": True,
                            "auth": {"type": "oauth2", "token_url": srv.url + "/token", "client_id": "radar",
                                     "client_secret_env": "AIRADAR_TEST_OAUTH_SECRET"}},
                           I.Common(), _plog(), sleep=lambda s: None)
        assert a.policy("AB1234")["valid"] is True
        assert a.policy("AB1235")["valid"] is True
        assert len(tokens) == 1
        st = a.status()
        assert st["auth"] == "oauth2" and "s3cr3t" not in json.dumps(st)
    finally:
        srv.close()


def test_processing_log_persistent(tmp_path):
    reg, _ = _facade(tmp_path)
    p = _valid_mock_plate()
    reg.lookup(p, purpose="violation_review", case_id="LV-CASE-1", user="juris")
    assert reg.plog.flush(5)
    rows = reg.queries(case_id="LV-CASE-1")
    assert {r["adapter"] for r in rows} == {"csdd_vehicles", "octa", "inspection", "wanted"}
    expect = hmac.new(b"p" * 32, p.encode(), hashlib.sha256).hexdigest()
    assert all(r["subject"] == expect and r["username"] == "juris" and r["legal_basis"] for r in rows)
    assert reg.queries(subject=p)                                  # meklēšana pēc numura → pseidonīms
    with pytest.raises(ValueError):
        reg.lookup(p, purpose="marketing")
    with pytest.raises(ValueError):
        with I.query_context("curiosity"):
            pass
    assert I.current_context()["purpose"] == "violation_detection"
    reg.close()


def test_notifier_mock_and_failure(tmp_path):
    _, n = _facade()
    assert n.send_decision({"uid": "LV-1"}, str(tmp_path / "x.pdf"))["ok"]
    bad = I.Notifier("eadrese", [], None)
    with pytest.raises(RuntimeError):
        bad.send_decision({"uid": "LV-1"}, str(tmp_path / "x.pdf"))


def test_eucaris_validation():
    reg, _ = _facade()
    assert reg.foreign_owner("LT", "ABC123")["found"] is False
    with pytest.raises(I.AdapterError):
        reg.foreign_owner("US", "ABC123")


# ====================================================================== pierādījumi
def _pkg(tmp_path, record=None):
    img = np.full((360, 640, 3), 90, np.uint8)
    return evidence.build_package(tmp_path, "LV-DEMO-20261002-101500-ABC123",
                                  {"overview": img, "plate": img[:40, :120]}, None, 10,
                                  record or {}, "0" * 64, b"k" * 32)


def test_manifest_has_calibration_software(tmp_path):
    rec = {"calibration": {"calibration_version": 3, "calibration_hash": "ab" * 32}}
    pkg = _pkg(tmp_path, rec)
    m = json.loads((Path(pkg["evidence_dir"]) / "manifest.json").read_text(encoding="utf-8"))
    rec_m = m.get("record", m)
    blob = json.dumps(m)
    assert "calibration_hash" in blob and "code_sha256" in blob
    assert evidence.verify_violation({**pkg, "prev_hash": "0" * 64}, b"k" * 32)["ok"]
    assert isinstance(rec_m, dict)


def test_verification_code():
    rh = "d81fb21fa2eb73c9d157" + "0" * 44
    code = evidence.verification_code(rh)
    assert code == "D81F-B21F-A2EB-73C9-D157"
    assert rh.startswith(evidence.normalize_code(code))
    assert evidence.normalize_code(" d81f b21f-A2EB ") == "d81fb21fa2eb"


def test_pdf_render_quality(tmp_path):
    pkg = _pkg(tmp_path)
    v = {"uid": "LV-DEMO-20261002-101500-ABC123", "type": "speeding", "ts": time.time(), "camera_id": "demo",
         "status": "review", "plate_display": "AB-1234", "plate_conf": 0.93, "vclass": "car", "color": "zila",
         "measured": {"speed_kmh": 78.2, "sigma_kmh": 0.6, "method": "regression", "deduction_kmh": 3,
                      "chargeable_kmh": 74, "limit_kmh": 50, "excess_kmh": 24, "location": "Brīvības iela"},
         "sanction": law.speeding_sanction(24, URB, "car").as_dict(),
         "registry": {"make": "Škoda", "model": "Octavia", "source": "MOCK"}, **pkg, "prev_hash": "0" * 64}
    out = evidence.render_pdf(v, tmp_path / "r.pdf", "AI RADAR Latvija", verify_base_url="https://radar.example.lv")
    assert out.read_bytes()[:4] == b"%PDF"
    fitz = pytest.importorskip("fitz")
    doc = fitz.open(str(out))
    text = "".join(p.get_text() for p in doc)
    assert evidence.verification_code(pkg["record_hash"]) in text
    assert "43.6" in text and "Brīvības" in text and "Škoda" in text   # diakritika saglabāta
    for page in doc:                                                    # nekas neiziet ārpus lapas
        for b in page.get_text("blocks"):
            assert b[2] <= page.rect.width + 1 and b[3] <= page.rect.height + 1


def test_metrology_reference(tmp_path):
    (tmp_path / "metrology").mkdir()
    (tmp_path / "metrology" / "latest_cam1.json").write_text(json.dumps(
        {"protocol_id": "MP-CAM1-20261002-101500-ABCD", "passed": True, "secret": "x"}), encoding="utf-8")
    ref = evidence.metrology_reference(tmp_path, "cam1")
    assert ref["passed"] is True and "secret" not in ref
    assert evidence.metrology_reference(tmp_path, "../etc") is None


# ====================================================================== metroloģija: tīrās funkcijas
def test_parse_csv_variants():
    txt = "laiks;ātrums;josla\n02.10.2026 10:15:03,250;61,4;1\n02.10.2026 10:16:00;bad;1\n\n2026-10-02T10:17:00Z;88;2\n"
    rows, errs = MT.parse_csv(txt.replace("10:15:03,250", "10:15:03.250"))
    assert len(rows) == 2 and rows[0]["ref_kmh"] == 61.4 and rows[0]["lane"] == "1"
    assert len(errs) == 1 and "Rinda 3" in errs[0]
    assert rows[1]["ts"] == datetime.fromisoformat("2026-10-02T10:17:00+00:00").timestamp()
    rows2, errs2 = MT.parse_csv("1790000000,50.5\n1790000010.5,72\n")      # bez galvenes, epoch
    assert [r["ref_kmh"] for r in rows2] == [50.5, 72.0] and not errs2
    rows3, errs3 = MT.parse_csv("a,b\n1,2\n")
    assert not rows3 and errs3
    rows4, errs4 = MT.parse_csv("timestamp,speed_kmh\n1790000000,999\n")
    assert not rows4 and "diapazona" in errs4[0]


def test_tolerance_and_t():
    assert MT.tolerance_kmh(80) == 3.0
    assert MT.tolerance_kmh(100) == 3.0
    assert abs(MT.tolerance_kmh(150) - 4.5) < 1e-9
    assert MT.t95(1) == 12.706 and abs(MT.t95(1000) - 1.962) < 0.01
    assert abs(MT.t95(35) - 2.032) < 0.005          # t(0,975; 34) = 2,032
    with pytest.raises(ValueError):
        MT.sanitize_criteria({"tol_abs_kmh": 100})
    assert MT.sanitize_criteria({"min_runs": "20", "junk": 1}) == {"min_runs": 20}


def _synthetic(n=40, bias=0.2, sd=0.5, seed=7, t0=1_790_000_000.0):
    rng = random.Random(seed)
    runs, passages = [], []
    for i in range(n):
        ref = rng.uniform(40, 130)
        t = t0 + 60 * i
        runs.append({"id": i + 1, "ts": t, "ref_kmh": round(ref, 2)})
        passages.append({"id": 1000 + i, "ts": t + 0.35, "speed_kmh": ref + rng.gauss(bias, sd),
                         "sigma_kmh": 0.4, "valid": True})
    return runs, passages


def test_match_runs():
    runs, passages = _synthetic(5)
    passages.append({"id": 1, "ts": runs[2]["ts"] + 0.6, "speed_kmh": 10.0, "valid": True})   # traucētājs tuvu
    m = MT.match_runs(runs, passages, window_s=2.0)
    assert [x["status"] for x in m] == ["matched", "matched", "ambiguous", "matched", "matched"]
    # numura pseidonīms novērš neviennozīmību
    runs[2]["plate_hash"] = "h1"
    passages[2]["plate_hash"] = "h1"
    passages[-1]["plate_hash"] = "h2"
    m = MT.match_runs(runs, passages, window_s=2.0)
    assert m[2]["status"] == "matched" and m[2]["passage"]["id"] == passages[2]["id"] and m[2]["by_plate"]
    # pulksteņu nobīde
    shifted = [{**p, "ts": p["ts"] + 30} for p in passages[:5]]
    assert all(x["status"] == "no_match" for x in MT.match_runs(runs, shifted, 2.0))
    assert sum(x["status"] == "matched" for x in MT.match_runs(runs, shifted, 2.0, clock_offset_s=30)) >= 4
    # joslas nesakritība
    r1 = [{"ts": 0.0, "ref_kmh": 50, "lane": "1"}]
    assert MT.match_runs(r1, [{"id": 1, "ts": 0.1, "speed_kmh": 50, "lane": "2"}])[0]["status"] == "no_match"


def test_evaluate_statistics_pass():
    runs, passages = _synthetic(40, bias=0.2, sd=0.5)
    res = MT.evaluate(MT.match_runs(runs, passages), {"min_runs": 30})
    s = res["stats"]
    errs = [p["speed_kmh"] - r["ref_kmh"] for r, p in zip(runs, passages)]
    assert s["n_used"] == 40 and abs(s["mean_error_kmh"] - sum(errs) / 40) < 1e-3
    assert abs(s["std_error_kmh"] - float(np.std(errs, ddof=1))) < 1e-3
    assert abs(s["max_abs_error_kmh"] - max(abs(e) for e in errs)) < 1e-3
    assert abs(s["rmse_kmh"] - math.sqrt(sum(e * e for e in errs) / 40)) < 1e-3
    assert s["ci95_mean_kmh"][0] < s["mean_error_kmh"] < s["ci95_mean_kmh"][1]
    assert s["share_within"] == 1.0 and s["n_overcharge"] == 0 and res["passed"]


def test_evaluate_fail_bias_and_overcharge():
    runs, passages = _synthetic(40, bias=4.0, sd=0.3)
    res = MT.evaluate(MT.match_runs(runs, passages), {"min_runs": 30})
    codes = {c["code"]: c["ok"] for c in res["checks"]}
    assert not res["passed"] and not codes["share_within_min"] and not codes["mean_bias_max_kmh"]
    assert not codes["overcharge_max"] and res["stats"]["n_overcharge"] > 0
    # Pārsodīšana: 80 km/h atsauce, mērīts 85,5 bez σ → 82 > 80
    m = MT.match_runs([{"ts": 0, "ref_kmh": 80}], [{"id": 1, "ts": 0, "speed_kmh": 85.5, "sigma_kmh": 0}])
    row = MT.evaluate(m, {"min_runs": 1})["rows"][0]
    assert row["chargeable_kmh"] == 82 and row["overcharge"] and not row["within"]


def test_evaluate_rejected_and_min_runs():
    runs, passages = _synthetic(10)
    passages[0]["valid"] = False
    res = MT.evaluate(MT.match_runs(runs, passages))
    assert res["stats"]["n_rejected_by_device"] == 1 and res["stats"]["n_used"] == 9
    assert not res["passed"]                                   # min_runs 30 noklusēti
    assert res["rows"][0]["status"] == "rejected_by_device"


# ====================================================================== metroloģija: DB plūsma
def _svc(tmp_path):
    db = DB(tmp_path / "radar.db")
    pk = b"q" * 32
    return SimpleNamespace(db=db, cfg={"metrology": {"capture": "session", "passage_retention_hours": 72},
                                       "system": {"name": "AI RADAR Latvija"}},
                           base=tmp_path, sign_key=b"s" * 32, device_id="LV-AIR-TEST",
                           plate_hash=lambda t: hmac.new(pk, t.encode(), hashlib.sha256).hexdigest())


def _speed(kmh, valid=True, sigma=0.4):
    return SimpleNamespace(kmh=kmh, sigma_kmh=sigma, method="regression", valid=valid, reason="",
                           samples=20, path_m=25.0, duration_s=1.2)


def test_metrology_full_flow(tmp_path):
    svc = _svc(tmp_path)
    cam = {"id": "cam1", "calibration": {"version": 2, "hash": "c" * 64}}
    tr = SimpleNamespace(id=1, lane="1")
    assert MT.record_passage(svc, cam, tr, _speed(50), wall=1_790_000_000.0) is False   # nav sesijas
    s = MT.create_session(svc.db, "cam1", {"title": "Lauka pārbaude", "reference_device": "VBOX 3i",
                                           "reference_serial": "123", "criteria": {"min_runs": 20}},
                          "anna", svc.cfg)
    assert s["status"] == "open" and MT.SID_RE.match(s["id"])
    runs, passages = _synthetic(25, t0=time.time() - 3600)
    for p in passages:
        assert MT.record_passage(svc, cam, tr, _speed(p["speed_kmh"]), wall=p["ts"])
    csv_txt = "timestamp,speed_kmh,lane\n" + "\n".join(f"{r['ts']:.3f},{r['ref_kmh']},1" for r in runs[:20])
    items, errs = MT.parse_csv(csv_txt)
    assert not errs
    assert MT.add_runs(svc.db, s["id"], items, "anna", "csv", svc.plate_hash) == 20
    MT.add_runs(svc.db, s["id"], [{"ts": r["ts"], "ref_kmh": r["ref_kmh"], "plate": "AB-1234"} for r in runs[20:]],
                "anna", "manual", svc.plate_hash)
    sess = MT.get_session(svc.db, s["id"])
    assert len(sess["runs"]) == 25 and sum(r["has_plate"] for r in sess["runs"]) == 5
    ev = MT.evaluate_session(svc.db, s["id"], svc.cfg)
    assert ev["passage_source"] == "metrology_passages" and ev["stats"]["n_used"] == 25 and ev["passed"]
    assert all("plate_hash" not in r for r in ev["rows"])

    res = MT.generate_protocol(svc, s["id"], "anna", "AI RADAR Latvija", cam=cam)
    pid = res["protocol_id"]
    d = MT.protocol_dir(tmp_path, pid)
    pdf = (d / "protocol.pdf").read_bytes()
    assert pdf[:4] == b"%PDF" and hashlib.sha256(pdf).hexdigest() == res["pdf_sha256"]
    doc = json.loads((d / "protocol.json").read_text(encoding="utf-8"))
    assert doc["passed"] and doc["calibration"]["calibration_hash"] == "c" * 64 and doc["valid_until"]
    sig = hmac.new(svc.sign_key, f"{pid}\n{res['json_sha256']}\n{res['pdf_sha256']}".encode(),
                   hashlib.sha256).hexdigest()
    assert sig == res["signature"]
    assert MT.verify_protocol(svc.db, tmp_path, svc.sign_key, pid)["ok"]
    ref = evidence.metrology_reference(tmp_path, "cam1")
    assert ref["protocol_id"] == pid and ref["passed"] and ref["pdf_sha256"] == res["pdf_sha256"]
    aud = svc.db.q("SELECT * FROM audit WHERE action='metrology_protocol'")
    assert aud and res["pdf_sha256"] in aud[0]["details"]
    # sesija slēgta
    with pytest.raises(PermissionError):
        MT.add_runs(svc.db, s["id"], items[:1], "anna", "csv")
    with pytest.raises(PermissionError):
        MT.generate_protocol(svc, s["id"], "anna", cam=cam)
    assert MT.record_passage(svc, cam, tr, _speed(50), wall=time.time()) is False
    # viltojums tiek atklāts
    (d / "protocol.pdf").write_bytes(pdf + b"%x")
    vr = MT.verify_protocol(svc.db, tmp_path, svc.sign_key, pid)
    assert not vr["ok"] and any("PDF" in p for p in vr["problems"])
    with pytest.raises(ValueError):
        MT.protocol_dir(tmp_path, "../../etc")
    fitz = pytest.importorskip("fitz")
    txt = "".join(p.get_text() for p in fitz.open(stream=pdf, filetype="pdf"))
    assert "Par mērījumu vienotību" in txt and "LNMC" in txt and pid in txt


def test_metrology_fallback_to_passages(tmp_path):
    svc = _svc(tmp_path)
    s = MT.create_session(svc.db, "cam2", {}, "anna", svc.cfg)
    t0 = time.time() - 600
    svc.db.x("INSERT INTO passages (camera_id,track_id,ts,speed_kmh,speed_sigma,lane,expires_at) VALUES (?,?,?,?,?,?,?)",
             ("cam2", 1, t0 + 0.2, 61.0, 0.3, "1", t0 + 86400))
    MT.add_runs(svc.db, s["id"], [{"ts": t0, "ref_kmh": 60.5}], "anna", "manual")
    ev = MT.evaluate_session(svc.db, s["id"], svc.cfg)
    assert ev["passage_source"] == "passages" and ev["stats"]["n_used"] == 1
    assert abs(ev["rows"][0]["error_kmh"] - 0.5) < 1e-9


def test_metrology_purge(tmp_path):
    svc = _svc(tmp_path)
    MT.ensure_schema(svc.db)
    svc.db.x("INSERT INTO metrology_passages (camera_id,ts,speed_kmh,expires_at) VALUES ('c',1,50,2)")
    assert MT.purge(svc.db, now=10) == 1


# ====================================================================== API (FastAPI TestClient)
def _app(tmp_path, public_verify=False):
    svc = _svc(tmp_path)
    svc.registry, _ = _facade()
    m = SimpleNamespace(cfg={**svc.cfg, "legal": {"public_verify": public_verify}}, svc=svc,
                        cams={"cam1": {"id": "cam1"}})
    audits = []

    def user(request: Request, authorization: str = Header(None), token: str = Query(None)):
        tok = (authorization or "").removeprefix("Bearer ").strip() or token
        if tok not in ("operator", "supervisor", "auditor", "admin"):
            raise HTTPException(401, "auth")
        return {"username": tok, "role": tok}

    deps = SimpleNamespace(manager=lambda: m, user=user, need=None,
                           audit=lambda u, a, t="", d=None: audits.append((u["username"], a, t)))
    app = FastAPI()
    app.include_router(api_metrology.make_router(deps))
    app.include_router(api_legal.make_router(deps))
    return TestClient(app), m, audits


def H(role):
    return {"Authorization": f"Bearer {role}"}


def test_api_metrology_roles_and_flow(tmp_path):
    c, m, audits = _app(tmp_path)
    assert c.get("/api/metrology/sessions").status_code == 401
    body = {"camera_id": "cam1", "title": "T"}
    assert c.post("/api/metrology/sessions", json=body, headers=H("operator")).status_code == 403
    assert c.post("/api/metrology/sessions", json=body, headers=H("auditor")).status_code == 403
    assert c.post("/api/metrology/sessions", json={"camera_id": "nope"}, headers=H("supervisor")).status_code == 404
    r = c.post("/api/metrology/sessions", json=body, headers=H("supervisor"))
    assert r.status_code == 200
    sid = r.json()["id"]
    r = c.post(f"/api/metrology/sessions/{sid}/runs/csv", json={"csv": "timestamp;speed_kmh\n1790000000;50,5\nx;y\n"},
               headers=H("supervisor"))
    assert r.json()["added"] == 1 and r.json()["n_errors"] == 1
    r = c.post(f"/api/metrology/sessions/{sid}/runs", json={"runs": [{"ts": "02.10.2026 10:00:00", "ref_kmh": 70}]},
               headers=H("admin"))
    assert r.json()["added"] == 1
    assert c.get(f"/api/metrology/sessions/{sid}/evaluate", headers=H("operator")).json()["stats"]["n_runs"] == 2
    assert c.put("/api/metrology/criteria", json={"criteria": {"min_runs": 5}}, headers=H("supervisor")).status_code == 403
    assert c.put("/api/metrology/criteria", json={"criteria": {"min_runs": 5}}, headers=H("admin")).json()["criteria"]["min_runs"] == 5
    assert c.put("/api/metrology/criteria", json={"criteria": {"tol_pct": 99}}, headers=H("admin")).status_code == 400
    r = c.post(f"/api/metrology/sessions/{sid}/protocol", headers=H("supervisor"))
    assert r.status_code == 200
    pid = r.json()["protocol_id"]
    assert not r.json()["passed"]                     # nav sasaistītu caurbraucienu
    assert c.get(f"/api/metrology/protocols/{pid}/pdf", headers=H("operator")).content[:4] == b"%PDF"
    assert c.get(f"/api/metrology/protocols/{pid}/verify", headers=H("auditor")).json()["ok"]
    assert c.get("/api/metrology/protocols/..%2F..%2Fradar.db/pdf", headers=H("admin")).status_code in (400, 404)
    assert c.get("/api/metrology/protocols/MP-X/json", headers=H("admin")).status_code == 400
    assert c.post(f"/api/metrology/sessions/{sid}/runs", json={"runs": [{"ts": 1790000000, "ref_kmh": 70}]},
                  headers=H("admin")).status_code == 409
    assert any(a[1] == "metrology_protocol" for a in audits)


def test_api_legal_verify_and_integrations(tmp_path):
    c, m, audits = _app(tmp_path)
    img = np.full((120, 200, 3), 128, np.uint8)
    uid = "LV-CAM1-20261002-101500-ABC123"
    pkg = evidence.build_package(tmp_path, uid, {"overview": img}, None, 10, {}, "0" * 64, m.svc.sign_key)
    m.svc.db.insert_violation({"uid": uid, "camera_id": "cam1", "type": "speeding", "ts": time.time(),
                               "evidence_dir": pkg["evidence_dir"], "manifest_hash": pkg["manifest_hash"],
                               "prev_hash": "0" * 64, "record_hash": pkg["record_hash"],
                               "signature": pkg["signature"], "created_at": time.time()})
    code = evidence.verification_code(pkg["record_hash"])
    assert c.get(f"/api/legal/verify?uid={uid}&code={code}").status_code == 401        # nav publisks
    r = c.get(f"/api/legal/verify?uid={uid}&code={code}", headers=H("operator"))
    assert r.status_code == 200 and r.json()["integrity_ok"] is True and "plate" not in json.dumps(r.json())
    assert c.get(f"/api/legal/verify?uid={uid}&code=0000-0000-0000-0000-0000",
                 headers=H("operator")).status_code == 404
    m.cfg["legal"]["public_verify"] = True
    assert c.get(f"/api/legal/verify?uid={uid}&code={code}").json()["integrity_ok"] is True
    assert "problems" not in c.get(f"/api/legal/verify?uid={uid}&code={code}").json()
    # integrācijas
    assert c.get("/api/legal/integrations", headers=H("operator")).status_code == 403
    st = c.get("/api/legal/integrations", headers=H("auditor")).json()
    assert st["name"] == "mock" and "violation_review" in st["purposes"]
    assert c.post("/api/legal/integrations/octa/test", json={"plate": "AB1234"}, headers=H("supervisor")).status_code == 403
    r = c.post("/api/legal/integrations/csdd_vehicles/test", json={"plate": _valid_mock_plate()}, headers=H("admin"))
    assert r.status_code == 200 and r.json()["outcome"] == "ok" and "owner" in r.json()["fields"]
    assert "Testa Īpašnieks" not in r.text
    q = c.get("/api/legal/integrations/queries?adapter=csdd_vehicles", headers=H("supervisor")).json()["items"]
    assert q and q[0]["purpose"] == "system_test" and q[0]["username"] == "admin"
    src = c.get("/api/legal/sources", headers=H("operator")).json()
    assert "CSL" in src["sources"] and src["summary"]["total"] > 0


def test_negative_registry_answers_must_be_explicit(no_proxy):
    """OCTA/TA: tikai skaidrs {"valid": false} var radīt pārkāpumu; 404 vai nepilna atbilde – nē."""
    def h(method, path, hdr, body, n):
        if path.startswith("/policies"):
            return (404, {"e": "nav"}, None) if "AB1111" in path else (200, {"insurer": "X"}, None)
        if path.startswith("/inspections/AB1111"):
            return 200, {"valid_until": "2001-01-01"}, None
        return 200, {"result": "?"}, None
    srv = _Srv(h)
    try:
        base = {"type": "http", "base_url": srv.url, "allow_insecure_http": True, "retries": 0}
        octa = I.OctaRegistry(base, I.Common(), _plog(), sleep=lambda s: None)
        insp = I.InspectionRegistry(base, I.Common(), _plog(), sleep=lambda s: None)
        assert octa.policy("AB1111") is None                   # 404 → nav secinājuma
        with pytest.raises(I.AdapterError):
            octa.policy("AB2222")                              # nav lauka "valid"
        assert insp.inspection("AB1111")["valid"] is False     # skaidrs beigu datums pagātnē
        with pytest.raises(I.AdapterError):
            insp.inspection("AB2222")
        reg, _ = _facade()
        reg.adapters["octa"] = octa
        p = _valid_mock_plate()
        octa.policy = lambda plate, ctx=None: None
        r = reg.lookup(p)
        assert r["checks"]["octa"] == "not_found" and "insurance" not in r
    finally:
        srv.close()
