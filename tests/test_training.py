"""Apmācības konveijera testi: sintētika, LV OCR dekodēšana/apvienošana, datu kopa (rinda, pārbaude,
eksports, sadale, kvota), vācējs, reģistrs (aktivizēšana/atgriešana), darbu izpildītājs (apakšprocess,
atcelšana), novērtēšanas metrikas, ONNX eksports un REST API (tiesības, ceļu drošība)."""
from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient

from radar.training import synth
from radar.training.common import safe_join, phash, hamming
from radar.training.dataset import DatasetStore, assign_split, validate_boxes
from radar.training.evaluate import box_ap, edit_distance, ocr_metrics
from radar.training.jobs import JobRunner, validate_params
from radar.training.registry import PromotionError, Registry
from radar.vision import lvocr


# ---------------------------------------------------------------- palīgi
@pytest.fixture(autouse=True, scope="module")
def _cv2_single_thread():
    """Pilnā komplektā citi moduļi atstāj daudz fona pavedienu; OpenCV parallel_for tad var neizdoties
    ("Unknown C++ exception"). Šeit attēlu operācijas ir sīkas – vienpavediena režīms, pēc tam atjauno."""
    prev = cv2.getNumThreads()
    cv2.setNumThreads(1)
    yield
    cv2.setNumThreads(prev)


def _logits_for(text: str, T: int = 32, conf: float = 8.0) -> np.ndarray:
    """Sintētiski CTC logits, kas kodē `text` (katrs simbols 2 kadros, starp tiem tukšais)."""
    lg = np.zeros((T, len(lvocr.CHARSET) + 1), np.float32)
    lg[:, 0] = conf
    t = 1
    for ch in text:
        k = lvocr.CHARSET.index(ch) + 1
        lg[t:t + 2, 0] = 0
        lg[t:t + 2, k] = conf
        t += 3
    return lg


def _frame(w=320, h=240, seed=0):
    rng = np.random.default_rng(seed)
    return (rng.random((h, w, 3)) * 255).astype(np.uint8)


def _store(tmp_path, **cfg) -> DatasetStore:
    return DatasetStore(tmp_path, {"eval_min_verified": 2, **cfg})


def _add_frame(store, cam="c1", ts=None, boxes=None, priority=0.1, split_cfg=None):
    ts = ts or time.time()
    rel = f"raw/{cam}/d/{int(ts * 1000)}.jpg"
    p = store.root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    img = _frame(seed=int(ts) % 1000)
    cv2.imwrite(str(p), img)
    boxes = boxes if boxes is not None else [{"cls": "car", "conf": 0.9, "track_id": 1, "xyxy": [10, 20, 110, 90]},
                                             {"cls": "truck", "conf": 0.3, "track_id": 2, "xyxy": [150, 30, 300, 200]}]
    (p.with_suffix(".json")).write_text(json.dumps({"w": 320, "h": 240, "boxes": boxes}), encoding="utf-8")
    return store.add_item(kind="frame", camera=cam, ts=ts, path=rel, nbytes=1000, w=320, h=240, priority=priority,
                          reasons=["low_conf"], classes={"car": 1}, split_cfg=split_cfg)


def _add_plate(store, cam="c1", ts=None, text="AB1234", conf=0.95, split_cfg=None):
    ts = ts or time.time()
    rel = f"raw/{cam}/d/{int(ts * 1000)}_p.jpg"
    p = store.root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    crop = _frame(200, 120, seed=3)
    cv2.imwrite(str(p), crop)
    g = synth.PlateGenerator(1)
    cv2.imwrite(str(p.with_name(p.stem + "_plate.png")), g.augment(g.render(text if text.isalnum() else "AB1234")))
    (p.with_suffix(".json")).write_text(json.dumps({"w": 200, "h": 120, "plate_box": [50, 70, 150, 95],
                                                    "pseudo_text": text, "pseudo_conf": conf,
                                                    "reads": [{"text": text, "conf": conf, "reader": "fast_alpr"}]}),
                                        encoding="utf-8")
    return store.add_item(kind="plate", camera=cam, ts=ts, path=rel, nbytes=500, w=200, h=120, priority=1 - conf,
                          plate_text=text, plate_conf=conf, split_cfg=split_cfg)


# ================================================================ sintētika
def test_synth_texts_valid_and_render():
    from radar.legal import plates
    g = synth.PlateGenerator(42)
    kinds = set()
    for _ in range(200):
        t, k = g.random_text()
        p = plates.parse(t)
        assert p.valid and p.text == t, t
        kinds.add(k)
    assert {"standard", "trailer", "taxi"} <= kinds
    img = g.render("AB1234", "standard")
    assert img.ndim == 3 and img.shape[1] > img.shape[0]
    two = g.render("AB123", "standard", two_row=True)
    assert two.shape[1] / two.shape[0] < 2.0
    aug = g.augment(img)
    assert aug.ndim == 3 and 8 <= aug.shape[0] <= 160
    prev = synth.preview(2, seed=1)
    assert len(prev) == 2 and prev[0]["clean"][:4] == b"\x89PNG"


