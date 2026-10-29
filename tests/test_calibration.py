"""Kalibrācijas studijas testi: sintētiska pinhole kamera (zināms f, augstums, slīpums, sasvērums),
zināmi ceļa punkti, pikseļu troksnis → katra metode atjauno attālumus; LOO, kontroles attālumi,
automātiskais ieteikums, jaucējvērtību stabilitāte, versiju vēsture un REST API ar viltus atkarībām."""
from __future__ import annotations

import json
import math
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from radar import calibration as K  # noqa: E402
from radar.vision.geometry import Calibration, denorm  # noqa: E402

W, H = 1920, 1080
DEMO = Path(os.environ.get("AIRADAR_DATA", Path.home() / "AIRadarData")) / "demo"


class Cam:
    """Sintētiska kamera: ceļa plakne (X šķērsām, Y gar ceļu, m) → pikseļi."""

    def __init__(self, f=1800.0, pan=-8.0, tilt=12.0, roll=1.5, h=7.0, xc=-2.0, yc=-15.0, w=W, hh=H):
        self.f, self.h, self.tilt, self.roll, self.w, self.hh = f, h, tilt, roll, w, hh
        self.G = K.camera_G(f, math.radians(pan), math.radians(tilt), math.radians(roll), h, xc, w, hh, yc=yc)
        self.R = K.rot(math.radians(pan), math.radians(tilt), math.radians(roll))
        self.C = np.array([xc, yc, h])
        self.K = K.Kmat(f, w, hh)

    def px(self, world):
        p, wgt = K.apply_h(self.G, world)
        assert np.all(wgt > 0)
        return p

    def n(self, world, noise=0.0, rng=None):
        p = self.px(world)
        if noise:
            p = p + rng.normal(0, noise, p.shape)
        return (p / [self.w, self.hh]).tolist()

    def px3(self, X):
        c = (self.R @ (np.asarray(X, float).reshape(-1, 3) - self.C).T).T
        p = (self.K @ c.T).T
        return p[:, :2] / p[:, 2:3]


@pytest.fixture
def cam():
    return Cam()


def dist(res, a, b):
    q, _ = K.apply_h(np.asarray(res["homography"]), [a, b])
    return float(np.linalg.norm(q[0] - q[1]))


def runtime_dist(res, a, b, w=W, hh=H):
    """Tas pats attālums caur esošo izpildlaika klasi (sintētiskie punkti → cv2.findHomography)."""
    c = Calibration(denorm(res["image_points"], w, hh), res["world_points"])
    q = c.to_world(denorm([a, b], w, hh))
    return float(np.linalg.norm(q[0] - q[1]))


GRID = np.array([[0, 0], [3.5, 0], [7, 0], [0, 25], [3.5, 25], [7, 25], [0, 50], [7, 50]], float)


# ---------------------------------------------------------------- metodes
def test_points_recovers_distances_and_camera(cam):
    rng = np.random.default_rng(1)
    pts = [{"img": i, "world": w.tolist()} for i, w in zip(cam.n(GRID, 0.5, rng), GRID)]
    a, b = cam.n([[1.0, 2.0], [1.0, 52.0]])
    res = K.solve("points", {"points": pts}, (W, H), checks=[{"a": a, "b": b, "dist_m": 50.0}], mc_n=60)
    assert res["ok"], res
    assert abs(dist(res, a, b) - 50.0) < 0.5            # < 1 % 50 m attālumā
    assert abs(runtime_dist(res, a, b) - 50.0) < 0.5
    c = res["camera"]
    assert abs(c["focal_px"] / cam.f - 1) < 0.03
    assert abs(c["tilt_deg"] - cam.tilt) < 0.5 and abs(c["roll_deg"] - cam.roll) < 0.5
    assert abs(c["height_m"] / cam.h - 1) < 0.03
    q = res["quality"]
    assert q["rms_m"] < 0.2 and q["loo_m"] is not None and q["dof"] == 8
    assert res["checks"][0]["status"] == "ok"
    assert len(res["image_points"]) >= 4 and len(res["world_points"]) == len(res["image_points"])
    assert q["rating"] in ("green", "amber", "red") and q["speed"]["u95_pct"] > 0
    assert res["horizon"] and res["overlays"]["grid"]


def test_points_outlier_ransac_and_loo(cam):
    rng = np.random.default_rng(2)
    world = np.vstack([GRID, [[3.5, 40], [0, 10]]])
    img = cam.n(world, 0.5, rng)
    wrong = world.copy()
    wrong[4] = [3.5, 31.0]                                # rupja kļūda: 6 m
    res = K.solve("points", {"points": [{"img": i, "world": w.tolist()} for i, w in zip(img, wrong)]}, (W, H),
                  mc_n=40)
    assert res["ok"]
    assert res["diagnostics"]["points"][4]["outlier"]
    assert any(w["code"] == "outliers_excluded" for w in res["warnings"])
    loo = [p["loo_m"] for p in res["diagnostics"]["points"] if not p["outlier"]]
    assert all(v is not None and v < 0.5 for v in loo)


