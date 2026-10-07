"""Ātrās iestatīšanas testi: OSM maxspeed/Overpass parsēšana un zonas priekšlikums (bez tīkla), analīze
uz sintētiskām trajektorijām ar zināmu homogrāfiju, pārbaudes (kontrolattālums, kontrolbrauciens),
sodu bloķēšana (enforcement_status, speeding_allowed) un REST API ar viltus atkarībām."""
from __future__ import annotations

import json
import math
import sys
import threading
import time
from collections import deque
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from radar import autosetup as A  # noqa: E402
from radar import calibration as K  # noqa: E402

W, H = 1920, 1080


class Cam:
    """Sintētiska pinhole kamera: ceļa plakne (X šķērsām, Y gar ceļu, m) → pikseļi."""

    def __init__(self, f=1800.0, pan=-6.0, tilt=11.0, roll=0.8, h=6.5, xc=-1.5, yc=-12.0):
        self.G = K.camera_G(f, math.radians(pan), math.radians(tilt), math.radians(roll), h, xc, W, H, yc=yc)
        self.R = K.rot(math.radians(pan), math.radians(tilt), math.radians(roll))
        self.C = np.array([xc, yc, h])
        self.K = K.Kmat(f, W, H)
        self.Hn = np.linalg.inv(np.diag([1 / W, 1 / H, 1.0]) @ self.G)     # normalizēts attēls → metri

    def px3(self, X):
        c = (self.R @ (np.asarray(X, float).reshape(-1, 3) - self.C).T).T
        p = (self.K @ c.T).T
        return p[:, :2] / p[:, 2:3]

    def n(self, world):
        p, w = K.apply_h(self.G, np.asarray(world, float).reshape(-1, 2))
        assert np.all(w > 0)
        return (p / [W, H]).tolist()


def traffic(cam, n=40, seed=5):
    """Satiksme divās joslās prom no kameras: atskaites punkts = riteņu kontakts ar ceļu (aizmugures
    vidus), rāmji no 3D kastes, numura zīmes (0,52 m) rāmji – mērogam. + ainas attēls (VP2/VP3)."""
    rng = np.random.default_rng(seed)
    trajs = []
    for k in range(n):
        lx = (1.75, 5.25)[k % 2] + rng.normal(0, 0.2)
        v = rng.uniform(70, 100) / 3.6
        y0 = rng.uniform(-2, 4)
        ts, pts, boxes, pbs = [], [], [], []
        for tt in np.arange(0, 3.0, 0.08):
            y = y0 + v * tt
            cs = np.array([[lx + sx * 0.9, y + sy, z] for sx in (-1, 1) for sy in (0, 4.5) for z in (0, 1.5)])
            p = cam.px3(cs)
            x1, y1, x2, y2 = p[:, 0].min(), p[:, 1].min(), p[:, 0].max(), p[:, 1].max()
            if x1 < 0 or x2 > W or y2 > H:
                continue
            g = cam.px3([[lx, y, 0]])[0]
            ts.append(float(tt))
            pts.append([g[0] / W, g[1] / H])
            boxes.append([x1 / W, y1 / H, x2 / W, y2 / H])
            pp = cam.px3([[lx + sx * 0.26, y, 0.5 + sz * 0.055] for sx in (-1, 1) for sz in (-1, 1)])
            if len(pbs) < 3 and np.ptp(pp[:, 0]) > 14:
                pbs.append([pp[:, 0].min() / W, pp[:, 1].min() / H, pp[:, 0].max() / W, pp[:, 1].max() / H])
        if len(pts) >= 5:
            trajs.append({"cls": "car", "t": ts, "pts": pts, "boxes": boxes, "plate_boxes": pbs, "v_kmh": v * 3.6})
    img = np.full((H, W, 3), 90, np.uint8)

    def seg(a, b, col, th):
        pa, pb = cam.px3([a])[0], cam.px3([b])[0]
        cv2.line(img, tuple(map(int, pa)), tuple(map(int, pb)), (col, col, col), th, cv2.LINE_AA)
    for y in (8, 9, 20, 21, 35):
        seg([-1, y, 0], [8, y, 0], 230, 4)
    for x in (-3, 10):
        for y in (5, 15, 25, 40):
            seg([x, y, 0], [x, y, 3], 20, 5)
    return trajs, img


def track_speed(Hn, tr) -> float:
    q, _ = K.apply_h(np.asarray(Hn, float), np.asarray(tr["pts"], float))
    t = np.asarray(tr["t"], float)
    M = np.column_stack([t - t[0], np.ones(len(t))])
    vx = np.linalg.lstsq(M, q[:, 0], rcond=None)[0][0]
    vy = np.linalg.lstsq(M, q[:, 1], rcond=None)[0][0]
    return math.hypot(vx, vy) * 3.6


