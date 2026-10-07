"""Kameras kalibrācija (homogrāfija attēls → ceļa plakne metros) un ātruma aprēķins."""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass

import cv2
import numpy as np


def denorm(points, w: int, h: int) -> np.ndarray:
    """Normalizētas (0..1) koordinātas → pikseļi."""
    a = np.asarray(points, dtype=np.float64).reshape(-1, 2)
    return a * np.array([w, h], dtype=np.float64)


def point_in_poly(pt, poly: np.ndarray) -> bool:
    if poly is None or len(poly) < 3:
        return False
    return cv2.pointPolygonTest(poly.astype(np.float32), (float(pt[0]), float(pt[1])), False) >= 0


def side_of_line(pt, a, b) -> float:
    """Zīme norāda, kurā līnijas pusē atrodas punkts."""
    return (b[0] - a[0]) * (pt[1] - a[1]) - (b[1] - a[1]) * (pt[0] - a[0])


class Calibration:
    """Homogrāfija no ≥4 attēla punktiem uz ceļa plaknes punktiem (metri)."""

    # Versijētas kalibrācijas metadati (radar.calibration); vecām konfigurācijām – None
    version: int | None = None
    hash: str | None = None
    method: str | None = None
    rating: str | None = None
    aspect_mismatch: bool = False

    @classmethod
    def from_config(cls, cal: dict, w: int, h: int) -> "Calibration":
        """Kalibrācija no kameras konfigurācijas. Ja ir saglabāta normalizētā `homography`
        (kalibrācijas studija) un tā sakrīt ar punktiem (≤1 cm), izmanto to precīzi; citādi – punktus."""
        c = cls(denorm(cal["image_points"], w, h), cal["world_points"])
        hn = cal.get("homography")
        if hn is not None:
            try:
                hp = np.asarray(hn, dtype=np.float64).reshape(3, 3) @ np.diag([1.0 / w, 1.0 / h, 1.0])
                chk = cv2.perspectiveTransform(c.image_px.reshape(-1, 1, 2), hp).reshape(-1, 2)
                if np.all(np.isfinite(chk)) and float(np.max(np.linalg.norm(chk - c.world_m, axis=1))) <= 0.01:
                    c.H, c.Hinv = hp, np.linalg.inv(hp)
            except (ValueError, TypeError, np.linalg.LinAlgError, cv2.error):
                pass
        fs = cal.get("frame_size")
        if fs and len(fs) == 2 and fs[0] and fs[1] and h:
            c.aspect_mismatch = abs(float(fs[0]) / float(fs[1]) - w / h) > 0.01 * (w / h)
        c.version, c.hash, c.method = cal.get("version"), cal.get("hash"), cal.get("method")
        c.rating = (cal.get("quality") or {}).get("rating")
        return c

    def citation(self) -> dict:
        """Kalibrācijas atsauce mērījuma ierakstam/PDF (tikai zināmie lauki)."""
        d = {"calibration_version": self.version, "calibration_hash": self.hash,
             "calibration_method": self.method, "calibration_rating": self.rating}
        return {k: v for k, v in d.items() if v is not None}

    def __init__(self, image_px: np.ndarray, world_m: np.ndarray):
        self.image_px = np.asarray(image_px, dtype=np.float64).reshape(-1, 2)
        self.world_m = np.asarray(world_m, dtype=np.float64).reshape(-1, 2)
        if len(self.image_px) < 4 or len(self.image_px) != len(self.world_m):
            raise ValueError("Kalibrācijai vajag vismaz 4 punktu pārus")
        H, _ = cv2.findHomography(self.image_px, self.world_m, 0)
        if H is None:
            raise ValueError("Neizdevās aprēķināt homogrāfiju (punkti uz vienas taisnes?)")
        self.H = H
        self.Hinv = np.linalg.inv(H)

    def to_world(self, pts) -> np.ndarray:
        p = np.asarray(pts, dtype=np.float64).reshape(-1, 1, 2)
        return cv2.perspectiveTransform(p, self.H).reshape(-1, 2)

    def to_image(self, pts) -> np.ndarray:
        p = np.asarray(pts, dtype=np.float64).reshape(-1, 1, 2)
        return cv2.perspectiveTransform(p, self.Hinv).reshape(-1, 2)

    def reprojection_error_m(self) -> float:
        return float(np.mean(np.linalg.norm(self.to_world(self.image_px) - self.world_m, axis=1)))

    def metres_per_pixel(self, pt) -> float:
        """Lokālā izšķirtspēja punktā – izmanto nenoteiktības novērtējumam."""
        x, y = float(pt[0]), float(pt[1])
        w = self.to_world([[x, y], [x + 1, y], [x, y + 1]])
        return float(max(np.linalg.norm(w[1] - w[0]), np.linalg.norm(w[2] - w[0])))