def test_check_distance_flags_wrong_scale(cam):
    rng = np.random.default_rng(3)
    pts = [{"img": i, "world": w.tolist()} for i, w in zip(cam.n(GRID, 0.3, rng), GRID)]
    a, b = cam.n([[1.0, 2.0], [1.0, 52.0]])
    res = K.solve("points", {"points": pts}, (W, H), checks=[{"a": a, "b": b, "dist_m": 46.0}], mc_n=40)
    assert res["checks"][0]["status"] == "fail" and res["quality"]["rating"] == "red"
    assert "check_failed" in res["quality"]["reasons"]


def test_collinear_points_rejected(cam):
    world = np.array([[0, 0], [0, 10], [0, 20], [0, 30], [0, 40]], float)
    res = K.solve("points", {"points": [{"img": i, "world": w.tolist()} for i, w in zip(cam.n(world), world)]},
                  (W, H))
    assert not res["ok"] and res["error"]["code"] == "points_collinear"


def test_too_few_points():
    res = K.solve("points", {"points": [{"img": [0.1, 0.9], "world": [0, 0]}]}, (W, H))
    assert not res["ok"] and res["error"]["code"] == "need_4_points"


def lanes_inputs(cam, rng, ref=(10.0, 22.0)):
    lines = []
    for x in (0.0, 3.5, 7.0):
        p = cam.px(np.column_stack([np.full(6, x), np.linspace(2, 60, 6)])) + rng.normal(0, 0.5, (6, 2))
        lines.append({"pts": (p / [W, H]).tolist()})
    a, b = cam.n([[3.5, ref[0]], [3.5, ref[1]]], 0.5, rng)
    return {"lines": lines, "widths": [3.5, 3.5], "refs": [{"a": a, "b": b, "dist_m": ref[1] - ref[0]}]}


def test_lanes_recovers_distances(cam):
    rng = np.random.default_rng(4)
    res = K.solve("lanes", lanes_inputs(cam, rng), (W, H), mc_n=20)
    assert res["ok"], res
    a, b = cam.n([[1.0, 2.0], [1.0, 52.0]])
    assert abs(dist(res, a, b) - 50.0) < 0.5
    c, d = cam.n([[0.0, 30.0], [7.0, 30.0]])
    assert abs(dist(res, c, d) - 7.0) < 0.07
    assert abs(res["camera"]["focal_px"] / cam.f - 1) < 0.05
    assert abs(res["camera"]["height_m"] / cam.h - 1) < 0.05


def test_lanes_two_lines_roll_zero():
    cam = Cam(roll=0.0)
    rng = np.random.default_rng(5)
    inp = lanes_inputs(cam, rng, ref=(8.0, 44.0))
    inp["lines"] = inp["lines"][:2]
    inp["widths"] = [3.5]
    res = K.solve("lanes", inp, (W, H), mc_n=20)
    assert res["ok"], res
    assert "roll_zero" in res["assumptions"]
    a, b = cam.n([[1.0, 2.0], [1.0, 52.0]])
    assert abs(dist(res, a, b) - 50.0) < 0.5


def test_lanes_needs_longitudinal_ref(cam):
    inp = lanes_inputs(cam, np.random.default_rng(6))
    inp["refs"] = []
    res = K.solve("lanes", inp, (W, H))
    assert not res["ok"] and res["error"]["code"] == "need_longitudinal_ref"


def test_vanishing_full_pinhole(cam):
    road = [{"pts": cam.n([[x, 3], [x, 60]])} for x in (0, 7)]
    cross = [{"pts": cam.n([[-1, y], [8, y]])} for y in (5, 40)]
    sa, sb = cam.n([[0, 5], [0, 45]])
    res = K.solve("vanishing", {"road_lines": road, "cross_lines": cross, "scale": {"a": sa, "b": sb, "dist_m": 40}},
                  (W, H), mc_n=40)
    assert res["ok"], res
    c = res["camera"]
    assert abs(c["focal_px"] - cam.f) < 5 and abs(c["tilt_deg"] - cam.tilt) < 0.1 and abs(c["roll_deg"] - cam.roll) < 0.1
    assert abs(c["height_m"] - cam.h) < 0.05
    a, b = cam.n([[1.0, 2.0], [1.0, 52.0]])
    assert abs(dist(res, a, b) - 50.0) < 0.1
    res2 = K.solve("vanishing", {"road_lines": road, "cross_lines": cross, "height_m": 7.0}, (W, H), mc_n=20)
    assert res2["ok"] and abs(dist(res2, a, b) - 50.0) < 0.1


