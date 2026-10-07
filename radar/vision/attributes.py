"""Transportlīdzekļa pilns apraksts, kā to sniegtu amatpersona: fiziskie izmēri ar
nenoteiktību, ES kategorija (L, M1, N1, M2/M3, N2, N3, N+O), virsbūves tips, krāsa.

Aprēķina VIENREIZ celiņa noslēgumā (labākais kadrs + celiņa rāmju vēsture), nevis katrā kadrā.

Ģeometrija
  • Kameras modelis P = K[R|t]: no kalibrācijas homogrāfijas (fokuss pašnovērtēts ar Zhang
    ierobežojumiem r1·r2 = 0, |r1| = |r2|; galvenais punkts – attēla centrs) vai no tiešiem
    parametriem calibration.camera {focal_px, tilt_deg, roll_deg, height_m}.
  • Forma – divu kastu siluets (virsbūve + salons) ar kursu no trajektorijas. L, W, H un
    pozīcijas katrā kadrā atrod ar Levenberga–Marquardta metodi, salīdzinot projicēto
    siluetu ar detektora rāmjiem vairākos kadros (mainīgais skata leņķis atdala garumu
    no augstuma).
  • Nenoteiktība: Jakobiāna kovariācija × atlikumu mērogs ⊕ fokusa nenoteiktība ⊕ formas
    modeļa sistemātiskā kļūda. Ja dati izmēru nenosaka (dominē apriorais sadalījums),
    izmērs atzīmēts kā "nav izmērīts" un kategorijas lēmumā netiek izmantots.

Tiesiskais princips (in dubio pro reo): kategorija drīkst padarīt atļauto ātrumu stingrāku
(smagais TL) tikai ar augstu ticamību UN izmērītiem izmēriem; šaubu gadījumā – vieglākā klase.
"""
from __future__ import annotations

import json
import logging
import math
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger("radar.attributes")

MODEL_VERSION = "va-1.0"

# ---------------------------------------------------------------------------
# Vārdnīcas (kodi ir latviski – tos glabā lietās; tulkojumi – UI pusē)

CATEGORIES = ("L", "M1", "N1", "M2/M3", "N2", "N3", "N+O")
HEAVY_CATS = frozenset({"M2/M3", "N2", "N3", "N+O"})      # > 3,5 t vai autobuss (ne ierobežojuma klase!)
COLOURS = ("balta", "melna", "pelēka", "sudraba", "sarkana", "zila", "zaļa", "dzeltena",
           "oranža", "brūna", "bēša", "violeta")
UNKNOWN_COLOUR = "nenosakāma"
BODY_TYPES = ("motorcycle", "hatchback", "sedan", "estate", "suv", "pickup", "van", "minibus",
              "bus", "rigid_truck", "tractor", "semi_trailer")
LAW_HEAVY = frozenset({"truck", "bus"})

# Kategoriju izmēri (vidējais, σ) metros: garums, platums (ar spoguļiem, kā redz detektora
# rāmis), augstums. Avoti: ES Regula 1230/2012 un 2015/719 (maks. 2,55 m, 4 m, 16,5/18,75 m),
# tipisko modeļu tehniskie dati.
CAT_DIMS = {
    "L":     ((2.10, 0.40), (0.85, 0.25), (1.30, 0.25)),
    "M1":    ((4.45, 0.45), (1.92, 0.12), (1.55, 0.17)),
    "N1":    ((5.50, 0.95), (2.08, 0.14), (2.25, 0.45)),
    "M2/M3": ((11.0, 2.80), (2.62, 0.12), (3.10, 0.35)),
    "N2":    ((7.80, 1.50), (2.55, 0.15), (3.30, 0.40)),
    "N3":    ((10.0, 2.20), (2.65, 0.12), (3.65, 0.35)),
    "N+O":   ((16.0, 1.60), (2.68, 0.12), (3.95, 0.18)),
}
# Latvijas autoceļu plūsmas sastāvs (aptuvens apriorais sadalījums; konfigurējams)
CAT_PRIOR = {"L": 0.01, "M1": 0.78, "N1": 0.11, "M2/M3": 0.015, "N2": 0.025, "N3": 0.03,
             "N+O": 0.03}
# P(COCO klase | kategorija) – YOLO/COCO tipiskās sajaukšanas
COCO_LIK = {
    "L":     {"motorcycle": 0.90, "car": 0.04, "truck": 0.03, "bus": 0.03},
    "M1":    {"car": 0.93, "truck": 0.05, "bus": 0.01, "motorcycle": 0.01},
    "N1":    {"car": 0.45, "truck": 0.50, "bus": 0.04, "motorcycle": 0.01},
    "M2/M3": {"bus": 0.80, "truck": 0.14, "car": 0.05, "motorcycle": 0.01},
    "N2":    {"truck": 0.85, "bus": 0.07, "car": 0.07, "motorcycle": 0.01},
    "N3":    {"truck": 0.90, "bus": 0.07, "car": 0.02, "motorcycle": 0.01},
    "N+O":   {"truck": 0.92, "bus": 0.05, "car": 0.02, "motorcycle": 0.01},
}
# Virsbūves tipi: kategorija, iekškategorijas apriorā varbūtība, izmēri (L, W, H)
BODY_MODEL = {
    "motorcycle":   ("L", 1.0, ((2.10, 0.40), (0.85, 0.25), (1.30, 0.25))),
    "hatchback":    ("M1", 0.30, ((4.10, 0.30), (1.90, 0.10), (1.48, 0.09))),
    "sedan":        ("M1", 0.25, ((4.75, 0.30), (1.94, 0.09), (1.45, 0.07))),
    "estate":       ("M1", 0.20, ((4.75, 0.30), (1.94, 0.09), (1.50, 0.08))),
    "suv":          ("M1", 0.25, ((4.60, 0.40), (1.98, 0.10), (1.70, 0.10))),
    "pickup":       ("N1", 0.15, ((5.35, 0.30), (2.02, 0.09), (1.82, 0.08))),
    "van":          ("N1", 0.85, ((5.40, 1.00), (2.10, 0.13), (2.35, 0.40))),
    "minibus":      ("M2/M3", 0.30, ((7.00, 0.80), (2.20, 0.15), (2.70, 0.30))),
    "bus":          ("M2/M3", 0.70, ((12.0, 2.50), (2.63, 0.10), (3.15, 0.30))),
    "rigid_truck":  ("N2|N3", 0.60, ((9.00, 2.50), (2.62, 0.13), (3.50, 0.40))),
    "tractor":      ("N3", 0.40, ((6.20, 0.50), (2.65, 0.10), (3.80, 0.25))),
    "semi_trailer": ("N+O", 1.0, ((16.0, 1.50), (2.68, 0.12), (3.95, 0.15))),
}
_UNIFORM = (1 / 20.0, 1 / 3.0, 1 / 4.5)   # robustuma "grīda" (L, W, H)

DEFAULTS = {
    "enabled": True,
    "max_frames": 8,              # cik celiņa rāmjus izmanto izmēru novērtējumā
    "min_conf": 0.75,             # kategorijas ticamība, lai to izmantotu vieglākai klasei
    "heavy_min_conf": 0.90,       # smagā TL (stingrāka ierobežojuma) slieksnis
    "lenient_on_doubt": True,     # COCO "truck/bus", bet izmēri liecina par vieglo → vieglā
    "shape_sys_rel": 0.04,        # formas modeļa sistemātiskā relatīvā kļūda
    "focal_rel_sigma": None,      # ja zināms (piem. no kalibrēšanas studijas)
    "body_model": None,           # ONNX virsbūves klasifikators (neobligāts)
    "make_model": None,           # ONNX markas klasifikators (neobligāts)
}


# ===========================================================================
# Kameras modelis

