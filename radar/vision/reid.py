"""Transportlīdzekļu atkārtotā identifikācija (ReID) un izskata indekss.

Izskata iezīmes:
  * torchvision ImageNet mugurkauls (mobilenet_v3_small vai resnet18) bez klasifikatora galvas,
    GeM apvienošana, spoguļattēla vidējošana, L2 normēšana; pakešu apstrāde uz GPU (fp16)
    ar CPU rezervi. Svari tiek ielādēti fonā – līdz tam (vai ja tie nav pieejami bezsaistē)
    izmanto rokām veidotas iezīmes (HSV histogrammas joslās + HOG), kas vienmēr strādā.
  * Dažādu veidu iezīmes (``emb_kind``) savā starpā NEsalīdzina.

Pielietojums:
  (a) numura zīmes klonu (viltotu numuru) noteikšana – tas pats pseidonimizētais numurs divās
      vietās ar fiziski neiespējamu pārvietošanās ātrumu, ar droši atšķirīgu kategoriju vai krāsu;
      izskata līdzība ir tikai papildu pazīme. Rezultāts ir trauksmes kandidāts, nevis lieta.
  (b) vidējā ātruma posmā – ja vienā galā numurs nav nolasāms, piedāvā operatoram
      visticamākos kandidātus otrā galā. TIKAI norāde operatoram, nekad vienīgais pierādījums.

Privātums: numurs glabājas tikai kā HMAC pseidonīms (Services.plate_hash); iezīmju vektori un
izgriezumi tiek dzēsti pēc ``emb_retention_hours`` (noklusēti = posma sasaistes logs), atribūtu
ieraksti – pēc ``retention_hours`` (noklusēti = caurbraucienu glabāšanas termiņš).
"""
from __future__ import annotations

import logging
import math
import os
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from .attributes import UNKNOWN_COLOUR, bgr_to_gray, bgr_to_hsv, category_group, colours_compatible

log = logging.getLogger("radar.reid")

HANDCRAFTED_KIND = "hsvhog-v2"
BACKBONES = {"mobilenet_v3_small": 576, "resnet18": 512}
IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], np.float32)
IMAGENET_STD = np.array([0.229, 0.224, 0.225], np.float32)

REID_DEFAULTS = {
    "enabled": True,
    "backbone": "mobilenet_v3_small",
    "device": "auto",                 # auto | cpu | cuda | cuda:0
    "weights_path": None,             # lokāls .pth (bezsaistes instalācijām)
    "allow_download": True,           # torchvision oficiālie svari (download.pytorch.org)
    "input_size": 224,
    "max_batch": 32,
    "ring_size": 3000,                # novērojumi atmiņā katrai kamerai
    "retention_hours": None,          # None → privacy.passage_retention_hours
    "emb_retention_hours": None,      # None → privacy.section_match_window_hours
    "store_crops": "sections",        # sections | all | none – izgriezumi operatora norādēm
    "clone": {
        "enabled": True,
        "min_plate_conf": 0.85,
        "max_travel_kmh": 250.0,
        "min_distance_km": 1.0,
        "clock_tolerance_s": 2.0,
        "same_camera_gap_s": 180.0,
        "cat_conf": 0.85,
        "colour_conf": 0.75,
        "app_low": 0.35,
        "dedup_hours": 6.0,
        "window_hours": 24.0,
    },
    "section": {"min_kmh": 20.0, "max_kmh": 250.0, "top_k": 5},
}