@pytest.fixture(scope="module")
def scene():
    cam = Cam()
    trajs, img = traffic(cam)
    return cam, trajs, img


# ---------------------------------------------------------------- 1. OSM
def test_parse_maxspeed():
    assert A.parse_maxspeed("50")["kmh"] == 50
    assert A.parse_maxspeed("LV:urban")["implicit"] == "urban"
    assert A.parse_maxspeed("LV:rural")["implicit"] == "rural"
    assert A.parse_maxspeed("LV:living_street")["implicit"] == "living_street"
    assert A.parse_maxspeed("walk")["implicit"] == "living_street"
    assert A.parse_maxspeed("30 mph")["kmh"] == 48
    m = A.parse_maxspeed("90;70")
    assert m["kmh"] == 90 and m["multiple"] is True
    for v in (None, "", "none", "signals", "abc"):
        assert A.parse_maxspeed(v)["kmh"] is None
    assert A.parse_conditional("100 @ (Mar 01-Nov 30)") == {"value": 100, "from": "03-01", "to": "11-30"}
    assert A.parse_conditional("nonsense") is None


def _osm(lat, lon, tags, place=None):
    els = [{"type": "way", "id": 11, "tags": tags,
            "geometry": [{"lat": lat - 0.0005, "lon": lon + 0.0001}, {"lat": lat + 0.0005, "lon": lon + 0.0001}]},
           {"type": "way", "id": 12, "tags": {"highway": "service"},
            "geometry": [{"lat": lat, "lon": lon - 0.0003}, {"lat": lat + 0.0001, "lon": lon - 0.0004}]}]
    if place:
        els.append({"type": "area", "id": 3600000001, "tags": {"place": place, "name": "Sigulda"}})
    return {"elements": els}


def test_parse_overpass_and_propose_zone():
    lat, lon = 57.15, 24.85
    lk = A.parse_overpass(_osm(lat, lon, {"highway": "primary", "ref": "P8", "name": "Rīgas iela",
                                          "maxspeed": "LV:rural", "lanes": "2"}), lat, lon, heading_deg=0)
    assert lk["road"]["ref"] == "P8" and lk["road"]["lanes"] == 2 and lk["road"]["distance_m"] < 15
    assert lk["urban_hint"] is None
    z = A.propose_zone(lk)
    assert z["type"] == "rural_paved" and z["limit_kmh"] == 90 and z["confidence"] == "high" and z["posted"] is None
    # zīme 70 ārpus apdzīvotas vietas → "posted" ar pamatojumu
    lk = A.parse_overpass(_osm(lat, lon, {"highway": "secondary", "maxspeed": "70"}), lat, lon)
    z = A.propose_zone(lk)
    assert z["posted"] == 70 and z["limit_kmh"] == 70 and "osm_maxspeed_sign" in z["basis"]
    # apdzīvotas vietas iekšpusē, bez maxspeed → pilsēta
    lk = A.parse_overpass(_osm(lat, lon, {"highway": "residential"}, place="town"), lat, lon)
    assert lk["urban_hint"] == "inside_place" and lk["place"] == "Sigulda"
    assert A.propose_zone(lk)["type"] == "urban"
    # dzīvojamā zona
    lk = A.parse_overpass(_osm(lat, lon, {"highway": "living_street"}), lat, lon)
    z = A.propose_zone(lk)
    assert z["type"] == "residential_zone" and z["limit_kmh"] == 20
    # nav datu
    z = A.propose_zone(None)
    assert z["type"] == "urban" and z["confidence"] == "low" and "no_road_data" in z["basis"]


def test_road_lookup_offline_and_fetch():
    lat, lon = 57.15, 24.85

    def boom(*a, **k):
        raise ConnectionError("offline")
    r = A.road_lookup(lat, lon, fetch=boom)
    assert r["ok"] is False and r["offline"] is True and r["zone"]["type"] == "urban"
    r = A.road_lookup(lat, lon, url="")                       # izslēgts konfigurācijā
    assert r["offline"] is True
    r = A.road_lookup(lat, lon, fetch=lambda la, lo: _osm(la, lo, {"highway": "motorway", "ref": "A1"}))
    assert r["ok"] is True and r["zone"]["type"] == "motorway" and r["road"]["ref"] == "A1"
    with pytest.raises(ValueError):
        A.road_lookup(95, lon)
    types = {z["type"]: z["default_kmh"] for z in A.zone_types()}
    assert types == {"urban": 50, "residential_zone": 20, "rural_paved": 90, "rural_gravel": 80, "motorway": 120}