@dataclass
class CameraModel:
    """Caurumkameras modelis; pasaules koordinātas – ceļa plakne (X, Y metros), Z uz augšu
    (uz kameras pusi)."""
    K: np.ndarray
    R: np.ndarray
    t: np.ndarray
    size: tuple[int, int]
    source: str
    focal_rel_sigma: float = 0.05
    reproj_px: float = 0.0

    def __post_init__(self):
        self.P = self.K @ np.hstack([self.R, self.t.reshape(3, 1)])
        G = self.P[:, [0, 1, 3]]
        self.G = G / G[2, 2] if abs(G[2, 2]) > 1e-12 else G
        try:
            self.Ginv = np.linalg.inv(self.G)
        except np.linalg.LinAlgError:
            self.Ginv = None

    @property
    def focal_px(self) -> float:
        return float(self.K[0, 0])

    @property
    def centre(self) -> np.ndarray:
        return -self.R.T @ self.t

    @property
    def height_m(self) -> float:
        return float(self.centre[2])

    @property
    def tilt_deg(self) -> float:
        ax = self.R[2] / np.linalg.norm(self.R[2])
        return math.degrees(math.asin(float(np.clip(-ax[2], -1, 1))))

    @property
    def roll_deg(self) -> float:
        ax = self.R[0] / np.linalg.norm(self.R[0])
        return math.degrees(math.asin(float(np.clip(ax[2], -1, 1))))

    def project(self, X: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        X = np.asarray(X, dtype=np.float64).reshape(-1, 3)
        p = np.hstack([X, np.ones((len(X), 1))]) @ self.P.T
        z = p[:, 2]
        return p[:, :2] / np.where(np.abs(z) < 1e-9, 1e-9, z)[:, None], z

    def to_ground(self, uv) -> np.ndarray:
        p = np.asarray(uv, dtype=np.float64).reshape(-1, 1, 2)
        return cv2.perspectiveTransform(p, self.Ginv).reshape(-1, 2)

    def info(self) -> dict:
        return {"source": self.source, "focal_px": round(self.focal_px, 1),
                "focal_rel_sigma": round(self.focal_rel_sigma, 3),
                "height_m": round(self.height_m, 2), "tilt_deg": round(self.tilt_deg, 2),
                "roll_deg": round(self.roll_deg, 2), "reproj_px": round(self.reproj_px, 2)}


def camera_from_params(focal_px: float, tilt_deg: float, height_m: float, size: tuple[int, int],
                       roll_deg: float = 0.0, image_width: float | None = None,
                       rel_sigma: float = 0.03) -> CameraModel:
    """Kamera augstumā height_m virs (0,0), skatās +Y virzienā, noliekta par tilt_deg uz leju."""
    w, h = size
    f = float(focal_px) * (w / float(image_width) if image_width else 1.0)
    th, ph = math.radians(tilt_deg), math.radians(roll_deg)
    zc = np.array([0.0, math.cos(th), -math.sin(th)])
    xc = np.array([1.0, 0.0, 0.0])
    yc = np.cross(zc, xc)
    Rz = np.array([[math.cos(ph), -math.sin(ph), 0], [math.sin(ph), math.cos(ph), 0], [0, 0, 1]])
    R = Rz @ np.vstack([xc, yc, zc])
    C = np.array([0.0, 0.0, float(height_m)])
    K = np.array([[f, 0, w / 2.0], [0, f, h / 2.0], [0, 0, 1]])
    return CameraModel(K, R, -R @ C, (w, h), "params", rel_sigma)


def _focal_residuals(A: np.ndarray, fns: np.ndarray) -> np.ndarray:
    """Mērogneatkarīgi Zhang ierobežojumi katram f/D: [cos∠(r1, r2), ln(|r1|/|r2|)] → (N, 2)."""
    fns = np.asarray(fns, dtype=np.float64).reshape(-1, 1)
    m1 = np.concatenate([A[None, :2, 0] / fns, np.full_like(fns, A[2, 0])], axis=1)
    m2 = np.concatenate([A[None, :2, 1] / fns, np.full_like(fns, A[2, 1])], axis=1)
    n1, n2 = np.linalg.norm(m1, axis=1), np.linalg.norm(m2, axis=1)
    return np.column_stack([np.sum(m1 * m2, axis=1) / (n1 * n2), np.log(n1 / n2)])


def _solve_focal(A: np.ndarray, eps_floor: float = 0.02) -> tuple[float, float] | None:
    """Fokuss (f/D) no homogrāfijas ar 1-D meklēšanu ln(f) telpā (stabils arī deģenerētos
    gadījumos, piem. tīrs slīpums bez pagrieziena). σ_rel = punktu nesaskaņotība / jutība."""
    A = A / np.linalg.norm(A)
    lo, hi = math.log(0.2), math.log(40.0)
    grid = np.linspace(lo, hi, 321)
    for _ in range(3):   # rupjš → smalks režģis
        cost = np.sum(_focal_residuals(A, np.exp(grid)) ** 2, axis=1)
        i = int(np.argmin(cost))
        a, b = grid[max(i - 1, 0)], grid[min(i + 1, len(grid) - 1)]
        grid = np.linspace(a, b, 101)
    fn = float(np.exp(grid[int(np.argmin(np.sum(_focal_residuals(A, np.exp(grid)) ** 2, axis=1)))]))
    r = _focal_residuals(A, [fn, fn * 1.01, fn / 1.01])
    sens = float(np.linalg.norm(r[1] - r[2]) / (2 * 0.00995))
    if sens < 0.05 or fn <= 0.2 * 1.01 or fn >= 40 / 1.01:
        return None   # fokuss no šīs homogrāfijas nav nosakāms
    eps = max(float(np.linalg.norm(r[0])), eps_floor)
    return fn, float(np.clip(eps / sens, 0.03, 0.5))


def camera_from_homography(H_img2world: np.ndarray, size: tuple[int, int],
                           focal_px: float | None = None, world_pts=None, image_pts=None,
                           rel_sigma: float | None = None) -> CameraModel | None:
    """Kameras modelis no ceļa plaknes homogrāfijas. focal_px=None → pašnovērtējums."""
    w, h = size
    try:
        G = np.linalg.inv(np.asarray(H_img2world, dtype=np.float64))
    except np.linalg.LinAlgError:
        return None
    D = float(max(w, h))
    cx, cy = w / 2.0, h / 2.0
    T = np.array([[1 / D, 0, -cx / D], [0, 1 / D, -cy / D], [0, 0, 1]])
    A = T @ G
    if focal_px:
        fn, rel, src = float(focal_px) / D, (rel_sigma or 0.02), "homography+focal"
    else:
        r = _solve_focal(A)
        if r is None:
            return None
        fn, rel = r
        src = "homography_selfcal"
        if rel_sigma:
            rel = rel_sigma
    if not 0.2 <= fn <= 40:
        return None
    M = np.diag([1 / fn, 1 / fn, 1.0]) @ A
    n1, n2 = np.linalg.norm(M[:, 0]), np.linalg.norm(M[:, 1])
    if n1 < 1e-12 or n2 < 1e-12:
        return None
    lam = 2.0 / (n1 + n2)
    wp = np.asarray(world_pts, dtype=np.float64).reshape(-1, 2) if world_pts is not None else np.zeros((1, 2))
    depth = (M @ np.array([wp[:, 0].mean(), wp[:, 1].mean(), 1.0]))[2] * lam
    if depth < 0:
        lam = -lam
    r1, r2, t = lam * M[:, 0], lam * M[:, 1], lam * M[:, 2]
    U, _, Vt = np.linalg.svd(np.column_stack([r1, r2]), full_matrices=False)
    R12 = U @ Vt
    r1, r2 = R12[:, 0], R12[:, 1]
    r3 = np.cross(r1, r2)
    R = np.column_stack([r1, r2, r3])
    if (-R.T @ t)[2] < 0:   # Z ass uz kameras pusi ("uz augšu")
        R = np.column_stack([r1, r2, -r3])
    K = np.array([[fn * D, 0, cx], [0, fn * D, cy], [0, 0, 1]])
    cam = CameraModel(K, R, t, (w, h), src, rel)
    if not 0.3 <= cam.height_m <= 300:
        return None
    if image_pts is not None and world_pts is not None:
        ip = np.asarray(image_pts, dtype=np.float64).reshape(-1, 2)
        uv, z = cam.project(np.column_stack([wp, np.zeros(len(wp))]))
        if np.any(z <= 0):
            return None
        cam.reproj_px = float(np.mean(np.linalg.norm(uv - ip, axis=1)))
        if cam.reproj_px > 0.03 * D:   # punkti nav saderīgi ar caurumkameru → neuzticams
            return None
        cam.focal_rel_sigma = min(0.5, math.hypot(cam.focal_rel_sigma, 3 * cam.reproj_px / D))
    return cam


_CAM_CACHE: dict = {}
_CAM_LOCK = threading.Lock()


def camera_for(calib, size: tuple[int, int], params: dict | None = None,
               focal_rel_sigma: float | None = None) -> CameraModel | None:
    """Labākais pieejamais kameras modelis (kešots – kalibrācija starp celiņiem nemainās).
    1) kalibrācijas homogrāfija + zināms fokuss; 2) tikai parametri; 3) homogrāfija ar
    pašnovērtētu fokusu. None → izmērus var novērtēt tikai aptuveni (pēdas platums)."""
    pr = params if params is not None else (getattr(calib, "camera", None) if calib is not None else None)
    key = (None if calib is None else np.asarray(calib.H).tobytes(), tuple(size),
           repr(sorted(pr.items())) if isinstance(pr, dict) else None, focal_rel_sigma)
    with _CAM_LOCK:
        if key in _CAM_CACHE:
            return _CAM_CACHE[key]
    cam = _camera_for(calib, size, pr, focal_rel_sigma)
    with _CAM_LOCK:
        if len(_CAM_CACHE) > 64:
            _CAM_CACHE.clear()
        _CAM_CACHE[key] = cam
    return cam


def camera_params_from_config(cal: dict | None) -> dict | None:
    """Kameras parametri no kameras konfigurācijas 'calibration' bloka. Atbalsta gan rokām
    ievadītu {focal_px, tilt_deg, roll_deg, height_m, image_width}, gan kalibrācijas studijas
    rezultātu ('camera' + 'frame_size'; focal_sigma_px → fokusa relatīvā nenoteiktība)."""
    if not isinstance(cal, dict):
        return None
    cam = cal.get("camera")
    if not isinstance(cam, dict) or not cam.get("focal_px"):
        return None
    out = dict(cam)
    if not out.get("image_width"):
        fs = cal.get("frame_size")
        try:
            if fs and len(fs) == 2 and float(fs[0]) > 0:
                out["image_width"] = float(fs[0])
        except (TypeError, ValueError):
            pass
    return out


def _camera_for(calib, size, params, focal_rel_sigma):
    params = params if params is not None else (getattr(calib, "camera", None) if calib is not None else None)
    params = params if isinstance(params, dict) else None
    try:
        f = float(params["focal_px"]) if params and params.get("focal_px") else None
        if f and params.get("image_width"):
            f *= size[0] / float(params["image_width"])
        if f and focal_rel_sigma is None and params.get("focal_sigma_px"):
            focal_rel_sigma = float(np.clip(float(params["focal_sigma_px"]) / float(params["focal_px"]), 0.01, 0.5))
    except (TypeError, ValueError, ZeroDivisionError):
        f = None
    if calib is not None:
        cam = camera_from_homography(calib.H, size, f, calib.world_m, calib.image_px,
                                     rel_sigma=focal_rel_sigma)
        if cam is not None:
            return cam
    if params and f and params.get("tilt_deg") is not None and params.get("height_m"):
        try:
            return camera_from_params(f, float(params["tilt_deg"]), float(params["height_m"]), size,
                                      float(params.get("roll_deg") or 0.0))
        except (TypeError, ValueError):
            return None
    return None


# ===========================================================================
# Izmēri: divu kastu silueta pielāgošana vairākos kadros

# Daļas: (l0, l1, platuma daļa, z0, z1) – garums no aizmugures (-0.5) līdz priekšai (+0.5)
SHAPES = {
    "car": ((-0.5, 0.5, 1.0, 0.0, 0.58), (-0.33, 0.22, 0.84, 0.58, 1.0)),
    "van": ((-0.5, 0.5, 1.0, 0.0, 0.50), (-0.5, 0.32, 0.95, 0.50, 1.0)),
    "box": ((-0.5, 0.5, 1.0, 0.0, 1.0),),
}
FIT_PRIOR = {  # L, σ, W, σ, H, σ – plaši (lai dati, nevis pieņēmums, nosaka rezultātu)
    "car": (4.6, 1.8, 1.95, 0.45, 1.6, 0.6),
    "truck": (8.0, 5.0, 2.4, 0.5, 2.9, 1.0),
    "bus": (11.0, 4.0, 2.6, 0.35, 3.1, 0.6),
    "motorcycle": (2.1, 0.6, 0.85, 0.3, 1.3, 0.4),
}
MEASURED_FRAC = 0.5   # "izmērīts", ja σ < 0,5 × apriorā σ (dati, nevis pieņēmums)
_LO = np.array([0.8, 0.4, 0.5])
_HI = np.array([25.0, 3.4, 4.8])


def _unit_corners(shape: str) -> np.ndarray:
    pts = []
    for l0, l1, wf, z0, z1 in SHAPES[shape]:
        for lf in (l0, l1):
            for s in (-0.5, 0.5):
                for zf in (z0, z1):
                    pts.append((lf, s * wf, zf))
    return np.asarray(pts, dtype=np.float64)


@dataclass
class Dimensions:
    length_m: float | None = None
    width_m: float | None = None
    height_m: float | None = None
    sigma: dict = field(default_factory=dict)        # {"length": σ, ...}
    measured: dict = field(default_factory=dict)     # {"length": bool, ...}
    method: str = "none"
    frames: int = 0
    rms_px: float | None = None
    shape: str | None = None
    heading_assumed: bool = False
    camera: dict | None = None

    def get(self, k: str):
        return {"length": self.length_m, "width": self.width_m, "height": self.height_m}[k]

    def as_dict(self) -> dict:
        r = lambda v, n=2: None if v is None else round(float(v), n)  # noqa: E731
        return {"length_m": r(self.length_m), "width_m": r(self.width_m), "height_m": r(self.height_m),
                "sigma_m": {k: r(v) for k, v in self.sigma.items()}, "measured": dict(self.measured),
                "method": self.method, "frames": self.frames, "rms_px": r(self.rms_px, 1),
                "shape": self.shape, "heading_assumed": self.heading_assumed, "camera": self.camera}


class _Fitter:
    """Vektorizēts LM: parametri [L, W, H, c0x, c0y, …]; atlikumi – rāmju malas / σ + apriorie."""

    def __init__(self, cam: CameraModel, boxes: np.ndarray, heading: np.ndarray, shape: str,
                 prior: tuple):
        self.P = cam.P
        self.obs = boxes                                  # (n, 4)
        self.n = len(boxes)
        self.d = heading / np.linalg.norm(heading)
        self.nv = np.array([-self.d[1], self.d[0]])
        self.U = _unit_corners(shape)
        sz = np.maximum(boxes[:, 2] - boxes[:, 0], boxes[:, 3] - boxes[:, 1])
        self.sig = (1.5 + 0.025 * sz)[:, None]            # detektora rāmja malas troksnis, px
        self.prior = np.array(prior[0::2]), np.array(prior[1::2])

    def residuals(self, prm: np.ndarray) -> np.ndarray:
        """prm (B, 3+2n) → (B, 4n+3)."""
        B, n, U = prm.shape[0], self.n, self.U
        L, W, Hh = prm[:, 0], prm[:, 1], prm[:, 2]
        C = prm[:, 3:].reshape(B, n, 2)
        off = (U[None, :, 0, None] * L[:, None, None]) * self.d + (U[None, :, 1, None] * W[:, None, None]) * self.nv
        XY = C[:, :, None, :] + off[:, None, :, :]                       # (B,n,K,2)
        Z = np.broadcast_to((U[None, :, 2] * Hh[:, None])[:, None, :], XY.shape[:3])
        X = np.concatenate([XY, Z[..., None], np.ones(XY.shape[:3] + (1,))], axis=-1)
        p = X @ self.P.T
        z = p[..., 2]
        uv = p[..., :2] / np.maximum(z, 1e-6)[..., None]
        box = np.stack([uv[..., 0].min(-1), uv[..., 1].min(-1), uv[..., 0].max(-1), uv[..., 1].max(-1)], -1)
        r = (box - self.obs[None]) / self.sig[None]
        r = np.where((z.min(-1) > 0.5)[..., None], r, 1e3)
        pr = (prm[:, :3] - self.prior[0]) / self.prior[1]
        return np.concatenate([r.reshape(B, -1), pr], axis=1)

    def jacobian(self, p: np.ndarray, r0: np.ndarray, h: float = 1e-3) -> np.ndarray:
        n = self.n
        P = np.repeat(p[None], 5, axis=0)
        for k in range(3):
            P[k, k] += h
        P[3, 3::2] += h
        P[4, 4::2] += h
        R = (self.residuals(P) - r0[None]) / h
        J = np.zeros((len(r0), len(p)))
        J[:, :3] = R[:3].T
        for i in range(n):
            rows = slice(4 * i, 4 * i + 4)
            J[rows, 3 + 2 * i] = R[3, rows]
            J[rows, 4 + 2 * i] = R[4, rows]
        return J

    def solve(self, p0: np.ndarray, iters: int = 30):
        p = p0.copy()
        lo = np.concatenate([_LO, np.full(2 * self.n, -1e5)])
        hi = np.concatenate([_HI, np.full(2 * self.n, 1e5)])
        r = self.residuals(p[None])[0]
        cost = float(r @ r)
        lam = 1e-2
        for _ in range(iters):
            J = self.jacobian(p, r)
            g = J.T @ r
            A = J.T @ J
            improved = False
            while lam < 1e9:
                try:
                    step = np.linalg.solve(A + lam * (np.diag(np.diag(A)) + 1e-9 * np.eye(len(p))), -g)
                except np.linalg.LinAlgError:
                    lam *= 10
                    continue
                pn = np.clip(p + step, lo, hi)
                rn = self.residuals(pn[None])[0]
                cn = float(rn @ rn)
                if cn < cost:
                    rel = (cost - cn) / max(cost, 1e-12)
                    p, r, cost = pn, rn, cn
                    lam = max(lam / 3, 1e-7)
                    improved = True
                    break
                lam *= 4
            if not improved or rel < 1e-6 or np.max(np.abs(step[:3])) < 1e-4:
                break
        J = self.jacobian(p, r)
        m, k = len(r), len(p)
        try:
            cov = np.linalg.inv(J.T @ J + 1e-12 * np.eye(k))
        except np.linalg.LinAlgError:
            cov = np.full((k, k), np.inf)
        obs_r = r[: 4 * self.n]
        chi2_red = float(obs_r @ obs_r) / max(m - k, 1)
        cov *= max(1.0, chi2_red)
        rms_px = float(np.sqrt(np.mean((obs_r.reshape(-1, 4) * self.sig) ** 2)))
        return p, cov, rms_px, cost, J, r


# Detektora rāmju sistemātiskās nobīdes (korelētas starp kadriem, tāpēc nevidējas):
# augšmala (antenas, jumta bagāžnieki), apakšmala (ēna), sānu malas (spoguļi)
BOX_BIAS = {"top": 0.04, "bottom": 0.03, "sides": 0.025}


def _box_bias_sigma(f: _Fitter, J: np.ndarray) -> np.ndarray:
    """Linearizēta izmēru nobīde, ja visi rāmji sistemātiski nobīdīti (L, W, H σ)."""
    hgt = f.obs[:, 3] - f.obs[:, 1]
    wid = f.obs[:, 2] - f.obs[:, 0]
    pats = []
    d = np.zeros_like(f.obs)
    d[:, 1] = -BOX_BIAS["top"] * hgt
    pats.append(d)
    d = np.zeros_like(f.obs)
    d[:, 3] = BOX_BIAS["bottom"] * hgt
    pats.append(d)
    d = np.zeros_like(f.obs)
    d[:, 0], d[:, 2] = -BOX_BIAS["sides"] * wid, BOX_BIAS["sides"] * wid
    pats.append(d)
    var = np.zeros(3)
    for dob in pats:
        dr = np.concatenate([(-dob / f.sig).reshape(-1), np.zeros(J.shape[0] - dob.size)])
        try:
            dp = -np.linalg.lstsq(J, dr, rcond=None)[0]
        except np.linalg.LinAlgError:  # pragma: no cover
            return np.full(3, np.inf)
        var += dp[:3] ** 2
    return np.sqrt(var)


def _heading(ground_pts: np.ndarray) -> tuple[np.ndarray | None, float]:
    """Braukšanas virziens ceļa plaknē (PCA, zīme – pēc laika secības) un nobrauktais ceļš."""
    if ground_pts is None or len(ground_pts) < 3:
        return None, 0.0
    g = np.asarray(ground_pts, dtype=np.float64)
    disp = g[-1] - g[0]
    span = float(np.linalg.norm(disp))
    c = g - g.mean(axis=0)
    _, _, Vt = np.linalg.svd(c, full_matrices=False)
    d = Vt[0]
    if d @ disp < 0:
        d = -d
    return d / np.linalg.norm(d), span


def _select(boxes: list, best_box, size, max_frames: int) -> np.ndarray:
    """Līdz max_frames rāmjiem, vienmērīgi pa celiņu (dažādi skata leņķi) + labākais kadrs."""
    W, H = size
    ok = []
    for b in boxes or []:
        x1, y1, x2, y2 = (float(v) for v in b)
        if x1 > 3 and y1 > 3 and x2 < W - 3 and y2 < H - 3 and (y2 - y1) >= 12 and (x2 - x1) >= 8:
            ok.append((x1, y1, x2, y2))
    if len(ok) > max_frames - 1:
        idx = np.linspace(0, len(ok) - 1, max_frames - 1).round().astype(int)
        ok = [ok[i] for i in sorted(set(idx))]
    if best_box is not None:
        bb = tuple(float(v) for v in best_box)
        if all(np.abs(np.subtract(bb, o)).max() > 0.5 for o in ok):
            ok.append(bb)
    return np.asarray(ok, dtype=np.float64).reshape(-1, 4)


def _perturbed(calib, cam: CameraModel) -> CameraModel | None:
    key = ("pert", np.asarray(calib.H).tobytes(), cam.size, round(cam.focal_px, 3), cam.focal_rel_sigma)
    with _CAM_LOCK:
        if key in _CAM_CACHE:
            return _CAM_CACHE[key]
    c2 = camera_from_homography(calib.H, cam.size, cam.focal_px * (1 + cam.focal_rel_sigma),
                                calib.world_m, calib.image_px)
    with _CAM_LOCK:
        _CAM_CACHE[key] = c2
    return c2


def _fit_once(cam, obs, d, shape, prior):
    f = _Fitter(cam, obs, d, shape, prior)
    gb = cam.to_ground(np.column_stack([(obs[:, 0] + obs[:, 2]) / 2, obs[:, 3]]))
    Cxy = cam.centre[:2]
    s = np.sign((gb - Cxy) @ f.d)
    s[s == 0] = 1
    c0 = gb + (s * prior[0] / 2)[:, None] * f.d
    p0 = np.concatenate([[prior[0], prior[2], prior[4]], c0.reshape(-1)])
    return f, f.solve(p0)


def estimate_dimensions(cam: CameraModel | None, best_box, coco_cls: str = "car", boxes=None,
                        ground_track=None, size=None, max_frames: int = 8,
                        shape_sys_rel: float = 0.04, calib=None) -> Dimensions:
    """Garums/platums/augstums ± σ. boxes – celiņa rāmji (x1,y1,x2,y2) laika secībā;
    ground_track – atsauces punktu pozīcijas ceļa plaknē (kursam)."""
    size = size or (cam.size if cam is not None else None)
    if cam is None or cam.Ginv is None:
        return _footprint_width(calib, best_box, ground_track)
    obs = _select(boxes, best_box, size, max_frames)
    if len(obs) == 0:
        return Dimensions(method="none")
    d, span = _heading(ground_track)
    assumed = d is None or span < 3.0
    if assumed:   # stāvošs TL – pieņemam ceļa asi (kalibrācijas Y ass)
        d = np.array([0.0, 1.0])
    pri = FIT_PRIOR.get(coco_cls, FIT_PRIOR["car"])
    shape = "car" if coco_cls == "car" else "box"
    f, (p, cov, rms, cost, J, r) = _fit_once(cam, obs, d, shape, pri)
    if shape == "car" and p[2] > 1.85:   # augsts – iespējams furgons
        f2, sol2 = _fit_once(cam, obs, d, "van", pri)
        if sol2[3] < cost:
            shape, f, (p, cov, rms, cost, J, r) = "van", f2, sol2
    sig = np.sqrt(np.clip(np.diag(cov)[:3], 0, None))
    # fokusa nenoteiktības ietekme: linearizēta atrisinājuma nobīde, ja f → f·(1+δ)
    sig_f = np.zeros(3)
    if cam.source.startswith("homography") and calib is not None:
        cam2 = _perturbed(calib, cam)
        if cam2 is not None:
            r2 = _Fitter(cam2, obs, d, shape, pri).residuals(p[None])[0]
            try:
                dp = -np.linalg.lstsq(J, r2 - r, rcond=None)[0]
                sig_f = np.abs(dp[:3])
            except np.linalg.LinAlgError:
                sig_f = 0.1 * p[:3]
    elif cam.source == "params":
        sig_f = p[:3] * cam.focal_rel_sigma
    if assumed:
        sig_f = np.hypot(sig_f, 0.15 * p[:3] * np.array([1.0, 1.0, 0.2]))
    sig_b = _box_bias_sigma(f, J)
    total = np.sqrt(sig ** 2 + sig_f ** 2 + sig_b ** 2 + (shape_sys_rel * p[:3]) ** 2)
    keys = ("length", "width", "height")
    at_bound = (p[:3] <= _LO * 1.02) | (p[:3] >= _HI * 0.98)
    measured = {k: bool(np.isfinite(total[i]) and not at_bound[i] and total[i] < MEASURED_FRAC * pri[2 * i + 1])
                for i, k in enumerate(keys)}
    return Dimensions(float(p[0]), float(p[1]), float(p[2]),
                      {k: float(total[i]) for i, k in enumerate(keys)}, measured,
                      "multiview_fit" if len(obs) > 1 else "single_view_fit", len(obs), rms, shape,
                      assumed, cam.info())


def _footprint_width(calib, box, ground_track) -> Dimensions:
    """Bez kameras modeļa: tikai platums no rāmja apakšmalas projekcijas uz ceļa (aptuveni)."""
    if calib is None or box is None:
        return Dimensions(method="none")
    x1, y1, x2, y2 = (float(v) for v in box)
    a, b = calib.to_world([[x1, y2], [x2, y2]])
    d, span = _heading(ground_track)
    assumed = d is None or span < 3.0
    if assumed:
        d = np.array([0.0, 1.0])
    nv = np.array([-d[1], d[0]])
    wdt = abs(float((b - a) @ nv))
    if not 0.3 < wdt < 6:
        return Dimensions(method="none")
    return Dimensions(None, wdt, None, {"width": 0.3 * wdt}, {"length": False, "width": False, "height": False},
                      "footprint", 1, None, None, assumed)


# ===========================================================================
# Kategorija, virsbūve, tiesībsargājošā klase

def _loglik_dims(dims: Dimensions | None, model) -> float:
    if dims is None:
        return 0.0
    ll = 0.0
    for i, k in enumerate(("length", "width", "height")):
        v = dims.get(k)
        if v is None or not dims.measured.get(k):
            continue
        mu, s = model[i]
        sm = dims.sigma.get(k, 0.0)
        st = math.sqrt(s * s + sm * sm)
        pdf = math.exp(-0.5 * ((v - mu) / st) ** 2) / (st * math.sqrt(2 * math.pi))
        ll += math.log(0.97 * pdf + 0.03 * _UNIFORM[i])
    return ll


def coco_distribution(votes) -> dict:
    """Counter{cls: Σconf} → normalizēts sadalījums tikai pa TL klasēm."""
    v = {k: float(x) for k, x in dict(votes or {}).items() if k in ("car", "truck", "bus", "motorcycle") and x > 0}
    s = sum(v.values())
    return {k: x / s for k, x in v.items()} if s > 0 else {}


def categorize(coco: dict, dims: Dimensions | None, prior: dict | None = None) -> dict:
    """Aposteriorais kategoriju sadalījums no COCO balsojuma un izmērītajiem izmēriem."""
    prior = prior or CAT_PRIOR
    logp = {}
    for c in CATEGORIES:
        lp = math.log(prior.get(c, 1e-3))
        for lab, q in coco.items():
            lp += q * math.log(COCO_LIK[c].get(lab, 0.01))
        lp += _loglik_dims(dims, CAT_DIMS[c])
        logp[c] = lp
    mx = max(logp.values())
    ex = {c: math.exp(v - mx) for c, v in logp.items()}
    s = sum(ex.values())
    return {c: v / s for c, v in ex.items()}


def body_type(cat_post: dict, dims: Dimensions | None, learned: dict | None = None) -> dict:
    out = {}
    for b, (cats, w, model) in BODY_MODEL.items():
        pc = sum(cat_post.get(c, 0.0) for c in cats.split("|"))
        out[b] = pc * w * math.exp(_loglik_dims(dims, model))
    s = sum(out.values()) or 1.0
    out = {k: v / s for k, v in out.items()}
    if learned:   # apmācīta klasifikatora saplūdināšana (ģeometriskais vidējais)
        fused = {k: math.sqrt(max(out.get(k, 0), 1e-6) * max(learned.get(k, 0), 1e-6)) for k in out}
        s = sum(fused.values()) or 1.0
        out = {k: v / s for k, v in fused.items()}
    return out


def _phi(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def _dims_ok(dims: Dimensions | None) -> bool:
    if dims is None:
        return False
    m = dims.measured
    return bool(m.get("length") or (m.get("width") and m.get("height")))


def enforcement_classes(coco_cls: str, va: "VehicleAttributes | None", min_conf: float = 0.75,
                        heavy_min_conf: float = 0.90, lenient_on_doubt: bool = True) -> dict:
    """Klase likuma funkcijām (law.speed_limit / law.speeding_sanction, ja masa nav zināma).

    • Smagais (stingrāks ierobežojums) no atribūtiem – tikai P(smags) ≥ heavy_min_conf un
      izmēri izmērīti.
    • Pārliecinoši viegls (piem. furgons, ko YOLO nosauc par "truck") → vieglā klase.
    • COCO "truck/bus", bet izmēri liecina par vieglo (P(smags) < 0,5) → vieglā (pro reo).
    • Citādi – pašreizējā COCO klase (atribūti nekad nepadara ierobežojumu stingrāku šaubās).
    Soda tabulai ("smagie" > 7,5 t) vajag pārliecinošu P(> 7,5 t)."""
    light = "motorcycle" if coco_cls == "motorcycle" else "car"
    if va is None or not va.category:
        return {"limit_class": coco_cls, "fine_class": coco_cls, "basis": "coco"}
    ph, p75 = va.heavy_prob, va.over_7_5t_prob
    ok = _dims_ok(va.dims)
    probs = va.category_probs or {}
    if ph >= heavy_min_conf and ok:
        bus = probs.get("M2/M3", 0.0) > sum(probs.get(c, 0.0) for c in ("N2", "N3", "N+O"))
        # Ierobežojumam "truck" = > 7,5 t (CSN 101.2.), tātad arī tam vajag pārliecinošu P(> 7,5 t)
        lim = "bus" if bus else ("truck" if p75 >= heavy_min_conf else "car")
        fine = lim if p75 >= heavy_min_conf else "car"
        return {"limit_class": lim, "fine_class": fine, "basis": "attributes"}
    if ok and ph <= 1 - min_conf:
        lc = "motorcycle" if va.category == "L" and va.category_conf >= min_conf else light
        if lc == "motorcycle" and coco_cls != "motorcycle":
            lc = "car"   # motocikla un vieglā ierobežojumi sakrīt; COCO vēl drošāks
        return {"limit_class": lc, "fine_class": lc, "basis": "attributes"}
    if coco_cls in LAW_HEAVY and ok and ph < 0.5 and lenient_on_doubt:
        return {"limit_class": "car", "fine_class": "car", "basis": "doubt_lenient"}
    return {"limit_class": coco_cls, "fine_class": coco_cls, "basis": "coco"}


# Reģistra salīdzināšana (iespējami viltoti numuri) – tikai trauksmei, nekad sodam
_REG_GROUP = {"L": "L", "M1": "light", "N1": "light", "M2": "heavy", "M3": "heavy", "M2/M3": "heavy",
              "N2": "heavy", "N3": "heavy", "N+O": "heavy", "O": "heavy"}
COMPATIBLE_COLOURS = [{"balta", "sudraba"}, {"sudraba", "pelēka"}, {"pelēka", "melna"},
                      {"balta", "bēša"}, {"bēša", "dzeltena"}, {"bēša", "brūna"}, {"brūna", "sarkana"},
                      {"sarkana", "oranža"}, {"oranža", "dzeltena"}, {"oranža", "brūna"},
                      {"zila", "violeta"}, {"sarkana", "violeta"}, {"zila", "zaļa"},
                      {"zila", "pelēka"}, {"zaļa", "pelēka"}, {"brūna", "pelēka"}]


_COLOUR_ALIASES = {
    "balts": "balta", "white": "balta", "белый": "balta",
    "melns": "melna", "black": "melna", "чёрный": "melna", "черный": "melna",
    "pelēks": "pelēka", "grey": "pelēka", "gray": "pelēka", "серый": "pelēka",
    "sudrabains": "sudraba", "sudrabaina": "sudraba", "sudrabots": "sudraba", "sudrabota": "sudraba",
    "silver": "sudraba", "серебристый": "sudraba",
    "sarkans": "sarkana", "red": "sarkana", "красный": "sarkana", "bordo": "sarkana", "ķiršu": "sarkana",
    "zils": "zila", "blue": "zila", "синий": "zila", "голубой": "zila",
    "zaļš": "zaļa", "green": "zaļa", "зелёный": "zaļa", "зеленый": "zaļa",
    "dzeltens": "dzeltena", "yellow": "dzeltena", "жёлтый": "dzeltena", "желтый": "dzeltena",
    "oranžs": "oranža", "orange": "oranža", "оранжевый": "oranža",
    "brūns": "brūna", "brown": "brūna", "коричневый": "brūna",
    "bēšs": "bēša", "beige": "bēša", "бежевый": "bēša",
    "violets": "violeta", "purple": "violeta", "violet": "violeta", "фиолетовый": "violeta",
}
_COLOUR_QUALIFIERS = ("tumši", "gaiši", "metālisk", "metallic", "dark", "light", "pērļu",
                      "тёмно", "темно", "светло", "металлик")


def normalize_colour(s: str | None) -> str | None:
    """Reģistra/brīva teksta krāsa → vārdnīcas vārds (piem. 'Tumši zils' → 'zila').
    Nezināms → None (salīdzināšanā uzskata par saderīgu – nekad neizdomā neatbilstību)."""
    if not s:
        return None
    t = str(s).strip().lower().replace("-", " ")
    words = [w for w in t.split() if w and not any(w.startswith(q) for q in _COLOUR_QUALIFIERS)]
    if not words:
        return None
    w = _COLOUR_ALIASES.get(words[-1], words[-1])
    if w not in COLOURS and len(words) > 1:
        w = _COLOUR_ALIASES.get(words[0], words[0])
    return w if w in COLOURS else None


def colours_compatible(a: str | None, b: str | None) -> bool:
    if not a or not b or a == b or UNKNOWN_COLOUR in (a, b) or a not in COLOURS or b not in COLOURS:
        return True
    return any({a, b} <= s for s in COMPATIBLE_COLOURS)


def category_group(cat: str | None) -> str | None:
    if not cat:
        return None
    c = str(cat).upper()
    if c.startswith("L"):
        return "L"
    return _REG_GROUP.get(c, _REG_GROUP.get(c[:2]))


def registry_consistency(va: "VehicleAttributes | None", reg: dict | None, cat_conf: float = 0.85,
                         colour_conf: float = 0.75) -> list[str]:
    """Neatbilstības starp redzēto TL un reģistra datiem (marka/krāsa/kategorija)."""
    if va is None or not reg:
        return []
    out = []
    g_obs, g_reg = category_group(va.category), category_group(reg.get("category"))
    if g_obs and g_reg and g_obs != g_reg and va.category_conf >= cat_conf and _dims_ok(va.dims):
        out.append("category_mismatch")
    c = va.colour
    reg_col = normalize_colour(reg.get("color"))
    if c and c.name != UNKNOWN_COLOUR and c.conf >= colour_conf and reg_col and \
            not colours_compatible(c.name, reg_col):
        out.append("colour_mismatch")
    return out


# ===========================================================================
# Krāsa

_PROTOS_RGB = {
    "balta": [(245, 245, 245), (230, 232, 235), (236, 233, 224), (250, 250, 250)],
    "melna": [(12, 12, 14), (28, 28, 30), (40, 42, 46)],
    "pelēka": [(62, 64, 68), (82, 84, 88), (102, 103, 106), (122, 123, 126)],
    "sudraba": [(150, 153, 158), (170, 172, 176), (188, 190, 194), (205, 207, 211)],
    "sarkana": [(180, 22, 28), (140, 16, 22), (205, 45, 40), (110, 14, 22), (225, 70, 60)],
    "zila": [(22, 42, 110), (32, 64, 150), (62, 102, 172), (16, 26, 62), (92, 132, 192), (42, 72, 104)],
    "zaļa": [(22, 92, 42), (44, 124, 64), (22, 62, 38), (104, 152, 84), (54, 104, 92)],
    "dzeltena": [(240, 200, 22), (228, 182, 34), (250, 222, 64)],
    "oranža": [(240, 120, 22), (220, 100, 32), (250, 152, 42)],
    "brūna": [(102, 62, 32), (82, 52, 32), (122, 84, 54), (62, 42, 32)],
    "bēša": [(202, 182, 142), (216, 202, 168), (182, 162, 122)],
    "violeta": [(92, 42, 112), (122, 62, 142), (62, 32, 82)],
}


# Krāsu telpu pārveidojumi – tīrs numpy (CIE Lab, D65, sRGB gamma; tā pati formula kā OpenCV
# peldošā punkta ceļā). Neizmanto cv2.cvtColor: ar OpenCV 5 + torch OpenMP konfliktu tas Windows
# vidē var mest "Unknown C++ exception"; turklāt rezultāts nav atkarīgs no OpenCV versijas.
_M_RGB2XYZ = np.array([[0.412453, 0.357580, 0.180423],
                       [0.212671, 0.715160, 0.072169],
                       [0.019334, 0.119193, 0.950227]], dtype=np.float64)
_M_XYZ2RGB = np.linalg.inv(_M_RGB2XYZ)
_WHITE = np.array([0.950456, 1.0, 1.088754])


def bgr_to_lab(img: np.ndarray) -> np.ndarray:
    """uint8/peldošs BGR (0..255) → float32 Lab (L 0..100, a/b ≈ -128..127)."""
    x = np.asarray(img, dtype=np.float64)[..., ::-1] / 255.0
    x = np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)
    xyz = (x @ _M_RGB2XYZ.T) / _WHITE
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16.0 / 116.0)
    Y = xyz[..., 1]
    L = np.where(Y > 0.008856, 116.0 * f[..., 1] - 16.0, 903.3 * Y)
    out = np.stack([L, 500.0 * (f[..., 0] - f[..., 1]), 200.0 * (f[..., 1] - f[..., 2])], axis=-1)
    return out.astype(np.float32)


