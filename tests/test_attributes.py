"""TL atribūtu (izmēri, kategorija, krāsa) un ReID moduļa testi."""
from __future__ import annotations

import json
import math
import os
import sys
import time
from collections import Counter, deque
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from radar.legal import law  # noqa: E402
from radar.storage import DB  # noqa: E402
from radar.vision import attributes as A  # noqa: E402
from radar.vision import reid as R  # noqa: E402
from radar.vision.geometry import Calibration  # noqa: E402


# ============================================================ sintētiska ģeometrija
def make_cam(f=1800.0, tilt=12.0, h=7.0, roll=0.0, size=(1920, 1080), world=None):
    cam = A.camera_from_params(f, tilt, h, size, roll)
    world = np.array(world if world is not None else [[-5, 15], [5, 15], [5, 80], [-5, 80]], float)
    img, _ = cam.project(np.column_stack([world, np.zeros(len(world))]))
    return cam, Calibration(img, world)


def synth_boxes(cam, L, W, H, shape, centres, d=(0.0, 1.0), noise=1.0, seed=0):
    rng = np.random.default_rng(seed)
    d = np.asarray(d, float) / np.linalg.norm(d)
    nv = np.array([-d[1], d[0]])
    U = A._unit_corners(shape)
    boxes, refs = [], []
    for c in centres:
        XY = np.asarray(c, float) + np.outer(U[:, 0] * L, d) + np.outer(U[:, 1] * W, nv)
        uv, _ = cam.project(np.column_stack([XY, U[:, 2] * H]))
        b = np.array([uv[:, 0].min(), uv[:, 1].min(), uv[:, 0].max(), uv[:, 1].max()]) + rng.normal(0, noise, 4)
        boxes.append(tuple(b))
        refs.append(((b[0] + b[2]) / 2, b[3]))
    return boxes, refs


@pytest.mark.parametrize("f,tilt,h,roll", [(1800, 12, 7.0, 0.0), (1200, 25, 9.0, -3.0), (3000, 5, 6.0, 2.0),
                                           (5000, 3, 8.0, 0.0)])
def test_camera_recovered_from_homography(f, tilt, h, roll):
    cam, cal = make_cam(f, tilt, h, roll)
    est = A.camera_from_homography(cal.H, cam.size, world_pts=cal.world_m, image_pts=cal.image_px)
    assert est is not None
    assert abs(est.focal_px - f) / f < 0.02
    assert abs(est.height_m - h) < 0.1
    assert abs(est.tilt_deg - tilt) < 0.3
    assert abs(est.roll_deg - roll) < 0.3
    assert est.reproj_px < 1.0


def test_camera_for_params_scaled_and_cached():
    c1 = A.camera_for(None, (1920, 1080), {"focal_px": 900, "image_width": 960, "tilt_deg": 12, "height_m": 7})
    assert c1 is not None and c1.source == "params"
    assert abs(c1.focal_px - 1800) < 1e-6 and abs(c1.height_m - 7) < 1e-6
    assert A.camera_for(None, (1920, 1080), {"focal_px": 900, "image_width": 960, "tilt_deg": 12, "height_m": 7}) is c1
    assert A.camera_for(None, (1920, 1080), None) is None


def test_studio_camera_params_and_rotated_world():
    """Kalibrācijas studijas formāts (camera + frame_size) un pagriezta pasaules sistēma (pan)."""
    cam, cal = make_cam(1800, 12, 7.0)
    th = math.radians(30)
    rot = np.array([[math.cos(th), -math.sin(th)], [math.sin(th), math.cos(th)]])
    cal2 = Calibration(cal.image_px, cal.world_m @ rot.T)
    params = A.camera_params_from_config({"camera": {"focal_px": 900.0, "focal_sigma_px": 27.0, "tilt_deg": 12,
                                                     "pan_deg": 30, "height_m": 7.0}, "frame_size": [960, 540]})
    assert params["image_width"] == 960.0
    assert A.camera_params_from_config({"image_points": []}) is None
    c2 = A.camera_for(cal2, cam.size, params)
    assert c2.source == "homography+focal"
    assert abs(c2.focal_px - 1800) < 1e-6 and abs(c2.height_m - 7.0) < 0.1 and abs(c2.tilt_deg - 12) < 0.3
    assert abs(c2.focal_rel_sigma - 0.03) < 0.005
    boxes, refs = synth_boxes(cam, 4.5, 1.9, 1.5, "car", [(1.5, y) for y in np.linspace(20, 60, 10)])
    d = A.estimate_dimensions(c2, boxes[0], "car", boxes, cal2.to_world(refs), cam.size, calib=cal2)
    assert abs(d.width_m - 1.9) < 0.15 and abs(d.height_m - 1.5) < 0.15