@dataclass
class SpeedEstimate:
    kmh: float
    sigma_kmh: float
    heading: tuple[float, float]  # vienības vektors pasaules koordinātās
    samples: int
    method: str
    valid: bool = True       # derīgs sodam (visas ticamības pārbaudes izietas)
    reason: str = ""         # noraidīšanas iemesls, ja nav derīgs
    path_m: float = 0.0      # nobrauktais attālums mērīšanas zonā
    duration_s: float = 0.0


class Kinematics:
    """Robusta ātruma novērtēšana: lineārā regresija pasaules pozīcijai pret laiku
    slīdošā logā + standartkļūda (σ), ko izmanto 'par labu vadītājam' atskaitījumam."""

    def __init__(self, window_s: float = 1.2, max_len: int = 400):
        self.window_s = window_s
        self.hist: deque[tuple[float, float, float, float]] = deque(maxlen=max_len)  # t, x, y, mpp
        self.estimates: list[SpeedEstimate] = []

    def add(self, t: float, world_xy, mpp: float = 0.0):
        self.hist.append((t, float(world_xy[0]), float(world_xy[1]), mpp))

    def _fit(self, rows) -> SpeedEstimate | None:
        if len(rows) < 5:
            return None
        a = np.asarray(rows, dtype=np.float64)
        t = a[:, 0] - a[0, 0]
        if t[-1] - t[0] < 0.25:
            return None
        A = np.vstack([t, np.ones_like(t)]).T
        out = []
        for col in (1, 2):
            coef, res, *_ = np.linalg.lstsq(A, a[:, col], rcond=None)
            n = len(t)
            ssr = float(res[0]) if len(res) else float(np.sum((A @ coef - a[:, col]) ** 2))
            sxx = float(np.sum((t - t.mean()) ** 2)) or 1e-9
            se = math.sqrt(max(ssr, 0.0) / max(n - 2, 1) / sxx)
            out.append((coef[0], se))
        (vx, sx), (vy, sy) = out
        v = math.hypot(vx, vy)
        sigma = math.sqrt((vx * sx) ** 2 + (vy * sy) ** 2) / v if v > 1e-6 else max(sx, sy)
        # Kvantizācijas kļūda no pikseļu izšķirtspējas
        mpp = float(np.median(a[:, 3]))
        dur = t[-1] - t[0]
        sigma = math.hypot(sigma, (mpp * 0.5) / max(dur, 1e-3))
        head = (vx / v, vy / v) if v > 1e-6 else (0.0, 0.0)
        return SpeedEstimate(v * 3.6, sigma * 3.6, head, len(rows), "regression")

    def update(self) -> SpeedEstimate | None:
        if not self.hist:
            return None
        t_end = self.hist[-1][0]
        rows = [r for r in self.hist if t_end - r[0] <= self.window_s]
        est = self._fit(rows)
        if est:
            self.estimates.append(est)
        return est

    def final(self, min_samples: int = 8, min_path_m: float = 8.0) -> SpeedEstimate | None:
        """Galīgais ātrums: visu logu mediāna; σ – no izkliedes un vidējās σ.
        Ticamības pārbaudes (sodam derīgs tikai, ja visas izietas):
          • pietiekami daudz punktu un nobrauktā attāluma;
          • pirmās un otrās puses ātrumi sakrīt (nav celiņa pārslēgšanās / aizsegšanas lēcienu);
          • pilnās trajektorijas regresija sakrīt ar logu mediānu;
          • vienmērīgas kustības modeļa atlikumi mazi (nav straujas paātrināšanās/bremzēšanas);
          • relatīvā nenoteiktība ≤ 5 %."""
        if not self.estimates:
            return None
        e = self.estimates[len(self.estimates) // 4:] or self.estimates  # izlaižam ieiešanas fāzi
        speeds = np.array([x.kmh for x in e])
        med = float(np.median(speeds))
        mad = float(np.median(np.abs(speeds - med))) * 1.4826
        sig = math.hypot(float(np.median([x.sigma_kmh for x in e])), mad / math.sqrt(len(e)))
        h = list(self.hist)
        n = len(h)
        dur = h[-1][0] - h[0][0] if n > 1 else 0.0
        path = self.displacement_m()
        reasons = []
        if n < min_samples:
            reasons.append("few_samples")
        if path < min_path_m:
            reasons.append("short_path")
        full = self._fit(h)
        if full is None:
            reasons.append("no_fit")
        else:
            if abs(full.kmh - med) > max(0.08 * med, 4.0):
                reasons.append("fit_disagree")
            sig = max(sig, abs(full.kmh - med) / 2)
            # Vienmērīgas kustības atlikumi metros
            a = np.asarray(h, dtype=np.float64)
            t = a[:, 0] - a[0, 0]
            A = np.vstack([t, np.ones_like(t)]).T
            res = []
            for col in (1, 2):
                coef, *_ = np.linalg.lstsq(A, a[:, col], rcond=None)
                res.append(A @ coef - a[:, col])
            rms = float(np.sqrt(np.mean(res[0] ** 2 + res[1] ** 2)))
            mpp = float(np.median(a[:, 3])) if n else 0.0
            if rms > max(0.9, 0.04 * path, 3 * mpp):
                reasons.append("nonuniform_motion")
        if n >= 10:
            a1, b1 = self._fit(h[: n // 2]), self._fit(h[n // 2:])
            if a1 and b1 and abs(a1.kmh - b1.kmh) > max(0.12 * med, 5.0):
                reasons.append("inconsistent_halves")
        if sig > 0.05 * med + 1.0:
            reasons.append("high_uncertainty")
        last = e[-1]
        return SpeedEstimate(med, sig, last.heading, n, "regression", not reasons, ",".join(reasons),
                             path, dur)

    def displacement_m(self) -> float:
        if len(self.hist) < 2:
            return 0.0
        return math.hypot(self.hist[-1][1] - self.hist[0][1], self.hist[-1][2] - self.hist[0][2])

    def distance_travelled_m(self) -> float:
        h = list(self.hist)
        return sum(math.hypot(h[i][1] - h[i - 1][1], h[i][2] - h[i - 1][2]) for i in range(1, len(h)))


class LineTimer:
    """Divu virtuālo līniju (cilpu) metode ar sub-kadra laika interpolāciju.
    Neatkarīga otrā metode ātruma verifikācijai."""

    def __init__(self, line_a, line_b, distance_m: float):
        self.a = [np.asarray(p, float) for p in line_a]
        self.b = [np.asarray(p, float) for p in line_b]
        self.distance_m = float(distance_m)

    def crossing_time(self, line, p0, t0, p1, t1) -> float | None:
        s0 = side_of_line(p0, *line)
        s1 = side_of_line(p1, *line)
        if s0 == 0 or s0 * s1 > 0:
            return None
        # Pārbaude, ka šķērsojums ir līnijas nogriežņa robežās
        d = np.asarray(p1, float) - np.asarray(p0, float)
        e = line[1] - line[0]
        den = d[0] * e[1] - d[1] * e[0]
        if abs(den) < 1e-9:
            return None
        u = ((line[0][0] - p0[0]) * e[1] - (line[0][1] - p0[1]) * e[0]) / den
        w = ((line[0][0] - p0[0]) * d[1] - (line[0][1] - p0[1]) * d[0]) / den
        if not (0 <= u <= 1 and -0.05 <= w <= 1.05):
            return None
        return t0 + u * (t1 - t0)

    def speed(self, ta: float, tb: float, frame_dt: float) -> SpeedEstimate | None:
        dt = abs(tb - ta)
        if dt < 0.05:
            return None
        v = self.distance_m / dt
        sigma_t = frame_dt / math.sqrt(6.0)  # divas interpolētas laika zīmes
        sigma = v * sigma_t / dt
        return SpeedEstimate(v * 3.6, sigma * 3.6, (0.0, 0.0), 2, "virtual_loops")