def test_composite_inserts_plate():
    rng = np.random.default_rng(0)
    img = _frame(400, 300)
    g = synth.PlateGenerator(0)
    comp, box = synth.composite(img, [150, 200, 250, 225], g.render("XY987", "standard"), rng)
    if comp is not None:
        assert comp.shape == img.shape and len(box) == 4 and box[2] > box[0]


# ================================================================ LV OCR
def test_preprocess_shapes_two_row():
    one = lvocr.to_input_gray(np.zeros((30, 140, 3), np.uint8))
    two = lvocr.to_input_gray(np.zeros((60, 70, 3), np.uint8))
    assert one.shape == two.shape == (lvocr.IMG_H, lvocr.IMG_W)
    x = lvocr.preprocess(np.full((30, 140, 3), 128, np.uint8))
    assert x.shape == (1, 32, 128) and x.dtype == np.float32


def test_decode_strict_and_free():
    r = lvocr.decode(_logits_for("AB1234"))
    assert r["text"] == "AB1234" and r["valid"] and r["kind"] == "standard"
    assert len(r["chars"]) == 6 and min(r["chars"]) > 0.9 and 0.5 < r["conf"] <= 1.0
    # grammatika: '0' burta pozīcijā ar mazu pārsvaru → stingrā veidne izvēlas burtu O
    lg = _logits_for("A01234")
    k_o = lvocr.CHARSET.index("O") + 1
    lg[4:6, k_o] = 7.5
    r2 = lvocr.decode(lg)
    assert r2["text"] == "AO1234" and r2["free_text"] == "A01234" and r2["mode"] == "strict"
    # personalizēta (neatbilst stingrajām veidnēm) → brīvā dekodēšana
    r3 = lvocr.decode(_logits_for("RIGA77"))
    assert r3["text"] == "RIGA77" and r3["mode"] == "free"


def test_fuse_rules():
    lv = {"text": "AB1234", "conf": 0.9, "chars": [0.9] * 6, "free_text": "AB1234", "mode": "strict"}
    f = lvocr.fuse([("AB1234", 0.8, None)], lv)
    assert f["source"] == "agree" and f["conf"] > 0.95 and len(f["alternatives"]) == 2
    f = lvocr.fuse([("AB123A", 0.95, None)], lv)            # tikai LV OCR atbilst gramatikai
    assert f["text"] == "AB1234" and f["source"] == "lvocr"
    f = lvocr.fuse([("AB1239", 0.95, None)], lv)            # abi derīgi, atšķiras → augstākā ticamība, sods
    assert f["text"] == "AB1239" and f["conf"] < 0.95 and not f["agree"]
    f = lvocr.fuse([], None)
    assert f["source"] == "none" and f["text"] == ""


def test_crnn_onnx_roundtrip(tmp_path):
    torch = pytest.importorskip("torch")
    from radar.training.ocr_model import CRNN, export_onnx
    m = CRNN().eval()
    x = torch.zeros(2, 1, 32, 128)
    assert tuple(m(x).shape) == (2, 32, len(lvocr.CHARSET) + 1)
    p = tmp_path / "m.onnx"
    export_onnx(m, p)
    (tmp_path / "m.json").write_text(json.dumps({"charset": lvocr.CHARSET, "preproc": lvocr.PREPROC_VERSION,
                                                 "temperature": 1.3}), encoding="utf-8")
    rd = lvocr.LVOCR(p)
    assert rd.ok and rd.temperature == 1.3
    r = rd.read(np.full((30, 140, 3), 200, np.uint8))
    assert r is not None and "text" in r and r["ms"] >= 0
    assert rd.read(np.zeros((2, 2, 3), np.uint8)) is None
    assert len(rd.read_batch([np.full((30, 140, 3), 90, np.uint8), None])) == 2


# ================================================================ datu kopa
def test_assign_split_blocks_and_guard():
    a = [assign_split("cam", 1000 + i * 60, 600, 0.2, 5) for i in range(200)]
    blocks = {}
    for (b, s), i in zip(a, range(200)):
        blocks.setdefault(b, set()).add(s)
    for s in blocks.values():                      # viens bloks → viena puse (val/gap vai train)
        assert s <= {"train"} or s <= {"val", "gap"}
    assert any(s == "val" for _, s in a) and any(s == "train" for _, s in a)
    b, s = assign_split("cam", 600 * 5 + 1, 600, 0.5, 5)   # bloka malā – gap, ja val
    assert s in ("train", "gap")


def test_validate_boxes():
    out = validate_boxes([{"cls": "car", "box": [0.5, 0.5, 0.1, 0.2]}, {"cls": "car", "box": [0.2, 0.2, 0.2, 0.3]}], ["car"])
    assert out == [{"cls": "car", "box": [0.1, 0.2, 0.5, 0.5]}]
    with pytest.raises(ValueError):
        validate_boxes([{"cls": "tank", "box": [0, 0, 1, 1]}], ["car"])
    with pytest.raises(ValueError):
        validate_boxes([{"cls": "car", "box": [0, 0, 1]}], ["car"])


def test_safe_join_rejects_traversal(tmp_path):
    assert safe_join(tmp_path, "a/b.jpg") == (tmp_path / "a/b.jpg").resolve()
    for bad in ("../x", "a/../../x", "/etc/passwd", "C:/Windows/x", ""):
        with pytest.raises(ValueError):
            safe_join(tmp_path, bad)


