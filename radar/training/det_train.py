"""Detektoru pielāgošana (darbi train_vehicle_detector / train_plate_detector) ar Ultralytics.

Plūsma: (1) datu kopas eksports (sadale pa kamera+laika blokiem, sk. dataset.py); (2) aktīvā modeļa
(bāzes) novērtējums uz atlikušās val daļas; (3) pielāgošana uz GPU ar progresu katrā epohā un
atcelšanu; CUDA OOM → partija uz pusi un atkārtojums; (4) kandidāta novērtējums uz TĀS PAŠAS val
kopas ar to pašu funkciju; (5) reģistrācija kā kandidāts. Automātiska aktivizēšana – tikai, ja
kandidāts pārspēj aktīvo UN kontroles kopa ir cilvēka pārbaudīta (uz pseidoiezīmēm salīdzinājums ir
apļveida – bāzes modelis pats tās radīja), citādi lēmumu pieņem administrators (auditēts).

* vehicle – transportlīdzekļu detektors (COCO-80 indeksācija; sākums no aktīvā modeļa, piem. yolo11s.pt)
* plate   – vienas klases numura zīmju detektors YOLO11n uz transportlīdzekļu izgriezumiem
            (+ sintētiski LV numuri, ievietoti reālos izgriezumos)

CLI: python -m radar.training.det_train --kind vehicle|plate --job <dir> --data-dir <dir>
"""
from __future__ import annotations

import argparse
import logging
import time
from pathlib import Path

from .common import ROOT, models_dir, remove_job_exports

log = logging.getLogger("radar.training.det_train")

DEFAULTS = {
    "vehicle": {"epochs": 5, "imgsz": 960, "batch": 4, "freeze": 10, "lr0": 0.002, "base": "",
                "workers": 2, "fraction": 1.0},
    "plate": {"epochs": 15, "imgsz": 384, "batch": 16, "freeze": 0, "lr0": 0.005, "base": "yolo11n.pt",
              "workers": 2, "synth_composites": 300},
}


class Cancelled(Exception):
    pass


def resolve_base(name: str, data_dir) -> str:
    """Bāzes svari: reģistra ID, faila nosaukums projekta saknē vai <data>/models/base/."""
    from .registry import REGISTRY
    m = REGISTRY.get(name) if name else None
    if m:
        p = REGISTRY.resolve_path(m)
        if p and not p.startswith("fast-alpr:"):
            return p
        raise ValueError(f"modelis {name} nav Ultralytics svari")
    for c in (ROOT / name, models_dir(data_dir) / "base" / name):
        if c.exists():
            return str(c)
    return str(models_dir(data_dir) / "base" / name)   # Ultralytics lejupielādēs (cwd = models/base)


def val_label_source(store, kind: str) -> dict:
    """Kontroles kopas iezīmju izcelsme: cik val ierakstu pārbaudījis cilvēks / iezīmējis skolotājs (relabel)."""
    ikind = "frame" if kind == "vehicle" else "plate"
    rows = store.q("SELECT status, source FROM items WHERE kind=? AND split='val' AND status!='rejected'", (ikind,))
    from .dataset import VERIFIED
    n = len(rows)
    ver = sum(1 for r in rows if r["status"] in VERIFIED)
    teach = sum(1 for r in rows if r["status"] not in VERIFIED and "+teacher" in (r.get("source") or ""))
    return {"n": n, "verified": ver, "teacher": teach, "student_pseudo": n - ver - teach}


def is_host_oom(e: BaseException) -> bool:
    s = f"{type(e).__name__}: {e}"
    return "MemoryError" in s or "Unable to allocate" in s or "paging file is too small" in s


def _metric_row(trainer) -> dict:
    row = {"epoch": int(trainer.epoch) + 1}
    try:
        names = list(getattr(trainer, "loss_names", []) or [])
        tl = getattr(trainer, "tloss", None)
        if tl is not None:
            vals = tl.tolist() if hasattr(tl, "tolist") else [float(tl)]
            vals = vals if isinstance(vals, list) else [vals]
            for n, v in zip(names, vals):
                row[str(n)] = float(v)
    except Exception:  # pragma: no cover
        pass
    m = getattr(trainer, "metrics", None) or {}
    for src, dst in (("metrics/mAP50(B)", "map50"), ("metrics/mAP50-95(B)", "map50_95"),
                     ("metrics/precision(B)", "precision"), ("metrics/recall(B)", "recall")):
        if src in m:
            row[dst] = float(m[src])
    return row