def test_vanishing_non_orthogonal():
    # abas līniju grupas krustojas vienā pusē no galvenā punkta → f² < 0
    road = [{"pts": [[0.40, 0.9], [0.45, 0.5]]}, {"pts": [[0.60, 0.9], [0.55, 0.5]]}]
    cross = [{"pts": [[0.1, 0.8], [0.9, 0.7]]}, {"pts": [[0.1, 0.6], [0.9, 0.55]]}]
    res = K.solve("vanishing", {"road_lines": road, "cross_lines": cross, "height_m": 6}, (W, H))
    assert not res["ok"] and res["error"]["code"] in ("vp_not_orthogonal", "focal_implausible", "vp2_at_infinity")


# ---------------------------------------------------------------- automātiskais ieteikums
def synthetic_traffic(cam, n=40, seed=5):
    rng = np.random.default_rng(seed)
    trajs = []
    for k in range(n):
        lx = [1.75, 5.25][k % 2] + rng.normal(0, 0.2)
        v = rng.uniform(70, 100) / 3.6
        y0 = rng.uniform(-2, 4)
        t = np.arange(0, 3.0, 0.08)
        pts, boxes, pbs = [], [], []
        for tt in t:
            y = y0 + v * tt
            cs = np.array([[lx + sx * 0.9, y + sy, z] for sx in (-1, 1) for sy in (0, 4.5) for z in (0, 1.5)])
            p = cam.px3(cs)
            x1, y1, x2, y2 = p[:, 0].min(), p[:, 1].min(), p[:, 0].max(), p[:, 1].max()
            if x1 < 0 or x2 > W or y2 > H:
                continue
            boxes.append([x1 / W, y1 / H, x2 / W, y2 / H])
            pts.append([(x1 + x2) / 2 / W, y2 / H])
            pp = cam.px3([[lx + sx * 0.26, y, 0.5 + sz * 0.055] for sx in (-1, 1) for sz in (-1, 1)])
            if len(pbs) < 3 and np.ptp(pp[:, 0]) > 14:
                pbs.append([pp[:, 0].min() / W, pp[:, 1].min() / H, pp[:, 0].max() / W, pp[:, 1].max() / H])
        if len(pts) >= 5:
            trajs.append({"cls": "car", "t": list(t[:len(pts)]), "pts": pts, "boxes": boxes, "plate_boxes": pbs})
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


def test_auto_from_traffic():
    cam = Cam(pan=-6, tilt=11, roll=0.8, h=6.5, xc=-1.5, yc=-12)
    trajs, img = synthetic_traffic(cam)
    res = K.auto_calibrate(trajs, (W, H), frame=img, opts={"posted_kmh": 90})
    assert res["ok"], res
    au = res["auto"]
    assert au["scale_source"] == "plates" and au["focal_source"] in ("vp2", "vp3", "vp2+vp3")
    assert 0.0 <= au["confidence"] <= 1.0 and au["label"] in ("high", "medium", "low")
    a, b = cam.n([[3, 5], [3, 45]])
    assert abs(dist(res, a, b) / 40.0 - 1) < 0.10       # tikai ieteikums: ±10 %
    assert res["quality"]["rating"] != "green"           # nekad "zaļš" bez operatora pārbaudes
    assert any(w["code"] == "auto_unverified" for w in res["warnings"])
    assert res["suggestion"]["method"] == "points" and len(res["suggestion"]["inputs"]["points"]) >= 4


