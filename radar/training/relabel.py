"""Pseidoiezīmju uzlabošana ar lielāku "skolotāja" modeli (piem. yolo11l @1280 + TTA).

Skolotājs pārraksta tikai NEPĀRBAUDĪTU kadru rāmjus (oriģinālie saglabājas `student_boxes`), un
nesaskaņa starp skolotāju un darba modeli paaugstina ieraksta prioritāti iezīmēšanas rindā.
Tas ir zināšanu destilācijas pamats: mazais darba modelis mācās no lielā, kas skatās lēnāk, bet labāk.

CLI (darbs relabel): python -m radar.training.relabel --job <dir> --data-dir <dir>
"""
from __future__ import annotations

import argparse
import json
import logging
import time
from pathlib import Path

import cv2

from .common import iou, label_classes, models_dir, write_json_atomic
from .dataset import DatasetStore

log = logging.getLogger("radar.training.relabel")


def resolve_weights(name: str, base) -> str:
    """Bāzes svari: absolūts ceļš, projekta sakne vai <data>/models/base/ (Ultralytics lejupielādē tur)."""
    from .common import ROOT
    p = Path(name)
    if p.is_absolute():
        return str(p)
    for c in (ROOT / name, models_dir(base) / "base" / name):
        if c.exists():
            return str(c)
    d = models_dir(base) / "base"
    d.mkdir(parents=True, exist_ok=True)
    return str(d / name)


def _match_disagreement(a: list[dict], b: list[dict], thr: float = 0.5) -> int:
    """Nesakritušo rāmju skaits (klase vai IoU < thr) starp diviem iezīmju komplektiem."""
    used = set()
    miss = 0
    for x in a:
        best, bj = 0.0, -1
        for j, y in enumerate(b):
            if j in used or y["cls"] != x["cls"]:
                continue
            v = iou(x["xyxy"], y["xyxy"])
            if v > best:
                best, bj = v, j
        if best >= thr:
            used.add(bj)
        else:
            miss += 1
    return miss + (len(b) - len(used))


def relabel(store: DatasetStore, weights: str, item_ids: list[int] | None = None, imgsz: int = 1280,
            conf: float = 0.25, augment: bool = True, device: str | None = None, progress=None,
            should_stop=None) -> dict:
    from ultralytics import YOLO
    model = YOLO(weights)
    names = model.names
    allowed = set(label_classes(store.tcfg))
    cls_ids = [i for i, n in names.items() if n in allowed]
    if item_ids is None:
        rows = store.q("SELECT id FROM items WHERE kind='frame' AND status IN ('new','skipped') ORDER BY id")
        item_ids = [r["id"] for r in rows]
    tag = f"teacher:{Path(weights).name}@{imgsz}{'+tta' if augment else ''}"
    n = changed = 0
    t0 = time.time()
    for k, iid in enumerate(item_ids):
        if should_stop and should_stop():
            break
        it = store.item(iid)
        if it is None or it["kind"] != "frame" or it["status"] not in ("new", "skipped"):
            continue
        p = store.abs_path(it["path"])
        img = cv2.imread(str(p))
        if img is None:
            continue
        r = model.predict(img, imgsz=imgsz, conf=conf, classes=cls_ids, augment=augment, device=device,
                          verbose=False, half=bool(device != "cpu"))[0]
        boxes = []
        if r.boxes is not None and len(r.boxes):
            for c, pc, bx in zip(r.boxes.cls.int().cpu().tolist(), r.boxes.conf.cpu().tolist(),
                                 r.boxes.xyxy.cpu().numpy().tolist()):
                boxes.append({"cls": names[int(c)], "conf": round(float(pc), 4), "track_id": None,
                              "xyxy": [round(float(v), 1) for v in bx]})
        mp = p.with_suffix(".json")
        meta = json.loads(mp.read_text(encoding="utf-8"))
        student = meta.get("student_boxes") or meta.get("boxes", [])
        dis = _match_disagreement([b for b in student if b["conf"] >= 0.4], [b for b in boxes if b["conf"] >= 0.4])
        meta["student_boxes"] = student
        meta["boxes"] = boxes
        meta["labeler"] = tag
        meta["teacher_disagreement"] = dis
        write_json_atomic(mp, meta)
        reasons = list(it.get("reasons") or [])
        prio = float(it.get("priority") or 0)
        if dis:
            changed += 1
            if "teacher_disagree" not in reasons:
                reasons.append("teacher_disagree")
            prio = 1 - (1 - prio) * (1 - min(0.8, 0.2 * dis))
        classes = {}
        for b in boxes:
            if b["conf"] >= 0.5:
                classes[b["cls"]] = classes.get(b["cls"], 0) + 1
        store.x("UPDATE items SET classes=?, priority=?, reasons=?, source=COALESCE(source,'')||? WHERE id=?",
                (json.dumps(classes), round(prio, 4), json.dumps(reasons),
                 "" if "+teacher" in (it.get("source") or "") else "+teacher", iid))
        n += 1
        if progress and (k % 10 == 0):
            progress(k + 1, len(item_ids))
    return {"relabelled": n, "disagreeing": changed, "teacher": tag, "seconds": round(time.time() - t0, 1)}


def main(argv=None):
    from .jobs import JobContext
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    ap.add_argument("--data-dir", required=True)
    a = ap.parse_args(argv)
    ctx = JobContext(a.job)
    try:
        p = ctx.params
        store = DatasetStore(a.data_dir, ctx.training_cfg())
        w = resolve_weights(str(p.get("teacher", "yolo11l.pt")), a.data_dir)
        res = relabel(store, w, imgsz=int(p.get("imgsz", 1280)), conf=float(p.get("conf", 0.25)),
                      augment=bool(p.get("tta", True)), device=ctx.device(),
                      progress=lambda i, n: ctx.progress(phase="relabel", step=i, steps=n, pct=100 * i / max(1, n)),
                      should_stop=ctx.cancelled)
        ctx.done(res)
    except Exception as e:  # pragma: no cover
        ctx.fail(e)
        raise


if __name__ == "__main__":
    main()