def test_queue_submit_and_exports(tmp_path):
    s = _store(tmp_path, split_block_s=600, val_fraction=0.5, split_guard_s=0)
    base = 1_700_000_000.0
    ids = [_add_frame(s, ts=base + i * 300, priority=i / 10) for i in range(8)]
    pids = [_add_plate(s, ts=base + i * 300 + 7, text=t) for i, t in
            enumerate(["AB1234", "CD123", "TX4567", "GX15OGJ", "A1234", "KL99", "MN1", "ZZ9999"])]
    it = s.next_item("alice", "frame")
    assert it is not None and it["status"] == "new"
    # cits lietotājs nevar iesniegt bloķētu ierakstu
    with pytest.raises(PermissionError):
        s.submit(it["id"], "bob", "accept")
    r = s.submit(it["id"], "alice", "accept")
    assert r["status"] == "accepted" and r["labels"]["boxes"][0]["cls"] == "car"
    r = s.submit(ids[1], "alice", "correct", boxes=[{"cls": "bus", "box": [0.1, 0.1, 0.5, 0.5]}])
    assert r["status"] == "corrected" and r["classes"] == {"bus": 1}
    assert s.submit(ids[2], "alice", "reject")["status"] == "rejected"
    # numura teksts: LV formāts obligāts, ja nav atzīmēts "ārvalstu"
    with pytest.raises(ValueError):
        s.submit(pids[3], "alice", "correct", plate_text="Q")
    with pytest.raises(ValueError):
        s.submit(pids[3], "alice", "correct", plate_text="ABCDEFGHIJK")
    r = s.submit(pids[3], "alice", "correct", plate_text="GX15 OGJ", foreign=True)
    assert r["labels"]["text"] == "GX15OGJ" and r["labels"]["foreign"]
    assert s.submit(pids[0], "alice", "accept")["labels"]["lv_kind"] == "standard"
    s.skip(ids[3], "alice")
    assert s.item(ids[3])["status"] == "skipped"
    assert len(s.history(ids[1])) == 1
    st = s.stats()
    assert st["by_status"]["frame:rejected"] == 1 and "c1" in st["cameras"]
    v = s.view(s.item(pids[1]))
    assert v["pseudo"]["text"] == "CD123" and v["pseudo"]["box"] is not None

    ex = s.export_detector(tmp_path / "exp" / "veh")
    # val: ja pārbaudīto val ierakstu ≥ eval_min_verified → tikai pārbaudītie (godīgs novērtējums)
    assert ex["train"] >= 1 and ex["val"] >= 1 and Path(ex["yaml"]).exists()
    assert ex["eval_kind"] in ("verified", "pseudo") and ex["eval_hash"].startswith("veh-")
    labels = list((tmp_path / "exp" / "veh" / "labels").rglob("*.txt"))
    assert labels and all(ln.split()[0] in ("2", "5", "7") for f in labels for ln in f.read_text().splitlines())
    # zemas ticamības pseidorāmis (truck 0.3) netiek eksportēts kā iezīme (tikai cilvēka apstiprinātajā kadrā)
    assert ex["boxes"].get("truck", 0) <= 1 and ex["masked_ambiguous"] >= 1
    exp = s.export_plates(tmp_path / "exp" / "pl", synth_composites=3)
    assert exp["real_train"] + exp["val"] >= 2
    exo = s.export_ocr(tmp_path / "exp" / "ocr")
    assert exo["train"] + exo["val"] >= 2
    from radar.training.dataset import read_ocr_split
    rows = read_ocr_split(tmp_path / "exp" / "ocr" / "train") + read_ocr_split(tmp_path / "exp" / "ocr" / "val")
    assert {r[1] for r in rows} >= {"AB1234", "GX15OGJ"}


def test_eviction_and_retention(tmp_path):
    s = _store(tmp_path)
    now = time.time()
    old = _add_frame(s, ts=now - 40 * 86400)
    a = _add_frame(s, ts=now - 1000)
    b = _add_frame(s, ts=now - 10)
    assert s.purge_retention(30, 365, now) == 1 and s.item(old) is None
    s.submit(a, "x", "accept")
    assert s.evict_to_quota(1500) == 1           # dzēš vecāko nepārbaudīto (b), pārbaudītais paliek
    assert s.item(a) is not None and s.item(b) is None