# =====================================================================================
# Iezīmju izvilkšana
# =====================================================================================
def hog_descriptor(gray: np.ndarray) -> np.ndarray:
    """HOG (Dalal–Triggs) 64×64 logam: šūna 8 px, bloks 2×2 šūnas ar soli 1 šūna, 9 neorientēti
    virzienu intervāli ar lineāru interpolāciju, L2-Hys normēšana → 7·7·4·9 = 1764.
    Tīrs numpy (OpenCV 5 HOGDescriptor vairs nav pamatpakotnē)."""
    g = np.asarray(gray, np.float32)
    if g.shape != (64, 64):
        g = cv2.resize(g, (64, 64), interpolation=cv2.INTER_AREA)
    gx = np.zeros_like(g)
    gy = np.zeros_like(g)
    gx[:, 1:-1] = g[:, 2:] - g[:, :-2]
    gy[1:-1, :] = g[2:, :] - g[:-2, :]
    mag = np.hypot(gx, gy)
    ang = (np.degrees(np.arctan2(gy, gx)) + 180.0) % 180.0
    pos = ang / 20.0 - 0.5
    b0 = np.floor(pos).astype(np.int32)
    w1 = (pos - b0).astype(np.float32)
    b0 %= 9
    b1 = (b0 + 1) % 9
    cell = (np.arange(64) // 8)
    cid = (cell[:, None] * 8 + cell[None, :]).ravel()
    hist = np.zeros((64, 9), np.float32)
    np.add.at(hist, (cid, b0.ravel()), (mag * (1 - w1)).ravel())
    np.add.at(hist, (cid, b1.ravel()), (mag * w1).ravel())
    hist = hist.reshape(8, 8, 9)
    blocks = np.concatenate([hist[:-1, :-1], hist[:-1, 1:], hist[1:, :-1], hist[1:, 1:]], axis=2)  # 7×7×36
    blocks /= np.sqrt((blocks ** 2).sum(axis=2, keepdims=True)) + 1e-6
    blocks = np.minimum(blocks, 0.2)
    blocks /= np.sqrt((blocks ** 2).sum(axis=2, keepdims=True)) + 1e-6
    return blocks.ravel().astype(np.float32)


def handcrafted_embedding(crop: np.ndarray) -> np.ndarray:
    """Krāsas sadalījums trīs horizontālās joslās (Hellingera transformācija) + HOG forma."""
    if crop is None or crop.size == 0 or min(crop.shape[:2]) < 4:
        return np.zeros(216 + 1764, np.float32)
    h, w = crop.shape[:2]
    inner = crop[int(0.08 * h):max(int(0.92 * h), int(0.08 * h) + 1), int(0.08 * w):max(int(0.92 * w), int(0.08 * w) + 1)]
    small = cv2.resize(inner, (48, 48), interpolation=cv2.INTER_AREA)
    hsv = bgr_to_hsv(small)
    parts = []
    for k in range(3):
        band = np.ascontiguousarray(hsv[16 * k:16 * (k + 1)])
        hist = cv2.calcHist([band], [0, 1, 2], None, [8, 3, 3], [0, 180, 0, 256, 0, 256]).ravel()
        hist = np.sqrt(hist / max(float(hist.sum()), 1.0))
        parts.append(hist)
    col = np.concatenate(parts).astype(np.float32)
    col /= np.linalg.norm(col) + 1e-9
    g = bgr_to_gray(cv2.resize(crop, (64, 64), interpolation=cv2.INTER_AREA))
    hog = hog_descriptor(g)
    hog /= np.linalg.norm(hog) + 1e-9
    v = np.concatenate([0.6 * col, 0.4 * hog])
    return v / (np.linalg.norm(v) + 1e-9)


def l2n(x: np.ndarray) -> np.ndarray:
    x = np.asarray(x, np.float32)
    n = np.linalg.norm(x, axis=-1, keepdims=True)
    return x / np.maximum(n, 1e-9)


def cosine(a, b) -> float:
    """Kosinusa līdzība [-1, 1]; 0, ja kāds vektors nav dots."""
    if a is None or b is None:
        return 0.0
    a, b = np.asarray(a, np.float32).ravel(), np.asarray(b, np.float32).ravel()
    if a.shape != b.shape:
        return 0.0
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))


def cosine_matrix(A, B) -> np.ndarray:
    A, B = l2n(np.atleast_2d(A)), l2n(np.atleast_2d(B))
    return A @ B.T


_CV_WARM = False


def opencv_parallel_warmup() -> bool:
    """Inicializē OpenCV paralēlo izpildi PIRMS torch ielādes.

    Windows vidē ar OpenCV 5 un torch, ja torch OpenMP izpildlaiks ielādējas pirms OpenCV
    pirmā paralēlā izsaukuma, cv2.cvtColor/GaussianBlur u.c. uz lieliem kadriem met
    "Unknown C++ exception". Viens 720×720 pārveidojums (≈1 ms) to novērš; ja torch jau ir
    ielādēts, izsaukums ir nekaitīgs."""
    global _CV_WARM
    if _CV_WARM:
        return True
    try:
        cv2.cvtColor(np.zeros((720, 720, 3), np.uint8), cv2.COLOR_BGR2GRAY)
        _CV_WARM = True
    except Exception as e:  # pragma: no cover – konflikts jau iestājies
        log.warning("OpenCV paralēlās izpildes iesildīšana neizdevās (torch ielādēts pirms OpenCV?): %s", e)
    return _CV_WARM


