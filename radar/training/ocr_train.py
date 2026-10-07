"""LV numuru OCR apmācība (darbs train_ocr): CRNN + CTC uz GPU.

Dati: (1) sintētisku LV numuru kopa (radar.training.synth, ģenerēta paralēli un kešota diskā kā
uint8 [N,32,128]); (2) reāli numuru izgriezumi no datu kopas – pārbaudīti vai augstas ticamības
fast-alpr pseidoiezīmes (lasījums sakrīt ar daudzkadru balsojumu), pārizlasīti `real_oversample` reizes.
Tiešsaistes GPU augmentācija (afīna, kontrasts, troksnis, izplūdums) mazina pārmācīšanos.

Pēc apmācības: temperatūras kalibrēšana (atsevišķa kalibrēšanas kopa), ONNX eksports un pārbaude
pret torch, latentuma mērījums, novērtēšana ar gramatikas ierobežotu dekodēšanu uz LV novērtēšanas
kopas (sintētiska atlikušā + pārbaudīti reāli) un – godīgi – uz reālajiem pseidoiezīmētajiem val
izgriezumiem. Reģistrē kā kandidātu; aktivizē tikai, ja pārspēj aktīvo modeli tajā pašā kopā.

CLI: python -m radar.training.ocr_train --job <dir> --data-dir <dir>
"""
from __future__ import annotations

import argparse
import logging
import multiprocessing as mp
import os
import time
from pathlib import Path

import cv2
import numpy as np

from . import synth
from .common import hash_parts, remove_job_exports, training_dir, write_json_atomic
from ..vision.lvocr import CHARSET, IMG_H, IMG_W, PREPROC_VERSION, to_input_gray

log = logging.getLogger("radar.training.ocr_train")

MAX_LEN = 10
CHUNK = 1000


class Cancelled(Exception):
    pass


# ---------------------------------------------------------------- sintētiskā kopa (paralēli)
def _gen_chunk(args):
    seed, n = args
    g = synth.PlateGenerator(seed)
    X = np.empty((n, IMG_H, IMG_W), np.uint8)
    texts, kinds = [], []
    for i in range(n):
        t, k = g.random_text()
        X[i] = to_input_gray(g.augment(g.render(t, k)))
        texts.append(t)
        kinds.append(k)
    return X, texts, kinds