def test_worker_hooks_feed_auto_and_passage():
    """CameraWorker āķi (radar/calib_hooks.py): detekcijas → traj_log → auto ieteikums; passage notikums."""
    from radar import calib_hooks as CH
    from radar.camera import Track
    from radar.vision.geometry import SpeedEstimate
    from radar.vision.models import Det

    cam = Cam(pan=-6, tilt=11, roll=0.8, h=6.5, xc=-1.5, yc=-12)
    trajs, img = synthetic_traffic(cam)
    worker = SimpleNamespace(id="c1", calib=Calibration.from_config(
        {"image_points": cam.n(GRID[[0, 2, 7, 6]]), "world_points": GRID[[0, 2, 7, 6]].tolist(),
         "version": 4, "hash": "cd" * 32, "method": "points", "quality": {"rating": "amber"}}, W, H))
    CH.init(worker)
    CH.init(worker)                                               # idempotents
    assert worker.traj_log.maxlen == CH.TRAJ_LOG_LEN
    for k, tj in enumerate(trajs):
        tr = Track(k + 1, 0.0, 0.0)
        for t, b in zip(tj["t"], tj["boxes"]):
            CH.sample(tr, Det(k + 1, "car", 0.9, (b[0] * W, b[1] * H, b[2] * W, b[3] * H)), W, H, t)
        for pb in tj["plate_boxes"]:                              # ANPR izgriezums ar nobīdi (100, 50)
            CH.plate_box(tr, 100, 50, (pb[0] * W - 100, pb[1] * H - 50, pb[2] * W - 100, pb[3] * H - 50), W, H)
        CH.on_finalize(worker, tr, "car")
    assert len(worker.traj_log) == len(trajs)
    e = worker.traj_log[0]
    assert len(e["pts"]) <= 40 and np.allclose(e["pts"][0], trajs[0]["pts"][0], atol=1e-4)
    assert np.allclose(e["plate_boxes"][0], trajs[0]["plate_boxes"][0], atol=1e-4)
    res = K.auto_calibrate(list(worker.traj_log), (W, H), frame=img, opts={"posted_kmh": 90})
    assert res["ok"] and res["auto"]["scale_source"] == "plates"
    a, b = cam.n([[3, 5], [3, 45]])
    assert abs(dist(res, a, b) / 40.0 - 1) < 0.10
    sp = SpeedEstimate(61.234, 0.71, (0.0, 1.0), 20, "regression", True, "", 30.0, 1.8)
    ev = CH.passage_event(worker, Track(7, 0.0, 0.0), "car", sp, 1000.0)
    assert ev["kind"] == ev["type"] == "passage" and ev["camera_id"] == ev["camera"] == "c1"
    assert ev["speed"] == 61.2 and ev["sigma"] == 0.71 and ev["valid"] and ev["track"] == 7
    assert ev["calibration_version"] == 4 and ev["calibration_hash"] == "cd" * 32 and "plate" not in ev
    ev0 = CH.passage_event(worker, Track(8, 0.0, 0.0), "car", None, 1000.0)
    assert ev0["speed"] is None and ev0["valid"] is False and ev0["reason"] == "no_speed"
    assert CH.cite(SimpleNamespace(calib=None)) == {}
    CH.on_finalize(SimpleNamespace(), Track(9, 0.0, 0.0), "car")  # bez traj_log – klusi


def test_auto_needs_tracks():
    res = K.auto_calibrate([], (W, H))
    assert not res["ok"] and res["error"]["code"] == "auto_few_tracks"


# ---------------------------------------------------------------- palīgi
def test_measure_and_grid(cam):
    rng = np.random.default_rng(7)
    pts = [{"img": i, "world": w.tolist()} for i, w in zip(cam.n(GRID, 0.3, rng), GRID)]
    res = K.solve("points", {"points": pts}, (W, H), mc_n=60)
    a, b = cam.n([[1, 5], [1, 35]])
    m = K.measure(res["homography"], a, b, (W, H), res["quality"]["h_cov"])
    assert m["valid"] and abs(m["distance_m"] - 30) < 0.3 and 0 < m["sigma_m"] < 1.0
    assert K.measure(res["homography"], [0.5, 0.01], [0.5, 0.9], (W, H))["valid"] is False   # virs horizonta
    g = K.grid(res["homography"], 5.0, np.asarray(res["region"]["world"]))
    assert g and all(len(x["pts"]) >= 2 for x in g)
    sz = res["suggested_zone"]
    assert sz and sz["length_m"] >= K.RATING["min_path_m"]
    assert np.all(np.asarray(sz["image"]) >= 0) and np.all(np.asarray(sz["image"]) <= 1)


def test_speed_uncertainty_model(cam):
    pts = [{"img": i, "world": w.tolist()} for i, w in zip(cam.n(GRID), GRID)]
    lo = K.solve("points", {"points": pts}, (W, H), opts={"fps": 25}, mc_n=30)["quality"]["speed"]
    hi = K.solve("points", {"points": pts}, (W, H), opts={"fps": 5}, mc_n=30)["quality"]["speed"]
    assert hi["rel_random_pct"] > lo["rel_random_pct"]        # mazāk kadru → lielāka gadījuma kļūda
    for r in lo["table"]:                                      # kopējā = gadījuma ⊕ sistemātiskā; U95 = 2σ
        assert r["rel_pct"] > 0 and r["total_pct"] >= r["rel_pct"]
        assert abs(r["u95_pct"] - 2 * r["total_pct"]) < 1e-9 and abs(r["u95_kmh"] - r["u95_pct"] * r["kmh"] / 100) < 1e-9