class Embedder:
    """Izskata iezīmju izvilcējs. Drošs vairākiem pavedieniem (viena slēdzene – GPU koplietots
    ar detektoru, paketes ir mazas). Ja CNN nav gatavs – rokām veidotās iezīmes."""

    def __init__(self, backbone: str = "mobilenet_v3_small", device: str = "auto",
                 weights_path: str | None = None, allow_download: bool = True,
                 input_size: int = 224, max_batch: int = 32):
        self.backbone = backbone if backbone in BACKBONES else "mobilenet_v3_small"
        self.device_req = device or "auto"
        self.weights_path = weights_path
        self.allow_download = bool(allow_download)
        self.input_size = int(max(96, min(int(input_size), 384)))
        self.max_batch = int(max(1, min(int(max_batch), 128)))
        self.state = "idle"          # idle | loading | ready | failed
        self.error = ""
        self.device = "cpu"
        self._trunk = None
        self._half = False
        self._lock = threading.Lock()
        self._load_lock = threading.Lock()
        self.calls = 0
        self.total_ms = 0.0

    # ---------------------------------------------------------------- ielāde
    @property
    def kind(self) -> str:
        return f"{self.backbone}-imagenet-gem" if self.state == "ready" else HANDCRAFTED_KIND

    @property
    def dim(self) -> int:
        return BACKBONES[self.backbone] if self.state == "ready" else 216 + 1764

    def start_background(self):
        if self.state == "idle":
            threading.Thread(target=self.load, name="reid-load", daemon=True).start()

    def _weights_cached(self, url: str) -> bool:
        import torch
        return os.path.isfile(os.path.join(torch.hub.get_dir(), "checkpoints", os.path.basename(url)))

    def load(self) -> bool:
        with self._load_lock:
            if self.state in ("ready", "failed"):
                return self.state == "ready"
            self.state = "loading"
            try:
                opencv_parallel_warmup()
                import torch
                from torch import nn
                from torchvision import models as tvm
                if self.backbone == "resnet18":
                    w = tvm.ResNet18_Weights.IMAGENET1K_V1
                    net = tvm.resnet18(weights=None)
                else:
                    w = tvm.MobileNet_V3_Small_Weights.IMAGENET1K_V1
                    net = tvm.mobilenet_v3_small(weights=None)
                if self.weights_path:
                    p = Path(self.weights_path)
                    if not p.is_file():
                        raise FileNotFoundError(f"svari nav atrasti: {p.name}")
                    sd = torch.load(str(p), map_location="cpu", weights_only=True)
                elif self.allow_download or self._weights_cached(w.url):
                    sd = w.get_state_dict(progress=False, check_hash=True)
                else:
                    raise RuntimeError("ImageNet svari nav pieejami bezsaistē (allow_download=false)")
                net.load_state_dict(sd)
                trunk = net.features if self.backbone != "resnet18" else nn.Sequential(*list(net.children())[:-2])
                dev = self.device_req
                if dev == "auto":
                    dev = "cuda:0" if torch.cuda.is_available() else "cpu"
                if dev.startswith("cuda") and not torch.cuda.is_available():
                    dev = "cpu"
                trunk = trunk.eval().to(dev)
                self._half = dev.startswith("cuda")
                if self._half:
                    trunk = trunk.half()
                self._trunk, self.device = trunk, dev
                self.state = "ready"
                with torch.inference_mode():   # iesildīšana (cuDNN algoritmu izvēle)
                    self._cnn([np.zeros((64, 96, 3), np.uint8)])
                log.info("ReID mugurkauls %s gatavs (%s)", self.backbone, dev)
            except Exception as e:
                self.state, self.error = "failed", str(e)[:300]
                self._trunk = None
                log.warning("ReID CNN nav pieejams (%s) – izmanto rokām veidotas iezīmes", self.error)
            return self.state == "ready"

    # ---------------------------------------------------------------- izvilkšana
    def _prep(self, crop: np.ndarray) -> np.ndarray:
        s = self.input_size
        if crop is None or crop.size == 0:
            crop = np.zeros((s, s, 3), np.uint8)
        if crop.ndim == 2:
            crop = np.repeat(crop.reshape(crop.shape[0], crop.shape[1], 1), 3, axis=2)
        x = cv2.resize(crop, (s, s), interpolation=cv2.INTER_AREA if min(crop.shape[:2]) > s else cv2.INTER_LINEAR)
        x = x[..., ::-1].astype(np.float32) / 255.0
        return ((x - IMAGENET_MEAN) / IMAGENET_STD).transpose(2, 0, 1)

    def _cnn(self, crops: list) -> np.ndarray:
        import torch
        out = []
        for i in range(0, len(crops), self.max_batch):
            x = torch.from_numpy(np.stack([self._prep(c) for c in crops[i:i + self.max_batch]]))
            x = x.to(self.device, non_blocking=True)
            if self._half:
                x = x.half()
            x = torch.cat([x, torch.flip(x, dims=[3])])            # spoguļattēla vidējošana
            f = self._trunk(x).float()
            f = f.clamp(min=1e-6).pow(3.0).mean(dim=(2, 3)).pow(1.0 / 3.0)   # GeM, p = 3
            n = f.shape[0] // 2
            f = torch.nn.functional.normalize(f[:n] + f[n:], dim=1)
            out.append(f.cpu().numpy())
        return np.concatenate(out).astype(np.float32)

    def embed(self, crops: list) -> tuple[np.ndarray, str]:
        """(N, D) L2 normētas iezīmes un to veids. Nekad nemet izņēmumu dēļ CNN kļūdām."""
        t0 = time.perf_counter()
        crops = list(crops)
        if not crops:
            return np.zeros((0, self.dim), np.float32), self.kind
        if self.state == "ready":
            try:
                import torch
                with self._lock, torch.inference_mode():
                    v = self._cnn(crops)
                self._acc(t0)
                return v, self.kind
            except Exception as e:  # pragma: no cover – piem. GPU atmiņa
                log.warning("ReID CNN kļūda (%s) – rokām veidotas iezīmes", e)
        v = np.stack([handcrafted_embedding(c) for c in crops]).astype(np.float32)
        self._acc(t0)
        return v, HANDCRAFTED_KIND

    def _acc(self, t0):
        self.calls += 1
        self.total_ms += (time.perf_counter() - t0) * 1000

    def info(self) -> dict:
        return {"backbone": self.backbone, "state": self.state, "kind": self.kind, "device": self.device,
                "error": self.error, "calls": self.calls,
                "mean_ms": round(self.total_ms / self.calls, 2) if self.calls else None}