# ---------------------------------------------------------------- 2. analīze
def test_analyse_recovers_speed_scale(scene):
    cam, trajs, img = scene
    assert A.usable_count(trajs, (W, H)) >= 30 and A.plate_count(trajs) >= 30
    res = A.analyse(trajs, (W, H), frame=img, opts={"posted_kmh": 90}, mc_n=30)
    assert res["ok"], res.get("error")
    # ātruma mērogs: sistēmas ātrums ↔ patiesais (sintētiskais) – dažu % robežās
    ratio = float(np.median([track_speed(res["homography"], t) / t["v_kmh"] for t in trajs]))
    assert abs(ratio - 1.0) < 0.03, ratio
    # attālums gar ceļu caur saglabāto homogrāfiju
    a, b = cam.n([[1.75, 5.0], [1.75, 30.0]])
    d = K.measure(np.asarray(res["homography"]), a, b, (W, H))["distance_m"]
    assert abs(d - 25.0) / 25.0 < 0.03
    assert len(res["lanes"]) == 2 and res["directions"] == 1
    assert all(ln["heading"] == "away" for ln in res["lanes"])
    assert 3.0 <= res["lane_width_est_m"] <= 4.0
    assert res["zone"] and res["zone"]["length_m"] >= K.RATING["min_path_m"] and len(res["zone"]["image"]) == 4
    assert res["approach_point"] and 0 < res["approach_point"][1] <= 1
    assert abs(res["estimate"]["height_m"] - 6.5) / 6.5 < 0.05
    assert res["assessment"]["rating"] in ("green", "amber", "red")
    assert all({"code", "level"} <= set(x) for x in res["assessment"]["reasons"])


def test_analyse_too_few_tracks():
    res = A.analyse([], (W, H))
    assert res["ok"] is False and res["assessment"]["rating"] == "red"


def test_session_with_worker_feed(scene):
    cam, trajs, img = scene
    w = SimpleNamespace(traj_log=deque(trajs), latest_raw=img, frame_size=(W, H), tracks={}, status="running")
    s = A.Session("c1", A.WorkerFeed(lambda: w), opts={"posted_kmh": 90}, max_s=2, every_s=0.5,
                  target_tracks=10, mc_n=20).start()
    s.join(120)
    assert not s.alive()
    snap = s.snapshot()
    assert snap["status"] == "ready" and snap["source"] == "worker" and snap["usable"] >= 30
    assert snap["overlays"]["lanes"] and snap["overlays"]["zone"] and snap["assessment"]["rating"]
    assert "result" not in snap and s.snapshot(full=True)["result"]["ok"]


def test_session_stop_during_analysis_stays_stopped(scene, monkeypatch):
    """stop() analīzes laikā (Apturēt / Piemērot): fona pavediens nedrīkst atjaunot "collecting"."""
    cam, trajs, img = scene
    w = SimpleNamespace(traj_log=deque(trajs), latest_raw=img, frame_size=(W, H), tracks={}, status="running")
    s = A.Session("c1", A.WorkerFeed(lambda: w), opts={"posted_kmh": 90}, max_s=30, every_s=0.0,
                  target_tracks=10_000)
    seen = []

    def analyse_now():
        seen.append(s.status)
        s.stop()
        assert s.status == "stopped"
        return None
    monkeypatch.setattr(s, "analyse_now", analyse_now)
    s.start()
    s.join(10)
    assert not s.alive() and seen == ["analysing"]
    assert s.status == "stopped" and s.snapshot()["status"] == "stopped"
    # pavediens, kas beidzas ar kļūdu, neatstāj "dzīvu" statusu
    s2 = A.Session("c2", A.WorkerFeed(lambda: w), max_s=30)
    monkeypatch.setattr(s2, "_count", lambda: 1 / 0)
    monkeypatch.setattr(threading, "excepthook", lambda a: None)     # sagaidāmā kļūda – bez trokšņa
    s2.start()
    s2.join(10)
    assert not s2.alive() and s2.status == "failed"