# ================================================================ vācējs
def test_collector_sampling_and_saving(tmp_path):
    from radar.training.collector import Collector
    c = Collector()
    c.configure({"system": {"data_dir": str(tmp_path)}, "training": {"frame_interval_s": 10, "hard_interval_s": 2,
                                                                      "blur_persons": "faces"}}, tmp_path)
    assert (tmp_path / "datasets" / "DATA_CARD.md").exists()
    f1, f2 = _frame(seed=1), _frame(seed=2)
    dets = [{"track_id": 1, "cls": "car", "conf": 0.9, "box": (10, 10, 100, 100)},
            {"track_id": 9, "cls": "person", "conf": 0.8, "box": (150, 20, 200, 200)}]
    assert c.offer_frame("cam1", f1, dets, t=100.0) is True        # pirmais – laika izlase
    assert c.offer_frame("cam1", f1, dets, t=101.0) is False       # par agru, nav grūts
    hard = [{"track_id": 2, "cls": "car", "conf": 0.3, "box": (10, 10, 100, 100)},
            {"track_id": 3, "cls": "truck", "conf": 0.35, "box": (120, 10, 300, 200)}]
    assert c.offer_frame("cam1", f2, hard, t=103.0) is True        # grūts piemērs
    assert c.offer_frame("cam1", f2, hard, t=103.5) is False       # grūtie ne biežāk kā 2 s
    crop = _frame(200, 120, seed=5)
    assert c.offer_plate("cam1", crop, (50, 70, 150, 95), [("AB1234", 0.95), ("AB1284", 0.6)], "AB1234", 0.9,
                         track_id=1, t=104.0)
    assert c.flush(20)
    st = c.store.stats()
    assert st["by_status"].get("frame:new") == 2 and st["by_status"].get("plate:new") == 1
    it = c.store.list_items(kind="plate")[0]
    assert "ocr_disagree" in it["reasons"] and c.store.plate_crop_path(it).exists()
    # kameras izslēgšana + konfigurācijas validācija
    c.update_config({"cameras": {"cam1": {"enabled": False}}})
    assert c.offer_frame("cam1", f1, dets, t=500.0) is False
    with pytest.raises(ValueError):
        c.update_config({"quota_gb": -1})
    with pytest.raises(ValueError):
        c.update_config({"data_dir": "x"})
    c.shutdown(2)


def test_phash_dedup():
    a = _frame(seed=1)
    assert hamming(phash(a), phash(a.copy())) == 0
    assert hamming(phash(a), phash(_frame(seed=99))) > 6


# ================================================================ reģistrs
def test_registry_promote_rollback(tmp_path):
    r = Registry().configure(tmp_path)
    assert r.active("plate_ocr")["id"] == "builtin-fastalpr-ocr"
    v0 = r.version
    r.record_eval("builtin-fastalpr-ocr", "E1", {"seq_acc": 0.80})
    f = tmp_path / "m.onnx"
    f.write_bytes(b"x")
    worse = r.register("plate_ocr", f, {"seq_acc": 0.70}, "E1")
    better = r.register("plate_ocr", f, {"seq_acc": 0.97}, "E1")
    other_set = r.register("plate_ocr", f, {"seq_acc": 0.99}, "E2")
    assert not r.compare(worse["id"])["better"]
    assert r.compare(better["id"])["better"]
    assert "nav novērtēts" in r.compare(other_set["id"])["reason"]
    with pytest.raises(PromotionError):
        r.promote(worse["id"])
    with pytest.raises(PromotionError):
        r.promote(worse["id"], force=True, reason="x")       # pamatojums par īsu
    audits = []
    res = r.promote(better["id"], user="adm", audit=lambda *a: audits.append(a))
    assert res["previous"] == "builtin-fastalpr-ocr" and r.version == v0 + 1 and audits[0][1] == "model.promote"
    assert r.active_path("plate_ocr").endswith("m.onnx")
    r.promote(worse["id"], force=True, reason="tests – piespiedu")
    assert r.active("plate_ocr")["forced_reason"]
    rb = r.rollback("plate_ocr")
    assert rb["active"] == better["id"] and r.active("plate_ocr")["id"] == better["id"]
    # otrs process (cits objekts) redz izmaiņas
    r2 = Registry().configure(tmp_path)
    assert r2.active("plate_ocr")["id"] == better["id"] and r2.version == r.version


# ================================================================ darbi
def test_validate_params():
    assert validate_params("train_ocr", {"steps": "500", "auto_promote": "false"}) == {"steps": 500, "auto_promote": False}
    for bad in ({"steps": 1}, {"nope": 1}, {"device": "gpu9"}):
        with pytest.raises(ValueError):
            validate_params("train_ocr", bad)
    with pytest.raises(ValueError):
        validate_params("evaluate", {"model_id": "../../etc"})
    with pytest.raises(ValueError):
        validate_params("rm_rf", {})


def test_job_runner_subprocess_and_cancel(tmp_path, monkeypatch):
    monkeypatch.setenv("AIRADAR_JOB_PRIORITY", "normal")      # noslogotā CPU testu mašīnā nebadināt apakšprocesu
    jr = JobRunner().configure(tmp_path, start_thread=False)
    ok = jr.submit("gpu_check", {"seconds": 0, "device": "cpu"}, "t")
    q2 = jr.submit("gpu_check", {"seconds": 0, "fail": True, "device": "cpu"}, "t")
    q3 = jr.submit("gpu_check", {"seconds": 30}, "t")
    try:
        jr.cancel(q3["id"], "t")                                   # rindā → atcelts uzreiz
        assert jr.status(q3["id"])["status"] == "cancelled"
        st = jr.wait(ok["id"], timeout=600)
        assert st["status"] == "done" and "python" in st["result"], st
        st2 = jr.wait(q2["id"], timeout=600)
        assert st2["status"] == "failed" and "pieprasīta" in (st2.get("error") or ""), st2
        assert "pieprasīta" in jr.log_tail(q2["id"])
        assert not (tmp_path / "training" / "gpu.lock").exists()
        assert len(jr.list()) == 3
    finally:
        for proc in list(jr._procs.values()):
            if proc.poll() is None:
                proc.kill()


