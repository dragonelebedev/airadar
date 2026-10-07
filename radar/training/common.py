"""Apmācības konveijera kopīgās palīgfunkcijas: ceļi, klašu saraksti, atomāra rakstīšana,
starpprocesu slēdzene, uztveres jaucējvērtība (pHash), drošs ceļu savienojums."""
from __future__ import annotations

import contextlib
import hashlib
import json
import math
import os
import re
import shutil
import tempfile
import time
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]

# Ultralytics/COCO klašu secība. Transportlīdzekļu datu kopa saglabā TO PAŠU indeksāciju, lai
# pielāgotais modelis būtu tieši aizvietojams VehicleTracker (COCO id 0,1,2,3,5,7) un galvas
# klasifikācijas slānis netiktu inicializēts no jauna.
COCO_NAMES = [
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck", "boat", "traffic light",
    "fire hydrant", "stop sign", "parking meter", "bench", "bird", "cat", "dog", "horse", "sheep", "cow",
    "elephant", "bear", "zebra", "giraffe", "backpack", "umbrella", "handbag", "tie", "suitcase", "frisbee",
    "skis", "snowboard", "sports ball", "kite", "baseball bat", "baseball glove", "skateboard", "surfboard",
    "tennis racket", "bottle", "wine glass", "cup", "fork", "knife", "spoon", "bowl", "banana", "apple",
    "sandwich", "orange", "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair", "couch",
    "potted plant", "bed", "dining table", "toilet", "tv", "laptop", "mouse", "remote", "keyboard",
    "cell phone", "microwave", "oven", "toaster", "sink", "refrigerator", "book", "clock", "vase",
    "scissors", "teddy bear", "hair drier", "toothbrush"]
VEHICLE_CLASSES = ["car", "motorcycle", "bus", "truck"]
VRU_CLASSES = ["person", "bicycle"]          # neaizsargātie satiksmes dalībnieki
KNOWN_EXTRA_CLASSES = ["van", "tractor", "trailer"]

PLATE_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_SAFE_ID = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")


def safe_id(s: str) -> str:
    """Kameras/darba identifikators, kas drošs kā direktorijas nosaukums."""
    s = re.sub(r"[^A-Za-z0-9_\-]", "_", str(s or ""))[:64]
    return s or "_"


def is_safe_id(s: str) -> bool:
    return bool(_SAFE_ID.match(str(s or "")))


def label_classes(tcfg: dict) -> list[str]:
    """Klases, ko piedāvā iezīmēšanas saskarne (karstie taustiņi 1–9 šajā secībā)."""
    out = list(VEHICLE_CLASSES)
    if tcfg.get("include_vru", True):
        out += VRU_CLASSES
    out += [c for c in tcfg.get("extra_classes") or [] if c not in out]
    return out


def detector_names(tcfg: dict) -> list[str]:
    """Eksportētās YOLO datu kopas klašu nosaukumi: COCO-80 + papildu LV klases (indeksi 80+)."""
    return COCO_NAMES + [c for c in tcfg.get("extra_classes") or [] if c not in COCO_NAMES]


# ---------------------------------------------------------------- ceļi
def datasets_dir(base) -> Path:
    return Path(base) / "datasets"


def models_dir(base) -> Path:
    return Path(base) / "models"


def training_dir(base) -> Path:
    return Path(base) / "training"


def safe_join(base, rel: str) -> Path:
    """Savieno ceļu un pārliecinās, ka rezultāts paliek bāzes direktorijā (aizsardzība pret ../)."""
    b = Path(base).resolve()
    rel = str(rel or "").replace("\\", "/")
    if not rel or rel.startswith("/") or re.match(r"^[A-Za-z]:", rel) or ".." in rel.split("/"):
        raise ValueError("nederīgs ceļš")
    p = (b / rel).resolve()
    if p != b and b not in p.parents:
        raise ValueError("ceļš ārpus datu direktorijas")
    return p


# ---------------------------------------------------------------- JSON
class StateFileError(ValueError):
    """Stāvokļa fails (registry.json, collector.json) ir bojāts vai nelasāms – to nedrīkst pārrakstīt."""


def json_safe(o):
    """NaN/±inf → None (rekursīvi), numpy → Python: tikai standarta JSON (Starlette atsakās no NaN)."""
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {(k.item() if isinstance(k, np.generic) else k): json_safe(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [json_safe(v) for v in o]
    if isinstance(o, np.ndarray):
        return json_safe(o.tolist())
    if isinstance(o, np.generic):
        return json_safe(o.item())
    return o


def write_json_atomic(path, obj) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp_", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(json_safe(obj), f, ensure_ascii=False, indent=1, default=_json_default, allow_nan=False)
            f.flush()
            os.fsync(f.fileno())   # pēc strāvas zuduma – vecais vai jaunais saturs, nevis tukšs fails
        for i in range(20):  # Windows: antivīruss/indeksētājs var īslaicīgi bloķēt mērķa failu
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                time.sleep(0.05 * (i + 1))
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            with contextlib.suppress(OSError):
                os.unlink(tmp)


def _json_default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, Path):
        return str(o)
    raise TypeError(type(o).__name__)


def _load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f, parse_constant=lambda _c: None)   # veci faili ar NaN/Infinity → None