def lab_to_bgr(lab) -> np.ndarray:
    """Lab → BGR 0..1 (apgrieztais pārveidojums; tikai paraugu krāsām)."""
    lab = np.asarray(lab, dtype=np.float64)
    fy = (lab[..., 0] + 16.0) / 116.0
    fx = fy + lab[..., 1] / 500.0
    fz = fy - lab[..., 2] / 200.0
    f = np.stack([fx, fy, fz], axis=-1)
    xyz = np.where(f > 0.206893, f ** 3, (f - 16.0 / 116.0) / 7.787) * _WHITE
    rgb = np.clip(xyz @ _M_XYZ2RGB.T, 0.0, 1.0)
    rgb = np.where(rgb <= 0.0031308, 12.92 * rgb, 1.055 * rgb ** (1 / 2.4) - 0.055)
    return np.clip(rgb[..., ::-1], 0.0, 1.0)


def bgr_to_hsv(img: np.ndarray) -> np.ndarray:
    """uint8 BGR → uint8 HSV OpenCV konvencijā (H 0..179, S/V 0..255)."""
    x = np.asarray(img, dtype=np.float32)
    b, g, r = x[..., 0], x[..., 1], x[..., 2]
    v = x.max(axis=-1)
    d = v - x.min(axis=-1)
    s = np.where(v > 0, 255.0 * d / np.maximum(v, 1e-6), 0.0)
    dd = np.maximum(d, 1e-6)
    h = np.where(v == r, 60.0 * (g - b) / dd, np.where(v == g, 120.0 + 60.0 * (b - r) / dd, 240.0 + 60.0 * (r - g) / dd))
    h = np.where(d == 0, 0.0, h) % 360.0
    return np.stack([np.round(h / 2.0) % 180, np.round(s), v], axis=-1).astype(np.uint8)