# ================================================================ novērtēšana
def test_metrics():
    assert edit_distance("AB1234", "AB1234") == 0 and edit_distance("AB1234", "AB124") == 1
    m = ocr_metrics([("AB1234", "AB1234", "standard"), ("AB124", "AB1234", "standard")])
    assert m["seq_acc"] == 0.5 and 0.9 < m["char_acc"] < 1
    gts = {"a": [[0, 0, 10, 10]], "b": [[5, 5, 20, 20]]}
    perfect = {"a": [(0.9, [0, 0, 10, 10])], "b": [(0.8, [5, 5, 20, 20])]}
    assert box_ap(perfect, gts)["map50_95"] > 0.99
    shifted = {"a": [(0.9, [2, 2, 12, 12])], "b": [(0.8, [30, 30, 40, 40])]}
    r = box_ap(shifted, gts)
    assert r["ap50"] < 0.6 and r["map50_95"] < r["ap50"] + 1e-9


def test_det_train_helpers(tmp_path):
    from radar.training.det_train import _metric_row, is_host_oom, resolve_base
    from radar.training.jobs import is_oom
    assert is_host_oom(RuntimeError("Caught MemoryError in DataLoader worker process 1"))
    assert not is_host_oom(RuntimeError("CUDA out of memory")) and is_oom(RuntimeError("CUDA out of memory"))
    tr = SimpleNamespace(epoch=2, loss_names=["box_loss", "cls_loss"], tloss=np.array([1.5, 0.5]),
                         metrics={"metrics/mAP50(B)": 0.7, "metrics/mAP50-95(B)": 0.5})
    row = _metric_row(tr)
    assert row == {"epoch": 3, "box_loss": 1.5, "cls_loss": 0.5, "map50": 0.7, "map50_95": 0.5}
    from radar.training.registry import REGISTRY
    REGISTRY.configure(tmp_path)
    assert resolve_base("yolo11n.pt", tmp_path).endswith("yolo11n.pt")
    with pytest.raises(ValueError):
        resolve_base("builtin-fastalpr-det", tmp_path)
    from radar.training.det_train import val_label_source
    st = _store(tmp_path, val_fraction=1.0, split_guard_s=0)
    for i in range(3):
        _add_frame(st, ts=1_700_000_000 + i * 10)
    iid = st.list_items(kind="frame")[0]["id"]
    st.x("UPDATE items SET source='bootstrap+teacher' WHERE id=?", (iid,))
    vs = val_label_source(st, "vehicle")
    assert vs["n"] == 3 and vs["teacher"] == 1 and vs["student_pseudo"] == 2 and vs["verified"] == 0


# ================================================================ REST API
@pytest.fixture()
def api_client(tmp_path):
    from radar import api_training
    from radar.training.collector import COLLECTOR
    from radar.training.jobs import JOBS
    from radar.training.registry import REGISTRY
    cfg = {"system": {"data_dir": str(tmp_path)}, "training": {"eval_min_verified": 1}}
    COLLECTOR.store = None
    COLLECTOR.configure(cfg, tmp_path)
    REGISTRY.configure(tmp_path)
    JOBS.configure(tmp_path, cfg, start_thread=False)
    store = COLLECTOR.store
    fid = _add_frame(store, cam="camA", ts=time.time() - 50)
    pid = _add_plate(store, cam="camA", ts=time.time() - 40)
    audit = []
    role = {"r": "admin"}
    order = {"operator": 1, "supervisor": 2, "auditor": 2, "admin": 3}

    def user():
        return {"username": "u_" + role["r"], "role": role["r"], "ip": "127.0.0.1"}

    def need(r):
        def dep(u=Depends(user)):
            if order[u["role"]] < order[r]:
                raise HTTPException(403, "forbidden")
            return u
        return dep

    mgr = SimpleNamespace(cfg=cfg, cams={"camA": {"name": "Kamera A"}}, workers={}, svc=None)
    deps = SimpleNamespace(manager=lambda: mgr, user=user, need=need,
                           audit=lambda u, a, target="", details=None: audit.append((u["username"], a, target)))
    app = FastAPI()
    app.include_router(api_training.make_router(deps))
    yield TestClient(app), role, audit, fid, pid, store
    COLLECTOR.shutdown(1)