# ---------------------------------------------------------------- 3. pārbaudes
def test_check_control_distance(scene):
    cam = scene[0]
    a, b = cam.n([[1.75, 5.0], [1.75, 30.0]])
    ok = A.check_control_distance(cam.Hn, a, b, 25.0, (W, H))
    assert ok["passed"] is True and abs(ok["error_pct"]) < 0.1
    near = A.check_control_distance(cam.Hn, a, b, 25.4, (W, H))       # 1,6 % – pieļaujams
    assert near["passed"] is True
    bad = A.check_control_distance(cam.Hn, a, b, 27.0, (W, H))         # 7,4 %
    assert bad["passed"] is False and bad["reason"] == "error_too_large"
    short = A.check_control_distance(cam.Hn, a, b, 3.0, (W, H))
    assert short["passed"] is False and short["reason"] == "too_short"


def test_check_drive_tolerance():
    p = {"ts": 100.0, "track": 5, "speed": 82.9, "valid": True, "cls": "car", "plate": "AB1234"}
    r = A.check_drive(80, p)
    assert r["passed"] and r["tolerance_kmh"] == 3.0 and "plate" not in r["passage"]
    assert not A.check_drive(80, {**p, "speed": 83.5})["passed"]
    assert A.check_drive(80, {**p, "speed": 83.5})["reason"] == "error_too_large"
    assert A.check_drive(100, {**p, "speed": 97.1})["passed"]          # 100 → 3 km/h
    r = A.check_drive(120, {**p, "speed": 123.5})                      # virs 100 → 3 % = 3,6 km/h
    assert r["passed"] and abs(r["tolerance_kmh"] - 3.6) < 1e-6
    assert not A.check_drive(120, {**p, "speed": 124.0})["passed"]
    assert A.check_drive(10, p)["reason"] == "too_slow"
    assert A.check_drive(80, None)["reason"] == "no_passage"
    assert A.check_drive(80, {**p, "speed": 80.5, "valid": False})["reason"] == "passage_not_valid"


def test_match_passage():
    ps = [{"ts": 1000.0, "track": 1, "speed": 50.0, "valid": True, "calibration_hash": "h1"},
          {"ts": 1010.0, "track": 2, "speed": 60.0, "valid": True, "calibration_hash": "h2"},
          {"ts": 1012.0, "track": 3, "speed": 61.0, "valid": False, "calibration_hash": "h2"},
          {"ts": 1500.0, "track": 4, "speed": None}]
    assert A.match_passage(ps, ts=1011.0)["track"] == 2                 # derīgais pirms nederīgā
    assert A.match_passage(ps, ts=1011.0, calibration_hash="h1")["track"] == 1
    assert A.match_passage(ps, ts=1011.0, track=3)["track"] == 3
    assert A.match_passage(ps, ts=5000.0) is None


# ---------------------------------------------------------------- 4. režīms un bloķēšana
def _cam_cfg(Hn, mode=None, verification=None, speeding=True):
    c = {"id": "c1", "rules": {"speeding": speeding, "red_light": True},
         "calibration": {"homography": np.asarray(Hn).tolist(), "image_points": [], "world_points": []}}
    if verification is not None:
        c["calibration"]["verification"] = verification
    if mode is not None:
        c["mode"] = mode
    return c


def test_enforcement_status_reasons(scene):
    Hn = scene[0].Hn
    assert A.enforcement_status({"id": "x", "calibration": {}})["reason"] == "not_calibrated"
    st = A.enforcement_status(_cam_cfg(Hn))
    assert st["legacy"] is True and st["mode"] == "enforcement" and st["reason"] == "not_verified"
    assert A.enforcement_status(_cam_cfg(Hn, speeding=False))["mode"] == "monitoring"
    a, b = scene[0].n([[1.75, 5.0], [1.75, 30.0]])
    cal = {"homography": np.asarray(Hn).tolist(), "version": 3, "hash": "abc"}
    good = A.check_record(A.check_control_distance(Hn, a, b, 25.0, (W, H)), cal, "adm")
    assert good["homography_sha"] == A.homography_sha(Hn) and good["calibration_version"] == 3 and good["id"]
    st = A.enforcement_status(_cam_cfg(Hn, "enforcement", good))
    assert st["enforcement_allowed"] is True and st["reason"] is None and st["legacy"] is False
    bad = A.check_record(A.check_control_distance(Hn, a, b, 28.0, (W, H)), cal, "adm")
    assert A.enforcement_status(_cam_cfg(Hn, "enforcement", bad))["reason"] == "verification_failed"
    H2 = np.asarray(Hn) * 1.0
    H2[0, 0] *= 1.01                                                      # pārkalibrēts
    st = A.enforcement_status(_cam_cfg(H2, "enforcement", good))
    assert st["enforcement_allowed"] is False and st["reason"] == "calibration_changed"
    # homogrāfijas mērogs (normalizācija) neietekmē jaucējvērtību
    assert A.homography_sha(np.asarray(Hn) * 7.0) == A.homography_sha(Hn)