# =====================================================================================
# Novērojumi un indekss
# =====================================================================================
@dataclass
class Observation:
    uid: str
    camera_id: str
    track_id: int
    ts: float
    plate_key: str | None = None
    plate_conf: float = 0.0
    category: str | None = None
    category_conf: float = 0.0
    heavy_prob: float = 0.0
    dims_ok: bool = False
    colour: str | None = None
    colour_conf: float = 0.0
    body: str | None = None
    body_conf: float = 0.0
    length_m: float | None = None
    width_m: float | None = None
    height_m: float | None = None
    emb: np.ndarray | None = None
    emb_kind: str | None = None
    emb_expires_at: float | None = None
    evidence: str | None = None
    passage_id: int | None = None
    expires_at: float = 0.0
    id: int | None = None
    extra: dict = field(default_factory=dict)

    def public(self) -> dict:
        """Operatoram rādāmie dati – bez numura pseidonīma un iezīmju vektora."""
        return {"uid": self.uid, "camera_id": self.camera_id, "track_id": self.track_id, "ts": self.ts,
                "plate_read": bool(self.plate_key), "plate_conf": round(self.plate_conf or 0.0, 3),
                "category": self.category, "category_conf": round(self.category_conf or 0.0, 3),
                "heavy_prob": round(self.heavy_prob or 0.0, 3), "dims_ok": bool(self.dims_ok),
                "colour": self.colour, "colour_conf": round(self.colour_conf or 0.0, 3),
                "body": self.body, "body_conf": round(self.body_conf or 0.0, 3),
                "length_m": self.length_m, "width_m": self.width_m, "height_m": self.height_m,
                "has_image": bool(self.evidence), "emb_kind": self.emb_kind if self.emb is not None else None}


