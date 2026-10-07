"""Modeļu novērtēšana uz atlikušajām (held-out) kopām.

* Transportlīdzekļu detektors – Ultralytics val uz eksportētās val daļas: mAP50 un mAP50-95 katrai
  transportlīdzekļa klasei un vidēji (tikai klases, kas ir val kopā), kā arī inferences latentums.
* Numuru detektors – sava AP implementācija (COCO 101 punkta interpolācija, IoU 0,50:0,95), lai
  vienādi novērtētu gan YOLO11n kandidātu, gan iebūvēto fast-alpr detektoru.
* OCR – secības precizitāte (viss numurs pareizs), simbolu precizitāte (1 − CER), sadalījums pa
  numuru tipiem, latentums. LV novērtēšanas kopa = fiksēta sintētiska atlikušā kopa (+ pārbaudīti
  reāli val izgriezumi, ja tādi ir) – visi kandidāti tiek salīdzināti uz tieši tās pašas kopas.

CLI (darbs evaluate): python -m radar.training.evaluate --job <dir> --data-dir <dir>
"""
from __future__ import annotations

import argparse
import hashlib
import logging
import time
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np

from ..legal import plates as lvplates
from .common import VEHICLE_CLASSES, iou, remove_job_exports, training_dir

log = logging.getLogger("radar.training.evaluate")

LV_EVAL_SEED = 1_000_003
LV_CALIB_SEED = 2_000_003


# ================================================================ OCR
def edit_distance(a: str, b: str) -> int:
    if a == b:
        return 0
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def ocr_metrics(rows: list[tuple[str, str, str]]) -> dict:
    """rows: [(prognoze, patiesais, tips)] → seq_acc, char_acc, by_kind."""
    n = len(rows)
    if not n:
        return {"n": 0, "seq_acc": None, "char_acc": None, "by_kind": {}}
    ok = sum(p == g for p, g, _ in rows)
    ed = sum(edit_distance(p, g) for p, g, _ in rows)
    chars = sum(len(g) for _, g, _ in rows) or 1
    kinds: dict[str, list] = defaultdict(list)
    for p, g, k in rows:
        kinds[k].append(p == g)
    return {"n": n, "seq_acc": round(ok / n, 5), "char_acc": round(max(0.0, 1 - ed / chars), 5),
            "by_kind": {k: {"n": len(v), "seq_acc": round(sum(v) / len(v), 4)} for k, v in sorted(kinds.items())}}


def lv_eval_set(data_dir, n: int = 4000, seed: int = LV_EVAL_SEED, store=None) -> dict:
    """Fiksēta LV novērtēšanas kopa: sintētiski izgriezumi (kešoti diskā) + pārbaudīti reāli val numuri.
    Atgriež {samples: [(crop BGR, text, kind, source)], eval_hash, synth_dir, n_synth, n_real}."""
    from . import synth
    d = training_dir(data_dir) / "ocr" / "evalsets" / f"lvsynth-{synth.GENERATOR_VERSION}-{seed}-{n}"
    lab = d / "labels.tsv"
    if not lab.exists():
        d.mkdir(parents=True, exist_ok=True)
        g = synth.PlateGenerator(seed)
        lines = []
        for i in range(n):
            text, kind = g.random_text()
            img = g.augment(g.render(text, kind))
            name = f"{i:05d}.png"
            cv2.imwrite(str(d / name), img)
            lines.append(f"{name}\t{text}\t{kind}")
        tmp = lab.with_suffix(".tmp")
        tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
        tmp.replace(lab)
    samples = []
    h = hashlib.sha256()
    for ln in lab.read_text(encoding="utf-8").splitlines():
        name, text, kind = ln.split("\t")
        raw = (d / name).read_bytes()
        h.update(raw)
        h.update(text.encode())
        samples.append((cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR), text, kind, "synth"))
    n_real = 0
    if store is not None:
        from .dataset import VERIFIED
        rows = [store._decode(r) for r in store.q(
            "SELECT * FROM items WHERE kind='plate' AND split='val' AND status IN ('accepted','corrected') ORDER BY id")]
        for it in rows:
            if it["status"] not in VERIFIED:
                continue
            txt, _ = store.ocr_text(it)
            pc = store.plate_crop_path(it)
            if not txt or not pc.exists():
                continue
            img = cv2.imread(str(pc))
            if img is None:
                continue
            h.update(f"real:{it['id']}:{txt}".encode())
            info = lvplates.parse(txt)
            samples.append((img, txt, info.kind if info.text == txt else "foreign", "verified"))
            n_real += 1
    return {"samples": samples, "eval_hash": "ocr-lv-" + h.hexdigest()[:16], "synth_dir": str(d),
            "n_synth": n, "n_real": n_real}