def test_speeding_allowed_gate(scene):
    Hn = scene[0].Hn
    a, b = scene[0].n([[1.75, 5.0], [1.75, 30.0]])
    cal = {"homography": np.asarray(Hn).tolist()}
    good = A.check_record(A.check_control_distance(Hn, a, b, 25.0, (W, H)), cal, "adm")
    bad = A.check_record(A.check_control_distance(Hn, a, b, 28.0, (W, H)), cal, "adm")
    assert A.speeding_allowed(None) is True
    assert A.speeding_allowed(_cam_cfg(Hn)) is True                      # mantotā kamera – kā līdz šim
    assert A.speeding_allowed(_cam_cfg(Hn, "monitoring", good)) is False
    assert A.speeding_allowed(_cam_cfg(Hn, "enforcement")) is False
    assert A.speeding_allowed(_cam_cfg(Hn, "enforcement", bad)) is False
    assert A.speeding_allowed(_cam_cfg(Hn, "enforcement", good)) is True
    assert A.speeding_allowed(_cam_cfg(Hn, "enforcement", good)) is True    # kešs
    H2 = np.asarray(Hn).copy()
    H2[1, 1] *= 1.02
    assert A.speeding_allowed(_cam_cfg(H2, "enforcement", good)) is False
    assert A.speeding_allowed(_cam_cfg(Hn, "sodi", good)) is False         # nezināms režīms – drošā puse
    c = _cam_cfg(Hn, "enforcement", good)
    c["calibration"]["homography"] = None
    assert A.speeding_allowed(c) is False


def test_mode_rules_roundtrip():
    rules = {"speeding": True, "red_light": False, "bus_lane": True, "stopped_vehicle": True}
    mon, saved = A.monitoring_rules(rules)
    assert all(mon[k] is False for k in A.FINE_RULES) and mon["stopped_vehicle"] is True
    assert saved == {"speeding": True, "red_light": False, "bus_lane": True}
    enf = A.enforcement_rules(mon, saved)
    assert enf["speeding"] is True and enf["bus_lane"] is True and enf["red_light"] is False
    assert A.enforcement_rules({}, None)["speeding"] is True


# ---------------------------------------------------------------- 5. REST API
class FakeWorker:
    def __init__(self, frame, trajs):
        self.latest_raw = frame
        self.frame_size = (frame.shape[1], frame.shape[0])
        self.fps = 12.5
        self.status = "running"
        self.tracks = {}
        self.traj_log = deque(trajs, maxlen=600)
        self.reconf = 0

    def reconfigure(self, cam):
        self.reconf += 1


class FakeManager:
    def __init__(self, data, cams, frame, trajs):
        from radar.engine import EventBus
        self.cfg = {"system": {"data_dir": str(data), "imgsz": 960}, "autosetup": {"overpass_url": ""}}
        self.cams = cams
        self.frame, self.trajs = frame, trajs
        self.workers = {cid: FakeWorker(frame, trajs) for cid in cams}
        self.svc = SimpleNamespace(bus=EventBus(), db=None)
        self.started, self.stopped = [], []

    def start(self, cid):
        self.started.append(cid)
        self.workers[cid] = FakeWorker(self.frame, self.trajs)

    def stop(self, cid):
        self.stopped.append(cid)
        self.workers.pop(cid, None)


@pytest.fixture
def api(tmp_path, monkeypatch, scene):
    from fastapi import FastAPI, Header, HTTPException
    from fastapi.testclient import TestClient

    from radar import api_autosetup, config

    monkeypatch.setattr(config, "CAMERA_DIR", tmp_path / "cameras")
    monkeypatch.setattr(A, "MAX_WAIT_S", 60)
    cam, trajs, img = scene
    rect = [[0.0, 0.0], [7.0, 0.0], [7.0, 40.0], [0.0, 40.0]]
    cfg = {"id": "c1", "name": "Tests", "source": "rtsp://user:secret@10.0.0.5/stream", "enabled": True,
           "zone": {"type": "rural_paved", "posted": 90}, "rules": {"speeding": True, "red_light": True},
           "calibration": {"image_points": cam.n(rect), "world_points": rect}}
    m = FakeManager(tmp_path / "data", {"c1": cfg}, img, trajs)
    audits = []
    users = {"op": "operator", "sup": "supervisor", "aud": "auditor", "adm": "admin"}

    def user(x_user: str = Header("op")):
        if x_user not in users:
            raise HTTPException(401)
        return {"username": x_user, "role": users[x_user]}

    deps = SimpleNamespace(manager=lambda: m, user=user, need=None,
                           audit=lambda u, a, t="", d=None: audits.append((u["username"], a, t, d)))
    app = FastAPI()
    app.include_router(api_autosetup.make_router(deps))
    c = TestClient(app)
    c.m, c.audits, c.cam, c.tmp = m, audits, cam, tmp_path
    yield c
    api_autosetup.stop_all()