SCHEMA = """
CREATE TABLE IF NOT EXISTS vehicle_observations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  uid TEXT UNIQUE NOT NULL,
  camera_id TEXT NOT NULL, track_id INTEGER, ts REAL NOT NULL, passage_id INTEGER,
  plate_key TEXT, plate_conf REAL,
  category TEXT, category_conf REAL, heavy_prob REAL, dims_ok INTEGER,
  colour TEXT, colour_conf REAL, body TEXT, body_conf REAL,
  length_m REAL, width_m REAL, height_m REAL,
  emb BLOB, emb_kind TEXT, emb_expires_at REAL, evidence TEXT,
  expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_vo_plate ON vehicle_observations(plate_key, ts);
CREATE INDEX IF NOT EXISTS ix_vo_cam ON vehicle_observations(camera_id, ts);
CREATE INDEX IF NOT EXISTS ix_vo_exp ON vehicle_observations(expires_at);
"""

_COLS = ("uid", "camera_id", "track_id", "ts", "passage_id", "plate_key", "plate_conf", "category",
         "category_conf", "heavy_prob", "dims_ok", "colour", "colour_conf", "body", "body_conf",
         "length_m", "width_m", "height_m", "emb", "emb_kind", "emb_expires_at", "evidence", "expires_at")


def _emb_to_blob(v: np.ndarray | None) -> bytes | None:
    return None if v is None else np.asarray(v, np.float16).tobytes()


def _blob_to_emb(b) -> np.ndarray | None:
    if not b:
        return None
    return l2n(np.frombuffer(b, np.float16).astype(np.float32))


def _row_to_obs(r: dict) -> Observation:
    return Observation(uid=r["uid"], camera_id=r["camera_id"], track_id=r.get("track_id") or 0, ts=r["ts"],
                       plate_key=r.get("plate_key"), plate_conf=r.get("plate_conf") or 0.0,
                       category=r.get("category"), category_conf=r.get("category_conf") or 0.0,
                       heavy_prob=r.get("heavy_prob") or 0.0, dims_ok=bool(r.get("dims_ok")),
                       colour=r.get("colour"), colour_conf=r.get("colour_conf") or 0.0,
                       body=r.get("body"), body_conf=r.get("body_conf") or 0.0,
                       length_m=r.get("length_m"), width_m=r.get("width_m"), height_m=r.get("height_m"),
                       emb=_blob_to_emb(r.get("emb")), emb_kind=r.get("emb_kind"),
                       emb_expires_at=r.get("emb_expires_at"), evidence=r.get("evidence"),
                       passage_id=r.get("passage_id"), expires_at=r["expires_at"], id=r.get("id"))


