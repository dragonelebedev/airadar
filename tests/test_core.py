import json
import math
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from radar import evidence  # noqa: E402
from radar.legal import law, plates  # noqa: E402
from radar.storage import DB  # noqa: E402
from radar.vision.geometry import Calibration, Kinematics, LineTimer  # noqa: E402


# ---------------------------------------------------------------- numura zīmes
@pytest.mark.parametrize("raw,display,kind", [
    ("AB-1234", "AB-1234", "standard"),
    ("ab 1234", "AB-1234", "standard"),
    ("A8I234", "AB-1234", "standard"),      # OCR: 8→B, I→1
    ("KO-5O", "KO-50", "standard"),          # O→0 cipara pozīcijā
    ("TX1234", "TX-1234", "taxi"),
    ("CD-123", "CD-123", "diplomatic"),
    ("RIGA2026", "RIGA2026", "personalized"),
])
def test_plate_parse(raw, display, kind):
    p = plates.parse(raw)
    assert p.valid and p.display == display and p.kind == kind


def test_plate_invalid():
    assert not plates.parse("12345678").valid
    assert not plates.parse("").valid


def test_plate_vote():
    reads = [("AB1234", 0.9), ("A81234", 0.7), ("AB1Z34", 0.5), ("AB1234", 0.8), ("AB-1234", 0.85)]
    p, c = plates.vote(reads)
    assert p.display == "AB-1234" and c > 0.6


# ---------------------------------------------------------------- likums
def test_speed_limits():
    assert law.speed_limit({"type": "urban"}, "car") == 50
    assert law.speed_limit({"type": "rural_paved"}, "car", datetime(2026, 1, 10)) == 90
    # CSN 101.2. (MK grozījumi 2024. g.): kravas > 7,5 t un ar piekabi ārpus apdzīvotām vietām – 90 km/h
    assert law.speed_limit({"type": "rural_paved"}, "truck", datetime(2026, 1, 10)) == 90
    seas = {"type": "rural_paved", "seasonal": {"value": 100, "from": "03-01", "to": "11-30"}}
    assert law.speed_limit(seas, "car", datetime(2026, 7, 1)) == 100
    assert law.speed_limit(seas, "car", datetime(2026, 12, 15)) == 90
    # CSN 102.: ceļa zīmes ātrums attiecas uz visiem TL (smagajiem zemāku – tikai ar papildzīmi posted_heavy)
    assert law.speed_limit(seas, "truck", datetime(2026, 7, 1)) == 100
    assert law.speed_limit({"type": "residential_zone"}, "car") == 20


def test_measurement_deduction_and_charge():
    assert law.measurement_deduction(80) == 3
    assert abs(law.measurement_deduction(150) - 4.5) < 1e-9
    assert law.chargeable_speed(84.9, 0.0) == 81  # 84.9-3 = 81.9 → 81 (uz leju)
    assert law.chargeable_speed(84.9, 1.0) == 79  # mīnus 2σ


def test_fines():
    s = law.speeding_sanction(25, {"type": "urban"}, "car")
    assert s.fine_applied == 80
    s = law.speeding_sanction(25, {"type": "rural_paved"}, "car")
    assert s.fine_applied == 40
    s = law.speeding_sanction(45, {"type": "rural_paved"}, "truck", mass_kg=18000)
    assert (s.fine_min, s.fine_max) == (320, 440) and s.fine_applied == 320
    assert law.speeding_sanction(10, {"type": "urban"}, "car") is None
    s = law.speeding_sanction(55, {"type": "rural_paved"}, "car")
    assert s.ban_months == (3, 3) and s.points == 0  # īpašnieka atbildība – bez punktiem


# ---------------------------------------------------------------- ģeometrija
def make_calib():
    # Sintētiska kamera: ceļa plakne 10 m × 60 m projicēta perspektīvā
    world = np.array([[0, 0], [10, 0], [10, 60], [0, 60]], float)
    img = np.array([[200, 1000], [1700, 1000], [1100, 300], [800, 300]], float)
    return Calibration(img, world)


def test_calibration_roundtrip():
    c = make_calib()
    assert c.reprojection_error_m() < 1e-6
    w = c.to_world([[950, 650]])
    back = c.to_image(w)
    assert np.allclose(back, [[950, 650]], atol=1e-6)