def test_traj_entry_and_median():
    s = [(i * 0.04, 0.5, 0.5 + i * 0.001, 0.4, 0.4, 0.6, 0.6) for i in range(100)]
    e = K.traj_entry("car", s, [[0.45, 0.55, 0.5, 0.56]])
    assert len(e["pts"]) == 40 and len(e["t"]) == 40 and e["plate_boxes"] and e["cls"] == "car"
    assert K.traj_entry("car", s[:3]) is None
    fr = [np.full((10, 12, 3), v, np.uint8) for v in (10, 200, 12, 11, 250)]
    assert int(K.median_stack(fr)[0, 0, 0]) == 12


# ---------------------------------------------------------------- jaucējvērtības un vēsture
def test_hash_stability():
    rec = {"b": [1.0, 2.0000000000001], "a": {"y": 0.1 + 0.2, "x": -0.0}, "n": 3}
    rec2 = {"n": 3, "a": {"x": 0.0, "y": 0.3}, "b": [1, 2.0]}
    assert K.canonical_json(rec) == K.canonical_json(rec2)
    assert K.record_hash(rec) == K.record_hash(rec2) and len(K.record_hash(rec)) == 64
    assert K.record_hash({**rec, "hash": "x"}) == K.record_hash(rec)
    rec3 = json.loads(json.dumps(rec))
    y = yaml.safe_load(yaml.safe_dump(rec3))
    assert K.record_hash(y) == K.record_hash(rec)


def test_store_versions_chain_rollback(tmp_path):
    st = K.CalibStore(tmp_path)
    r1 = st.save("cam1", {"method": "points", "homography": [[1, 0, 0], [0, 1, 0], [0, 0, 1]], "image_points": [],
                          "world_points": []}, "anna", "pirmā")
    r2 = st.save("cam1", {"method": "lanes", "homography": [[2, 0, 0], [0, 1, 0], [0, 0, 1]], "image_points": [],
                          "world_points": []}, "jānis", "otrā")
    assert (r1["version"], r2["version"]) == (1, 2) and r2["prev_hash"] == r1["hash"]
    assert st.verify("cam1")["ok"]
    d = K.diff_records(r1, r2)
    assert {x["path"] for x in d} >= {"method", "homography"}
    r3 = st.save("cam1", st.get("cam1", 1), "anna", "atpakaļ", rollback_of=1)
    assert r3["version"] == 3 and r3["rollback_of"] == 1 and r3["homography"] == r1["homography"]
    assert [h["version"] for h in st.history("cam1")] == [1, 2, 3]
    cur = {"hash": r3["hash"], "image_points": [], "world_points": [], "homography": r3["homography"]}
    assert st.verify("cam1", cur)["ok"]
    assert not st.verify("cam1", {**cur, "homography": [[9, 0, 0], [0, 1, 0], [0, 0, 1]]})["ok"]
    p = tmp_path / "cam1" / "v2.json"                                          # viltojums vēsturē
    p.write_text(p.read_text(encoding="utf-8").replace("jānis", "pēteris"), encoding="utf-8")
    v = st.verify("cam1")
    assert not v["ok"] and any(x["version"] == 2 for x in v["problems"])
    with pytest.raises(K.CalibError):
        st.versions("../evil")


# ---------------------------------------------------------------- reālais demo kadrs
@pytest.mark.skipif(not (DEMO / "traffic_frame.jpg").exists(), reason="nav demo datu")
def test_demo_frame_reproduces_current_homography():
    cal = yaml.safe_load((ROOT / "config" / "cameras" / "demo_a1.yaml").read_text(encoding="utf-8"))["calibration"]
    img = cv2.imread(str(DEMO / "traffic_frame.jpg"))
    hh, w = img.shape[:2]
    pts = [{"img": i, "world": x} for i, x in zip(cal["image_points"], cal["world_points"])]
    res = K.solve("points", {"points": pts}, (w, hh), mc_n=40)
    assert res["ok"], res
    legacy = Calibration(denorm(cal["image_points"], w, hh), cal["world_points"])
    new = Calibration(denorm(res["image_points"], w, hh), res["world_points"])
    rng = np.random.default_rng(0)
    q = rng.uniform([0.15, 0.45], [0.85, 0.95], (300, 2)) * [w, hh]
    assert np.max(np.linalg.norm(legacy.to_world(q) - new.to_world(q), axis=1)) < 0.001
    hn = np.asarray(res["homography"])
    assert np.max(np.linalg.norm(K.apply_h(hn, q / [w, hh])[0] - legacy.to_world(q), axis=1)) < 0.001
    # izpildlaiks ar saglabāto homogrāfiju un metadatiem
    c = Calibration.from_config({**res, "version": 3, "hash": "ab" * 32, "method": "points"}, 3840, 2160)
    assert c.version == 3 and c.citation()["calibration_hash"] == "ab" * 32 and not c.aspect_mismatch
    q4 = q / [w, hh] * [3840, 2160]
    assert np.max(np.linalg.norm(c.to_world(q4) - legacy.to_world(q), axis=1)) < 0.001
    old = Calibration.from_config(cal, w, hh)
    assert old.version is None and old.citation() == {}