def bgr_to_gray(img: np.ndarray) -> np.ndarray:
    x = np.asarray(img, dtype=np.float32)
    if x.ndim == 2:
        return x.astype(np.uint8)
    return np.clip(np.round(x[..., 0] * 0.114 + x[..., 1] * 0.587 + x[..., 2] * 0.299), 0, 255).astype(np.uint8)


def _to_lab(img: np.ndarray) -> np.ndarray:
    return bgr_to_lab(img)


def _proto_lab():
    names, labs = [], []
    for n, cols in _PROTOS_RGB.items():
        bgr = np.array([[c[::-1] for c in cols]], dtype=np.uint8)
        for v in _to_lab(bgr)[0]:
            names.append(n)
            labs.append(v)
    return names, np.asarray(labs, dtype=np.float64)


_PROTO_NAMES, _PROTO_LAB = _proto_lab()


@dataclass
class ColourResult:
    name: str
    conf: float
    lab: tuple | None = None
    hex: str | None = None
    reason: str = ""
    alternatives: list = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"name": self.name, "conf": round(self.conf, 3),
                "lab": [round(float(x), 1) for x in self.lab] if self.lab is not None else None,
                "hex": self.hex, "reason": self.reason,
                "alternatives": [[n, round(p, 3)] for n, p in self.alternatives]}