@pytest.mark.parametrize("v_kmh", [30, 50, 90, 130])
def test_speed_estimation_accuracy(v_kmh):
    c = make_calib()
    k = Kinematics(window_s=1.0)
    rng = np.random.default_rng(1)
    v = v_kmh / 3.6
    fps = 25
    for i in range(int(fps * 2.0)):
        t = i / fps
        y = 5 + v * t
        if y > 58:
            break
        px = c.to_image([[5.0, y]])[0] + rng.normal(0, 1.0, 2)  # 1 px detektora troksnis
        k.add(t, c.to_world([px])[0], c.metres_per_pixel(px))
        k.update()
    est = k.final()
    assert est is not None
    assert abs(est.kmh - v_kmh) < max(2.0, 0.03 * v_kmh), (est.kmh, v_kmh)
    # Konservatīvā inkriminācija nekad nepārsniedz patieso ātrumu
    assert law.chargeable_speed(est.kmh, est.sigma_kmh) <= v_kmh
    if v_kmh >= 50:  # pietiekams nobraukums zonā → derīgs sodam
        assert est.valid, est.reason


def _feed(k, c, ys, fps=10, noise=0.5, seed=2):
    rng = np.random.default_rng(seed)
    for i, y in enumerate(ys):
        px = c.to_image([[5.0, y]])[0] + rng.normal(0, noise, 2)
        k.add(i / fps, c.to_world([px])[0], c.metres_per_pixel(px))
        k.update()
    return k.final()


def test_speed_rejects_track_jump():
    """Aizsegšana/celiņa pārslēgšanās: pozīcija 'aizlec' par 12 m – mērījums nav derīgs sodam."""
    c = make_calib()
    ys = [5 + 1.0 * i for i in range(12)] + [5 + 12 + 1.0 * i + 12 for i in range(12)]  # 36 km/h ar lēcienu
    est = _feed(Kinematics(window_s=1.0), c, ys)
    assert est is not None and not est.valid


def test_speed_rejects_stop_and_go():
    """Sastrēgums: stāv → strauji kustas → stāv. Vienmērīgas kustības modelis neatbilst."""
    c = make_calib()
    ys = [5.0] * 10 + [5 + 2.5 * i for i in range(1, 9)] + [25.0] * 10
    est = _feed(Kinematics(window_s=1.0), c, ys)
    assert est is not None and not est.valid


def test_virtual_loops():
    lt = LineTimer([(0, 100), (100, 100)], [(0, 200), (100, 200)], 20.0)
    ta = lt.crossing_time(lt.a, (50, 90), 0.0, (50, 110), 0.04)
    tb = lt.crossing_time(lt.b, (50, 190), 0.80, (50, 210), 0.84)
    assert abs(ta - 0.02) < 1e-9 and abs(tb - 0.82) < 1e-9
    s = lt.speed(ta, tb, 0.04)
    assert abs(s.kmh - 90.0) < 1e-6


# ---------------------------------------------------------------- pierādījumi
def test_evidence_chain(tmp_path):
    key = b"k" * 32
    db = DB(tmp_path / "t.db")
    img = np.full((120, 200, 3), 128, np.uint8)
    for i in range(3):
        prev = db.last_record_hash()
        pkg = evidence.build_package(tmp_path, f"UID{i}", {"overview": img}, None, 10,
                                     {"i": i}, prev, key)
        db.insert_violation({"uid": f"UID{i}", "camera_id": "c", "type": "speeding", "ts": time.time(),
                             "evidence_dir": pkg["evidence_dir"], "manifest_hash": pkg["manifest_hash"],
                             "prev_hash": prev, "record_hash": pkg["record_hash"],
                             "signature": pkg["signature"], "created_at": time.time()})
    rows = db.q("SELECT * FROM violations ORDER BY id")
    assert evidence.verify_chain(rows, key)["ok"]
    # Viltojums: attēla maiņa tiek atklāta
    p = Path(rows[1]["evidence_dir"]) / "overview.jpg"
    p.write_bytes(p.read_bytes() + b"x")
    res = evidence.verify_chain(rows, key)
    assert not res["ok"] and res["bad"][0]["uid"] == "UID1"
    # Ieraksta dzēšana pārrauj ķēdi
    rows2 = [rows[0], rows[2]]
    assert not evidence.verify_chain(rows2, key)["ok"]