def test_geometry_backward_compatible():
    c = Calibration([[0, 0], [100, 0], [100, 100], [0, 100]], [[0, 0], [1, 0], [1, 1], [0, 1]])
    assert c.version is None and c.hash is None and c.citation() == {}
    bad = Calibration.from_config({"image_points": [[0, 0], [1, 0], [1, 1], [0, 1]],
                                   "world_points": [[0, 0], [1, 0], [1, 1], [0, 1]],
                                   "homography": [[5, 0, 0], [0, 5, 0], [0, 0, 1]], "frame_size": [4, 3]}, 100, 100)
    assert np.allclose(bad.to_world([[50, 50]]), [[0.5, 0.5]])          # nesaskanīga H → punkti
    assert bad.aspect_mismatch


def test_sanitize_inputs():
    raw = {"points": [{"img": [0.1, 0.2], "world": [1, "2"], "evil": "x" * 9999, "label": "A" * 500}],
           "junk": 1}
    s = K.sanitize_inputs("points", raw)
    assert s == {"points": [{"img": [0.1, 0.2], "world": [1.0, 2.0], "label": "A" * 60}]}
    ln = K.sanitize_inputs("lanes", {"lines": [{"pts": [[0, 0], [1, 1]]}], "widths": [3.5],
                                     "refs": [{"a": [0, 0]}, {"a": [0, 0], "b": [1, 1], "dist_m": 12}]})
    assert len(ln["refs"]) == 1


# ---------------------------------------------------------------- REST API
class FakeWorker:
    def __init__(self, frame, fps=20.0):
        self.latest_raw = frame
        self.frame_size = (frame.shape[1], frame.shape[0])
        self.fps = fps
        self.status = "running"
        self.tracks = {}
        self.reconf = 0

    def reconfigure(self, cam):
        self.reconf += 1


class FakeManager:
    def __init__(self, data, cams, frame):
        self.cfg = {"system": {"data_dir": str(data), "imgsz": 960}}
        self.cams = cams
        self.workers = {cid: FakeWorker(frame) for cid in cams}
        self.started, self.stopped, self.frame = [], [], frame

    def start(self, cid):
        self.started.append(cid)
        self.workers[cid] = FakeWorker(self.frame)

    def stop(self, cid):
        self.stopped.append(cid)
        self.workers.pop(cid, None)


@pytest.fixture
def api(tmp_path, monkeypatch):
    from fastapi import FastAPI, Header, HTTPException
    from fastapi.testclient import TestClient

    from radar import api_calib, config

    monkeypatch.setattr(config, "CAMERA_DIR", tmp_path / "cameras")
    cam = Cam()
    frame = np.full((H, W, 3), 80, np.uint8)
    cfg = {"id": "c1", "name": "Tests", "source": "rtsp://user:secret@10.0.0.5/stream", "enabled": True,
           "zone": {"type": "rural_paved", "posted": 90},
           "calibration": {"image_points": cam.n(GRID[[0, 2, 7, 6]]), "world_points": GRID[[0, 2, 7, 6]].tolist()}}
    m = FakeManager(tmp_path / "data", {"c1": cfg}, frame)
    audits = []
    users = {"op": "operator", "sup": "supervisor", "aud": "auditor", "adm": "admin"}

    def user(x_user: str = Header("op")):
        if x_user not in users:
            raise HTTPException(401)
        return {"username": x_user, "role": users[x_user]}

    deps = SimpleNamespace(manager=lambda: m, user=user, need=None,
                           audit=lambda u, a, t="", d=None: audits.append((u["username"], a, t, d)))
    app = FastAPI()
    app.include_router(api_calib.make_router(deps))
    c = TestClient(app)
    c.m, c.audits, c.cam = m, audits, cam
    return c


def body(cam, **kw):
    pts = [{"img": i, "world": w.tolist()} for i, w in zip(cam.n(GRID), GRID)]
    a, b = cam.n([[1.0, 2.0], [1.0, 52.0]])
    return {"method": "points", "inputs": {"points": pts}, "checks": [{"a": a, "b": b, "dist_m": 50.0}], **kw}