SUP, ADM, AUD, OP = ({"x-user": u} for u in ("sup", "adm", "aud", "op"))


def wait_result(c, timeout=150.0) -> dict:
    t0 = time.time()
    while time.time() - t0 < timeout:
        s = c.get("/api/autosetup/c1/status", headers=SUP).json()["session"]
        if s and (s.get("assessment") or s["status"] in ("failed", "low_traffic", "stopped")):
            return s
        time.sleep(0.5)
    raise AssertionError("sesija nepabeidza analīzi")


def test_api_roles_and_validation(api):
    assert api.get("/api/autosetup/c1/status", headers=OP).status_code == 403
    assert api.get("/api/autosetup/c1/status", headers=AUD).status_code == 200
    assert api.get("/api/autosetup/zone_types", headers=SUP).json()["items"][0]["type"] == "urban"
    assert api.get("/api/autosetup/overview", headers=OP).json()["items"]["c1"]["display"] == "enforcement"
    for h in (OP, SUP, AUD):
        assert api.post("/api/autosetup/c1/start", json={}, headers=h).status_code == 403
        assert api.post("/api/autosetup/c1/mode", json={"mode": "monitoring"}, headers=h).status_code == 403
        assert api.post("/api/autosetup/c1/verify/control_distance",
                        json={"a": [0.1, 0.5], "b": [0.2, 0.6], "distance_m": 10}, headers=h).status_code == 403
    assert api.get("/api/autosetup/bad%20id/status", headers=SUP).status_code == 400
    assert api.get("/api/autosetup/nav/status", headers=SUP).status_code == 404
    assert api.post("/api/autosetup/c1/start", json={"height_m": 500}, headers=ADM).status_code == 422
    assert api.post("/api/autosetup/c1/start", json={"lat": 91, "lon": 24}, headers=ADM).status_code == 422
    assert api.post("/api/autosetup/c1/start", json={"zone": {"type": "space"}}, headers=ADM).status_code == 422
    assert api.post("/api/autosetup/road_lookup", json={"lat": 57, "lon": 200}, headers=SUP).status_code == 422
    assert api.post("/api/autosetup/c1/verify/drive", json={"gps_kmh": 900}, headers=ADM).status_code == 422
    # bez kalibrācijas (homogrāfijas) pārbaudes nav iespējamas; bez rezultāta nav ko piemērot
    r = api.post("/api/autosetup/c1/verify/drive", json={"gps_kmh": 80}, headers=ADM)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "not_calibrated"
    r = api.post("/api/autosetup/c1/apply", json={"acknowledge": True}, headers=ADM)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "no_result"
    r = api.post("/api/autosetup/c1/mode", json={"mode": "enforcement"}, headers=ADM)
    assert r.status_code == 409 and r.json()["detail"]["params"]["reason"] == "not_calibrated"


def test_api_manager_not_ready():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from radar import api_autosetup
    deps = SimpleNamespace(manager=lambda: None, user=lambda: {"username": "a", "role": "admin"}, need=None,
                           audit=lambda *a, **k: None)
    app = FastAPI()
    app.include_router(api_autosetup.make_router(deps))
    c = TestClient(app)
    assert c.get("/api/autosetup/c1/status").status_code == 503
    assert c.post("/api/autosetup/c1/start", json={}).status_code == 503


def test_api_road_lookup(api, monkeypatch):
    r = api.post("/api/autosetup/road_lookup", json={"lat": 57.15, "lon": 24.85}, headers=SUP).json()
    assert r["offline"] is True and r["zone"]["type"] == "urban"                # overpass_url "" → bezsaiste
    api.m.cfg["autosetup"] = {}
    monkeypatch.setattr(A, "fetch_overpass",
                        lambda la, lo, url=None: _osm(la, lo, {"highway": "primary", "ref": "P8", "maxspeed": "LV:rural"}))
    r = api.post("/api/autosetup/road_lookup", json={"lat": 57.15, "lon": 24.85, "heading_deg": 10}, headers=SUP).json()
    assert r["ok"] is True and r["road"]["ref"] == "P8" and r["zone"]["type"] == "rural_paved"
    r2 = api.post("/api/autosetup/road_lookup", json={"lat": 57.15, "lon": 24.85, "heading_deg": 10}, headers=SUP)
    assert r2.json().get("cached") is True