def test_dims_car_multiview():
    cam, cal = make_cam()
    boxes, refs = synth_boxes(cam, 4.5, 1.9, 1.5, "car", [(1.5, y) for y in np.linspace(20, 60, 10)])
    d = A.estimate_dimensions(A.camera_for(cal, cam.size), boxes[0], "car", boxes, cal.to_world(refs), cam.size,
                              calib=cal)
    assert d.method == "multiview_fit"
    assert abs(d.width_m - 1.9) < 0.15 and abs(d.height_m - 1.5) < 0.15
    assert d.measured["width"] and d.measured["height"]
    assert all(v > 0 for v in d.sigma.values())
    assert d.length_m is not None and abs(d.length_m - 4.5) < 2 * d.sigma["length"]


def test_dims_side_view_measures_length():
    cam, cal = make_cam(1400, 8, 6.0, world=[[-15, 20], [15, 20], [15, 40], [-15, 40]])
    boxes, refs = synth_boxes(cam, 4.6, 1.85, 1.45, "car", [(x, 28.0) for x in np.linspace(-8, 8, 9)], d=(1, 0))
    d = A.estimate_dimensions(A.camera_for(cal, cam.size), boxes[4], "car", boxes, cal.to_world(refs), cam.size,
                              calib=cal)
    assert d.measured["length"], d.as_dict()
    assert abs(d.length_m - 4.6) < 0.5


def test_dims_truck_heavy_and_semi():
    cam, cal = make_cam()
    for L, W, H in ((10.5, 2.55, 3.8), (16.5, 2.55, 4.0)):
        boxes, refs = synth_boxes(cam, L, W, H, "box", [(1.8, y) for y in np.linspace(25, 70, 10)])
        d = A.estimate_dimensions(A.camera_for(cal, cam.size), boxes[0], "truck", boxes, cal.to_world(refs),
                                  cam.size, calib=cal)
        post = A.categorize(A.coco_distribution({"truck": 5.0}), d)
        assert sum(post[c] for c in A.HEAVY_CATS) > 0.95
        assert abs(d.width_m - W) < 0.3 and abs(d.height_m - H) < 0.4


def test_dims_degrade_without_camera_model():
    cam, cal = make_cam()
    boxes, refs = synth_boxes(cam, 4.5, 1.9, 1.5, "car", [(1.5, y) for y in np.linspace(20, 60, 6)])
    d = A.estimate_dimensions(None, boxes[0], "car", boxes, cal.to_world(refs), cam.size, calib=cal)
    assert d.method in ("footprint", "none")
    assert not d.measured.get("length")
    d0 = A.estimate_dimensions(None, boxes[0], "car", boxes, None, cam.size, calib=None)
    assert d0.method == "none"


def _scene(bgr, seed=0, size=(640, 480), box=(220, 160, 420, 320)):
    rng = np.random.default_rng(seed)
    W, H = size
    f = np.full((H, W, 3), (92, 90, 88), np.uint8)
    f = np.clip(f.astype(int) + rng.normal(0, 4, f.shape), 0, 255).astype(np.uint8)
    x1, y1, x2, y2 = box
    car = np.clip(np.array(bgr, float) + rng.normal(0, 5, (y2 - y1, x2 - x1, 3)), 0, 255)
    h, w = car.shape[:2]
    car[0:int(.28 * h), int(.15 * w):int(.85 * w)] = (35, 33, 30)                 # logi
    car[int(.81 * h):, int(.07 * w):int(.27 * w)] = (15, 15, 15)                  # riteņi
    car[int(.81 * h):, int(.73 * w):int(.93 * w)] = (15, 15, 15)
    car[int(.37 * h):int(.41 * h), int(.3 * w):int(.6 * w)] = (250, 250, 250)     # atspīdums
    f[y1:y2, x1:x2] = car.astype(np.uint8)
    cv2.rectangle(f, (x1, y2), (x2, min(H - 1, y2 + 12)), (60, 60, 62), -1)       # ēna
    return f, box


def test_analyze_end_to_end_serializable_and_fast():
    cam, cal = make_cam(size=(1280, 720))
    boxes, refs = synth_boxes(cam, 4.5, 1.9, 1.5, "car", [(1.5, y) for y in np.linspace(20, 60, 10)])
    frame, _ = _scene((40, 30, 170), size=(1280, 720), box=tuple(int(v) for v in boxes[0]))
    t0 = time.perf_counter()
    va = A.analyze(frame, boxes[0], calib=cal, coco_votes=Counter({"car": 8.0}), boxes=boxes,
                   trajectory=[(i * 0.1, r) for i, r in enumerate(refs)])
    assert (time.perf_counter() - t0) < 1.0
    assert va.category == "M1" and va.heavy_prob < 0.05
    assert va.colour.name == "sarkana"
    d = va.as_dict()
    json.dumps(d, ensure_ascii=False)
    assert d["dims"]["camera"]["source"].startswith("homography")