def read_json(path, default=None):
    try:
        return _load_json(path)
    except (OSError, ValueError):
        return default


def read_state_json(path, default=None):
    """Stāvokļa failiem: noklusējums TIKAI, ja faila nav; bojāts/nelasāms → StateFileError (izsaucējs
    nedrīkst to pārrakstīt ar noklusējumu – citādi klusi zustu viss saturs)."""
    err: Exception | None = None
    for i in range(5):
        try:
            return _load_json(path)
        except FileNotFoundError:
            return default
        except PermissionError as e:   # Windows: cits process tieši veic os.replace
            err = e
            time.sleep(0.05 * (i + 1))
        except (OSError, ValueError) as e:
            raise StateFileError(f"{Path(path).name} ir bojāts vai nelasāms: {e}") from e
    raise StateFileError(f"{Path(path).name} nav nolasāms: {err}") from err


# ---------------------------------------------------------------- darbu eksporti (VDAR)
JOB_EXPORT_DIRS = ("dataset", "export", "ocr_export")   # attēlu kopijas/cietās saites + numuru teksti


def remove_job_exports(job_dir) -> None:
    """Dzēš darba datu kopas eksportus (personas datu kopijas); svari, metrikas un žurnāls paliek."""
    for name in JOB_EXPORT_DIRS:
        p = Path(job_dir) / name
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)


def write_bytes_atomic(path, data: bytes) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".tmp_{os.getpid()}_{path.name}")
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