def test_pdf(tmp_path):
    img = np.full((360, 640, 3), 90, np.uint8)
    pkg = evidence.build_package(tmp_path, "UIDPDF", {"overview": img, "plate": img[:50, :150]}, None, 10,
                                 {}, "0" * 64, b"k" * 32)
    v = {"uid": "UIDPDF", "type": "speeding", "ts": time.time(), "camera_id": "demo", "status": "review",
         "plate_display": "AB-1234", "plate_conf": 0.93, "vclass": "car", "color": "zila",
         "measured": {"speed_kmh": 78.2, "sigma_kmh": 0.6, "method": "regression", "deduction_kmh": 3,
                      "chargeable_kmh": 74, "limit_kmh": 50, "excess_kmh": 24, "location": "Brīvības iela"},
         "sanction": law.speeding_sanction(24, {"type": "urban"}, "car").as_dict(),
         "registry": {"make": "Škoda", "model": "Octavia", "color": "zila", "category": "M1", "source": "MOCK"},
         **pkg, "prev_hash": "0" * 64}
    out = evidence.render_pdf(v, tmp_path / "r.pdf", "AI RADAR Latvija")
    assert out.exists() and out.stat().st_size > 2000


def test_near_plate_dedup():
    from radar.engine import near_plate
    assert near_plate("AB1234", "AB1234")
    assert near_plate("AB1234", "AB1284")      # viens OCR simbols
    assert near_plate("7AC3391", "7AC391")     # izkritis simbols
    assert not near_plate("AB1234", "AB5678")
    assert not near_plate("AB12", "AB13")      # īsiem numuriem tikai pilna sakritība


def _signed_case(tmp_path, db, key, fine=400, status="review", plate="XY1234"):
    """Parakstīta lieta ar pilnu ierakstu (kā engine.create_violation)."""
    img = np.full((120, 200, 3), 128, np.uint8)
    ts = time.time()
    uid = f"UID{ts:.6f}".replace(".", "")
    measured = {"speed_kmh": 91.4, "sigma_kmh": 0.5, "chargeable_kmh": 87, "limit_kmh": 50}
    sanction = {"fine_applied": fine, "code": "speeding.test"}
    rec = {"camera_id": "c1", "type": "speeding", "ts": ts, "plate": plate, "measured": measured,
           "sanction": sanction}
    prev = db.last_record_hash()
    pkg = evidence.build_package(tmp_path, uid, {"overview": img}, None, 10, rec, prev, key)
    return db.insert_violation({"uid": uid, "camera_id": "c1", "type": "speeding", "status": status,
                                "ts": ts, "plate": plate, "plate_display": plate, "plate_conf": 0.95,
                                "measured": measured, "sanction": sanction,
                                "evidence_dir": pkg["evidence_dir"], "manifest_hash": pkg["manifest_hash"],
                                "prev_hash": prev, "record_hash": pkg["record_hash"],
                                "signature": pkg["signature"], "created_at": time.time()})


def test_evidence_db_fields_bound_to_manifest(tmp_path):
    key = b"k" * 32
    db = DB(tmp_path / "t.db")
    vid = _signed_case(tmp_path, db, key)
    assert evidence.verify_violation(db.violation(vid), key)["ok"]
    # Numura labojums pārskatīšanā ir atļauts (tiek auditēts) – integritāti nebojā
    db.update_violation(vid, plate="AB1234", plate_display="AB-1234")
    assert evidence.verify_violation(db.violation(vid), key)["ok"]
    # DB viltojums: lielāks ātrums/sods nekā parakstītajā manifestā → atklāts
    v = db.violation(vid)
    db.update_violation(vid, measured=json.dumps({**v["measured"], "chargeable_kmh": 120}),
                        sanction=json.dumps({**v["sanction"], "fine_applied": 1200}))
    res = evidence.verify_violation(db.violation(vid), key)
    assert not res["ok"] and any("measured" in p and "sanction" in p for p in res["problems"])