# ============================================================ kategorija un likuma klases
def _va(ph, p75, dims_ok=True, cat=None, probs=None, conf=0.9):
    probs = probs or ({"N3": ph, "M1": 1 - ph} if ph >= 0.5 else {"M1": 1 - ph, "N3": ph})
    cat = cat or max(probs, key=probs.get)
    dims = A.Dimensions(5.0, 2.0, 2.0, {"length": .3, "width": .1, "height": .1},
                        {"length": dims_ok, "width": dims_ok, "height": dims_ok}, "multiview_fit", 8)
    return A.VehicleAttributes(cat, conf, probs, ph, p75, dims, "van", .8, [], None, {"car": 1.0})


@pytest.mark.parametrize("coco,ph,p75,ok,exp", [
    ("car", 0.97, 0.95, True, ("truck", "truck", "attributes")),
    ("car", 0.97, 0.50, True, ("car", "car", "attributes")),       # > 3,5 t droši, > 7,5 t nav drošs → vieglā (pro reo)
    ("car", 0.85, 0.80, True, ("car", "car", "coco")),             # zem sliekšņa – nekad stingrāk
    ("car", 0.97, 0.97, False, ("car", "car", "coco")),            # izmēri nav izmērīti
    ("truck", 0.05, 0.00, True, ("car", "car", "attributes")),     # furgons, ko YOLO sauc par "truck"
    ("truck", 0.40, 0.10, True, ("car", "car", "doubt_lenient")),  # šaubas → vieglākā klase
    ("truck", 0.70, 0.30, True, ("truck", "truck", "coco")),       # paliek esošā (COCO) uzvedība
    ("truck", 0.97, 0.97, False, ("truck", "truck", "coco")),
])
def test_enforcement_decision_table(coco, ph, p75, ok, exp):
    r = A.enforcement_classes(coco, _va(ph, p75, ok))
    assert (r["limit_class"], r["fine_class"], r["basis"]) == exp


def test_enforcement_bus_and_none():
    va = _va(0.98, 0.97, True, probs={"M2/M3": 0.9, "N3": 0.08, "M1": 0.02})
    assert A.enforcement_classes("truck", va)["limit_class"] == "bus"
    assert A.enforcement_classes("car", None) == {"limit_class": "car", "fine_class": "car", "basis": "coco"}


def test_enforcement_never_stricter_on_doubt():
    """Īpašība: stingrāks ierobežojums/sods nekā COCO klasei – tikai ar P(smags) ≥ 0,9 un izmērītiem izmēriem."""
    rng = np.random.default_rng(1)
    zones = [{"type": "rural_paved", "posted": 90}, {"type": "urban"}]
    for _ in range(400):
        coco = ["car", "truck", "bus", "motorcycle"][rng.integers(4)]
        ph, ok = float(rng.random()), bool(rng.random() < 0.7)
        p75 = float(rng.random()) * ph
        r = A.enforcement_classes(coco, _va(ph, p75, ok))
        for z in zones:
            stricter = law.speed_limit(z, r["limit_class"]) < law.speed_limit(z, coco)
            assert not stricter or (ph >= 0.9 and ok)
            s_new = law.speeding_sanction(25, z, r["fine_class"])
            s_old = law.speeding_sanction(25, z, coco)
            if s_new and s_old and (s_new.fine_applied or 0) > (s_old.fine_applied or 0):
                assert p75 >= 0.9 and ok


def test_categorize_van_truck_car():
    def dims(L, W, H):
        return A.Dimensions(L, W, H, {"length": .5, "width": .1, "height": .15},
                            {"length": True, "width": True, "height": True}, "multiview_fit", 8)
    van = A.categorize(A.coco_distribution({"truck": 3.0}), dims(5.4, 2.05, 2.45))
    assert max(van, key=van.get) == "N1" and sum(van[c] for c in A.HEAVY_CATS) < 0.5
    trk = A.categorize(A.coco_distribution({"truck": 3.0}), dims(9.5, 2.55, 3.6))
    assert sum(trk[c] for c in A.HEAVY_CATS) > 0.95
    car = A.categorize(A.coco_distribution({"car": 3.0}), dims(4.4, 1.9, 1.5))
    assert car["M1"] > 0.95
    nodims = A.categorize(A.coco_distribution({"car": 3.0}), None)
    assert abs(sum(nodims.values()) - 1) < 1e-9