def test_api_session_view_keeps_inputs(api):
    """UI 1. solis atkārtotai palaišanai ņem ievadītos datus no sesijas skata (arī joslas platumu)."""
    body = {"lat": 57.15, "lon": 24.85, "heading_deg": 10, "road": "P8", "place": "Ādaži",
            "height_m": 6.5, "lane_width_m": 3.5, "zone": {"type": "rural_paved", "posted": 70,
                                                          "seasonal": {"value": 70, "from": "03-01", "to": "11-30"}}}
    r = api.post("/api/autosetup/c1/start", json=body, headers=ADM)
    assert r.status_code == 200, r.text
    s = r.json()["session"]
    assert s["lane_width_m"] == 3.5 and s["height_m"] == 6.5 and s["applied"] is None
    assert s["zone"]["type"] == "rural_paved" and s["zone"]["posted"] == 70
    assert s["zone"]["seasonal"] == {"value": 70, "from": "03-01", "to": "11-30"}
    assert s["location"]["road"] == "P8" and s["location"]["place"] == "Ādaži" and s["location"]["heading_deg"] == 10
    # "Sākt no jauna" ar minimālu ķermeni (UI placeBody bez koordinātām) — restart aizstāj darbojošos sesiju
    r = api.post("/api/autosetup/c1/start", json={"road": "", "place": "", "restart": True}, headers=ADM)
    assert r.status_code == 200, r.text
    s = r.json()["session"]
    assert s["lane_width_m"] is None and s["zone"] == {"type": "rural_paved", "posted": 90}
    st = api.get("/api/autosetup/c1/status", headers=AUD).json()
    assert "lane_width_m" in st["session"] and st["session"]["location"] is None
    r = api.post("/api/autosetup/c1/stop", headers=ADM)
    assert r.status_code == 200 and r.json()["session"]["status"] not in ("collecting", "analysing")
    # citai kamerai sesijas nav — kļūda ir {code, params} formā, ko UI lokalizē
    api.m.cams["c2"] = dict(api.m.cams["c1"], id="c2")
    r = api.post("/api/autosetup/c2/stop", headers=ADM)
    assert r.status_code == 404 and r.json()["detail"] == {"code": "no_session", "params": {}}


