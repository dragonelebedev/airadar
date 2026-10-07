"""AI RADAR — apmācības datu kopas sākotnēja izveide bezsaistē no videofailiem.

Darbina pašreizējo detektoru (YOLO + ByteTrack) un fast-alpr uz video failiem un padod rezultātus
tieši vācēja (COLLECTOR) loģikai – tieši tāpat kā tiešraides kamera, tikai ar video laiku.
Pēc izvēles pseidoiezīmes uzlabo lielāks skolotāja modelis (yolo11l @1280 + TTA).

  python scripts/bootstrap_training.py                      # visi <data>/demo/*.mp4
  python scripts/bootstrap_training.py --videos a.mp4 b.mp4 --teacher none
"""
from __future__ import annotations

import argparse
import glob
import json
import logging
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
if "AIRADAR_DATA" not in os.environ and "onedrive" in str(ROOT).lower():
    os.environ["AIRADAR_DATA"] = str(Path.home() / "AIRadarData")

from radar.training.common import disable_wmi_queries  # noqa: E402

disable_wmi_queries()  # pirms torch importa – sk. common.disable_wmi_queries (Windows 0xC000070A)
log = logging.getLogger("radar.training.bootstrap")


def scene_groups(videos: list[Path]) -> dict[Path, str]:
    """Vienas ainas video (piem. 720p un 4K versija) → viena grupa, lai sadale train/val nenoplūst."""
    import cv2
    from radar.training.common import hamming, phash, safe_id
    hs = {}
    for v in videos:
        cap = cv2.VideoCapture(str(v))
        ok, fr = cap.read()
        cap.release()
        hs[v] = phash(cv2.resize(fr, (64, 64), interpolation=cv2.INTER_AREA)) if ok else None
    out: dict[Path, str] = {}
    for v in videos:
        for u, g in out.items():
            if hs[v] is not None and hs[u] is not None and hamming(hs[v], hs[u]) <= 8:
                out[v] = g
                break
        else:
            out[v] = "boot_" + safe_id(v.stem)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--videos", nargs="*", help="video faili (noklusējums: <data>/demo/*.mp4)")
    ap.add_argument("--data-dir", help="datu direktorija (noklusējums: system.yaml data_dir)")
    ap.add_argument("--stride", type=int, default=2, help="apstrādāt katru N-to kadru")
    ap.add_argument("--max-s", type=float, default=0, help="max sekundes no katra video (0 = viss)")
    ap.add_argument("--frame-interval", type=float, default=0.75, help="kadru izlase, video sekundes")
    ap.add_argument("--block-s", type=float, default=4.0, help="sadales bloka garums (video sekundes)")
    ap.add_argument("--guard-s", type=float, default=0.5)
    ap.add_argument("--anpr-every", type=int, default=2, help="ANPR katrā N-tajā apstrādātajā kadrā trajektorijai")
    ap.add_argument("--no-anpr", action="store_true")
    ap.add_argument("--teacher", default="yolo11l.pt", help="skolotāja svari vai 'none'")
    ap.add_argument("--teacher-imgsz", type=int, default=1280)
    ap.add_argument("--device", default=None)
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    from radar.training.common import cuda_warmup
    cuda_warmup()
    import cv2
    from radar.config import load_system
    from radar.legal import plates
    from radar.training.collector import COLLECTOR
    from radar.training.relabel import relabel, resolve_weights
    from radar.vision import models

    cfg = load_system()
    if a.data_dir:
        cfg["system"]["data_dir"] = str(Path(a.data_dir).resolve())
    base_dir = Path(cfg["system"]["data_dir"])
    videos = [Path(v) for v in (a.videos or sorted(glob.glob(str(base_dir / "demo" / "*.mp4"))))]
    if not videos:
        sys.exit("Nav video failu")
    COLLECTOR.configure(cfg, base_dir, source="bootstrap", overrides={
        "enabled": True, "frame_interval_s": a.frame_interval, "hard_interval_s": a.frame_interval / 3,
        "plate_interval_s": 0.1, "plate_per_track": 4, "queue_size": 64})
    COLLECTOR.split_cfg = {"split_block_s": a.block_s, "split_guard_s": a.guard_s}
    groups = scene_groups(videos)
    sysc = cfg["system"]
    weights = sysc.get("model", "yolo11s.pt")
    weights = str(ROOT / weights) if (ROOT / weights).exists() else weights
    reader = None
    if not a.no_anpr:
        an = cfg.get("anpr", {})
        reader = models.PlateReader(an.get("detector_model", "yolo-v9-t-384-license-plate-end2end"),
                                    an.get("ocr_model", "cct-s-v2-global-model"))
        if not reader.ok:
            log.warning("ANPR nav pieejams – numuri netiks vākti")
            reader = None
    base_wall = (int(time.time()) // 86400) * 86400 + 6 * 3600  # šodien 09:00 Rīgā – kopēja laika ass
    summary = {}
    for v in videos:
        cam = groups[v]
        tracker = models.VehicleTracker(weights, a.device or sysc.get("device", "auto"), int(sysc.get("imgsz", 960)),
                                        float(sysc.get("det_conf", 0.3)))
        cap = cv2.VideoCapture(str(v))
        fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
        n = 0
        tracks: dict[int, dict] = {}
        t0 = time.time()
        while True:
            if n % a.stride:
                if not cap.grab():
                    break
                n += 1
                continue
            ok, frame = cap.read()
            if not ok:
                break
            mt = n / fps
            n += 1
            if a.max_s and mt > a.max_s:
                break
            dets = tracker(frame)
            COLLECTOR.offer_frame(cam, frame, dets, t=mt, wall=base_wall + mt)
            if reader is not None:
                H, W = frame.shape[:2]
                for d in dets:
                    if d.cls not in models.VEHICLES:
                        continue
                    tr = tracks.setdefault(d.track_id, {"reads": [], "k": 0})
                    tr["k"] += 1
                    x1, y1, x2, y2 = d.box
                    if (x2 - x1) < 60 or (y2 - y1) < 40 or len(tr["reads"]) >= 8 or tr["k"] % a.anpr_every:
                        continue
                    mx, my = 0.05 * (x2 - x1), 0.05 * (y2 - y1)
                    crop = frame[max(0, int(y1 - my)):min(H, int(y2 + my)), max(0, int(x1 - mx)):min(W, int(x2 + mx))]
                    res = reader.read(crop)
                    if not res:
                        continue
                    text, conf, box = res[0]
                    tr["reads"].append((text, conf))
                    vp, vc = plates.vote(tr["reads"])
                    COLLECTOR.offer_plate(cam, crop, box, [(text, conf, "fast_alpr")], vp.text, vc,
                                          track_id=f"{v.stem}:{d.track_id}", t=mt, wall=base_wall + mt,
                                          vehicle_cls=d.cls)
            if COLLECTOR._q.qsize() > COLLECTOR._q.maxsize // 2:
                COLLECTOR.flush(60)
        cap.release()
        COLLECTOR.flush(120)
        summary[v.name] = {"camera": cam, "frames_processed": n // a.stride, "seconds": round(time.time() - t0, 1)}
        log.info("%s → %s: %s", v.name, cam, summary[v.name])
        del tracker
    COLLECTOR.flush(120)
    store = COLLECTOR.store
    if a.teacher and a.teacher.lower() != "none":
        ids = [r["id"] for r in store.q("SELECT id FROM items WHERE kind='frame' AND source LIKE 'bootstrap%' "
                                        "AND status IN ('new','skipped') ORDER BY id")]
        tw = resolve_weights(a.teacher, base_dir)
        log.info("Skolotājs %s pārskata %d kadrus…", tw, len(ids))
        summary["teacher"] = relabel(store, tw, ids, imgsz=a.teacher_imgsz, conf=0.25, augment=True,
                                     device=a.device or models.pick_device("auto"))
    summary["collector"] = COLLECTOR.runtime()
    st = store.stats()
    summary["dataset"] = {k: st[k] for k in ("by_status", "by_split", "classes", "bytes")}
    COLLECTOR.shutdown()
    print(json.dumps(summary, ensure_ascii=False, indent=1, default=str))


if __name__ == "__main__":
    main()