def scene_light(frame: np.ndarray) -> dict:
    """Kadra apgaismojums: IR/monohroms (nakts režīms) un tumsa. Lēti (retināts kadrs)."""
    h, w = frame.shape[:2]
    step = max(1, int(max(h, w) / 160))
    small = np.ascontiguousarray(frame[::step, ::step])
    if small.ndim == 2 or small.shape[2] == 1:
        return {"mono": True, "dark": False, "median_L": None}
    lab = _to_lab(small)
    chroma = np.hypot(lab[..., 1], lab[..., 2])
    mono = float(np.percentile(chroma, 95)) < 4.0
    medL = float(np.median(lab[..., 0]))
    return {"mono": mono, "dark": medL < 22.0, "median_L": round(medL, 1)}


def _smooth(x, a, b):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def classify_lab(lab, tau: float = 8.0) -> list[tuple[str, float]]:
    """L*a*b* → [(krāsa, varbūtība)] dilstošā secībā (tuvākie prototipi, svērts ΔE)."""
    lab = np.asarray(lab, dtype=np.float64)
    d = _PROTO_LAB - lab
    de = np.sqrt((0.55 * d[:, 0]) ** 2 + d[:, 1] ** 2 + d[:, 2] ** 2)
    best = {}
    for n, v in zip(_PROTO_NAMES, de):
        best[n] = min(best.get(n, 1e9), float(v))
    m = min(best.values())
    sc = {n: math.exp(-(v * v - m * m) / (2 * tau * tau)) for n, v in best.items()}  # stabils softmax
    s = sum(sc.values())
    return sorted(((n, v / s) for n, v in sc.items()), key=lambda x: -x[1])