def test_api_permissions_and_flow(api_client):
    c, role, audit, fid, pid, store = api_client
    role["r"] = "supervisor"
    st = c.get("/api/training/stats")
    assert st.status_code == 200 and st.json()["camera_flags"] == {"camA": True}
    assert c.get("/api/training/models").status_code == 200
    for path in ("/api/training/config", "/api/training/queue/next", f"/api/training/items/{fid}/image"):
        assert c.get(path).status_code == 403, path
    role["r"] = "operator"
    assert c.get("/api/training/stats").status_code == 403
    role["r"] = "admin"
    r = c.put("/api/training/config", json={"patch": {"frame_interval_s": 5}})
    assert r.status_code == 200 and r.json()["frame_interval_s"] == 5.0
    assert c.put("/api/training/config", json={"patch": {"quota_gb": "x"}}).status_code == 400
    nx = c.get("/api/training/queue/next?kind=frame").json()
    assert nx["item"]["id"] == fid and "car" in nx["classes"]
    img = c.get(f"/api/training/items/{fid}/image")
    assert img.status_code == 200 and img.headers["content-type"] == "image/jpeg"
    assert img.headers["cache-control"] == "no-store"              # personas dati – bez kešošanas
    assert c.get(f"/api/training/items/{pid}/plate").status_code == 200
    assert c.get(f"/api/training/items/{fid}/plate").status_code == 400
    r = c.post(f"/api/training/items/{fid}/submit", json={"action": "correct",
                                                          "boxes": [{"cls": "car", "box": [0.1, 0.1, 0.4, 0.5]}]})
    assert r.status_code == 200 and r.json()["status"] == "corrected"
    assert c.post(f"/api/training/items/{pid}/submit", json={"action": "correct", "plate_text": "Q"}).status_code == 400
    assert c.post(f"/api/training/items/{pid}/submit", json={"action": "accept"}).json()["status"] == "accepted"
    assert c.post("/api/training/items/99999/skip").status_code == 404
    assert any(a[1] == "training.label" for a in audit)
    # ceļa pārlēkšana: ieraksts ar ļaunprātīgu ceļu netiek pasniegts
    bad = store.add_item(kind="frame", camera="camA", ts=time.time(), path="../../secret.jpg", nbytes=1, w=1, h=1)
    assert c.get(f"/api/training/items/{bad}/image").status_code == 400
    # darbi
    jt = c.get("/api/training/job_types").json()
    assert jt["train_ocr"]["params"]["steps"]["type"] == "int"
    assert c.post("/api/training/jobs", json={"type": "rm", "params": {}}).status_code == 400
    assert c.post("/api/training/jobs", json={"type": "train_ocr", "params": {"steps": 1}}).status_code == 400
    j = c.post("/api/training/jobs", json={"type": "gpu_check", "params": {"seconds": 0}}).json()
    assert j["status"] == "queued"
    assert c.get(f"/api/training/jobs/{j['id']}").json()["queue_position"] == 1
    assert c.get("/api/training/jobs/..%5Cx").status_code in (400, 404)
    assert c.post(f"/api/training/jobs/{j['id']}/cancel").json()["status"] == "cancelled"
    assert c.get(f"/api/training/jobs/{j['id']}/log").status_code == 200
    # modeļi
    m = c.get("/api/training/models").json()
    assert m["active"]["plate_ocr"] == "builtin-fastalpr-ocr"
    assert c.post("/api/training/models/builtin-fastalpr-ocr/promote", json={}).status_code == 409
    assert c.post("/api/training/models/rollback/plate_ocr").status_code == 409
    assert c.post("/api/training/models/rollback/bogus").status_code == 400
    assert c.get("/api/training/models/nope/compare").status_code == 404
    pv = c.get("/api/training/synth/preview?n=2&seed=3").json()
    assert len(pv) == 2 and pv[0]["augmented"].startswith("data:image/png;base64,")


def test_synth_pool_incremental_cache(tmp_path, monkeypatch):
    from radar.training import ocr_train
    monkeypatch.setattr(ocr_train, "CHUNK", 100)
    X1, T1, K1, d1 = ocr_train.synth_pool(tmp_path, 100, 3, 1)
    X2, T2, K2, d2 = ocr_train.synth_pool(tmp_path, 200, 3, 1)        # pirmie 100 pārņemti no kešatmiņas
    assert d1 != d2 and len(T2) == 200 and T2[:100] == T1 and K2[:100] == K1
    assert np.array_equal(np.asarray(X2[:100]), np.asarray(X1)) and np.asarray(X2[100:]).any()
    X3, T3, _, d3 = ocr_train.synth_pool(tmp_path, 200, 3, 1)         # gatavs → tikai ielāde
    assert d3 == d2 and T3 == T2


# ================================================================ drošības regresijas
def test_job_exports_removed_when_job_finishes(tmp_path):
    """VDAR: darba dataset/export/ocr_export (cietās saites, numuru teksti) dzēš, svari/žurnāls paliek."""
    s = _store(tmp_path, val_fraction=0.5, split_guard_s=0)
    _add_plate(s, ts=1_700_000_000.0)
    jid = "20260101-000000-trainocr-0001"
    jd = tmp_path / "training" / "jobs" / jid
    exo = s.export_ocr(jd / "ocr_export")
    assert exo["train"] + exo["val"] == 1 and list((jd / "ocr_export").rglob("*.png"))
    s.export_plates(jd / "dataset")
    (jd / "train1" / "weights").mkdir(parents=True)
    (jd / "train1" / "weights" / "best.pt").write_bytes(b"w")
    (jd / "log.txt").write_text("x", encoding="utf-8")
    from radar.training.common import write_json_atomic
    write_json_atomic(jd / "job.json", {"id": jid, "type": "train_ocr", "status": "running", "pid": None, "gpu": True})
    jr = JobRunner().configure(tmp_path, start_thread=False)          # _recover → _finish
    assert jr.status(jid)["status"] == "failed"
    assert not (jd / "ocr_export").exists() and not (jd / "dataset").exists()
    assert (jd / "train1" / "weights" / "best.pt").exists() and (jd / "log.txt").exists()