def synth_pool(data_dir, n: int, seed: int, workers: int, progress=None, should_stop=None):
    """Kešota sintētiskā kopa: <data>/training/ocr/cache/pool-…/x.npy (+ labels.tsv)."""
    d = training_dir(data_dir) / "ocr" / "cache" / f"pool-{synth.GENERATOR_VERSION}-{PREPROC_VERSION}-{seed}-{n}"
    if (d / "done").exists():
        X = np.load(d / "x.npy", mmap_mode="r")
        rows = [ln.split("\t") for ln in (d / "labels.tsv").read_text(encoding="utf-8").splitlines()]
        return X, [r[0] for r in rows], [r[1] for r in rows], d
    d.mkdir(parents=True, exist_ok=True)
    X = np.lib.format.open_memmap(d / "x.npy", mode="w+", dtype=np.uint8, shape=(n, IMG_H, IMG_W))
    chunks = [(seed * 100_003 + i, min(CHUNK, n - i * CHUNK)) for i in range((n + CHUNK - 1) // CHUNK)]
    texts, kinds = [], []
    off = 0
    t0 = time.time()
    # gabala i saturs atkarīgs tikai no (sēkla, i) → mazāka gatava pūla ar to pašu sēklu sākumu var pārņemt
    prev = _reusable_pool(d.parent, seed, n)
    if prev is not None:
        pX, pT, pK, pd = prev
        m = len(pT)
        X[:m] = pX[:m]
        texts, kinds, off = list(pT), list(pK), m
        chunks = chunks[m // CHUNK:]
        log.info("Pārņemti %d paraugi no %s, ģenerēju vēl %d", m, pd.name, n - m)
        del pX
    start_off = off

    def _consume(results):
        nonlocal off, texts, kinds
        for x, t, kd in results:
            X[off:off + len(x)] = x
            off += len(x)
            texts += t
            kinds += kd
            if progress:
                progress(off, n, time.time() - t0)
            if should_stop and should_stop():
                raise Cancelled()

    try:
        with mp.get_context("spawn").Pool(max(1, workers)) as pool:
            _consume(pool.imap(_gen_chunk, chunks))
    except Cancelled:
        raise
    except Exception as e:  # procesu pūls nav pieejams (ierobežota vide) → pavedieni (OpenCV atbrīvo GIL)
        log.warning("Procesu pūls neizdevās (%s) – ģenerēju pavedienos", e)
        from concurrent.futures import ThreadPoolExecutor
        done_chunks = (off - start_off) // CHUNK      # gabali, ko pūls paguva pabeigt (secībā)
        with ThreadPoolExecutor(max(1, workers)) as ex:
            _consume(ex.map(_gen_chunk, chunks[done_chunks:]))
    X.flush()
    if off != n or len(texts) != n:      # nepilnu kopu nekad neatzīmēt kā gatavu
        del X
        raise RuntimeError(f"sintētiskā kopa nepilna ({off}/{n})")
    (d / "labels.tsv").write_text("\n".join(f"{t}\t{k}" for t, k in zip(texts, kinds)) + "\n", encoding="utf-8")
    (d / "done").write_text(str(time.time()), encoding="utf-8")
    del X
    return np.load(d / "x.npy", mmap_mode="r"), texts, kinds, d


def _reusable_pool(cache: Path, seed: int, n: int):
    """Lielākais gatavais pūls ar to pašu ģeneratoru/sēklu un M < n paraugiem (M dalās ar CHUNK)."""
    pre = f"pool-{synth.GENERATOR_VERSION}-{PREPROC_VERSION}-{seed}-"
    best = None
    for c in cache.glob(pre + "*"):
        try:
            m = int(c.name[len(pre):])
        except ValueError:
            continue
        if m < n and m % CHUNK == 0 and (c / "done").exists() and (best is None or m > best[0]):
            best = (m, c)
    if best is None:
        return None
    c = best[1]
    rows = [ln.split("	") for ln in (c / "labels.tsv").read_text(encoding="utf-8").splitlines()]
    if len(rows) != best[0]:
        return None
    return np.load(c / "x.npy", mmap_mode="r"), [r[0] for r in rows], [r[1] for r in rows], c


def _encode(texts: list[str]) -> tuple[np.ndarray, np.ndarray]:
    idx = {c: i + 1 for i, c in enumerate(CHARSET)}
    lab = np.zeros((len(texts), MAX_LEN), np.int64)
    lens = np.zeros(len(texts), np.int64)
    for i, t in enumerate(texts):
        t = t[:MAX_LEN]
        lab[i, :len(t)] = [idx[c] for c in t]
        lens[i] = len(t)
    return lab, lens


def real_train_set(store, out_dir) -> tuple[np.ndarray, list[str], dict]:
    from .dataset import read_ocr_split
    ex = store.export_ocr(out_dir, include_unverified=True)
    X, T = [], []
    for p, text, _src in read_ocr_split(Path(out_dir) / "train"):
        img = cv2.imread(str(p))
        if img is None or not text or any(c not in CHARSET for c in text) or len(text) > MAX_LEN:
            continue
        try:
            X.append(to_input_gray(img))
            T.append(text)
        except ValueError:
            continue
    return (np.stack(X) if X else np.zeros((0, IMG_H, IMG_W), np.uint8)), T, ex


# ---------------------------------------------------------------- GPU augmentācija
def _gpu_aug(x, gen):
    """x: [N,32,128] float 0..255 uz GPU → augmentēts."""
    import math
    import torch
    import torch.nn.functional as F
    n = x.shape[0]
    dev = x.device
    r = lambda lo, hi: torch.rand(n, device=dev, generator=gen) * (hi - lo) + lo  # noqa: E731
    s = r(0.92, 1.06)
    ang = r(-1.5, 1.5) * math.pi / 180
    sh = r(-0.06, 0.06)
    tx, ty = r(-0.04, 0.04), r(-0.08, 0.08)
    cos, sin = torch.cos(ang) / s, torch.sin(ang) / s
    theta = torch.stack([torch.stack([cos, -sin * 0.25 + sh, tx], 1), torch.stack([sin * 4.0, cos, ty], 1)], 1)
    grid = F.affine_grid(theta, (n, 1, IMG_H, IMG_W), align_corners=False)
    x = F.grid_sample(x[:, None], grid, mode="bilinear", padding_mode="border", align_corners=False)[:, 0]
    m = x.mean((1, 2), keepdim=True)
    x = (x - m) * r(0.7, 1.3)[:, None, None] + m + r(-25, 25)[:, None, None]
    blur = (torch.rand(n, device=dev, generator=gen) < 0.2)[:, None, None]
    xb = F.avg_pool2d(x[:, None], 3, 1, 1, count_include_pad=False)[:, 0]
    x = torch.where(blur, xb, x)
    x = x + torch.randn(x.shape, device=dev, generator=gen) * r(0, 6)[:, None, None]
    return x.clamp(0, 255)


def _standardize(x):
    m = x.mean((1, 2), keepdim=True)
    sd = x.std((1, 2), keepdim=True, unbiased=False)
    return ((x - m) / (sd + 8.0))[:, None]


def _greedy_acc(model, Xe: np.ndarray, Te: list[str], dev, bs: int = 1024) -> tuple[float, float]:
    import torch
    from .evaluate import edit_distance
    from .ocr_model import greedy_decode
    model.eval()
    preds = []
    with torch.no_grad():
        for i in range(0, len(Xe), bs):
            x = torch.from_numpy(np.ascontiguousarray(Xe[i:i + bs])).to(dev).float()
            with torch.autocast("cuda", dtype=torch.float16, enabled=dev.type == "cuda"):
                lg = model(_standardize(x))
            preds += greedy_decode(lg.float())
    model.train()
    ok = sum(p == t for p, t in zip(preds, Te))
    ed = sum(edit_distance(p, t) for p, t in zip(preds, Te))
    return ok / max(1, len(Te)), 1 - ed / max(1, sum(len(t) for t in Te))


def calibrate_temperature(model, Xc: np.ndarray, Tc: list[str], dev) -> tuple[float, dict]:
    """T, kas minimizē secības negatīvo log-varbūtību (CTC NLL) kalibrēšanas kopā."""
    import torch
    import torch.nn.functional as F
    model.eval()
    with torch.no_grad():
        lg = []
        for i in range(0, len(Xc), 1024):
            x = torch.from_numpy(np.ascontiguousarray(Xc[i:i + 1024])).to(dev).float()
            lg.append(model(_standardize(x)).float())
        lg = torch.cat(lg)
    lab, lens = _encode(Tc)
    tgt = torch.from_numpy(lab).to(dev)
    tl = torch.from_numpy(lens).to(dev)
    il = torch.full((len(Tc),), lg.shape[1], dtype=torch.long, device=dev)
    best = (1.0, float("inf"))
    curve = {}
    for T in np.arange(0.5, 3.01, 0.05):
        lp = (lg / float(T)).log_softmax(-1).permute(1, 0, 2)
        nll = F.ctc_loss(lp, tgt, il, tl, blank=0, reduction="none", zero_infinity=True).mean().item()
        curve[round(float(T), 2)] = round(nll, 4)
        if nll < best[1]:
            best = (round(float(T), 2), nll)
    model.train()
    return best[0], {"nll_at_T": round(best[1], 4), "nll_at_1": curve.get(1.0)}


# ---------------------------------------------------------------- galvenā plūsma
def run(ctx, data_dir) -> dict:
    import torch
    import torch.nn as nn
    from .dataset import DatasetStore
    from .evaluate import (FastAlprOCR, LV_CALIB_SEED, eval_ocr_reader, lv_eval_set, ocr_metrics,
                           real_ocr_samples)
    from .jobs import free_cuda, is_oom
    from .ocr_model import CRNN, export_onnx
    from .registry import REGISTRY
    from ..vision.lvocr import LVOCR, benchmark

    p = ctx.params
    n_syn = int(p.get("synth_samples", 150_000))
    steps = int(p.get("steps", 15_000))
    batch = int(p.get("batch", 256))
    lr = float(p.get("lr", 2e-3))
    seed = int(p.get("seed", 7))
    oversample = int(p.get("real_oversample", 4))
    workers = int(p.get("workers", max(1, min(8, (os.cpu_count() or 4) // 3))))
    n_eval = int(p.get("eval_samples", 4000))
    REGISTRY.configure(data_dir)
    store = DatasetStore(data_dir, ctx.training_cfg())
    dev = torch.device("cuda:0" if ctx.device() != "cpu" and torch.cuda.is_available() else "cpu")

    # 1) dati
    ctx.progress(phase="synth", pct=0, message="sintētisko numuru ģenerēšana")
    X, Ts, Ks, pool_dir = synth_pool(data_dir, n_syn, seed, workers,
                                     progress=lambda i, n, el: ctx.progress(phase="synth", pct=25 * i / n,
                                                                            step=i, steps=n),
                                     should_stop=ctx.cancelled)
    X = np.ascontiguousarray(X)   # visa kopa RAM (N×4 KB) – nejauša piekļuve bez diska
    if p.get("include_real", True):
        Xr, Tr, ocr_export = real_train_set(store, ctx.out_dir("ocr_export"))
    else:
        Xr, Tr, ocr_export = np.zeros((0, IMG_H, IMG_W), np.uint8), [], {"dir": "", "train": 0, "val": 0}
    log.info("Sintētiski: %d, reāli (train): %d", len(Ts), len(Tr))
    ctx.progress(phase="eval_set", pct=26, message="LV novērtēšanas kopa")
    es = lv_eval_set(data_dir, n=n_eval, store=store)
    syn_eval = [s for s in es["samples"] if s[3] == "synth"]
    Xe = np.stack([to_input_gray(s[0]) for s in syn_eval])
    Te = [s[1] for s in syn_eval]
    cal = lv_eval_set(data_dir, n=max(200, min(2000, n_eval // 2)), seed=LV_CALIB_SEED)
    Xc = np.stack([to_input_gray(s[0]) for s in cal["samples"]])
    Tc = [s[1] for s in cal["samples"]]
    lab_s, len_s = _encode(Ts)
    lab_r, len_r = _encode(Tr) if Tr else (np.zeros((0, MAX_LEN), np.int64), np.zeros(0, np.int64))
    real_frac = 0.0 if not len(Tr) else min(0.25, oversample * len(Tr) / max(1, len(Ts)))

    # 2) apmācība
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    gen = torch.Generator(device=dev)
    gen.manual_seed(seed)
    parent = REGISTRY.active("plate_ocr")
    model = CRNN().to(dev)
    if p.get("init"):
        im = REGISTRY.get(str(p["init"]))
        ip = REGISTRY.resolve_path(im) if im else None
        pt = Path(ip).with_suffix(".pt") if ip and not ip.startswith("fast-alpr:") else None
        if pt is None or not pt.exists():
            raise ValueError(f"init: modelim {p['init']} nav PyTorch svaru (.pt)")
        model.load_state_dict(torch.load(pt, map_location="cpu", weights_only=True))
        parent = im
        log.info("Siltā sākšana no %s", im["id"])
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=lr, total_steps=steps, pct_start=0.08,
                                                div_factor=20, final_div_factor=200)
    scaler = torch.amp.GradScaler("cuda", enabled=dev.type == "cuda")
    ctc = nn.CTCLoss(blank=0, zero_infinity=True)
    model.train()
    t0 = time.time()
    ema = None
    best = {"seq_acc": -1.0}
    eval_every = max(100, steps // 30)
    step = 0
    while step < steps:
        if ctx.cancelled():
            raise Cancelled()
        try:
            nr = int(round(batch * real_frac))
            ns = batch - nr
            ids = np.sort(rng.integers(0, len(Ts), ns))
            xb = X[ids]
            lb, ln = lab_s[ids], len_s[ids]
            if nr:
                rid = rng.integers(0, len(Tr), nr)
                xb = np.concatenate([xb, Xr[rid]])
                lb = np.concatenate([lb, lab_r[rid]])
                ln = np.concatenate([ln, len_r[rid]])
            x = torch.from_numpy(np.ascontiguousarray(xb)).to(dev, non_blocking=True).float()
            x = _standardize(_gpu_aug(x, gen))
            # polsterēti mērķi [N, MAX_LEN] + garumi (bez Python cikla un GPU sinhronizācijām katram paraugam)
            tgt = torch.from_numpy(np.ascontiguousarray(lb)).to(dev, non_blocking=True)
            lnt = torch.from_numpy(np.ascontiguousarray(ln)).to(dev, non_blocking=True)
            with torch.autocast("cuda", dtype=torch.float16, enabled=dev.type == "cuda"):
                logits = model(x)
            lp = logits.float().log_softmax(-1).permute(1, 0, 2)
            il = torch.full((x.shape[0],), lp.shape[0], dtype=torch.long, device=dev)
            loss = ctc(lp, tgt, il, lnt)
            opt.zero_grad(set_to_none=True)
            scaler.scale(loss).backward()
            scaler.unscale_(opt)
            nn.utils.clip_grad_norm_(model.parameters(), 5.0)
            scaler.step(opt)
            scaler.update()
            sched.step()
        except Exception as e:
            if is_oom(e) and batch > 16:
                free_cuda()
                batch //= 2
                log.warning("CUDA OOM – samazinu partiju uz %d", batch)
                continue
            raise
        step += 1
        lv = float(loss.item()) if step % 25 == 0 or step == 1 else None
        if lv is not None:
            ema = lv if ema is None else 0.9 * ema + 0.1 * lv
        if step % eval_every == 0 or step == steps:
            acc, cacc = _greedy_acc(model, Xe, Te, dev)
            if acc > best["seq_acc"]:
                best = {"seq_acc": acc, "char_acc": cacc, "step": step,
                        "state": {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}}
            ctx.progress(phase="train", step=step, steps=steps, pct=30 + 55 * step / steps,
                         message=f"apmācība {step}/{steps}, val {acc:.3f}",
                         history={"step": step, "loss": ema, "val_seq_acc": acc, "val_char_acc": cacc,
                                  "lr": sched.get_last_lr()[0], "batch": batch})
            log.info("solis %d/%d loss %.4f val_seq %.4f val_char %.4f", step, steps, ema or 0, acc, cacc)
        elif step % 50 == 0:
            ctx.progress(phase="train", step=step, steps=steps, pct=30 + 55 * step / steps,
                         message=f"apmācība {step}/{steps}")
    model.load_state_dict(best["state"])
    train_s = round(time.time() - t0, 1)

    # 3) kalibrēšana + eksports
    ctx.progress(phase="calibrate", pct=86, message="temperatūras kalibrēšana, ONNX eksports")
    T, cal_info = calibrate_temperature(model, Xc, Tc, dev)
    out = ctx.out_dir("model")
    onnx_path = out / "lvocr.onnx"
    export_onnx(model, onnx_path)
    torch.save({k: v.detach().float().cpu() for k, v in model.state_dict().items()}, onnx_path.with_suffix(".pt"))
    with torch.no_grad():
        xt = torch.from_numpy(np.ascontiguousarray(Xe[:8])).float()
        ref = model.float().cpu().eval()(_standardize(xt)).numpy()
    import onnxruntime as ort
    sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    onx = sess.run(None, {sess.get_inputs()[0].name: _standardize(xt).numpy()})[0]
    max_diff = float(np.abs(ref - onx).max())
    if max_diff > 1e-2:
        raise RuntimeError(f"ONNX nesakrīt ar torch (max diff {max_diff:.4g})")
    meta = {"charset": CHARSET, "preproc": PREPROC_VERSION, "input": [1, IMG_H, IMG_W], "temperature": T,
            "arch": "crnn-m1", "generator": synth.GENERATOR_VERSION, "trained": time.time(),
            "synth_samples": len(Ts), "real_samples": len(Tr), "steps": steps, "best_step": best["step"]}
    write_json_atomic(onnx_path.with_suffix(".json"), meta)

    # 4) novērtēšana ar ONNX + gramatikas dekodēšanu
    ctx.progress(phase="evaluate", pct=90, message="ONNX novērtēšana")
    rd = LVOCR(onnx_path)
    lat = benchmark(rd, 300)
    m_lv = eval_ocr_reader(rd.read, es["samples"])
    m_syn = eval_ocr_reader(rd.read, syn_eval)
    real_val = real_ocr_samples(ocr_export["dir"]) if ocr_export.get("dir") else []
    m_real = eval_ocr_reader(rd.read, real_val) if real_val else {"n": 0}
    ctx.progress(phase="baseline", pct=94, message="fast-alpr bāzes novērtēšana")
    base = REGISTRY.get("builtin-fastalpr-ocr")
    cached = ((base or {}).get("evals") or {}).get(es["eval_hash"])
    try:
        fa = FastAlprOCR((base or {}).get("path", "fast-alpr:cct-s-v2-global-model").split(":", 1)[-1])
        b_lv = dict(cached, cached=True) if cached else eval_ocr_reader(fa.read, es["samples"])
        b_real = eval_ocr_reader(fa.read, real_val) if real_val else {"n": 0}
    except Exception as e:  # pragma: no cover
        log.warning("fast-alpr bāzes novērtējums neizdevās: %s", e)
        b_lv, b_real = (dict(cached, cached=True) if cached else None), None
    if base and b_lv and not cached:
        REGISTRY.record_eval(base["id"], es["eval_hash"], b_lv)
    metrics = {"seq_acc": m_lv["seq_acc"], "char_acc": m_lv["char_acc"], "free_seq_acc": m_lv.get("free_seq_acc"),
               "synth_seq_acc": m_syn["seq_acc"], "synth_char_acc": m_syn["char_acc"],
               "synth_greedy_seq_acc": round(best["seq_acc"], 5), "by_kind": m_syn["by_kind"],
               "real_pseudo_seq_acc": m_real.get("seq_acc"), "real_pseudo_char_acc": m_real.get("char_acc"),
               "real_pseudo_free_seq_acc": m_real.get("free_seq_acc"), "real_pseudo_n": m_real.get("n", 0),
               "latency_ms_p50": lat["p50_ms"], "latency_ms_p95": lat["p95_ms"], "temperature": T,
               "n_eval": m_lv["n"], "eval_real_verified": es["n_real"],
               "eval_kind": "verified" if es["n_real"] else "synth"}
    dataset_hash = hash_parts([pool_dir.name, ocr_export.get("dir", ""), len(Tr), real_frac])[:16]
    notes = (str(p.get("notes") or "") + f" | sintētiski {len(Ts)}, reāli {len(Tr)}×{oversample}").strip(" |")
    entry = REGISTRY.register("plate_ocr", onnx_path, metrics, es["eval_hash"], dataset_hash,
                              parent=(parent or {}).get("id"), notes=notes,
                              extra_files=[onnx_path.with_suffix(".json"), onnx_path.with_suffix(".pt")], user=ctx.job.get("user", "system"))
    cmp = REGISTRY.compare(entry["id"])
    promoted = None
    if p.get("auto_promote", True) and cmp["better"]:
        promoted = REGISTRY.promote(entry["id"], user=ctx.job.get("user", "system"))
    return {"model_id": entry["id"], "metrics": metrics, "compare": cmp, "promoted": bool(promoted),
            "baseline_fast_alpr": {"lv_eval": b_lv, "real_pseudo": b_real,
                                   "note": "reālās pseidoiezīmes ir no fast-alpr – bāzes rezultāts uz tām ir apļveida"},
            "calibration": {"temperature": T, **cal_info}, "onnx_max_diff": max_diff,
            "train_seconds": train_s, "final_batch": batch, "steps": steps, "best_step": best["step"],
            "eval_hash": es["eval_hash"], "real_export": {k: ocr_export.get(k) for k in ("train", "val", "eval_hash")}}


def main(argv=None):
    from .jobs import JobContext
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    ap.add_argument("--data-dir", required=True)
    a = ap.parse_args(argv)
    ctx = JobContext(a.job)
    try:
        from .common import cuda_warmup
        cuda_warmup()
        res = run(ctx, a.data_dir)
        ctx.done(res)
    except Cancelled:
        ctx.progress(force=True, phase="cancelled")
        print("Atcelts", flush=True)
    except Exception as e:
        ctx.fail(e)
        raise SystemExit(1)
    finally:
        remove_job_exports(ctx.dir)   # ocr_export/ – numuru izgriezumi + teksts (VDAR); modelis paliek



if __name__ == "__main__":
    main()