def _kmeans(X: np.ndarray, K: int, iters: int = 20, tol: float = 0.05) -> np.ndarray:
    """Deterministiski k-vidējie (bez gadījumskaitļiem – rezultāts atkārtojams pierādījumos,
    bez globāla RNG stāvokļa starp kameru pavedieniem). Sēklas: punkts, kas tuvākais vidējam,
    tad tālākā punkta princips."""
    X = np.asarray(X, dtype=np.float32)
    n = len(X)
    K = max(1, min(K, n))
    C = np.empty((K, X.shape[1]), dtype=np.float32)
    C[0] = X[np.argmin(((X - X.mean(axis=0)) ** 2).sum(axis=1))]
    d2 = ((X - C[0]) ** 2).sum(axis=1)
    for j in range(1, K):
        C[j] = X[int(np.argmax(d2))]
        d2 = np.minimum(d2, ((X - C[j]) ** 2).sum(axis=1))
    labels = np.zeros(n, dtype=np.int32)
    for _ in range(iters):
        D = ((X[:, None, :] - C[None, :, :]) ** 2).sum(axis=2)
        labels = np.argmin(D, axis=1).astype(np.int32)
        move = 0.0
        for j in range(K):
            m = labels == j
            if m.any():
                c = X[m].mean(axis=0)
                move = max(move, float(np.abs(c - C[j]).max()))
                C[j] = c
        if move < tol:
            break
    return labels