def test_expired_exports_purged_by_maintenance(tmp_path):
    import os
    from radar.training.collector import Collector
    from radar.training.common import write_json_atomic
    tdir = tmp_path / "training"
    old = tdir / "exports" / "20260101-000000-exportdatas-0001"
    (old / "ocr" / "train").mkdir(parents=True)
    (old / "ocr" / "train" / "labels.tsv").write_text("c1_1.png\tAB1234\tpseudo\tc1\n", encoding="utf-8")
    fresh = tdir / "exports" / "20260101-000000-exportdatas-0002"
    (fresh / "ocr").mkdir(parents=True)
    run_d = tdir / "jobs" / "20260101-000000-trainvehicle-0003"
    done_d = tdir / "jobs" / "20260101-000000-trainvehicle-0004"
    for d, st in ((run_d, "running"), (done_d, "done")):
        (d / "dataset" / "images").mkdir(parents=True)
        write_json_atomic(d / "job.json", {"id": d.name, "status": st})
    past = time.time() - 40 * 86400
    for p in (old, run_d / "dataset", done_d / "dataset"):
        os.utime(p, (past, past))
    c = Collector()
    try:
        c.configure({"system": {"data_dir": str(tmp_path)}, "training": {"retention_days": 30}}, tmp_path)
        c._maintenance(force=True)
        assert not old.exists() and fresh.exists()
        assert (run_d / "dataset").exists() and not (done_d / "dataset").exists()   # aktīvu darbu neaiztiek
    finally:
        c.shutdown(1)


def test_delete_item_removes_verification_history(tmp_path):
    s = _store(tmp_path)
    assert s.q("PRAGMA secure_delete")[0]["secure_delete"] == 1
    pid = _add_plate(s, ts=time.time() - 100)
    s.submit(pid, "alice", "correct", plate_text="AB1234", note="piezīme")
    assert len(s.history(pid)) == 1
    s.delete_item(s.item(pid))
    assert s.history(pid) == [] and s.q("SELECT COUNT(*) n FROM verifications")[0]["n"] == 0
    # agrāk atstātie bāreņi tiek iztīrīti glabāšanas apkopē
    s.x("INSERT INTO verifications (item_id,ts,username,action,labels) VALUES (999,1,'bob','correct','{\"text\":\"XY1\"}')")
    s.purge_retention(30, 365)
    assert s.q("SELECT COUNT(*) n FROM verifications")[0]["n"] == 0


def test_nan_metrics_never_reach_json_or_promotion(tmp_path):
    from radar.training.common import read_json, write_json_atomic
    p = tmp_path / "x.json"
    write_json_atomic(p, {"a": float("nan"), "b": [np.float32("inf"), 1.5],
                          "c": {"d": np.float64("nan"), "e": np.int64(3)}, "f": np.array([1.0, np.nan])})
    txt = p.read_text(encoding="utf-8")
    assert json.loads(txt) == {"a": None, "b": [None, 1.5], "c": {"d": None, "e": 3}, "f": [1.0, None]}
    p.write_text('{"m": NaN, "n": -Infinity}', encoding="utf-8")       # vecs fails ar NaN
    assert read_json(p) == {"m": None, "n": None}
    r = box_ap({"a": [(0.9, [0, 0, 10, 10])]}, {"a": []})             # nav patieso rāmju
    assert r["map50_95"] is None and r["ap50"] is None
    reg = Registry().configure(tmp_path)
    rp = tmp_path / "models" / "registry.json"
    before = rp.read_text(encoding="utf-8")
    for bad in (r, {"map50_95": float("nan")}):
        with pytest.raises(ValueError):
            reg.record_eval("builtin-fastalpr-det", "pld-x", bad)
    assert rp.read_text(encoding="utf-8") == before
    reg.record_eval("builtin-fastalpr-det", "pld-x", {"map50_95": 0.5})
    f = tmp_path / "w.pt"
    f.write_bytes(b"x")
    cand = reg.register("plate_detector", f, {"map50_95": float("nan")}, "pld-x")
    cmp = reg.compare(cand["id"])
    assert not cmp["better"] and cmp["candidate_value"] is None
    with pytest.raises(PromotionError):
        reg.promote(cand["id"])
    json.dumps(reg.public(), allow_nan=False)                          # GET /models nekrīt
    assert "NaN" not in rp.read_text(encoding="utf-8")