def test_api_happy_path(api):
    m, cam = api.m, api.cam
    st = api.get("/api/autosetup/c1/status", headers=SUP).json()
    assert st["session"] is None and st["enforcement"]["legacy"] is True
    body = {"lat": 57.15, "lon": 24.85, "heading_deg": 12.5, "road": "P8", "height_m": 6.5,
            "zone": {"type": "rural_paved", "posted": 70}}
    r = api.post("/api/autosetup/c1/start", json=body, headers=ADM)
    assert r.status_code == 200, r.text
    assert r.json()["session"]["source"] == "worker"
    r = api.post("/api/autosetup/c1/start", json=body, headers=ADM)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "already_running"
    s = wait_result(api)
    assert s["assessment"]["rating"] in ("green", "amber", "red") and s["overlays"]["zone"]
    assert s["estimate"]["lanes"] == 2
    if s["assessment"]["rating"] == "red":
        r = api.post("/api/autosetup/c1/apply", json={}, headers=ADM)
        assert r.status_code == 409 and r.json()["detail"]["code"] == "rating_red_ack_required"
    r = api.post("/api/autosetup/c1/apply", json={"acknowledge": True}, headers=ADM)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["version"] == 1 and out["mode"] == "monitoring" and out["lanes_replaced"] is True
    c1 = m.cams["c1"]
    assert c1["mode"] == "monitoring" and c1["calibration"]["method"] == "auto"
    assert c1["calibration"]["hash"] == out["hash"] and c1["calibration"]["homography"]
    assert all(c1["rules"][k] is False for k in A.FINE_RULES)
    assert c1["autosetup"]["saved_rules"] == {"speeding": True, "red_light": True}
    assert c1["zone"] == {"type": "rural_paved", "posted": 70}
    assert c1["location"]["lat"] == 57.15 and c1["location"]["road"] == "P8"
    assert len(c1["lanes"]) == 2 and len(c1["measurement_zone"]) == 4 and c1["approach_point"]
    assert (api.tmp / "cameras" / "c1.yaml").exists() and m.workers["c1"].reconf >= 1
    assert (api.tmp / "data" / "calibration" / "c1" / "v1.json").exists()
    assert A.speeding_allowed(c1) is False
    assert api.get("/api/autosetup/overview", headers=OP).json()["items"]["c1"]["display"] == "monitoring"
    # sodi bloķēti līdz pārbaudei
    r = api.post("/api/autosetup/c1/mode", json={"mode": "enforcement"}, headers=ADM)
    assert r.status_code == 409 and r.json()["detail"] == {"code": "enforcement_locked",
                                                           "params": {"reason": "not_verified"}}
    # (a) kontrolattālums: neveiksmīgs → verification_failed; veiksmīgs → atļauts
    Hs = np.asarray(c1["calibration"]["homography"])
    a, b = cam.n([[1.75, 5.0], [1.75, 30.0]])
    d = K.measure(Hs, a, b, tuple(c1["calibration"]["frame_size"]))["distance_m"]
    r = api.post("/api/autosetup/c1/verify/control_distance", json={"a": a, "b": b, "distance_m": d * 1.08},
                 headers=ADM).json()
    assert r["passed"] is False and r["enforcement"]["reason"] == "verification_failed"
    r = api.post("/api/autosetup/c1/mode", json={"mode": "enforcement"}, headers=ADM)
    assert r.json()["detail"]["params"]["reason"] == "verification_failed"
    r = api.post("/api/autosetup/c1/verify/control_distance", json={"a": a, "b": b, "distance_m": d * 1.005},
                 headers=ADM).json()
    assert r["passed"] is True and r["enforcement"]["enforcement_allowed"] is True
    assert m.cams["c1"]["calibration"]["verification"]["homography_sha"] == A.homography_sha(Hs)
    r = api.post("/api/autosetup/c1/mode", json={"mode": "enforcement", "comment": "pārbaudīts"}, headers=ADM)
    assert r.status_code == 200 and r.json()["mode"] == "enforcement"
    c1 = m.cams["c1"]
    assert c1["rules"]["speeding"] is True and c1["rules"]["red_light"] is True and "saved_rules" not in c1["autosetup"]
    assert A.speeding_allowed(c1) is True
    assert api.get("/api/autosetup/c1/enforcement", headers=AUD).json()["display"] == "enforcement"
    # (b) kontrolbrauciens: notikums no kopnes (numurs nekad netiek atgriezts)
    now = time.time()
    m.svc.bus.publish({"kind": "passage", "camera_id": "c1", "speed": 81.5, "ts": now - 4, "track": 9, "valid": True,
                       "cls": "car", "calibration_hash": c1["calibration"]["hash"], "plate": "AB1234",
                       "vehicle": {"plate": "AB1234"}})
    r = api.post("/api/autosetup/c1/verify/drive", json={"gps_kmh": 80, "ts": now}, headers=ADM)
    assert r.status_code == 200 and "AB1234" not in r.text
    j = r.json()
    assert j["passed"] is True and j["check"]["passage"]["track"] == 9 and j["check"]["tolerance_kmh"] == 3.0
    assert "AB1234" not in api.get("/api/autosetup/c1/passages", headers=SUP).text
    # neveiksmīgs brauciens (kļūda 11,5 km/h) → sodi atkal bloķēti, bet režīms paliek
    r = api.post("/api/autosetup/c1/verify/drive", json={"gps_kmh": 70, "ts": now}, headers=ADM).json()
    assert r["passed"] is False and r["check"]["reason"] == "error_too_large"
    assert A.speeding_allowed(m.cams["c1"]) is False
    assert api.get("/api/autosetup/overview", headers=OP).json()["items"]["c1"]["display"] == "enforcement_locked"
    # atpakaļ uz monitoringu – noteikumi saglabājas atjaunošanai
    r = api.post("/api/autosetup/c1/mode", json={"mode": "monitoring"}, headers=ADM)
    assert r.status_code == 200 and m.cams["c1"]["autosetup"]["saved_rules"]["speeding"] is True
    assert api.post("/api/autosetup/c1/stop", headers=ADM).status_code == 200
    acts = [a for _, a, _, _ in api.audits]
    for a_ in ("autosetup_start", "autosetup_apply", "autosetup_verify_distance", "autosetup_verify_drive",
               "autosetup_mode", "autosetup_stop"):
        assert a_ in acts
    assert all("AB1234" not in json.dumps(d, default=str) for *_, d in api.audits)
    log_ = (api.tmp / "data" / "calibration" / "c1" / "autosetup_checks.jsonl").read_text(encoding="utf-8")
    assert len(log_.splitlines()) == 4 and "AB1234" not in log_