def test_registry_consistency():
    va = _va(0.01, 0.0, True, probs={"M1": 0.97, "N1": 0.03}, conf=0.97)
    va.colour = A.ColourResult("sarkana", 0.9)
    assert set(A.registry_consistency(va, {"category": "N3", "color": "zila"})) == {"category_mismatch",
                                                                                     "colour_mismatch"}
    va.colour = A.ColourResult("balta", 0.9)
    assert A.registry_consistency(va, {"category": "M1", "color": "sudraba"}) == []
    assert A.colours_compatible("pelēka", "sudraba") and not A.colours_compatible("sarkana", "zila")
    assert A.normalize_colour("Tumši zils") == "zila" and A.normalize_colour("SILVER metallic") == "sudraba"
    assert A.normalize_colour("Balts") == "balta" and A.normalize_colour("хамелеон") is None
    va.colour = A.ColourResult("sarkana", 0.9)
    assert A.registry_consistency(va, {"category": "M1", "color": "Zils"}) == ["colour_mismatch"]
    assert A.registry_consistency(va, {"category": "M1", "color": "daudzkrāsains"}) == []


# ============================================================ krāsa
@pytest.mark.parametrize("name,bgr", [
    ("sarkana", (40, 30, 170)), ("zila", (150, 70, 25)), ("balta", (240, 240, 238)), ("melna", (22, 22, 24)),
    ("sudraba", (185, 185, 182)), ("zaļa", (50, 120, 40)), ("dzeltena", (30, 200, 230)),
    ("oranža", (20, 110, 230)), ("brūna", (30, 55, 95)),
])
def test_colour_synthetic_patches(name, bgr):
    f, box = _scene(bgr)
    r = A.vehicle_colour(f, box)
    assert r.name == name, r.as_dict()
    assert 0 < r.conf <= 0.99


def test_colour_ir_dark_small_unknown():
    f, box = _scene((40, 30, 170))
    g = np.repeat(A.bgr_to_gray(f)[..., None], 3, axis=2)
    assert A.vehicle_colour(g, box).as_dict()["name"] == A.UNKNOWN_COLOUR
    assert A.vehicle_colour(g, box).reason == "ir_monochrome"
    dark = (f * 0.12).astype(np.uint8)
    assert A.vehicle_colour(dark, box).name == A.UNKNOWN_COLOUR
    assert A.vehicle_colour(f, (10, 10, 20, 20)).reason == "too_small"


def test_colour_space_helpers():
    lab = A.bgr_to_lab(np.array([[[255, 255, 255], [0, 0, 0], [0, 0, 255]]], np.uint8))[0]
    assert abs(lab[0, 0] - 100) < 0.1 and abs(lab[0, 1]) < 0.1 and abs(lab[0, 2]) < 0.1
    assert abs(lab[1, 0]) < 0.1
    assert abs(lab[2, 0] - 53.24) < 0.2 and abs(lab[2, 1] - 80.09) < 0.3 and abs(lab[2, 2] - 67.2) < 0.3
    back = A.lab_to_bgr(lab)
    assert np.abs(back * 255 - np.array([[255, 255, 255], [0, 0, 0], [0, 0, 255]])).max() < 1.0
    hsv = A.bgr_to_hsv(np.array([[[0, 0, 255], [0, 255, 0], [255, 0, 0], [128, 128, 128]]], np.uint8))[0]
    assert hsv[:, 0].tolist() == [0, 60, 120, 0] and hsv[3, 1] == 0 and hsv[0, 1] == 255
    assert A.bgr_to_gray(np.array([[[0, 0, 255]]], np.uint8))[0, 0] == 76
    lbl = A._kmeans(np.r_[np.zeros((50, 3)), np.ones((50, 3)) * 10].astype(np.float32), 2)
    assert len(set(lbl[:50])) == 1 and len(set(lbl[50:])) == 1 and lbl[0] != lbl[-1]


def test_colour_deterministic():
    f, box = _scene((150, 70, 25), seed=3)
    a, b = A.vehicle_colour(f, box), A.vehicle_colour(f, box)
    assert a.name == b.name and a.conf == b.conf


# ============================================================ ReID
def _vehicle_img(seed: int, body=None, w=200, h=120):
    rng = np.random.default_rng(seed)
    body = np.array(body if body is not None else rng.integers(20, 235, 3), float)
    img = np.clip(body + rng.normal(0, 6, (h, w, 3)), 0, 255)
    wx0, wx1 = int(rng.uniform(.1, .3) * w), int(rng.uniform(.6, .9) * w)
    img[int(.05 * h):int(rng.uniform(.25, .45) * h), wx0:wx1] = rng.integers(10, 60, 3)
    for cx in (int(rng.uniform(.12, .3) * w), int(rng.uniform(.7, .88) * w)):
        cv2.circle(img, (cx, int(.88 * h)), int(rng.uniform(.08, .14) * h), (15, 15, 15), -1)
    for _ in range(4):
        p1 = (int(rng.integers(0, w)), int(rng.integers(int(.45 * h), int(.8 * h))))
        p2 = (int(rng.integers(0, w)), int(rng.integers(int(.45 * h), int(.8 * h))))
        cv2.line(img, p1, p2, [float(v) for v in rng.integers(0, 255, 3)], 2)
    return img.astype(np.uint8)