def vehicle_colour(frame: np.ndarray, box, scene: dict | None = None) -> ColourResult:
    """Dominējošā virsbūves krāsa. Izslēdz logus, riteņus, ceļu, ēnas un atspīdumus
    (ģeometriska virsbūves maska + spilgtuma/piesātinājuma kārtulas), LAB k-vidējie,
    baltā balanss pēc asfalta (neitrāli pelēks), latviešu policijas krāsu vārdnīca."""
    if frame is None or box is None:
        return ColourResult(UNKNOWN_COLOUR, 0.0, reason="no_image")
    H, W = frame.shape[:2]
    x1, y1, x2, y2 = (int(round(v)) for v in box)
    x1, y1, x2, y2 = max(0, x1), max(0, y1), min(W, x2), min(H, y2)
    bw, bh = x2 - x1, y2 - y1
    if bw < 16 or bh < 16:
        return ColourResult(UNKNOWN_COLOUR, 0.0, reason="too_small")
    scene = scene or scene_light(frame)
    if scene.get("mono"):
        return ColourResult(UNKNOWN_COLOUR, 0.0, reason="ir_monochrome")
    k = 96.0 / max(bw, bh)
    crop = frame[y1:y2, x1:x2]
    c = cv2.resize(crop, (max(8, int(bw * k)), max(8, int(bh * k))), interpolation=cv2.INTER_AREA) if k < 1 else crop
    lab = _to_lab(c).reshape(-1, 3)
    h, w = c.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]
    xn, yn = (xx + 0.5) / w, (yy + 0.5) / h
    geo = (1 - _smooth(np.abs(xn - 0.5), 0.30, 0.46)) * _smooth(yn, 0.04, 0.12) * (1 - _smooth(yn, 0.80, 0.92))
    geo = geo.reshape(-1)
    yn = yn.reshape(-1)
    # ceļa atsauce: josla zem rāmja un sānos (apakšējā pusē)
    strips = []
    ry2 = min(H, y2 + max(4, int(0.12 * bh)))
    if ry2 - y2 >= 3:
        strips.append(frame[y2:ry2, x1:x2])
    sw = max(3, int(0.08 * bw))
    if x1 - sw >= 0:
        strips.append(frame[y1 + bh // 2:y2, x1 - sw:x1])
    if x2 + sw <= W:
        strips.append(frame[y1 + bh // 2:y2, x2:x2 + sw])
    road = None
    px = [s.reshape(-1, 3)[::max(1, s.size // 3 // 400)] for s in strips if s.size]
    if px:
        rl = _to_lab(np.concatenate(px)[None])[0]
        road = np.median(rl, axis=0)
    L, A, Bc = lab[:, 0], lab[:, 1], lab[:, 2]
    chroma = np.hypot(A, Bc)
    cand = geo > 0.2
    if cand.sum() < 30:
        return ColourResult(UNKNOWN_COLOUR, 0.0, reason="too_small")
    dark = L < 16
    spec = (L > 92) & (chroma < 6)
    excl = np.zeros_like(cand)
    if dark[cand].mean() < 0.5:
        excl |= dark
    if spec[cand].mean() < 0.5:
        excl |= spec
    if road is not None and math.hypot(road[1], road[2]) < 15:
        road_like = np.linalg.norm(lab - road, axis=1) < 7
        if road_like[cand].mean() < 0.6:
            excl |= road_like
    use = cand & ~excl
    if use.sum() < 30:
        use = cand
    S = lab[use].astype(np.float32)
    wts = geo[use]
    ys = yn[use]
    feat = S * np.array([0.6, 1.0, 1.0], dtype=np.float32)
    K = 3 if len(S) >= 90 else 2
    labels = _kmeans(feat, K)
    tot = float(wts.sum()) or 1.0
    best, best_score, share = None, -1.0, 0.0
    for j in range(K):
        m = labels == j
        if not m.any():
            continue
        wj = float(wts[m].sum()) / tot
        cen = np.median(S[m], axis=0)
        cj = math.hypot(cen[1], cen[2])
        score = wj
        if cen[0] < 30 and cj < 8 and ys[m].mean() < 0.5 and wj < 0.6:
            score *= 0.5          # stikls (tumšs, nepiesātināts, augšdaļā)
        if cen[0] > 90 and cj < 6 and wj < 0.5:
            score *= 0.6          # atspīdums
        if score > best_score:
            best, best_score, share = cen, score, wj
    lab_c = best.astype(np.float64).copy()
    if road is not None and math.hypot(road[1], road[2]) < 12:
        lab_c[1:] -= 0.6 * road[1:]      # baltā balanss pēc asfalta
    ranked = classify_lab(lab_c)
    name, p = ranked[0]
    conf = p * min(1.0, 0.45 + share)
    reason = ""
    if scene.get("dark"):
        if lab_c[0] < 45 or conf < 0.8:
            return ColourResult(UNKNOWN_COLOUR, 0.0, tuple(lab_c), _hex(lab_c), "night")
        conf *= 0.6
        reason = "night"
    return ColourResult(name, float(min(conf, 0.99)), tuple(lab_c), _hex(lab_c), reason,
                        [(n, float(v)) for n, v in ranked[1:3]])


def _hex(lab) -> str:
    bgr = lab_to_bgr(np.asarray(lab, dtype=np.float64).reshape(3))
    b, g, r = (int(np.clip(round(float(v) * 255), 0, 255)) for v in bgr)
    return f"#{r:02x}{g:02x}{b:02x}"


# ===========================================================================
# Neobligāti apmācīti klasifikatori (ONNX): virsbūve, marka

class OnnxImageClassifier:
    """Vispārīgs attēlu klasifikators. Blakus failā <modelis>.json:
    {"labels": [...], "input_size": 224, "mean": [...], "std": [...], "licence": "...", "source": "..."}.
    Ja modeļa nav vai tas nav ielādējams – ok=False (funkcija vienkārši netiek izmantota)."""

    def __init__(self, path: str | Path):
        self.ok, self.path, self.meta = False, str(path), {}
        self._lock = threading.Lock()
        try:
            import onnxruntime as ort
            p = Path(path)
            self.meta = json.loads(p.with_suffix(".json").read_text(encoding="utf-8"))
            self.labels = list(self.meta["labels"])
            self.size = int(self.meta.get("input_size", 224))
            self.mean = np.array(self.meta.get("mean", [0.485, 0.456, 0.406]), np.float32)
            self.std = np.array(self.meta.get("std", [0.229, 0.224, 0.225]), np.float32)
            self.sess = ort.InferenceSession(str(p), providers=["CPUExecutionProvider"])
            self.inp = self.sess.get_inputs()[0].name
            self.ok = True
            log.info("Klasifikators %s ielādēts (%d klases)", p.name, len(self.labels))
        except Exception as e:
            log.info("Klasifikators %s nav pieejams: %s", path, e)

    def predict(self, crop: np.ndarray, top: int = 5) -> list[tuple[str, float]]:
        if not self.ok or crop is None or crop.size == 0:
            return []
        x = cv2.resize(np.ascontiguousarray(crop[..., ::-1]), (self.size, self.size), interpolation=cv2.INTER_AREA)
        x = ((x.astype(np.float32) / 255.0 - self.mean) / self.std).transpose(2, 0, 1)[None]
        with self._lock:
            y = self.sess.run(None, {self.inp: x})[0].reshape(-1).astype(np.float64)
        if y.min() < 0 or abs(y.sum() - 1) > 1e-3:
            y = np.exp(y - y.max())
            y /= y.sum()
        idx = np.argsort(-y)[:top]
        return [(self.labels[i], float(y[i])) for i in idx if i < len(self.labels)]


_CLASSIFIERS: dict[str, OnnxImageClassifier] = {}
_CLS_LOCK = threading.Lock()


def get_classifier(path: str | None) -> OnnxImageClassifier | None:
    if not path:
        return None
    with _CLS_LOCK:
        if path not in _CLASSIFIERS:
            _CLASSIFIERS[path] = OnnxImageClassifier(path)
    c = _CLASSIFIERS[path]
    return c if c.ok else None


# ===========================================================================
# Kopējais rezultāts

@dataclass
class VehicleAttributes:
    category: str | None
    category_conf: float
    category_probs: dict
    heavy_prob: float
    over_7_5t_prob: float
    dims: Dimensions | None
    body: str | None
    body_conf: float
    body_alt: list
    colour: ColourResult | None
    coco: dict
    make: dict | None = None
    latency_ms: float = 0.0
    version: str = MODEL_VERSION

    def as_dict(self) -> dict:
        top = sorted(self.category_probs.items(), key=lambda x: -x[1])[:3]
        return {"version": self.version, "category": self.category,
                "category_conf": round(self.category_conf, 3),
                "category_top": [[c, round(p, 3)] for c, p in top],
                "heavy_prob": round(self.heavy_prob, 3), "over_7_5t_prob": round(self.over_7_5t_prob, 3),
                "dims": self.dims.as_dict() if self.dims else None,
                "body": self.body, "body_conf": round(self.body_conf, 3),
                "body_alt": [[b, round(p, 3)] for b, p in self.body_alt],
                "colour": self.colour.as_dict() if self.colour else None,
                "coco": {k: round(v, 3) for k, v in self.coco.items()},
                "make": self.make, "latency_ms": round(self.latency_ms, 1)}


def _crop(frame, box, pad: float = 0.05):
    H, W = frame.shape[:2]
    x1, y1, x2, y2 = box
    mx, my = pad * (x2 - x1), pad * (y2 - y1)
    a, b = max(0, int(x1 - mx)), max(0, int(y1 - my))
    c, d = min(W, int(x2 + mx)), min(H, int(y2 + my))
    return frame[b:d, a:c] if c > a and d > b else None


def analyze(frame: np.ndarray, box, *, calib=None, camera_params: dict | None = None,
            coco_votes=None, boxes=None, trajectory=None, cfg: dict | None = None,
            camera: CameraModel | None = None) -> VehicleAttributes:
    """Pilna TL analīze. frame – labākais kadrs; box – TL rāmis tajā; boxes – celiņa rāmji
    (laika secībā); trajectory – [(t, (u, v))] atsauces punkti (rāmja apakšas centrs);
    calib – geometry.Calibration vai None; coco_votes – Counter{cls: Σconf}."""
    t0 = time.perf_counter()
    cfg = {**DEFAULTS, **(cfg or {})}
    H, W = frame.shape[:2]
    coco = coco_distribution(coco_votes) or {"car": 1.0}
    coco_cls = max(coco, key=coco.get)
    cam = camera if camera is not None else camera_for(calib, (W, H), camera_params, cfg.get("focal_rel_sigma"))
    pts = [p for _, p in (trajectory or [])]
    if not pts and boxes:
        pts = [((b[0] + b[2]) / 2, b[3]) for b in boxes]
    ground = None
    if len(pts) >= 3:
        if calib is not None:
            ground = calib.to_world(pts)
        elif cam is not None and cam.Ginv is not None:
            ground = cam.to_ground(pts)
    dims = None
    try:
        dims = estimate_dimensions(cam, box, coco_cls, boxes, ground, (W, H), int(cfg["max_frames"]),
                                   float(cfg["shape_sys_rel"]), calib)
    except Exception as e:  # pragma: no cover – nekad nebloķē celiņa noslēgumu
        log.warning("izmēru novērtējums: %s", e)
    post = categorize(coco, dims)
    cat = max(post, key=post.get)
    heavy = sum(post[c] for c in HEAVY_CATS)
    p_l10 = 0.5
    if dims is not None and dims.length_m is not None and dims.measured.get("length"):
        p_l10 = _phi((dims.length_m - 10.0) / max(dims.sigma.get("length", 1.0), 0.05))
    over75 = post["N3"] + post["N+O"] + post["M2/M3"] * p_l10
    crop = _crop(frame, box)
    learned = None
    try:
        bc = get_classifier(cfg.get("body_model"))
        if bc is not None and crop is not None:
            learned = {k: v for k, v in bc.predict(crop, top=len(BODY_TYPES)) if k in BODY_MODEL}
    except Exception as e:  # pragma: no cover
        log.warning("virsbūves modelis: %s", e)
    bpost = body_type(post, dims, learned)
    ranked = sorted(bpost.items(), key=lambda x: -x[1])
    try:
        colour = vehicle_colour(frame, box)
    except Exception as e:  # pragma: no cover
        log.warning("krāsa: %s", e)
        colour = ColourResult(UNKNOWN_COLOUR, 0.0, reason="error")
    make = None
    try:
        mc = get_classifier(cfg.get("make_model"))
        if mc is not None and crop is not None:
            top = mc.predict(crop, top=3)
            if top:
                make = {"name": top[0][0], "conf": round(top[0][1], 3),
                        "alt": [[n, round(p, 3)] for n, p in top[1:]], "model": Path(mc.path).name,
                        "licence": mc.meta.get("licence"), "source": mc.meta.get("source")}
    except Exception as e:  # pragma: no cover
        log.warning("marķas modelis: %s", e)
    return VehicleAttributes(cat, post[cat], post, heavy, over75, dims, ranked[0][0], ranked[0][1],
                             ranked[1:3], colour, coco, make, (time.perf_counter() - t0) * 1000)