class VehicleIndex:
    """Novērojumu indekss: atmiņas gredzens katrai kamerai + SQLite tabula (radar.db)."""

    def __init__(self, db, ring_size: int = 3000, per_plate: int = 12):
        self.db = db
        self.ring_size = int(max(100, ring_size))
        self.per_plate = per_plate
        self._rings: dict[str, deque] = {}
        self._by_uid: dict[str, Observation] = {}
        self._by_plate: dict[str, deque] = {}
        self._lock = threading.RLock()
        with db.lock:
            db.conn.executescript(SCHEMA)
            db.conn.commit()

    # ---------------------------------------------------------------- rakstīšana
    def add(self, o: Observation) -> int | None:
        vals = {c: getattr(o, c) for c in _COLS}
        vals["emb"] = _emb_to_blob(o.emb)
        vals["dims_ok"] = int(bool(o.dims_ok))
        try:
            o.id = self.db.x(f"INSERT OR REPLACE INTO vehicle_observations ({','.join(_COLS)}) "
                             f"VALUES ({','.join('?' * len(_COLS))})", [vals[c] for c in _COLS])
        except Exception as e:
            log.warning("ReID ieraksts: %s", e)
        self._remember(o)
        return o.id

    def _remember(self, o: Observation):
        with self._lock:
            ring = self._rings.setdefault(o.camera_id, deque())
            ring.append(o)
            self._by_uid[o.uid] = o
            if o.plate_key:
                self._by_plate.setdefault(o.plate_key, deque(maxlen=self.per_plate)).append(o)
            while len(ring) > self.ring_size:
                old = ring.popleft()
                self._by_uid.pop(old.uid, None)

    def update_passage(self, uid: str, passage_id: int | None):
        if passage_id is None:
            return
        o = self.get(uid)
        if o is not None:
            o.passage_id = passage_id
        self.db.x("UPDATE vehicle_observations SET passage_id=? WHERE uid=?", (passage_id, uid))

    # ---------------------------------------------------------------- lasīšana
    def get(self, uid: str) -> Observation | None:
        with self._lock:
            o = self._by_uid.get(uid)
        if o is not None:
            return o
        r = self.db.q("SELECT * FROM vehicle_observations WHERE uid=?", (uid,))
        return _row_to_obs(r[0]) if r else None

    def by_plate(self, plate_key: str, since: float) -> list[Observation]:
        if not plate_key:
            return []
        with self._lock:
            mem = [o for o in self._by_plate.get(plate_key, ()) if o.ts >= since]
        if mem:
            return mem
        rows = self.db.q("SELECT * FROM vehicle_observations WHERE plate_key=? AND ts>=? ORDER BY ts DESC LIMIT ?",
                         (plate_key, since, self.per_plate))
        return [_row_to_obs(r) for r in rows]

    def window(self, camera_id: str, t_from: float, t_to: float, limit: int = 500) -> list[Observation]:
        with self._lock:
            ring = self._rings.get(camera_id)
            mem = [o for o in ring if t_from <= o.ts <= t_to] if ring else []
            covered = bool(ring) and ring[0].ts <= t_from
        if covered:
            return mem[-limit:]
        rows = self.db.q("SELECT * FROM vehicle_observations WHERE camera_id=? AND ts BETWEEN ? AND ? "
                         "ORDER BY ts DESC LIMIT ?", (camera_id, t_from, t_to, limit))
        return [self._by_uid.get(r["uid"]) or _row_to_obs(r) for r in rows]

    def load(self, now: float | None = None, hours: float = 24.0):
        """Startējot ielādē neizbeigušos novērojumus atmiņā."""
        now = now or time.time()
        try:
            rows = self.db.q("SELECT * FROM vehicle_observations WHERE expires_at>? AND ts>? ORDER BY ts",
                             (now, now - hours * 3600))
        except Exception as e:  # pragma: no cover
            log.warning("ReID ielāde: %s", e)
            return 0
        for r in rows:
            self._remember(_row_to_obs(r))
        return len(rows)

    def purge(self, now: float | None = None) -> list[str]:
        """Dzēš izbeigušos ierakstus; iezīmju vektorus un izgriezumus dzēš ātrāk.
        Atgriež dzēšamo attēlu ceļus."""
        now = now or time.time()
        files = [r["evidence"] for r in self.db.q(
            "SELECT evidence FROM vehicle_observations WHERE evidence IS NOT NULL AND "
            "(expires_at<? OR emb_expires_at<?)", (now, now))]
        self.db.x("DELETE FROM vehicle_observations WHERE expires_at<?", (now,))
        self.db.x("UPDATE vehicle_observations SET emb=NULL, evidence=NULL WHERE emb_expires_at<? AND "
                  "(emb IS NOT NULL OR evidence IS NOT NULL)", (now,))
        with self._lock:
            for cid, ring in self._rings.items():
                keep = deque(o for o in ring if o.expires_at >= now)
                for o in ring:
                    if o.expires_at < now:
                        self._by_uid.pop(o.uid, None)
                    elif o.emb_expires_at is not None and o.emb_expires_at < now:
                        o.emb, o.evidence = None, None
                self._rings[cid] = keep
            for k in list(self._by_plate):
                dq = deque((o for o in self._by_plate[k] if o.expires_at >= now), maxlen=self.per_plate)
                if dq:
                    self._by_plate[k] = dq
                else:
                    del self._by_plate[k]
        return files

    def stats(self) -> dict:
        with self._lock:
            mem = {k: len(v) for k, v in self._rings.items()}
        try:
            n = self.db.q("SELECT COUNT(*) n, SUM(emb IS NOT NULL) e FROM vehicle_observations")[0]
        except Exception:  # pragma: no cover
            n = {"n": None, "e": None}
        return {"in_memory": mem, "stored": n["n"], "with_embedding": n["e"] or 0}


# =====================================================================================
# (a) Numuru klonu noteikšana
# =====================================================================================
def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371.0088 * math.asin(min(1.0, math.sqrt(h)))


def appearance_similarity(a: Observation, b: Observation) -> float | None:
    if a.emb is None or b.emb is None or a.emb_kind != b.emb_kind:
        return None
    return cosine(a.emb, b.emb)