def test_api_state_frame_solve(api):
    r = api.get("/api/calib/c1/state")
    assert r.status_code == 200
    s = r.json()
    assert "secret" not in json.dumps(s) and s["source_masked"] and s["legacy_inputs"]
    assert s["frame_size"] == [W, H] and s["can_save"] is False
    r = api.get("/api/calib/c1/frame")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg" and r.headers["x-frame-size"] == "1920x1080"
    r = api.post("/api/calib/c1/solve", json=body(api.cam))
    assert r.status_code == 200 and r.json()["ok"]
    assert api.get("/api/calib/presets").json()["presets"]["objects"][0]["width_m"] == 0.52
    assert api.get("/api/calib/../etc/state").status_code in (400, 404)
    assert api.get("/api/calib/nope/state").status_code == 404


def test_api_state_masks_dict_and_query_secrets(api):
    """Vārdnīcas avota parole un ?token= nenonāk pārlūkā (arī auditoram/operatoram)."""
    onv = {"type": "onvif", "host": "10.0.0.5", "username": "admin", "password": "S3cret!pw"}
    api.m.cams["c1"]["source"] = dict(onv)
    st = api.get("/api/calib/c1/state", headers={"x-user": "aud"}).json()
    assert "S3cret!pw" not in json.dumps(st)
    masked = st["scene"]["source"]
    api.m.cams["c1"]["source"] = "https://cam.example/snap.jpg?token=Q1w2e3r4t5"
    assert "Q1w2e3r4t5" not in json.dumps(api.get("/api/calib/c1/state").json())
    # Maskēts JSON avots: parole tiek atjaunota tikai tam pašam galapunktam
    api.m.cams["c1"]["source"] = dict(onv)
    r = api.put("/api/calib/c1/scene", json={"source": masked}, headers={"x-user": "adm"})
    assert r.status_code == 200 and api.m.cams["c1"]["source"]["password"] == "S3cret!pw"
    moved = json.dumps({**json.loads(masked), "host": "203.0.113.7"})
    api.put("/api/calib/c1/scene", json={"source": moved}, headers={"x-user": "adm"})
    assert "S3cret!pw" not in json.dumps(api.m.cams["c1"]["source"])