# ---------------------------------------------------------------- serveris: piekļuve, CSRF, četru acu princips
@pytest.fixture
def srv(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from fastapi.testclient import TestClient
    from radar import server
    db = DB(tmp_path / "s.db")
    for name, role in (("op", "operator"), ("sup", "supervisor"), ("sup2", "supervisor"),
                       ("aud", "auditor"), ("adm", "admin")):
        db.create_user(name, "parole123", role)
    sent = []
    svc = SimpleNamespace(db=db, sign_key=b"k" * 32, bus=SimpleNamespace(publish=lambda ev: None),
                          notifier=SimpleNamespace(send_decision=lambda v, pdf, user="": sent.append(v["uid"]) or {}))
    M = SimpleNamespace(svc=svc, cams={"c1": {"id": "c1"}}, workers={}, start=lambda cid: None,
                        stop=lambda cid: None, cfg={"system": {"name": "T"}, "anpr": {"min_confidence": 0.6},
                                                    "review": {"four_eyes_above_eur": 300}})
    monkeypatch.setattr(server, "M", M)
    monkeypatch.setattr(server, "_LOGIN_FAILS", {})
    return SimpleNamespace(c=TestClient(server.app), db=db, M=M, sent=sent, tmp=tmp_path,
                           h=lambda n: {"Authorization": f"Bearer {db.new_session(n)}"})


def test_auditor_is_read_only(srv):
    assert srv.c.get("/api/audit", headers=srv.h("aud")).status_code == 200
    # Auditora līmenis = supervisor, bet maiņas darbības tam aizliegtas
    assert srv.c.post("/api/cameras/c1/restart", headers=srv.h("aud")).status_code == 403
    assert srv.c.post("/api/alerts/1/ack", headers=srv.h("aud")).status_code == 403
    assert srv.c.post("/api/cameras/c1/restart", headers=srv.h("sup")).status_code == 200
    assert srv.c.post("/api/cameras/c1/restart", headers=srv.h("op")).status_code == 403


def test_cookie_csrf_origin_check(srv):
    srv.c.cookies.set("radar_token", srv.db.new_session("op"))
    evil = {"Origin": "http://testserver:8443"}           # tā pati vietne, cits ports (SameSite to neaptur)
    assert srv.c.post("/api/alerts/1/ack", headers=evil).status_code == 403
    assert srv.c.get("/api/me", headers=evil).status_code == 200              # lasīšana atļauta
    assert srv.c.post("/api/alerts/1/ack", headers={"Origin": "http://testserver"}).status_code == 200
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect):
        with srv.c.websocket_connect("/ws", headers=evil) as ws:
            ws.receive_text()


def test_login_lockout(srv, monkeypatch):
    from radar import server
    monkeypatch.setattr(server, "LOGIN_MAX_USER", 3)
    for _ in range(3):
        assert srv.c.post("/api/login", json={"username": "op", "password": "nepareiza"}).status_code == 401
    # Pēc limita arī pareizā parole tiek atteikta (minēšana apturēta)
    assert srv.c.post("/api/login", json={"username": "op", "password": "parole123"}).status_code == 429
    assert srv.c.post("/api/login", json={"username": "sup", "password": "parole123"}).status_code == 200


def test_password_change_revokes_other_sessions(srv):
    a, b = srv.db.new_session("op"), srv.db.new_session("op")
    r = srv.c.post("/api/password", json={"old": "parole123", "new": "jauna-parole-1"},
                   headers={"Authorization": f"Bearer {a}"})
    assert r.status_code == 200
    assert srv.db.session_user(a) and not srv.db.session_user(b)


def test_violation_file_name_and_camera_id(srv):
    vid = _signed_case(srv.tmp, srv.db, srv.M.svc.sign_key)
    h = srv.h("op")
    assert srv.c.get(f"/api/violations/{vid}/files/overview.jpg", headers=h).status_code == 200
    for bad in ("D:x.jpg", "overview.jpg:ads", "..%5Cs.db", "%5C%5Cserver%5Cx"):
        assert srv.c.get(f"/api/violations/{vid}/files/{bad}", headers=h).status_code == 404, bad
    assert srv.c.put("/api/cameras/a.b/config", json={}, headers=srv.h("adm")).status_code == 400
    assert srv.c.put("/api/cameras/..%5Cx/config", json={}, headers=srv.h("adm")).status_code == 400