def assess_clone(a: Observation, b: Observation, locations: dict | None = None,
                 cfg: dict | None = None) -> dict | None:
    """Vai divi novērojumi ar vienu un to pašu numura pseidonīmu var būt viens TL?
    Atgriež {'reasons', 'strong', 'similarity', ...}, ja ir pretrunas, citādi None.
    Stipri iemesli: neiespējams pārvietošanās ātrums; droši atšķirīga kategoriju grupa.
    Krāsas pretruna ir pietiekama tikai kopā ar izskata atšķirību. Izskats viens pats – nekad."""
    c = {**REID_DEFAULTS["clone"], **(cfg or {})}
    if not a.plate_key or a.plate_key != b.plate_key or a.uid == b.uid:
        return None
    if min(a.plate_conf or 0.0, b.plate_conf or 0.0) < c["min_plate_conf"]:
        return None
    dt = abs(a.ts - b.ts)
    same_cam = a.camera_id == b.camera_id
    reasons: list[dict] = []
    strong = False
    # 1) Neiespējams pārvietošanās ātrums starp kamerām
    la, lb = (locations or {}).get(a.camera_id), (locations or {}).get(b.camera_id)
    if not same_cam and la and lb:
        d = haversine_km(la, lb)
        if d >= c["min_distance_km"]:
            v = d / ((dt + c["clock_tolerance_s"]) / 3600.0)
            if v > c["max_travel_kmh"]:
                reasons.append({"code": "impossible_travel", "distance_km": round(d, 2), "dt_s": round(dt, 1),
                                "implied_kmh": round(v)})
                strong = True
    # 2) Droši atšķirīga kategoriju grupa (vieglais / smagais / L)
    ga, gb = category_group(a.category), category_group(b.category)
    if ga and gb and ga != gb and a.dims_ok and b.dims_ok and \
            min(a.category_conf, b.category_conf) >= c["cat_conf"]:
        reasons.append({"code": "category_mismatch", "a": a.category, "b": b.category})
        strong = True
    # 3) Krāsa (tikai droši noteiktas, ne naktī) + izskata atšķirība
    sim = appearance_similarity(a, b)
    fragment = same_cam and dt < c["same_camera_gap_s"]   # iespējams sadalīts celiņš
    colour_bad = (not fragment and a.colour and b.colour and UNKNOWN_COLOUR not in (a.colour, b.colour)
                  and min(a.colour_conf, b.colour_conf) >= c["colour_conf"]
                  and not colours_compatible(a.colour, b.colour))
    if colour_bad:
        reasons.append({"code": "colour_mismatch", "a": a.colour, "b": b.colour})
    app_bad = sim is not None and sim < c["app_low"]
    if app_bad:
        reasons.append({"code": "appearance_dissimilar", "similarity": round(sim, 3)})
    if not (strong or (colour_bad and app_bad)):
        return None
    return {"reasons": reasons, "strong": strong, "similarity": None if sim is None else round(sim, 3),
            "dt_s": round(dt, 1), "same_camera": same_cam}


class CloneDetector:
    """Salīdzina jaunu novērojumu ar iepriekšējiem ar to pašu numura pseidonīmu."""

    def __init__(self, index: VehicleIndex, cfg: dict | None = None):
        self.index = index
        self.cfg = {**REID_DEFAULTS["clone"], **(cfg or {})}
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()

    def check(self, o: Observation, locations: dict | None = None) -> tuple[Observation, dict] | None:
        if not self.cfg.get("enabled", True) or not o.plate_key or o.plate_conf < self.cfg["min_plate_conf"]:
            return None
        since = o.ts - self.cfg["window_hours"] * 3600
        best = None
        for p in self.index.by_plate(o.plate_key, since):
            if p.uid == o.uid:
                continue
            r = assess_clone(o, p, locations, self.cfg)
            if r and (best is None or (r["strong"], len(r["reasons"])) > (best[1]["strong"], len(best[1]["reasons"]))):
                best = (p, r)
        if best is None:
            return None
        with self._lock:
            last = self._last.get(o.plate_key)
            if last is not None and o.ts - last < self.cfg["dedup_hours"] * 3600:
                return None
            self._last[o.plate_key] = o.ts
            if len(self._last) > 20000:   # ierobežots atmiņas apjoms
                cut = o.ts - self.cfg["dedup_hours"] * 3600
                self._last = {k: v for k, v in self._last.items() if v >= cut}
        return best