def test_api_save_history_rollback(api):
    b = body(api.cam, comment="Uzmērīts ar ruleti 2026-10-02")
    assert api.put("/api/calib/c1", json=b).status_code == 403                       # operators
    assert api.put("/api/calib/c1", json=b, headers={"x-user": "aud"}).status_code == 403
    assert api.put("/api/calib/c1", json={**b, "comment": ""}, headers={"x-user": "sup"}).status_code == 422
    r = api.put("/api/calib/c1", json=b, headers={"x-user": "sup"})
    if r.status_code == 409:
        assert r.json()["detail"]["code"] == "rating_red_ack_required"
        r = api.put("/api/calib/c1", json={**b, "acknowledge": True}, headers={"x-user": "sup"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["version"] == 1 and len(out["hash"]) == 64
    saved = yaml.safe_load((api.m.cams and (Path(api.m.cfg["system"]["data_dir"]).parent / "cameras" / "c1.yaml"))
                           .read_text(encoding="utf-8"))
    assert saved["calibration"]["hash"] == out["hash"] and saved["source"].startswith("rtsp://user:secret@")
    assert api.m.workers["c1"].reconf == 1
    assert api.audits[-1][1] == "calibration_save"
    b2 = body(api.cam, comment="Otrā versija", method="points", acknowledge=True)
    b2["inputs"]["points"] = b2["inputs"]["points"][:6]
    assert api.put("/api/calib/c1", json=b2, headers={"x-user": "adm"}).json()["version"] == 2
    h = api.get("/api/calib/c1/history").json()
    assert [x["version"] for x in h["items"]] == [2, 1] and h["chain"]["ok"] and h["current"]["version"] == 2
    d = api.get("/api/calib/c1/history/2").json()
    assert d["hash_ok"] and d["diff_against"] == 1 and d["diff"]
    assert api.post("/api/calib/c1/rollback/1", json={"comment": "x"}, headers={"x-user": "sup"}).status_code == 422
    r = api.post("/api/calib/c1/rollback/1", json={"comment": "Atgriežam v1"}, headers={"x-user": "sup"})
    assert r.status_code == 200 and r.json()["version"] == 3
    assert api.m.cams["c1"]["calibration"]["rollback_of"] == 1
    m = api.post("/api/calib/c1/measure", json={"a": api.cam.n([[1, 5]])[0], "b": api.cam.n([[1, 35]])[0]}).json()
    assert m["valid"] and abs(m["distance_m"] - 30) < 0.3 and m["sigma_cal_m"] > 0


def test_api_auto_verifications_scene(api):
    r = api.post("/api/calib/c1/auto", json={})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "auto_no_traj_log"
    cam = Cam(pan=-6, tilt=11, roll=0.8, h=6.5, xc=-1.5, yc=-12)
    trajs, img = synthetic_traffic(cam)
    w = api.m.workers["c1"]
    w.traj_log, w.latest_raw = trajs, img
    r = api.post("/api/calib/c1/auto", json={})
    assert r.status_code == 200 and r.json()["ok"] and r.json()["n_trajectories"] == len(trajs)
    vb = {"passes": [{"measured_kmh": 61.2, "reference_kmh": 60.0}, {"measured_kmh": 88.0, "reference_kmh": 90.0}],
          "reference": "GNSS (Racelogic)"}
    assert api.post("/api/calib/c1/verifications", json=vb).status_code == 403
    r = api.post("/api/calib/c1/verifications", json=vb, headers={"x-user": "sup"})
    assert r.status_code == 200 and r.json()["record"]["summary"]["all_within_deduction"]
    assert len(api.get("/api/calib/c1/verifications").json()["items"]) == 1
    before = json.dumps(api.m.cams["c1"]["calibration"], sort_keys=True)
    sc = {"name": "Jauns", "source": "rtsp://***@10.0.0.5/stream", "lanes": [], "measurement_zone": [],
          "calibration": {"image_points": []}}
    assert api.put("/api/calib/c1/scene", json=sc, headers={"x-user": "sup"}).status_code == 403
    r = api.put("/api/calib/c1/scene", json=sc, headers={"x-user": "adm"})
    assert r.status_code == 200 and r.json()["restarted"] is False
    c = api.m.cams["c1"]
    assert c["name"] == "Jauns" and c["source"].startswith("rtsp://user:secret@")
    assert json.dumps(c["calibration"], sort_keys=True) == before                  # kalibrācija neskarta
    r = api.put("/api/calib/c2/scene", json={"name": "Jaunā", "source": "C:/video.mp4"}, headers={"x-user": "adm"})
    assert r.status_code == 200 and "c2" in api.m.cams and "c2" in api.m.started
    assert api.put("/api/calib/c2/scene", json={"source": "a\nb"}, headers={"x-user": "adm"}).status_code == 422


def test_api_scene_geometry_validation(api):
    """Nekorekta ainas ģeometrija (josla, grafiks, ROI) tiek noraidīta, pirms tā nonāk kameras pavedienā."""
    adm = {"x-user": "adm"}
    lane = {"id": "1", "polygon": [[0.1, 0.9], [0.4, 0.9], [0.45, 0.5], [0.3, 0.5]],
            "direction": [[0.3, 0.8], [0.35, 0.6]], "kind": "bus", "allowed_classes": ["bus", "evil"],
            "schedule": "weekdays 07:00-10:00,16:00-19:00"}
    r = api.put("/api/calib/c1/scene", json={"lanes": [lane], "traffic_light_roi": [0.8, 0.1, 0.05, 0.1],
                                              "speed_lines": {"a": [[0.1, 0.7], [0.9, 0.7]], "b": [[0.1, 0.6], [0.9, 0.6]],
                                                              "distance_m": "12.5"},
                                              "no_stopping_zones": [{"polygon": [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2]]}],
                                              "zone": {"type": "urban", "posted": "50"}},
                headers=adm)
    assert r.status_code == 200, r.text
    c = api.m.cams["c1"]
    assert c["lanes"][0]["allowed_classes"] == ["bus"] and c["lanes"][0]["schedule"].startswith("weekdays")
    assert c["speed_lines"]["distance_m"] == 12.5 and c["no_stopping_zones"][0]["max_dwell_s"] == 60
    assert c["zone"]["posted"] == 50
    bad = [{"lanes": [{**lane, "schedule": "7-10"}]}, {"lanes": [{**lane, "polygon": [[0.1, 0.1], [0.2, 0.2]]}]},
           {"measurement_zone": [[0.1, 0.1], [0.2, 0.2], [9, 9]]}, {"traffic_light_roi": [0.1, 0.1, 0, 0.1]},
           {"stop_line": [[0.1, 0.5]]}, {"approach_point": "x"}, {"speed_lines": {"distance_m": -3}},
           {"no_stopping_zones": [{"polygon": [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2]], "max_dwell_s": "abc"}]},
           {"rules": [1, 2]}]
    for b in bad:
        r = api.put("/api/calib/c1/scene", json=b, headers=adm)
        assert r.status_code == 422, (b, r.text)
    assert api.put("/api/calib/c1/scene", json=bad[0], headers=adm).json()["detail"]["code"] == "bad_schedule"
    assert api.m.cams["c1"]["lanes"][0]["schedule"].startswith("weekdays")           # nekas nav sabojāts