# ---------------------------------------------------------------- starpprocesu slēdzene
@contextlib.contextmanager
def file_lock(path, timeout: float = 15.0, stale_s: float = 60.0):
    """Vienkārša slēdzene ar O_EXCL failu (darbojas starp serveri un apmācības apakšprocesiem)."""
    lock = Path(str(path) + ".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    while True:
        try:
            fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            break
        except FileExistsError:
            try:
                if time.time() - lock.stat().st_mtime > stale_s:
                    lock.unlink()
                    continue
            except OSError:
                pass
            if time.monotonic() - t0 > timeout:
                raise TimeoutError(f"slēdzene aizņemta: {lock.name}")
            time.sleep(0.02)
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            lock.unlink()


# ---------------------------------------------------------------- jaucējvērtības
def sha256_file(path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def hash_parts(parts) -> str:
    h = hashlib.sha256()
    for p in parts:
        h.update(str(p).encode("utf-8"))
        h.update(b"\x00")
    return h.hexdigest()


def phash(img: np.ndarray) -> int:
    """64 bitu uztveres jaucējvērtība (DCT pHash) – gandrīz identisku kadru atmešanai."""
    g = img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    g = cv2.resize(g, (32, 32), interpolation=cv2.INTER_AREA).astype(np.float32)
    d = cv2.dct(g)[:8, :8]
    med = np.median(d.flatten()[1:])
    bits = (d > med).flatten()
    v = 0
    for b in bits:
        v = (v << 1) | int(b)
    return v


def hamming(a: int, b: int) -> int:
    return int(a ^ b).bit_count()


def luma(img: np.ndarray, step: int = 16) -> float:
    """Lēts vidējā spilgtuma novērtējums (katrs `step`-ais pikselis)."""
    s = img[::step, ::step]
    if s.ndim == 3:
        return float(s[..., 1].mean() * 0.59 + s[..., 2].mean() * 0.30 + s[..., 0].mean() * 0.11)
    return float(s.mean())


def iou(a, b) -> float:
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    inter = iw * ih
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / u if u > 0 else 0.0


def clean_plate(text: str) -> str:
    from ..legal.plates import clean
    return clean(text)


# ---------------------------------------------------------------- noklusējuma konfigurācija
# config/system.yaml sadaļa `training:` pārraksta šīs vērtības; administratora izmaiņas no
# saskarnes glabājas <data_dir>/datasets/collector.json (pārraksta abas iepriekšējās).
TRAINING_DEFAULTS: dict = {
    "enabled": True,                 # datu vākšana no kamerām
    "default_camera_enabled": True,  # jaunām kamerām vākšana ieslēgta pēc noklusējuma
    "cameras": {},                   # {kameras_id: {enabled: bool}}
    "camera_groups": {},             # {kameras_id: grupa} – viena aina vairākās kamerās (sadalei)
    "frame_interval_s": 10.0,        # parastā izlase: 1 kadrs / N s kamerai
    "hard_interval_s": 2.0,          # sarežģītie piemēri: ne biežāk kā 1 / N s
    "hard_threshold": 0.45,          # nenoteiktības slieksnis (0..1) ārpuskārtas izlasei
    "ambiguous_conf": [0.25, 0.55],  # detektora ticamības josla, ko uzskatām par neskaidru
    "night_luma": 55.0,              # vidējais spilgtums, zem kura kadrs ir "nakts"
    "plate_interval_s": 1.5,         # numuru izgriezumi: ne biežāk kā 1 / N s kamerai
    "plate_per_track": 3,            # max numuru izgriezumu no viena transportlīdzekļa
    "dedup_hamming": 6,              # pHash attālums, zem kura kadrs ir dublikāts
    "queue_size": 16,                # rinda starp kameras ciklu un rakstītāju (pilna → atmet)
    "max_side": 1920,                # saglabātā kadra garākā mala (0 = oriģināls)
    "jpeg_quality": 92,
    "quota_gb": 20.0,                # diska kvota; pārsniedzot dzēš vecākos (vispirms nepārbaudītos)
    "retention_days": 30,            # nepārbaudīti dati (VDAR: glabāšanas ierobežojums)
    "verified_retention_days": 365,  # pārbaudīti (iezīmēti) dati
    "blur_persons": "faces",         # faces | full | none – personu aizmiglošana saglabātajos kadros
    "blur_plates_in_frames": False,  # numuru aizmiglošana pilnajos kadros (transportlīdzekļu detektoram)
    "include_vru": True,             # person/bicycle iezīmes transportlīdzekļu datu kopā
    "extra_classes": [],             # papildu LV klases, piem. ["van", "tractor", "trailer"]
    "split_block_s": 600.0,          # sadale train/val pa kamera+laika blokiem (nevis pa kadriem)
    "val_fraction": 0.2,
    "split_guard_s": 5.0,            # val kadri bloka malās netiek izmantoti (noplūdes aizsardzība)
    "eval_min_verified": 50,         # līdz šim skaitam pārbaudes rinda dod priekšroku val kadriem
    "pseudo_min_conf": 0.5,          # nepārbaudītas pseidoiezīmes eksportā: min ticamība
    "ocr_pseudo_min_conf": 0.85,     # nepārbaudīts numura teksts OCR datu kopā: min ticamība
    "job_priority": "below_normal",  # apmācības apakšprocesu prioritāte: below_normal | normal
    "purpose": ("Transportlīdzekļu un numura zīmju atpazīšanas modeļu uzlabošana un kvalitātes "
                "kontrole (VDAR 5. panta 1. punkta b) apakšpunkts, 6. panta 1. punkta e) apakšpunkts)."),
}


def disable_wmi_queries() -> bool:
    """Windows + Python 3.12: `platform.machine()/uname()` izsauc WMI vaicājumu (`_wmi`), kas šajā
    vidē atgriež E_OUTOFMEMORY un atstāj pamestu threadpool pavedienu; dažas sekundes vēlāk process
    nejauši avarē ar 0xC000070A (STATUS_THREADPOOL_HANDLE_EXCEPTION) – parasti pirmās YOLO CUDA
    konvolūcijas laikā. Aizstājot `_wmi_query` ar OSError, `platform` izmanto savus rezerves avotus
    (vides mainīgie, reģistrs). Jāizsauc pirms torch/ultralytics importa. Atgriež True, ja piemērots."""
    import platform
    import sys
    if sys.platform != "win32" or not hasattr(platform, "_wmi_query"):
        return False
    if getattr(platform._wmi_query, "_radar_disabled", False):
        return True

    def _no_wmi(*_a, **_k):
        raise OSError("WMI vaicājumi atslēgti (radar.training.common.disable_wmi_queries)")

    _no_wmi._radar_disabled = True  # type: ignore[attr-defined]
    platform._wmi_query = _no_wmi
    return True


def cuda_warmup() -> bool:
    """Inicializē CUDA/cuDNN ar sīku konvolūciju (agrīna kļūdu atklāšana, mazāka pirmā kadra aizture)."""
    disable_wmi_queries()
    try:
        import torch
        if not torch.cuda.is_available():
            return False
        x = torch.zeros(1, 3, 32, 32, device="cuda", dtype=torch.float16)
        w = torch.zeros(8, 3, 3, 3, device="cuda", dtype=torch.float16)
        torch.nn.functional.conv2d(x, w)
        torch.cuda.synchronize()
        return True
    except Exception:  # pragma: no cover
        return False