def train_yolo(ctx, base: str, data_yaml: str, p: dict, kind: str) -> tuple[Path, int, dict]:
    """Ultralytics apmācība ar progresu, atcelšanu un OOM atkāpšanos. → (best.pt, gala partija, info)."""
    from ultralytics import YOLO
    from .jobs import free_cuda, is_oom
    epochs = int(p["epochs"])
    batch = int(p["batch"])
    attempt = 0
    while True:
        attempt += 1
        model = YOLO(base)
        t0 = time.time()

        def on_epoch_end(tr):
            row = _metric_row(tr)
            if row["epoch"] > epochs:      # Ultralytics gala validācija (best.pt) izsauc atzvanu vēlreiz
                row["epoch"] = epochs
                row["final"] = True
            ctx.progress(phase="train", epoch=row["epoch"], epochs=epochs,
                         pct=20 + 60 * row["epoch"] / max(1, epochs), history=row,
                         message=f"epoha {row['epoch']}/{epochs}")
            log.info("epoha %d/%d %s", row["epoch"], epochs,
                     {k: round(v, 4) for k, v in row.items() if isinstance(v, float)})

        def on_batch_end(tr):
            if ctx.cancelled():
                raise Cancelled()

        model.add_callback("on_fit_epoch_end", on_epoch_end)
        model.add_callback("on_train_batch_end", on_batch_end)
        kw = dict(data=data_yaml, epochs=epochs, imgsz=int(p["imgsz"]), batch=batch, device=ctx.device(),
                  workers=int(p.get("workers", 2)), project=str(ctx.dir), name=f"train{attempt}", exist_ok=True,
                  lr0=float(p["lr0"]), freeze=int(p.get("freeze", 0)) or None, plots=False, verbose=False,
                  amp=ctx.device() != "cpu", patience=max(3, epochs), seed=0, deterministic=False,
                  close_mosaic=max(0, min(2, epochs - 1)), warmup_epochs=min(1.0, epochs / 3), cache=False)
        if kind == "vehicle":
            kw["fraction"] = float(p.get("fraction", 1.0))
        else:  # numura zīmes: bez horizontālā spoguļattēla (burti!), mērena mozaīka
            kw.update(fliplr=0.0, mosaic=0.5, degrees=2.0, shear=1.0)
        try:
            model.train(**kw)
        except Cancelled:
            raise
        except Exception as e:
            if is_oom(e) and batch > 1 and attempt < 4:
                free_cuda()
                batch = max(1, batch // 2)
                log.warning("CUDA OOM – atkārtoju ar partiju %d", batch)
                ctx.progress(phase="train", message=f"CUDA OOM – partija {batch}")
                continue
            if is_host_oom(e) and attempt < 4:      # RAM/pagefile izsmelts datu ielādes procesos
                free_cuda()
                p = {**p, "workers": 0}
                batch = max(1, batch // 2) if batch > 2 else batch
                log.warning("Operatīvās atmiņas trūkums – atkārtoju bez datu ielādes procesiem, partija %d", batch)
                ctx.progress(phase="train", message=f"RAM trūkums – workers 0, partija {batch}")
                continue
            raise
        tr = model.trainer
        best = Path(getattr(tr, "best", "") or "")
        if not best.exists():
            best = Path(getattr(tr, "last", "") or "")
        if not best.exists():
            raise RuntimeError("apmācība nesaglabāja svarus")
        del model
        free_cuda()
        return best, batch, {"train_seconds": round(time.time() - t0, 1), "attempts": attempt}


def run(ctx, data_dir, kind: str) -> dict:
    from .dataset import DatasetStore
    from .evaluate import eval_plate_detector, eval_vehicle_detector
    from .registry import REGISTRY
    REGISTRY.configure(data_dir)
    p = {**DEFAULTS[kind], **ctx.params}
    store = DatasetStore(data_dir, ctx.training_cfg())
    inc = bool(p.get("include_unverified", True))
    rkind = "vehicle_detector" if kind == "vehicle" else "plate_detector"
    dev = ctx.device()

    # 1) eksports
    ctx.progress(phase="export", pct=2, message="datu kopas eksports")
    if kind == "vehicle":
        ex = store.export_detector(ctx.dir / "dataset", inc)
    else:
        ex = store.export_plates(ctx.dir / "dataset", inc, int(p.get("synth_composites", 0)))
    if ex["train"] < 8 or ex["val"] < 2:
        raise ValueError(f"datu kopa pārāk maza (train {ex['train']}, val {ex['val']}) – vāciet vairāk datu")
    log.info("Eksports: %s", {k: v for k, v in ex.items() if k not in ("yaml", "dir")})
    lsrc = val_label_source(store, kind)
    ex["val_labels"] = lsrc

    def evaluate(path: str) -> dict:
        if kind == "vehicle":
            return eval_vehicle_detector(path, ex["yaml"], imgsz=int(p["imgsz"]), device=dev,
                                         batch=max(1, min(8, int(p["batch"]))))
        return eval_plate_detector(path, Path(ex["dir"]), imgsz=int(p["imgsz"]), device=dev)

    # 2) bāzes (aktīvā) modeļa novērtējums uz tās pašas val kopas
    active = REGISTRY.active(rkind)
    ctx.progress(phase="baseline", pct=8, message="aktīvā modeļa novērtējums")
    base_metrics = None
    if active:
        try:
            ap = REGISTRY.resolve_path(active)
            base_metrics = evaluate(ap)
            REGISTRY.record_eval(active["id"], ex["eval_hash"], {**base_metrics, "eval_kind": ex["eval_kind"]})
            log.info("Bāze %s: %s", active["id"], base_metrics)
        except Exception as e:
            log.warning("Bāzes novērtējums neizdevās: %s", e)
    if ctx.cancelled():
        raise Cancelled()

    # 3) apmācība
    if p.get("base"):
        base = resolve_base(str(p["base"]), data_dir)
    elif active and not str(active.get("path", "")).startswith("fast-alpr:"):
        base = REGISTRY.resolve_path(active)
    else:
        base = resolve_base(DEFAULTS[kind]["base"] or "yolo11s.pt", data_dir)
    ctx.progress(phase="train", pct=20, epoch=0, epochs=int(p["epochs"]), message=f"bāze {Path(base).name}")
    best, final_batch, tinfo = train_yolo(ctx, base, ex["yaml"], p, kind)

    # 4) kandidāta novērtējums
    ctx.progress(phase="evaluate", pct=85, message="kandidāta novērtējums")
    cand = evaluate(str(best))
    cand["eval_kind"] = ex["eval_kind"]
    log.info("Kandidāts: %s", cand)

    # 5) reģistrācija + (nosacīta) aktivizēšana
    notes = (f"{str(p.get('notes') or '')} | bāze {Path(base).name}, {p['epochs']} ep., imgsz {p['imgsz']}, "
             f"partija {final_batch}, train {ex['train']} / val {ex['val']} ({ex['eval_kind']})").strip(" |")
    entry = REGISTRY.register(rkind, best, cand, ex["eval_hash"], ex["dataset_hash"],
                              parent=(active or {}).get("id"), notes=notes, user=ctx.job.get("user", "system"))
    cmp = REGISTRY.compare(entry["id"])
    promoted, why = False, ""
    if not p.get("auto_promote", True):
        why = "automātiskā aktivizēšana izslēgta"
    elif not cmp["better"]:
        why = cmp["reason"]
    elif ex["eval_kind"] != "verified" and not p.get("promote_on_pseudo", False):
        if lsrc["teacher"] > lsrc["student_pseudo"]:
            why = ("kontroles kopu iezīmējis skolotāja modelis (relabel), nevis cilvēks – rezultāts rāda "
                   "atbilstību skolotājam (destilācija); aktivizēšanu izlemj administrators")
        else:
            why = ("kontroles kopa nav cilvēka pārbaudīta (pseidoiezīmes no darba modeļa – salīdzinājums ir "
                   "apļveida); aktivizēšanu izlemj administrators")
    else:
        REGISTRY.promote(entry["id"], user=ctx.job.get("user", "system"))
        promoted = True
    return {"model_id": entry["id"], "kind": rkind, "metrics": cand, "baseline": base_metrics,
            "baseline_id": (active or {}).get("id"), "compare": cmp, "promoted": promoted,
            "not_promoted_reason": why, "export": {k: v for k, v in ex.items() if k not in ("yaml",)},
            "base_weights": Path(base).name, "final_batch": final_batch, **tinfo}


def main(argv=None):
    from .jobs import JobContext
    ap = argparse.ArgumentParser()
    ap.add_argument("--kind", choices=("vehicle", "plate"), required=True)
    ap.add_argument("--job", required=True)
    ap.add_argument("--data-dir", required=True)
    a = ap.parse_args(argv)
    ctx = JobContext(a.job)
    try:
        from .common import cuda_warmup
        cuda_warmup()
        ctx.done(run(ctx, a.data_dir, a.kind))
    except Cancelled:
        ctx.progress(force=True, phase="cancelled")
        print("Atcelts", flush=True)
    except Exception as e:
        ctx.fail(e)
        raise SystemExit(1)
    finally:
        remove_job_exports(ctx.dir)   # dataset/ – kadru kopijas/cietās saites (VDAR); svari paliek


if __name__ == "__main__":
    main()