def test_corrupt_state_files_fail_closed(tmp_path):
    from radar.training.collector import Collector
    from radar.training.common import StateFileError, read_state_json
    assert read_state_json(tmp_path / "nav.json", {"x": 1}) == {"x": 1}     # nav faila → noklusējums
    r = Registry().configure(tmp_path)
    f = tmp_path / "m.onnx"
    f.write_bytes(b"x")
    mid = r.register("plate_ocr", f, {"seq_acc": 0.9}, "E1")["id"]
    rp = tmp_path / "models" / "registry.json"
    rp.write_text('{"version": 3, "models": [', encoding="utf-8")       # pārtraukts ieraksts
    with pytest.raises(StateFileError):
        Registry().configure(tmp_path)                                  # nepārraksta ar tikai iebūvētajiem
    with pytest.raises(StateFileError):
        r.set_notes(mid, "x")
    assert rp.read_text(encoding="utf-8") == '{"version": 3, "models": ['
    r._checked, r._mtime = 0.0, -1.0                                    # piespiedu pārlāde
    assert r.version == 0 and r.get(mid) is not None                    # pēdējie derīgie dati paliek
    # collector.json bojāts → vākšana NEieslēdzas visās kamerās
    d = tmp_path / "c"
    cj = d / "datasets" / "collector.json"
    cj.parent.mkdir(parents=True)
    cj.write_text('{"enabled": fal', encoding="utf-8")
    c = Collector()
    try:
        c.configure({"system": {"data_dir": str(d)}}, d)
        assert c.enabled is False and c.offer_frame("cam1", _frame(), [], t=1.0) is False
        with pytest.raises(ValueError):
            c.update_config({"frame_interval_s": 5})
        assert cj.read_text(encoding="utf-8") == '{"enabled": fal'
        cj.write_text(json.dumps({"cameras": {"cam1": {"enabled": False}}}), encoding="utf-8")
        c.configure({"system": {"data_dir": str(d)}}, d)
        assert c.enabled and not c.camera_enabled("cam1")
        cj.write_text("{", encoding="utf-8")                            # derīgs → bojāts: pēdējais derīgais
        c.configure({"system": {"data_dir": str(d)}}, d)
        assert c.enabled and not c.camera_enabled("cam1")
    finally:
        c.shutdown(1)


def test_job_recover_does_not_trust_reused_pid(tmp_path, monkeypatch):
    import os
    from radar.training import jobs as jobs_mod
    from radar.training.common import write_json_atomic
    killed = []
    monkeypatch.setattr(jobs_mod, "kill_tree", lambda pid: killed.append(pid))   # nekad nenogalināt pytest
    me = os.getpid()
    assert jobs_mod.job_proc_alive({"pid": me, "pid_ctime": jobs_mod.proc_start_time(me)})
    assert not jobs_mod.job_proc_alive({"pid": me})                          # vecs job.json
    assert not jobs_mod.job_proc_alive({"pid": me, "pid_ctime": 12345.0})    # PID atkārtoti izmantots
    jdir = tmp_path / "training" / "jobs"
    ids = ["20260101-000000-gpucheck-0001", "20260101-000000-gpucheck-0002"]
    for jid, extra in zip(ids, ({}, {"pid_ctime": 12345.0})):
        (jdir / jid / "dataset").mkdir(parents=True)
        write_json_atomic(jdir / jid / "job.json", {"id": jid, "type": "gpu_check", "status": "cancelling",
                                                    "pid": me, "gpu": True, "cancel_requested": 1.0, **extra})
    jr = JobRunner().configure(tmp_path, start_thread=False)
    jr.tick()
    for jid in ids:
        st = jr.status(jid)
        assert st["status"] == "failed" and st.get("orphaned") and "identificējams" in st["error"], st
        assert not (jdir / jid / "dataset").exists()
    assert killed == []


def test_export_names_and_camera_toggle_use_safe_id(tmp_path):
    from radar.training.collector import Collector
    from radar.training.dataset import read_ocr_split
    s = _store(tmp_path, val_fraction=0.5, split_guard_s=0)
    evil = "cam 1:x\tB"                                                 # ':' = NTFS ADS, '\t' – TSV kolonna
    for i in range(4):
        iid = _add_frame(s, ts=1_700_000_000.0 + i * 600)
        pid = _add_plate(s, ts=1_700_000_000.0 + i * 600 + 7)
        s.x("UPDATE items SET camera=? WHERE id IN (?,?)", (evil, iid, pid))
    out = tmp_path / "exp"
    s.export_detector(out / "veh")
    s.export_plates(out / "pl")
    s.export_ocr(out / "ocr")
    imgs = list(out.rglob("*.jpg")) + list(out.rglob("*.png"))
    assert imgs and all(p.name.startswith("cam_1_x_B_") for p in imgs)
    for split in ("train", "val"):
        for ln in (out / "ocr" / split / "labels.tsv").read_text(encoding="utf-8").splitlines():
            assert len(ln.split("\t")) == 4 and ln.endswith("\tcam_1_x_B")
    assert len(read_ocr_split(out / "ocr" / "train") + read_ocr_split(out / "ocr" / "val")) == 4
    c = Collector()
    try:
        c.configure({"system": {"data_dir": str(tmp_path / "c")}}, tmp_path / "c")
        c.update_config({"cameras": {"cam 1": {"enabled": False}}})      # glabājas kā "cam_1"
        assert not c.camera_enabled("cam 1") and c.offer_frame("cam 1", _frame(), [], t=1.0) is False
        assert c.camera_enabled("cam2")
    finally:
        c.shutdown(1)