def _augment(img, seed=0):
    rng = np.random.default_rng(seed)
    h, w = img.shape[:2]
    dx, dy = int(.05 * w), int(.05 * h)
    out = img[dy:h - dy // 2, dx // 2:w - dx]
    out = cv2.resize(out, (int(w * 1.3), int(h * 1.3)))
    out = np.clip(out.astype(float) * 1.08 + 6 + rng.normal(0, 3, out.shape), 0, 255).astype(np.uint8)
    pad = np.pad(out.astype(np.float32), ((1, 1), (1, 1), (0, 0)), mode="edge")
    hh, ww = out.shape[:2]
    blur = sum(pad[i:i + hh, j:j + ww] for i in range(3) for j in range(3)) / 9.0
    return np.clip(blur, 0, 255).astype(np.uint8)


def _reid_margin(embed):
    base = [_vehicle_img(s) for s in range(8)]
    aug = [_augment(b, s) for s, b in enumerate(base)]
    a, b = embed(base), embed(aug)
    S = R.cosine_matrix(a, b)
    for i in range(len(base)):
        others = np.delete(S[i], i)
        assert S[i, i] > others.max(), (i, S[i, i], others.max())
    return float(np.mean(np.diag(S)))


def test_reid_handcrafted_same_vehicle_scores_higher():
    _reid_margin(lambda cs: np.stack([R.handcrafted_embedding(c) for c in cs]))


def _weights_cached() -> bool:
    try:
        import torch
        return os.path.isfile(os.path.join(torch.hub.get_dir(), "checkpoints", "mobilenet_v3_small-047dcff4.pth"))
    except Exception:
        return False


@pytest.mark.skipif(not _weights_cached(), reason="ImageNet svari nav kešatmiņā (bezsaistē)")
def test_reid_cnn_same_vehicle_scores_higher():
    e = R.Embedder("mobilenet_v3_small", device="cpu", allow_download=False)
    assert e.load(), e.error
    v, kind = e.embed([_vehicle_img(1)])
    assert kind.startswith("mobilenet") and v.shape == (1, 576)
    assert abs(float(np.linalg.norm(v[0])) - 1) < 1e-3
    _reid_margin(lambda cs: e.embed(cs)[0])


def test_embedder_fallback_without_weights(tmp_path):
    e = R.Embedder(weights_path=str(tmp_path / "missing.pth"), device="cpu")
    assert not e.load() and e.state == "failed"
    v, kind = e.embed([_vehicle_img(1), _vehicle_img(2)])
    assert kind == R.HANDCRAFTED_KIND and v.shape[0] == 2
    assert R.cosine(v[0], v[0]) == pytest.approx(1.0, abs=1e-5)
    assert R.cosine(None, v[0]) == 0.0


# ============================================================ klonu noteikšana un indekss
def _obs(uid, cam, ts, key="k1", conf=0.95, cat="M1", cconf=0.95, colour="balta", colconf=0.9, emb=None, **kw):
    return R.Observation(uid=uid, camera_id=cam, track_id=1, ts=ts, plate_key=key, plate_conf=conf,
                         category=cat, category_conf=cconf, dims_ok=True, colour=colour, colour_conf=colconf,
                         emb=emb, emb_kind="x" if emb is not None else None, expires_at=ts + 86400,
                         emb_expires_at=ts + 7200, **kw)


LOC = {"riga": (56.95, 24.10), "valmiera": (57.54, 25.43), "riga2": (56.951, 24.101)}


def test_assess_clone_rules():
    t = 1_700_000_000.0
    # 100 km 10 minūtēs → 600 km/h
    r = R.assess_clone(_obs("a", "riga", t), _obs("b", "valmiera", t + 600), LOC)
    assert r and r["strong"] and r["reasons"][0]["code"] == "impossible_travel"
    # tas pats attālums 2 stundās – iespējams
    assert R.assess_clone(_obs("a", "riga", t), _obs("b", "valmiera", t + 7200), LOC) is None
    # zema numura ticamība → nekad
    assert R.assess_clone(_obs("a", "riga", t, conf=0.7), _obs("b", "valmiera", t + 60), LOC) is None
    # droši atšķirīga kategoriju grupa
    r = R.assess_clone(_obs("a", "riga", t), _obs("b", "riga", t + 3600, cat="N3"), LOC)
    assert r and r["strong"] and r["reasons"][0]["code"] == "category_mismatch"
    # nedroša kategorija → nē
    assert R.assess_clone(_obs("a", "riga", t), _obs("b", "riga", t + 3600, cat="N3", cconf=0.6), LOC) is None
    # tikai krāsa (izskats līdzīgs) → nē; krāsa + izskata atšķirība → jā (vājš)
    e1 = R.l2n(np.ones(8))
    e2 = R.l2n(np.r_[np.ones(4), -np.ones(4)])
    assert R.assess_clone(_obs("a", "riga", t, emb=e1), _obs("b", "riga", t + 3600, colour="sarkana", emb=e1),
                          LOC) is None
    r = R.assess_clone(_obs("a", "riga", t, emb=e1), _obs("b", "riga", t + 3600, colour="sarkana", emb=e2), LOC)
    assert r and not r["strong"] and {x["code"] for x in r["reasons"]} == {"colour_mismatch", "appearance_dissimilar"}
    # saderīgas krāsas, viens TL
    assert R.assess_clone(_obs("a", "riga", t), _obs("b", "riga2", t + 900, colour="sudraba"), LOC) is None
    # tas pats novērojums / dažādi numuri
    assert R.assess_clone(_obs("a", "riga", t), _obs("a", "riga", t), LOC) is None
    assert R.assess_clone(_obs("a", "riga", t), _obs("b", "valmiera", t + 60, key="k2"), LOC) is None


def test_index_detector_and_purge(tmp_path):
    db = DB(tmp_path / "r.db")
    idx = R.VehicleIndex(db, ring_size=100)
    now = time.time()
    a = _obs("u1", "riga", now - 600, emb=R.l2n(np.ones(8)), evidence=str(tmp_path / "u1.jpg"))
    idx.add(a)
    det = R.CloneDetector(idx)
    b = _obs("u2", "valmiera", now)
    idx.add(b)
    hit = det.check(b, LOC)
    assert hit and hit[0].uid == "u1"
    c = _obs("u3", "valmiera", now + 5)
    idx.add(c)
    assert det.check(c, LOC) is None                       # dedup
    # jauns indekss no tās pašas DB (restarts) – ielādē no tabulas
    idx2 = R.VehicleIndex(db)
    assert idx2.load(now + 10) == 3
    o = idx2.get("u1")
    assert o is not None and o.emb is not None and abs(float(np.linalg.norm(o.emb)) - 1) < 1e-2
    # iezīmju termiņš: pēc 2 h vektors un attēls dzēsti, atribūti paliek
    files = idx2.purge(now + 3 * 3600)
    assert str(tmp_path / "u1.jpg") in files
    assert idx2.get("u1").emb is None
    row = db.q("SELECT emb, evidence, category FROM vehicle_observations WHERE uid='u1'")[0]
    assert row["emb"] is None and row["evidence"] is None and row["category"] == "M1"
    # pilns termiņš
    idx2.purge(now + 2 * 86400)
    assert db.q("SELECT COUNT(*) n FROM vehicle_observations")[0]["n"] == 0
    assert idx2.get("u1") is None


def test_section_candidates_rank_and_hint_only(tmp_path):
    db = DB(tmp_path / "s.db")
    idx = R.VehicleIndex(db)
    t = time.time()
    rng = np.random.default_rng(0)
    target = R.l2n(rng.normal(size=32))
    sec = {"id": "S1", "entry_camera": "in", "exit_camera": "out", "distance_m": 10000}
    idx.add(_obs("e1", "in", t - 400, key=None, conf=0, emb=target + 0.05 * rng.normal(size=32)))   # 90 km/h
    idx.add(_obs("e2", "in", t - 380, key=None, conf=0, emb=R.l2n(rng.normal(size=32))))
    idx.add(_obs("e3", "in", t - 420, key=None, conf=0, cat="N3", colour="sarkana",
                 emb=R.l2n(rng.normal(size=32))))
    idx.add(_obs("e4", "in", t - 20000, key=None, conf=0, emb=target))                             # par lēnu
    exit_obs = _obs("x1", "out", t, key=None, conf=0, emb=target)
    c = R.section_candidates(idx, exit_obs, sec)
    assert [x["uid"] for x in c][0] == "e1"
    assert all(x["hint_only"] for x in c) and "e4" not in [x["uid"] for x in c]
    assert "plate_key" not in c[0] and "emb" not in c[0]
    assert abs(c[0]["implied_kmh"] - 90) < 1
    # novērojums ārpus posma
    assert R.section_candidates(idx, _obs("z", "other", t), sec) == []


def test_haversine():
    assert abs(R.haversine_km((56.95, 24.10), (57.54, 25.43)) - 101) < 3


# ============================================================ āķi un API
class _FakeSvc:
    def __init__(self, tmp):
        self.cfg = {"attributes": {"reid": {"allow_download": False, "device": "cpu"}},
                    "privacy": {"passage_retention_hours": 24, "section_match_window_hours": 2}}
        self.db = DB(tmp / "radar.db")
        self.sections = [{"id": "S1", "name": "Tests", "entry_camera": "camA", "exit_camera": "camB",
                          "distance_m": 10000}]
        self._tmp = tmp
        self.alerts = []

    def plate_hash(self, s):
        return "h_" + s

    def transient_dir(self):
        p = self._tmp / "transient"
        p.mkdir(parents=True, exist_ok=True)
        return p

    def create_alert(self, cam_id, atype, severity, data, snapshot=None):
        self.alerts.append((cam_id, atype, severity, data, snapshot))


def _worker_track(svc, cam_id, lat, lon, tid=7, wall=None, colour=(40, 30, 170)):
    cam, cal = make_cam(size=(1280, 720))
    boxes, refs = synth_boxes(cam, 4.5, 1.9, 1.5, "car", [(1.5, y) for y in np.linspace(20, 60, 10)])
    frame, _ = _scene(colour, size=(1280, 720), box=tuple(int(v) for v in boxes[0]))
    worker = SimpleNamespace(id=cam_id, svc=svc, calib=cal, latest_raw=frame,
                             cam={"id": cam_id, "location": {"lat": lat, "lon": lon}, "calibration": {}})
    det = SimpleNamespace(track_id=tid, box=boxes[0])
    tr = SimpleNamespace(id=tid, first_wall=wall or time.time(), best_frame=frame, best_dets=[det], last_det=det,
                         cls_votes=Counter({"car": 8.0}), img_motion=deque((i * 0.1, r) for i, r in enumerate(refs)),
                         boxes=deque(boxes))
    return worker, tr


def _wait(cond, timeout=20.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if cond():
            return True
        time.sleep(0.05)
    return False


def test_hooks_finalize_classes_passage_and_clone_alert(tmp_path):
    from radar import attr_hooks
    svc = _FakeSvc(tmp_path)
    w1, tr1 = _worker_track(svc, "camA", 56.95, 24.10)
    va = attr_hooks.on_finalize(w1, tr1)
    assert va is not None and tr1.va_uid.startswith("camA-7-")
    assert attr_hooks.on_finalize(w1, tr1) is va                     # vienreiz celiņā
    cls = attr_hooks.classes(w1, tr1, "car")
    assert cls["limit_class"] == "car"
    vd = attr_hooks.vehicle_dict(tr1)
    json.dumps(vd, ensure_ascii=False)
    assert vd["obs"] == tr1.va_uid and vd["enforcement"] == cls
    assert attr_hooks.compact(tr1)["category"] == "M1"
    assert attr_hooks.colour_name(tr1, "x") == "sarkana"
    plate = SimpleNamespace(valid=True, text="AB1234", display="AB-1234")
    attr_hooks.on_passage(w1, tr1, plate, 0.95, passage_id=11, wall=time.time())
    assert _wait(lambda: getattr(svc, "_vehicle_index", None) is not None
                 and svc._vehicle_index.get(tr1.va_uid) is not None)
    o = svc._vehicle_index.get(tr1.va_uid)
    assert o.plate_key == "h_AB1234" and o.passage_id == 11 and o.emb is not None
    assert o.evidence and Path(o.evidence).is_file()               # sekcijas kamera → izgriezums
    # Tas pats numurs 200+ km attālumā pēc 30 s → klonu trauksme
    w2, tr2 = _worker_track(svc, "camB", 58.2, 22.5, tid=9, colour=(150, 70, 25))
    attr_hooks.on_finalize(w2, tr2)
    attr_hooks.on_passage(w2, tr2, plate, 0.95, passage_id=12, wall=time.time() + 30)
    assert _wait(lambda: len(svc.alerts) == 1)
    cam_id, atype, sev, data, snap = svc.alerts[0]
    assert atype == "plate_clone_suspect" and sev == "warning" and data["plate"] == "AB-1234"
    assert "impossible_travel" in [r["code"] for r in data["reasons"]]
    assert "plate_key" not in json.dumps(data) and snap is not None
    st = attr_hooks.status(svc)
    assert st["index"]["stored"] >= 2 and "camA" in st["latency"]


def test_hooks_never_raise():
    from radar import attr_hooks
    bad_worker = SimpleNamespace(id="x", svc=SimpleNamespace(cfg={}), cam={}, calib=None)
    bad_tr = SimpleNamespace(id=1, first_wall=0.0, best_frame=np.zeros((10, 10, 3), np.uint8), best_dets=None,
                             last_det=None, cls_votes=Counter(), img_motion=deque())
    assert attr_hooks.on_finalize(bad_worker, bad_tr) is None
    assert attr_hooks.classes(bad_worker, bad_tr, "truck")["limit_class"] == "truck"
    attr_hooks.on_passage(bad_worker, bad_tr, None, 0.0)
    assert attr_hooks.vehicle_dict(bad_tr) is None
    assert attr_hooks.registry_flags(bad_tr, {"category": "N3"}) == []


def _client(svc, workers):
    from radar import api_attributes
    roles = {"operator": 1, "supervisor": 2, "auditor": 2, "admin": 3}
    audit = []

    def user(request: Request) -> dict:
        r = request.headers.get("x-role")
        if r not in roles:
            raise HTTPException(401)
        return {"username": r, "role": r, "ip": "test"}

    def need(role):
        def dep(u: dict = Depends(user)):
            if roles[u["role"]] < roles[role]:
                raise HTTPException(403)
            return u
        return dep

    deps = SimpleNamespace(manager=lambda: SimpleNamespace(svc=svc, workers=workers, cams={}), user=user, need=need,
                           audit=lambda u, action, target="", details=None: audit.append((u["username"], action,
                                                                                          target, details)))
    app = FastAPI()
    app.include_router(api_attributes.make_router(deps))
    return TestClient(app), audit


def test_api_permissions_and_validation(tmp_path):
    svc = _FakeSvc(tmp_path)
    w, tr = _worker_track(svc, "camA", 56.95, 24.10)
    c, audit = _client(svc, {"camA": w})
    H = lambda r: {"x-role": r}  # noqa: E731
    assert c.get("/api/attributes/status").status_code == 401
    assert c.get("/api/attributes/status", headers=H("operator")).status_code == 200
    W, Hh = 1280, 720
    b = tr.best_dets[0].box
    body = {"camera_id": "camA", "box": [b[0] / W, b[1] / Hh, b[2] / W, b[3] / Hh]}
    assert c.post("/api/attributes/analyze", json=body, headers=H("operator")).status_code == 403
    assert c.post("/api/attributes/analyze", json=body, headers=H("supervisor")).status_code == 403
    r = c.post("/api/attributes/analyze", json=body, headers=H("admin"))
    assert r.status_code == 200 and r.json()["attributes"]["colour"]["name"] == "sarkana"
    assert audit and audit[-1][1] == "attributes_analyze"
    assert c.post("/api/attributes/analyze", json={**body, "box": [0.5, 0.5, 2, 3]},
                  headers=H("admin")).status_code == 400
    assert c.post("/api/attributes/analyze", json={**body, "camera_id": "../x"}, headers=H("admin")).status_code == 400
    assert c.post("/api/attributes/analyze", json={**body, "camera_id": "nav"}, headers=H("admin")).status_code == 404
    assert c.get("/api/attributes/fleet", headers=H("operator")).status_code == 403
    f = c.get("/api/attributes/fleet?hours=24", headers=H("supervisor"))
    assert f.status_code == 200 and f.json()["calibration_check"]["status"] == "insufficient"
    assert c.get("/api/attributes/fleet?hours=99999", headers=H("supervisor")).status_code == 422


def test_api_reid_hints_and_image_safety(tmp_path):
    svc = _FakeSvc(tmp_path)
    idx = R.get_index(svc)
    t = time.time()
    tdir = svc.transient_dir() / "reid"
    tdir.mkdir(parents=True, exist_ok=True)
    img = tdir / "e1.jpg"
    cv2.imwrite(str(img), _vehicle_img(1))
    outside = tmp_path / "secret.jpg"
    cv2.imwrite(str(outside), _vehicle_img(2))
    e = R.l2n(np.ones(16))
    idx.add(_obs("e1", "camA", t - 400, key=None, conf=0, emb=e, evidence=str(img)))
    idx.add(_obs("evil", "camA", t - 390, key=None, conf=0, emb=e, evidence=str(outside)))
    idx.add(_obs("x1", "camB", t, key=None, conf=0, emb=e))
    c, audit = _client(svc, {})
    H = {"x-role": "operator"}
    r = c.get("/api/reid/section_hints?uid=x1", headers=H)
    assert r.status_code == 200
    j = r.json()
    assert j["sections"][0]["role"] == "exit" and j["sections"][0]["candidates"][0]["uid"] in ("e1", "evil")
    assert j["notice"]["lv"] and audit[-1][1] == "reid_section_hints"
    assert c.get("/api/reid/section_hints?uid=..%2F..%2Fetc", headers=H).status_code == 404
    assert c.get("/api/reid/section_hints?uid=missing", headers=H).json()["observation"] is None
    assert c.get("/api/reid/observations/e1/image", headers=H).status_code == 200
    assert c.get("/api/reid/observations/evil/image", headers=H).status_code == 404     # ārpus transient/reid
    assert c.get("/api/reid/observations/..%2Fsecret/image", headers=H).status_code == 404
    assert c.get("/api/reid/observations/e1/image").status_code == 401
    rec = c.get("/api/reid/recent?camera_id=camA&minutes=60", headers=H)
    assert rec.status_code == 200 and len(rec.json()) == 2 and "plate_key" not in rec.json()[0]