# =====================================================================================
# (b) Vidējā ātruma posms – kandidāti, ja numurs vienā galā nav nolasāms
# =====================================================================================
def _speed_plausibility(v: float, lo: float, hi: float) -> float:
    if v < lo or v > hi:
        return 0.0
    if 40 <= v <= 160:
        return 1.0
    return 0.5


def section_candidates(index: VehicleIndex, o: Observation, section: dict, cfg: dict | None = None,
                       k: int | None = None) -> list[dict]:
    """Operatora norāde: visticamākie novērojumi posma otrā galā. Rangs = izskats, kategorija,
    krāsa, ticams vidējais ātrums. Nekad netiek izmantots automātiskai lietas izveidei."""
    c = {**REID_DEFAULTS["section"], **(cfg or {})}
    k = int(k or c["top_k"])
    dist_km = float(section.get("distance_m", 0)) / 1000.0
    if dist_km <= 0:
        return []
    lo, hi = float(c["min_kmh"]), float(c["max_kmh"])
    if o.camera_id == section.get("exit_camera"):
        other, t0, t1 = section.get("entry_camera"), o.ts - dist_km / lo * 3600, o.ts - dist_km / hi * 3600
    elif o.camera_id == section.get("entry_camera"):
        other, t0, t1 = section.get("exit_camera"), o.ts + dist_km / hi * 3600, o.ts + dist_km / lo * 3600
    else:
        return []
    if not other:
        return []
    out = []
    for p in index.window(other, t0, t1):
        # abos galos droši nolasīti dažādi numuri – cits TL
        if o.plate_key and p.plate_key and o.plate_key != p.plate_key and \
                min(o.plate_conf, p.plate_conf) >= 0.85:
            continue
        dt_h = abs(o.ts - p.ts) / 3600.0
        v = dist_km / max(dt_h, 1e-6)
        sim = appearance_similarity(o, p)
        app = 0.5 if sim is None else float(np.clip((sim - 0.3) / 0.6, 0.0, 1.0))
        ga, gb = category_group(o.category), category_group(p.category)
        if ga and gb:
            cat = 1.0 if ga == gb else (0.05 if min(o.category_conf, p.category_conf) >= 0.85 else 0.4)
        else:
            cat = 0.5
        if o.colour and p.colour and UNKNOWN_COLOUR not in (o.colour, p.colour):
            if colours_compatible(o.colour, p.colour):
                col = 1.0
            else:
                col = 0.15 if min(o.colour_conf, p.colour_conf) >= 0.6 else 0.5
        else:
            col = 0.5
        sp = _speed_plausibility(v, lo, hi)
        same_plate = bool(o.plate_key and p.plate_key == o.plate_key)
        score = 0.5 * app + 0.2 * cat + 0.15 * col + 0.15 * sp + (0.5 if same_plate else 0.0)
        out.append({**p.public(), "similarity": None if sim is None else round(sim, 3),
                    "implied_kmh": round(v, 1), "score": round(min(score, 1.5), 3),
                    "same_plate": same_plate, "hint_only": True})
    out.sort(key=lambda d: -d["score"])
    return out[:k]


# =====================================================================================
# Vienīgās instances
# =====================================================================================
_EMB: Embedder | None = None
_EMB_LOCK = threading.Lock()


def get_embedder(cfg: dict | None = None) -> Embedder:
    global _EMB
    with _EMB_LOCK:
        if _EMB is None:
            c = {**REID_DEFAULTS, **(cfg or {})}
            _EMB = Embedder(c["backbone"], c["device"], c["weights_path"], c["allow_download"],
                            c["input_size"], c["max_batch"])
        return _EMB


def get_index(svc, cfg: dict | None = None) -> VehicleIndex:
    idx = getattr(svc, "_vehicle_index", None)
    if idx is None:
        with _EMB_LOCK:
            idx = getattr(svc, "_vehicle_index", None)
            if idx is None:
                c = {**REID_DEFAULTS, **(cfg or {})}
                idx = VehicleIndex(svc.db, int(c["ring_size"]))
                priv = (getattr(svc, "cfg", {}) or {}).get("privacy", {})
                idx.load(hours=float(c.get("retention_hours") or priv.get("passage_retention_hours", 24)))
                svc._vehicle_index = idx
    return idx