class FastAlprOCR:
    """Iebūvētais fast-alpr OCR (tas pats modelis, ko izmanto PlateReader) salīdzināšanai."""

    def __init__(self, model: str = "cct-s-v2-global-model"):
        from fast_alpr.default_ocr import DefaultOCR
        self.ocr = DefaultOCR(hub_ocr_model=model, device="cpu")

    def read(self, crop: np.ndarray) -> tuple[str, float]:
        r = self.ocr.predict(crop)
        if r is None or not r.text:
            return "", 0.0
        c = r.confidence
        if isinstance(c, (list, tuple, np.ndarray)):
            c = float(np.mean(c)) if len(c) else 0.0
        return lvplates.clean(r.text), float(c)


def eval_ocr_reader(read_fn, samples: list, key: str = "text") -> dict:
    """read_fn(crop) → dict{text,...} | (text, conf). Atgriež metrikas + latentumu (ms/izgriezums)."""
    rows, free_rows, ts = [], [], []
    for crop, text, kind, _src in samples:
        t0 = time.perf_counter()
        r = read_fn(crop)
        ts.append((time.perf_counter() - t0) * 1000)
        if isinstance(r, dict):
            rows.append((r.get(key) or "", text, kind))
            free_rows.append((r.get("free_text") or "", text, kind))
        else:
            rows.append(((r or ("", 0))[0] or "", text, kind))
    m = ocr_metrics(rows)
    if free_rows:
        fm = ocr_metrics(free_rows)
        m["free_seq_acc"], m["free_char_acc"] = fm["seq_acc"], fm["char_acc"]
    ts.sort()
    if ts:
        m["latency_ms_p50"] = round(ts[len(ts) // 2], 3)
        m["latency_ms_p95"] = round(ts[int(len(ts) * 0.95)], 3)
    return m


def real_ocr_samples(export_dir) -> list:
    """Reālie val izgriezumi no export_ocr (pseidoiezīmes = fast-alpr + balsojums; pārbaudītie)."""
    from .dataset import read_ocr_split
    out = []
    for p, text, src in read_ocr_split(Path(export_dir) / "val"):
        img = cv2.imread(str(p))
        if img is None:
            continue
        info = lvplates.parse(text)
        out.append((img, text, info.kind if (info.valid and info.text == text) else "foreign", src))
    return out


# ================================================================ detektori
def ap_101(tp: np.ndarray, conf: np.ndarray, n_gt: int) -> float:
    if n_gt == 0:
        return float("nan")
    if len(tp) == 0:
        return 0.0
    order = np.argsort(-conf)
    tp = tp[order]
    ctp = np.cumsum(tp)
    cfp = np.cumsum(1 - tp)
    rec = ctp / n_gt
    prec = ctp / np.maximum(ctp + cfp, 1e-9)
    mpre = np.concatenate([[1.0], prec, [0.0]])
    mrec = np.concatenate([[0.0], rec, [1.0]])
    mpre = np.flip(np.maximum.accumulate(np.flip(mpre)))
    x = np.linspace(0, 1, 101)
    return float(np.trapezoid(np.interp(x, mrec, mpre), x)) if hasattr(np, "trapezoid") else \
        float(np.trapz(np.interp(x, mrec, mpre), x))


def box_ap(preds: dict, gts: dict) -> dict:
    """preds: {img: [(score, [x1,y1,x2,y2])]}, gts: {img: [[x1,y1,x2,y2]]} → ap50, ap50_95, P/R@0.5."""
    thrs = np.arange(0.5, 0.96, 0.05)
    n_gt = sum(len(v) for v in gts.values())
    all_scores, all_tp = [], []
    for img, plist in preds.items():
        g = gts.get(img, [])
        plist = sorted(plist, key=lambda p: -p[0])
        ious = np.array([[iou(p[1], gb) for gb in g] for p in plist]) if g and plist else np.zeros((len(plist), 0))
        tp = np.zeros((len(plist), len(thrs)))
        for ti, t in enumerate(thrs):
            used = set()
            for pi in range(len(plist)):
                if ious.shape[1] == 0:
                    break
                cand = [(ious[pi, gi], gi) for gi in range(ious.shape[1]) if gi not in used and ious[pi, gi] >= t]
                if cand:
                    used.add(max(cand)[1])
                    tp[pi, ti] = 1
        all_scores += [p[0] for p in plist]
        all_tp.append(tp)
    tp = np.concatenate(all_tp) if all_tp else np.zeros((0, len(thrs)))
    sc = np.array(all_scores)
    aps = [ap_101(tp[:, i], sc, n_gt) for i in range(len(thrs))]
    tp50 = tp[:, 0].sum() if len(tp) else 0
    if not n_gt:   # nav patieso rāmju → AP nav definēts (None, nevis NaN – reģistrs to atraida)
        return {"ap50": None, "map50_95": None, "n_gt": 0, "n_pred": int(len(sc)), "recall50": 0.0,
                "precision50": 0.0}
    return {"ap50": round(float(aps[0]), 5), "map50_95": round(float(np.mean(aps)), 5), "n_gt": n_gt,
            "n_pred": int(len(sc)), "recall50": round(float(tp50) / max(1, n_gt), 4),
            "precision50": round(float(tp50) / max(1, len(sc)), 4)}


def _yolo_gts(img_dir: Path, lbl_dir: Path) -> tuple[list[Path], dict]:
    imgs = sorted(p for p in img_dir.glob("*.jpg"))
    gts = {}
    for p in imgs:
        im = cv2.imread(str(p))
        if im is None:
            continue
        H, W = im.shape[:2]
        boxes = []
        lf = lbl_dir / (p.stem + ".txt")
        if lf.exists():
            for ln in lf.read_text(encoding="utf-8").splitlines():
                parts = ln.split()
                if len(parts) == 5:
                    _, cx, cy, w, h = map(float, parts)
                    boxes.append([(cx - w / 2) * W, (cy - h / 2) * H, (cx + w / 2) * W, (cy + h / 2) * H])
        gts[p.name] = boxes
    return imgs, gts


def eval_plate_detector(kind_or_path: str, data_dir: Path, imgsz: int = 384, device: str = "cpu",
                        conf: float = 0.05) -> dict:
    """Numuru detektors uz eksportētās numuru val kopas (transportlīdzekļu izgriezumi)."""
    data_dir = Path(data_dir)
    imgs, gts = _yolo_gts(data_dir / "images" / "val", data_dir / "labels" / "val")
    preds: dict = {}
    ts = []
    if kind_or_path.startswith("fast-alpr:"):
        from fast_alpr.default_detector import DefaultDetector
        det = DefaultDetector(model_name=kind_or_path.split(":", 1)[1], conf_thresh=conf)
        for p in imgs:
            im = cv2.imread(str(p))
            h, w = im.shape[:2]
            scale = 480 / max(h, w) if max(h, w) < 480 else 1.0   # tāpat kā PlateReader.read
            x = cv2.resize(im, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC) if scale != 1 else im
            t0 = time.perf_counter()
            res = det.predict(x)
            ts.append((time.perf_counter() - t0) * 1000)
            preds[p.name] = [(float(r.confidence), [r.bounding_box.x1 / scale, r.bounding_box.y1 / scale,
                                                    r.bounding_box.x2 / scale, r.bounding_box.y2 / scale]) for r in res]
    else:
        from ultralytics import YOLO
        m = YOLO(kind_or_path)
        for p in imgs:
            im = cv2.imread(str(p))
            t0 = time.perf_counter()
            r = m.predict(im, imgsz=imgsz, conf=conf, device=device, verbose=False)[0]
            ts.append((time.perf_counter() - t0) * 1000)
            b = r.boxes
            preds[p.name] = [(float(c), [float(v) for v in xy]) for c, xy in
                             zip(b.conf.cpu().tolist(), b.xyxy.cpu().numpy())] if b is not None else []
    res = box_ap(preds, gts)
    ts.sort()
    res["latency_ms_p50"] = round(ts[len(ts) // 2], 2) if ts else None
    res["n_images"] = len(imgs)
    return res


def eval_vehicle_detector(weights: str, data_yaml: str, imgsz: int = 960, device: str = "0",
                          batch: int = 4, classes: list[str] | None = None) -> dict:
    """Ultralytics val; galvenā metrika = vidējais mAP50-95 pa transportlīdzekļu klasēm val kopā."""
    from ultralytics import YOLO
    import yaml
    names = yaml.safe_load(Path(data_yaml).read_text(encoding="utf-8"))["names"]
    names = {int(k): v for k, v in names.items()}
    want = classes or VEHICLE_CLASSES
    ids = [i for i, n in names.items() if n in want]
    m = YOLO(weights)
    r = m.val(data=data_yaml, imgsz=imgsz, batch=batch, device=device, half=str(device) != "cpu", plots=False,
              verbose=False, classes=ids, workers=0, save_json=False, split="val")
    per = {}
    aci = getattr(r.box, "ap_class_index", None)          # numpy masīvs – nelietot `or`
    ap_idx = [] if aci is None else [int(x) for x in np.asarray(aci).ravel()]
    for k, ci in enumerate(ap_idx):
        n = names.get(int(ci))
        if n in want:
            per[n] = {"ap50": round(float(r.box.ap50[k]), 5), "ap50_95": round(float(r.box.ap[k]), 5)}
    vals = [v["ap50_95"] for v in per.values()]
    v50 = [v["ap50"] for v in per.values()]
    return {"map50_95": round(float(np.mean(vals)), 5) if vals else 0.0,
            "map50": round(float(np.mean(v50)), 5) if v50 else 0.0, "per_class": per,
            "latency_ms": round(float(r.speed.get("inference", 0.0)), 2), "imgsz": imgsz}


# ================================================================ CLI (darbs evaluate)
def main(argv=None):
    from .jobs import JobContext
    from .registry import REGISTRY
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    ap.add_argument("--data-dir", required=True)
    a = ap.parse_args(argv)
    ctx = JobContext(a.job)
    try:
        REGISTRY.configure(a.data_dir)
        p = ctx.params
        kind = p.get("kind")
        mid = p.get("model_id") or "active"
        m = REGISTRY.active(kind) if mid == "active" else REGISTRY.get(mid)
        if m is None:
            raise ValueError("modelis nav atrasts")
        kind = m["kind"]
        path = REGISTRY.resolve_path(m)
        from .dataset import DatasetStore
        store = DatasetStore(a.data_dir, ctx.training_cfg())
        ctx.progress(phase="prepare", pct=5)
        if kind == "plate_ocr":
            es = lv_eval_set(a.data_dir, store=store)
            if path.startswith("fast-alpr:"):
                rd = FastAlprOCR(path.split(":", 1)[1])
                fn = rd.read
            else:
                from ..vision.lvocr import LVOCR
                rd = LVOCR(path)
                fn = rd.read
            ctx.progress(phase="evaluate", pct=30)
            met = eval_ocr_reader(fn, es["samples"])
            eh = es["eval_hash"]
        elif kind == "vehicle_detector":
            ex = store.export_detector(ctx.out_dir("export") / "vehicles", True)
            ctx.progress(phase="evaluate", pct=30)
            met = eval_vehicle_detector(path, ex["yaml"], device=ctx.device())
            met["eval_kind"] = ex["eval_kind"]
            eh = ex["eval_hash"]
        else:
            ex = store.export_plates(ctx.out_dir("export") / "plates", True)
            ctx.progress(phase="evaluate", pct=30)
            met = eval_plate_detector(path, Path(ex["dir"]), device=ctx.device())
            met["eval_kind"] = ex["eval_kind"]
            eh = ex["eval_hash"]
        REGISTRY.record_eval(m["id"], eh, met)
        ctx.done({"model_id": m["id"], "kind": kind, "eval_hash": eh, "metrics": met})
    except Exception as e:
        ctx.fail(e)
        raise SystemExit(1)
    finally:
        remove_job_exports(ctx.dir)   # eksportētie kadri/izgriezumi – personas dati (VDAR)



if __name__ == "__main__":
    main()