def test_review_four_eyes_plate_change_and_integrity(srv):
    key = srv.M.svc.sign_key
    vid = _signed_case(srv.tmp, srv.db, key, fine=400)

    def rv(who, **b):
        return srv.c.post(f"/api/violations/{vid}/review", json=b, headers=srv.h(who))
    assert rv("aud", action="approve").status_code == 403
    r = rv("sup", action="approve")
    assert r.status_code == 200 and r.json()["reviewer"] == "sup" and r.json()["status"] == "review"
    # Numura maiņa pēc pirmā apstiprinājuma → četru acu pārbaude sākas no jauna
    r = rv("op", action="correct", plate="AB-1234")
    assert r.status_code == 200 and r.json()["reviewer"] is None and r.json()["status"] == "review"
    r = rv("sup2", action="approve")
    assert r.json()["status"] == "review" and r.json()["reviewer"] == "sup2"
    r = rv("sup", action="approve")
    assert r.json()["status"] == "approved"
    assert rv("sup", action="send").status_code == 200 and len(srv.sent) == 1
    assert rv("sup", action="send").status_code == 409 and len(srv.sent) == 1     # nav dubultas nosūtīšanas
    assert rv("op", action="correct", plate="CD-5678").status_code == 409         # nosūtītu lietu nelabo
    # DB viltojums (sods) → apstiprināt nevar
    vid2 = _signed_case(srv.tmp, srv.db, key, fine=100)
    srv.db.update_violation(vid2, sanction=json.dumps({"fine_applied": 900, "code": "x"}))
    r = srv.c.post(f"/api/violations/{vid2}/review", json={"action": "approve"}, headers=srv.h("sup"))
    assert r.status_code == 409 and "integritāte" in r.json()["detail"]


def test_delete_camera_no_traversal(tmp_path, monkeypatch):
    from radar import config
    cams = tmp_path / "cameras"
    cams.mkdir()
    (tmp_path / "system.yaml").write_text("x: 1", encoding="utf-8")
    monkeypatch.setattr(config, "CAMERA_DIR", cams)
    config.delete_camera("..\\system")
    config.delete_camera("../system")
    assert (tmp_path / "system.yaml").exists()


def test_section_check_rejects_low_conf_entry_and_implausible(tmp_path):
    from types import SimpleNamespace
    from radar.engine import Services
    db = DB(tmp_path / "t.db")

    def ph(t):
        return "h" + t
    fake = SimpleNamespace(db=db, plate_hash=ph, cfg={"anpr": {"min_confidence": 0.6}},
                           sections=[{"id": "S", "entry_camera": "in", "exit_camera": "out", "distance_m": 2000}])
    plate = plates.parse("AB1234")
    now = time.time()

    def run(conf=0.9):
        return list(Services.section_check(fake, {"id": "out"}, now, plate, conf, "car", None))
    db.insert_passage({"camera_id": "in", "track_id": 1, "ts": now - 60, "plate_hash": ph(plate.text),
                       "plate_conf": 0.9, "expires_at": now + 3600})                 # 120 km/h
    res = run()
    assert len(res) == 1 and res[0]["speed_kmh"] == pytest.approx(120, abs=0.1)
    assert run(conf=0.3) == []                                                     # izejas numurs neticams
    # Vēlāks ieejas ieraksts ar zemu ticamību (cita TL kļūdains nolasījums) netiek izmantots
    db.insert_passage({"camera_id": "in", "track_id": 2, "ts": now - 20, "plate_hash": ph(plate.text),
                       "plate_conf": 0.4, "expires_at": now + 3600})
    assert run() == []
    db.insert_passage({"camera_id": "in", "track_id": 3, "ts": now - 10, "plate_hash": ph(plate.text),
                       "plate_conf": 0.95, "expires_at": now + 3600})                # 720 km/h – neticami
    assert run() == []


def test_housekeeping_purges_alerts_and_rejected_details(tmp_path):
    from types import SimpleNamespace
    from radar.engine import Services
    db = DB(tmp_path / "t.db")
    snap = tmp_path / "a.jpg"
    snap.write_bytes(b"x")
    old = time.time() - 40 * 86400
    db.insert_alert({"camera_id": "c1", "type": "wanted_vehicle", "ts": old, "severity": "critical",
                     "data": {"plate": "AB-1234"}, "snapshot": str(snap)})
    db.insert_alert({"camera_id": "c1", "type": "x", "ts": time.time(), "severity": "info", "data": {}})
    vid = _signed_case(tmp_path, db, b"k" * 32, status="rejected")
    db.update_violation(vid, reviewed_at=old, review_note="AB-1234 nav vainīgs",
                        measured=json.dumps({"speed_kmh": 90, "ocr_alternatives": ["AB1234"], "vehicle": {"c": 1}}))
    waits = iter([False, True])
    fake = SimpleNamespace(db=db, cfg={"privacy": {}}, _stop=SimpleNamespace(wait=lambda s: next(waits)))
    Services._housekeeping(fake)
    assert [a["type"] for a in db.alerts()] == ["x"] and not snap.exists()
    v = db.violation(vid)
    assert v["status"] == "purged" and v["plate"] is None and v["review_note"] is None
    assert v["measured"] == {"speed_kmh": 90}
