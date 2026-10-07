"""Kameras kalibrācija ceļa plaknei: risinātāji, nenoteiktības (kvalitātes) modelis, pārklājumi
un versiju vēsture ar SHA-256 ķēdi.

Metodes
  points    – ≥4 attēla ↔ ceļa plaknes punktu pāri metros. Mazāko kvadrātu homogrāfija (OpenCV DLT +
              Levenberga–Markvarta precizēšana attēla pikseļos); ≥6 punkti – RANSAC izlēcēju atklāšana;
              atlikumi katram punktam; "atstāj vienu ārā" (LOO) krusteniskā validācija.
  lanes     – ≥2 joslu robežlīnijas + joslu platumi + ≥1 garenvirziena atskaite (svītru ritms, zināms
              attālums). Pinhole kameras modelis (f, pagrieziens, slīpums, sasvērums, augstums, sānu
              novietojums) tiek pielāgots ar Levenberga–Markvarta metodi.
  vanishing – divi ortogonāli nogriešanās punkti (VP) → fokusa attālums (galvenais punkts attēla
              centrā), K, R, t; mērogs no zināma attāluma uz ceļa vai no kameras augstuma.
  auto      – ieteikums no satiksmes: VP no trajektorijām (RANSAC), 2./3. VP no līniju segmentiem
              (transportlīdzekļu/ainas malas, vertikāles), mērogs no ES numura zīmes platuma 0,520 m vai
              vieglā auto platuma ~1,8 m. Rezultāts tiek tikai ieteikts – nekad netiek piemērots bez
              operatora apstiprinājuma.

Nenoteiktība: Monte Karlo ievades sadalījumu izplatīšana (JCGM 101:2008, GUM 1. papildinājums):
klikšķa precizitāte pikseļos, mērlentes un atskaišu tolerances metros. Ātruma nenoteiktība mērīšanas
zonā = sistemātiskā (kalibrācija, nav ietverta izpildlaika σ) ⊕ gadījuma (detektora troksnis,
kvantizācija modeļa izšķirtspējā, kadru frekvence, laika zīmju nestabilitāte).

Koordinātes: attēls – normalizēts 0..1 (x pa labi, y uz leju); ceļa plakne – metri, X šķērsām
(pa labi), Y gar ceļu (prom no kameras). Homogrāfija `homography` attēlo normalizētu attēla punktu
uz ceļa plakni un ir normēta tā, ka w = 1 kalibrētā apgabala centrā (w > 0 ⇔ punkts zem horizonta).
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import cv2
import numpy as np

log = logging.getLogger("radar.calibration")

SOLVER = {"name": "radar.calibration", "version": "1.0.0"}
SCHEMA = 1
METHODS = ("points", "lanes", "vanishing", "auto")
PLATE_W_M, PLATE_H_M = 0.520, 0.110       # ES numura zīme (Regula (EK) Nr. 2411/98; LV: 520×110 mm)
CAR_WIDTH_M = 1.80                         # vieglā auto mediānais platums bez spoguļiem (vāja atskaite)
PLATE_HEIGHT_M = 0.50                      # numura zīmes centra augstums virs ceļa (tipisks)
RIGA = ZoneInfo("Europe/Riga")
CID_RE = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")

# Noklusētais ievades nenoteiktības modelis (standartnovirzes, k=1). Operators var norādīt savu.
UNC = {
    "click_px": 1.0,      # punkta novietošana pilnas izšķirtspējas pikseļos (ar lupu ~0,5 px)
    "world_m": 0.05,      # punkta koordināte no mērlentes/plāna, m
    "ref_abs_m": 0.02,    # uz vietas izmērīts attālums: 0,02 m + 0,1 % (mērlente/lāzera tālmērs)
    "ref_rel": 0.001,
    "preset_rel": 0.03,   # tipiskā (uz vietas NEizmērītā) sagataves vērtība: 3 %
    "width_m": 0.03,      # izmērīts joslas platums, m
    "det_px": 1.0,        # detektora rāmja apakšmalas troksnis modeļa ievades pikseļos
    "time_s": 0.004,      # kadra laika zīmes nestabilitāte, s
}
# Vērtējuma sliekšņi (%). Sistemātisko kļūdu izpildlaika 2σ NEsedz, tāpēc tai jābūt krietni mazākai
# par likumā paredzēto ierīces kļūdas atskaitījumu (3 km/h līdz 100 km/h, 3 % virs tā).
RATING = {"sys_u95_green": 1.0, "sys_u95_red": 2.0, "rand_green": 2.5, "rand_red": 5.0,
          "check_green": 1.0, "check_red": 2.0, "loo_green": 1.0, "loo_red": 2.0,
          "mpp_amber": 0.25, "mpp_red": 0.5, "min_path_m": 8.0}
SPEEDS_KMH = (30, 50, 70, 90, 110, 130)


class CalibError(ValueError):
    """Kalibrācijas kļūda ar mašīnlasāmu kodu (saskarne to tulko LV/RU/EN)."""

    def __init__(self, code: str, **params):
        super().__init__(code)
        self.code, self.params = code, params


# =============================================================================== ģeometrija
def _hom(pts) -> np.ndarray:
    a = np.asarray(pts, dtype=np.float64).reshape(-1, 2)
    return np.hstack([a, np.ones((len(a), 1))])


def apply_h(H, pts) -> tuple[np.ndarray, np.ndarray]:
    """Projektīvā transformācija → (punkti, w). Zīme w nosaka, vai punkts ir 'priekšā kamerai'."""
    p = _hom(pts) @ np.asarray(H, dtype=np.float64).T
    w = p[:, 2]
    with np.errstate(divide="ignore", invalid="ignore"):
        return p[:, :2] / w[:, None], w


def _S(W: float, Hh: float) -> np.ndarray:
    return np.diag([float(W), float(Hh), 1.0])


def _shift(dx: float, dy: float) -> np.ndarray:
    """Pasaules koordināšu nobīde: jaunās = vecās − (dx, dy) ⇒ G_jauns = G_vecs @ _shift(dx, dy)."""
    return np.array([[1.0, 0, dx], [0, 1.0, dy], [0, 0, 1.0]])


def _line(a, b) -> np.ndarray:
    l = np.cross([a[0], a[1], 1.0], [b[0], b[1], 1.0])
    n = math.hypot(l[0], l[1])
    return l / n if n > 0 else l


def fit_line(pts) -> tuple[np.ndarray, float, float]:
    """Kopējo mazāko kvadrātu taisne → (l ar vienības normāli, RMS attālums px, garums px)."""
    p = np.asarray(pts, dtype=np.float64).reshape(-1, 2)
    c = p.mean(0)
    _, s, vt = np.linalg.svd(p - c, full_matrices=False)
    d = vt[0]
    n = np.array([-d[1], d[0]])
    proj = (p - c) @ d
    rms = float(s[1] / math.sqrt(len(p))) if len(s) > 1 else 0.0
    return np.array([n[0], n[1], -float(n @ c)]), rms, float(proj.max() - proj.min())


def vanishing_point(lines, weights=None, scale: float = 1000.0) -> np.ndarray:
    """Taišņu kopīgais krustpunkts (homogēns, |V|=1) – mazāko kvadrātu algebriskais attālums
    nosacītās koordinātēs (p/scale), lai SVD būtu labi nosacīta."""
    L = np.asarray(lines, dtype=np.float64).reshape(-1, 3).copy()
    L[:, 2] /= scale                      # l·(x,y,1) = 0 ⇔ (l0,l1,l2/s)·(x/s,y/s,1) = 0
    L /= np.linalg.norm(L[:, :2], axis=1, keepdims=True) + 1e-15
    if weights is not None:
        L *= np.sqrt(np.asarray(weights, dtype=np.float64))[:, None]
    _, _, vt = np.linalg.svd(L)
    v = vt[-1].copy()
    v[:2] *= scale
    return v / np.linalg.norm(v)


def _finite(v, lim: float) -> np.ndarray | None:
    """Homogēns punkts → (x, y), ja tas ir galīgs un saprātīgā attālumā."""
    if abs(v[2]) < 1e-12:
        return None
    p = v[:2] / v[2]
    return p if np.all(np.abs(p) < lim) else None


def rot(pan: float, tilt: float, roll: float) -> np.ndarray:
    """Rotācija pasaule → kamera. Rindas = kameras asis (x pa labi, y uz leju, z uz priekšu)
    pasaules koordinātēs. pan>0 – pa labi (+X), tilt>0 – uz leju, roll – ap optisko asi."""
    cp, sp, ct, s_t = math.cos(pan), math.sin(pan), math.cos(tilt), math.sin(tilt)
    cz = np.array([sp * ct, cp * ct, -s_t])
    cx0 = np.array([cp, -sp, 0.0])
    cy0 = np.cross(cz, cx0)
    cr, sr = math.cos(roll), math.sin(roll)
    return np.vstack([cr * cx0 + sr * cy0, -sr * cx0 + cr * cy0, cz])


def Kmat(f: float, W: float, Hh: float) -> np.ndarray:
    return np.array([[f, 0, W / 2.0], [0, f, Hh / 2.0], [0, 0, 1.0]])


def camera_G(f, pan, tilt, roll, h, xc, W, Hh, yc: float = 0.0) -> np.ndarray:
    """Ceļa plakne (X, Y, 1) → attēla pikseļi: G = K [r1 r2 t], t = −R·C, C = (xc, yc, h)."""
    R = rot(pan, tilt, roll)
    t = -R @ np.array([xc, yc, h], dtype=np.float64)
    return Kmat(f, W, Hh) @ np.column_stack([R[:, 0], R[:, 1], t])


def angles(R: np.ndarray) -> tuple[float, float, float]:
    """(pan, tilt, roll) radiānos no rotācijas matricas (rindas – kameras asis pasaulē)."""
    z, x = R[2], R[0]
    tilt = math.asin(max(-1.0, min(1.0, -z[2])))
    pan = math.atan2(z[0], z[1])
    ct = math.cos(tilt)
    roll = math.asin(max(-1.0, min(1.0, -x[2] / ct))) if ct > 1e-6 else 0.0
    return pan, tilt, roll


def _orthonormal(M: np.ndarray) -> np.ndarray:
    U, _, Vt = np.linalg.svd(M)
    R = U @ Vt
    if np.linalg.det(R) < 0:
        U[:, -1] *= -1
        R = U @ Vt
    return R


def camera_params(f: float, R: np.ndarray, C, W: float, Hh: float, **extra) -> dict:
    """Kameras parametri cilvēkam saprotamā formā (grādi, metri)."""
    pan, tilt, roll = angles(R)
    return {"focal_px": f, "hfov_deg": math.degrees(2 * math.atan(W / (2 * f))),
            "vfov_deg": math.degrees(2 * math.atan(Hh / (2 * f))),
            "tilt_deg": math.degrees(tilt), "roll_deg": math.degrees(roll), "pan_deg": math.degrees(pan),
            "height_m": float(C[2]), "position_m": [float(C[0]), float(C[1])], **extra}


def camera_from_G(G: np.ndarray, W: float, Hh: float, ref_world=(0.0, 0.0)) -> dict | None:
    """Pinhole kameras dekompozīcija no homogrāfijas (galvenais punkts centrā, kvadrātiski pikseļi).
    Fokusa attālumu dod divi ortogonalitātes nosacījumi (Zhang, viens skats); to savstarpējā
    atšķirība `pinhole_consistency` atklāj kļūdainus pasaules mērus vai objektīva kropļojumus."""
    G = np.asarray(G, dtype=np.float64) / np.linalg.norm(G)
    s = float(max(W, Hh))
    Gt = G.copy()
    Gt[0] = (G[0] - W / 2.0 * G[2]) / s
    Gt[1] = (G[1] - Hh / 2.0 * G[2]) / s
    a1 = Gt[0, 0] * Gt[0, 1] + Gt[1, 0] * Gt[1, 1]
    b1 = Gt[2, 0] * Gt[2, 1]
    a2 = Gt[0, 0] ** 2 + Gt[1, 0] ** 2 - Gt[0, 1] ** 2 - Gt[1, 1] ** 2
    b2 = Gt[2, 0] ** 2 - Gt[2, 1] ** 2
    A = np.array([a1, a2])
    B = np.array([b1, b2])
    if float(A @ A) < 1e-18:
        return None
    u = -float(A @ B) / float(A @ A)            # u = s²/f²
    if not u > 0:
        return None
    f = s / math.sqrt(u)
    ests = [s / math.sqrt(-b / a) for a, b in ((a1, b1), (a2, b2))
            if abs(a) > 0.05 * math.sqrt(float(A @ A)) and -b / a > 0]
    consistency = (max(ests) - min(ests)) / f if len(ests) == 2 else None
    Ki = np.linalg.inv(Kmat(f, W, Hh))
    M = Ki @ G
    m1, m2, m3 = M[:, 0], M[:, 1], M[:, 2]
    lam = (np.linalg.norm(m1) + np.linalg.norm(m2)) / 2.0
    if lam <= 0:
        return None
    if (M @ np.array([ref_world[0], ref_world[1], 1.0]))[2] < 0:   # punktiem jābūt priekšā kamerai
        lam = -lam
    r1, r2 = m1 / lam, m2 / lam
    # kolonnas = pasaules asis kamerā ⇒ pasaule→kamera rotācija (rindas = kameras asis pasaulē)
    Rwc = _orthonormal(np.column_stack([r1 / np.linalg.norm(r1), r2 / np.linalg.norm(r2),
                                        np.cross(r1, r2) / (np.linalg.norm(np.cross(r1, r2)) + 1e-15)]))
    t = m3 / lam
    C = -Rwc.T @ t
    handed = "right"
    if C[2] < 0:                                  # kreisā koordinātu sistēma (X pa kreisi)
        D = np.diag([-1.0, 1.0, -1.0])
        Rwc, C, handed = Rwc @ D, D @ C, "left"
    return camera_params(f, Rwc, C, W, Hh, pinhole_consistency=consistency, handedness=handed)


# =============================================================================== Levenberg–Marquardt
def _lm(fun, x0, iters: int = 60, tol: float = 1e-12):
    x = np.asarray(x0, dtype=np.float64).copy()
    r = fun(x)
    cost = float(r @ r)
    lam = 1e-3
    J = None
    for _ in range(iters):
        J = np.empty((len(r), len(x)))
        for j in range(len(x)):
            h = 1e-6 * max(1.0, abs(x[j]))
            xp = x.copy()
            xp[j] += h
            J[:, j] = (fun(xp) - r) / h
        A, g = J.T @ J, J.T @ r
        step_ok = False
        for _ in range(12):
            try:
                dx = np.linalg.solve(A + lam * (np.diag(np.diag(A)) + 1e-9 * np.eye(len(x))), -g)
            except np.linalg.LinAlgError:
                lam *= 10
                continue
            xn = x + dx
            rn = fun(xn)
            cn = float(rn @ rn)
            if np.isfinite(cn) and cn < cost:
                step_ok = True
                lam = max(lam / 10, 1e-12)
                break
            lam *= 10
        if not step_ok:
            break
        done = cost - cn < tol * (1.0 + cost)
        x, r, cost = xn, rn, cn
        if done:
            break
    return x, r, J


# =============================================================================== ievades sagatavošana
def _num(v, lo=-1e7, hi=1e7) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise CalibError("bad_input") from None
    if not math.isfinite(x) or not lo <= x <= hi:
        raise CalibError("bad_input")
    return x


def _px(p, W, Hh) -> np.ndarray:
    if not isinstance(p, (list, tuple)) or len(p) != 2:
        raise CalibError("bad_input")
    return np.array([_num(p[0], -1.0, 2.0) * W, _num(p[1], -1.0, 2.0) * Hh])


def _ref_sigma(r: dict, d: float, o: dict) -> float:
    if r.get("sigma_m") not in (None, ""):
        return max(_num(r["sigma_m"], 1e-6, 1e4), 1e-4)
    if r.get("measured") is False:
        return o["preset_rel"] * d
    return o["ref_abs_m"] + o["ref_rel"] * d


def _lines_px(raw, W, Hh, code: str) -> list[np.ndarray]:
    out = []
    for ln in raw or []:
        pts = ln.get("pts") if isinstance(ln, dict) else ln
        if not pts or len(pts) < 2 or len(pts) > 50:
            continue
        p = np.array([_px(q, W, Hh) for q in pts])
        if np.linalg.norm(p[-1] - p[0]) < 8:
            continue
        out.append(p)
    if len(out) > 60:
        raise CalibError("too_many_inputs")
    return out


def _segment(r, W, Hh, o, code="need_scale") -> dict:
    if not isinstance(r, dict) or r.get("a") is None or r.get("b") is None:
        raise CalibError(code)
    d = _num(r.get("dist_m"), 0.05, 20000)
    a, b = _px(r["a"], W, Hh), _px(r["b"], W, Hh)
    if np.linalg.norm(a - b) < 3:
        raise CalibError("segment_too_short")
    return {"a": a, "b": b, "dist": d, "sigma": _ref_sigma(r, d, o)}


def _prep(method: str, inp: dict, W: int, Hh: int, o: dict) -> dict:
    inp = inp or {}
    if method == "points":
        raw = inp.get("points") or []
        if len(raw) > 200:
            raise CalibError("too_many_inputs")
        used = []
        for i, p in enumerate(raw):
            if not isinstance(p, dict) or p.get("enabled", True) is False:
                continue
            w = p.get("world")
            if not w or len(w) != 2 or w[0] in (None, "") or w[1] in (None, "") or p.get("img") is None:
                continue
            sig = p.get("sigma_m")
            used.append({"i": i, "img": _px(p["img"], W, Hh),
                         "world": np.array([_num(w[0], -1e5, 1e5), _num(w[1], -1e5, 1e5)]),
                         "sigma": max(_num(sig, 1e-6, 100), 1e-4) if sig not in (None, "") else o["world_m"]})
        return {"points": used, "n_raw": len(raw)}
    if method == "lanes":
        lines = _lines_px(inp.get("lines"), W, Hh, "need_2_lines")
        n = len(lines)
        if n < 2:
            raise CalibError("need_2_lines", n=n)
        if inp.get("offsets_m"):
            offs = [_num(x, -1e4, 1e4) for x in inp["offsets_m"]]
        else:
            ws = inp.get("widths") or []
            if len(ws) < n - 1 or any(w in (None, "") for w in ws[:n - 1]):
                raise CalibError("need_widths", n=n - 1)
            ws = [_num(w, 0.3, 60) for w in ws[:n - 1]]
            offs = [0.0] + list(np.cumsum(ws))
        if len(offs) != n:
            raise CalibError("need_widths", n=n - 1)
        ws_sig = inp.get("width_sigma_m")
        if isinstance(ws_sig, (list, tuple)):
            wsig = [_num(x, 1e-5, 10) for x in ws_sig[:n - 1]] + [o["width_m"]] * max(0, n - 1 - len(ws_sig))
        else:
            wsig = [_num(ws_sig, 1e-5, 10) if ws_sig not in (None, "") else o["width_m"]] * (n - 1)
        refs = [_segment(r, W, Hh, o, "need_longitudinal_ref") for r in (inp.get("refs") or [])[:40]]
        if not refs:
            raise CalibError("need_longitudinal_ref")
        roll = inp.get("roll", "auto")
        return {"lines": lines, "offsets": np.array(offs, float), "width_sigma": np.array(wsig[:n - 1]),
                "refs": refs, "roll": roll if roll in ("auto", "zero", "free") else "auto"}
    if method == "vanishing":
        road = _lines_px(inp.get("road_lines"), W, Hh, "need_2_road_lines")
        cross = _lines_px(inp.get("cross_lines"), W, Hh, "need_cross_lines")
        if len(road) < 2:
            raise CalibError("need_2_road_lines", n=len(road))
        P = {"road": road, "cross": cross, "focal": None, "scale": None, "height": None}
        if inp.get("focal_px") not in (None, ""):
            P["focal"] = _num(inp["focal_px"], 50, 1e6)
        if len(cross) < 2 and P["focal"] is None:
            raise CalibError("need_cross_lines", n=len(cross))
        if inp.get("scale"):
            P["scale"] = _segment(inp["scale"], W, Hh, o)
        elif inp.get("height_m") not in (None, ""):
            hv = inp["height_m"]
            val = _num(hv.get("value") if isinstance(hv, dict) else hv, 0.3, 500)
            sig = hv.get("sigma_m") if isinstance(hv, dict) else None
            P["height"] = (val, _num(sig, 1e-4, 50) if sig not in (None, "") else 0.05)
        else:
            raise CalibError("need_scale")
        return P
    raise CalibError("bad_method")


# =============================================================================== kodola risinātāji
def _degeneracy(pts: np.ndarray) -> float:
    """0 = deģenerēts (punkti uz vienas taisnes) … ~1 = labi izkliedēts."""
    c = pts - pts.mean(0)
    s = np.linalg.svd(c, compute_uv=False)
    if s[0] <= 0:
        return 0.0
    if len(pts) == 4:
        d2 = max(float(np.sum((a - b) ** 2)) for a in pts for b in pts) or 1.0
        tri = []
        for k in range(4):
            a, b, c3 = [pts[j] for j in range(4) if j != k]
            tri.append(abs((b[0] - a[0]) * (c3[1] - a[1]) - (b[1] - a[1]) * (c3[0] - a[0])) / 2.0 / d2)
        return float(min(min(tri) * 8.0, s[1] / s[0]))
    return float(s[1] / s[0])


def _hull(pts: np.ndarray) -> np.ndarray:
    p = np.asarray(pts, dtype=np.float32).reshape(-1, 2)
    if len(p) < 3:
        return p.astype(np.float64)
    return cv2.convexHull(p).reshape(-1, 2).astype(np.float64)


def _core_points(P: dict, W, Hh, o, robust: bool = True) -> dict:
    pts = P["points"]
    n = len(pts)
    if n < 4:
        raise CalibError("need_4_points", n=n)
    img = np.array([p["img"] for p in pts])
    wld = np.array([p["world"] for p in pts])
    dw, di = _degeneracy(wld), _degeneracy(img)
    if min(dw, di) < 0.02:
        raise CalibError("points_collinear")
    mask = np.ones(n, bool)
    if robust and n >= 6:
        thr = max(3.0, 4.0 * o["click_px"])
        Gr, m = cv2.findHomography(wld, img, cv2.RANSAC, thr, maxIters=3000, confidence=0.999)
        if Gr is not None and m is not None and int(m.sum()) >= 4:
            mask = m.ravel().astype(bool)
    G, _ = cv2.findHomography(wld[mask], img[mask], 0)
    if G is None or not np.all(np.isfinite(G)):
        raise CalibError("solve_failed")
    c = wld[mask].mean(0)
    if (G @ np.array([c[0], c[1], 1.0]))[2] < 0:
        G = -G
    Hi = np.linalg.inv(G)
    wp, ww = apply_h(Hi, img)
    res_m = np.linalg.norm(wp - wld, axis=1)
    ip, _ = apply_h(G, wld)
    res_px = np.linalg.norm(ip - img, axis=1)
    loo = np.full(n, np.nan)
    idx = np.flatnonzero(mask)
    if len(idx) >= 5:
        for k in idx:
            m2 = mask.copy()
            m2[k] = False
            Gk, _ = cv2.findHomography(wld[m2], img[m2], 0)
            if Gk is not None:
                loo[k] = float(np.linalg.norm(apply_h(np.linalg.inv(Gk), img[k:k + 1])[0][0] - wld[k]))
    per = [{"i": p["i"], "res_m": float(res_m[j]), "res_px": float(res_px[j]),
            "res_vec_m": [float(wp[j, 0] - wld[j, 0]), float(wp[j, 1] - wld[j, 1])],
            "proj_px": [float(ip[j, 0]), float(ip[j, 1])], "img_px": [float(img[j, 0]), float(img[j, 1])],
            "loo_m": None if np.isnan(loo[j]) else float(loo[j]), "outlier": bool(not mask[j])}
           for j, p in enumerate(pts)]
    ok = res_m[mask]
    fin = loo[~np.isnan(loo)]
    return {"G": G, "region": _hull(wld[mask]), "camera": None,
            "fit": {"n": int(mask.sum()), "n_total": n, "dof": int(2 * mask.sum() - 8),
                    "rms_m": float(np.sqrt(np.mean(ok ** 2))), "max_m": float(ok.max()),
                    "rms_px": float(np.sqrt(np.mean(res_px[mask] ** 2))),
                    "loo_m": float(np.sqrt(np.mean(fin ** 2))) if len(fin) else None,
                    "loo_max_m": float(fin.max()) if len(fin) else None,
                    "outliers": [p["i"] for j, p in enumerate(pts) if not mask[j]],
                    "degeneracy": min(dw, di)},
            "points": per, "mask": mask, "assumptions": []}


def _lanes_setup(P: dict, W, Hh):
    lines = P["lines"]
    fits = [fit_line(p) for p in lines]
    xb = []
    for l, _, _ in fits:
        if abs(l[0]) < 1e-6:
            raise CalibError("line_horizontal")
        xb.append(-(l[1] * Hh + l[2]) / l[0])
    order = np.argsort(xb)
    return [lines[i] for i in order], [fits[i][0] for i in order], order


def _lanes_residual_fn(lines, offs, refs, W, Hh, o, roll_mode, fixed_roll=0.0):
    sig = o["click_px"]

    def unpack(x):
        if roll_mode == "free":
            lf, pan, tilt, roll, lh, xc = x
        else:
            lf, pan, tilt, lh, xc = x
            roll = fixed_roll
        return math.exp(lf), pan, tilt, roll, math.exp(lh), xc

    def fun(x):
        f, pan, tilt, roll, h, xc = unpack(x)
        G = camera_G(f, pan, tilt, roll, h, xc, W, Hh)
        try:
            Gi = np.linalg.inv(G)
        except np.linalg.LinAlgError:
            return np.full(64, 1e6)
        r = []
        for pts, c in zip(lines, offs):
            l = Gi.T @ np.array([1.0, 0.0, -c])
            nn = math.hypot(l[0], l[1]) or 1e-12
            r.extend((_hom(pts) @ l) / nn / sig)
        for ref in refs:
            q, w = apply_h(Gi, [ref["a"], ref["b"]])
            if np.any(w <= 0) or not np.all(np.isfinite(q)):
                r.append(1e4)
                continue
            r.append((float(np.linalg.norm(q[0] - q[1])) - ref["dist"]) / ref["sigma"])
        if roll_mode == "free":
            r.append(roll / math.radians(10.0))   # vāja aprioritāte – stabilizē slikti nosacītus gadījumus
        return np.asarray(r, dtype=np.float64)
    return fun, unpack


def _core_lanes(P: dict, W, Hh, o, x0=None, ymin=None) -> dict:
    lines, ls, order = _lanes_setup(P, W, Hh)
    offs, refs = P["offsets"], P["refs"]
    V = vanishing_point(ls)
    Vp = _finite(V, 60 * max(W, Hh))
    if Vp is None:
        raise CalibError("vp_at_infinity")
    ally = np.concatenate([p[:, 1] for p in lines])
    if Vp[1] > ally.min():
        raise CalibError("vp_below_lines")
    roll_mode = P["roll"]
    if roll_mode == "auto":
        roll_mode = "free" if (len(lines) >= 3 or len(refs) >= 2) else "zero"
    fun, unpack = _lanes_residual_fn(lines, offs, refs, W, Hh, o, roll_mode)
    if x0 is None:
        best = None
        for f in np.geomspace(0.25 * W, 8.0 * W, 140):
            tilt = math.atan((Hh / 2.0 - Vp[1]) / f)
            pan = math.atan(-(Vp[0] - W / 2.0) * math.cos(tilt) / f)
            Gi = np.linalg.inv(camera_G(f, pan, tilt, 0.0, 1.0, 0.0, W, Hh))
            cp = []
            for pts in lines:
                q, w = apply_h(Gi, pts)
                if np.any(w <= 0):
                    break
                cp.append(float(q[:, 0].mean()))
            if len(cp) != len(lines):
                continue
            A = np.column_stack([cp, np.ones(len(cp))])
            (h, xc), *_ = np.linalg.lstsq(A, offs, rcond=None)
            if not h > 0:
                continue
            x = [math.log(f), pan, tilt] + ([0.0] if roll_mode == "free" else []) + [math.log(h), xc]
            r = fun(np.array(x))
            c = float(r @ r)
            if best is None or c < best[0]:
                best = (c, x)
        if best is None:
            raise CalibError("lanes_inconsistent")
        x0 = best[1]
    x, r, J = _lm(fun, x0, iters=80 if ymin is None else 25)
    f, pan, tilt, roll, h, xc = unpack(x)
    if not (0.1 * W < f < 50 * W) or not (0 < h < 1000):
        raise CalibError("lanes_inconsistent")
    G = camera_G(f, pan, tilt, roll, h, xc, W, Hh)
    Gi = np.linalg.inv(G)
    q, w = apply_h(Gi, np.vstack(lines))
    if np.any(w <= 0):
        raise CalibError("lanes_inconsistent")
    if ymin is None:
        ymin = float(q[:, 1].min())
    ymax = float(q[:, 1].max())
    G = G @ _shift(0.0, ymin)
    nl = len(lines)
    line_res = [float(np.sqrt(np.mean(r[sum(len(p) for p in lines[:k]):sum(len(p) for p in lines[:k + 1])] ** 2)))
                * o["click_px"] for k in range(nl)]
    Gi = np.linalg.inv(G)
    ref_out = []
    for ref in refs:
        qq, _ = apply_h(Gi, [ref["a"], ref["b"]])
        est = float(np.linalg.norm(qq[0] - qq[1]))
        ref_out.append({"dist_m": ref["dist"], "est_m": est, "err_m": est - ref["dist"], "sigma_m": ref["sigma"]})
    R = rot(pan, tilt, roll)
    cam = camera_params(f, R, [xc, -ymin, h], W, Hh)
    region = np.array([[offs.min(), 0.0], [offs.max(), 0.0], [offs.max(), ymax - ymin], [offs.min(), ymax - ymin]])
    nres = sum(len(p) for p in lines) + len(refs)
    return {"G": G, "region": region, "camera": cam, "x": x, "ymin": ymin,
            "fit": {"n": nres, "dof": int(nres - len(x)), "rms_px": float(np.sqrt(np.mean(np.square(line_res)))),
                    "rms_m": float(np.sqrt(np.mean([e["err_m"] ** 2 for e in ref_out]))),
                    "max_m": float(max(abs(e["err_m"]) for e in ref_out)), "loo_m": None},
            "lines": [{"input_index": int(order[k]), "offset_m": float(offs[k]), "rms_px": line_res[k]}
                      for k in range(nl)],
            "refs": ref_out, "vp": [float(Vp[0]), float(Vp[1])],
            "assumptions": ["principal_point_center", "square_pixels", "no_distortion"] +
                           (["roll_zero"] if roll_mode == "zero" else [])}


def _rot_from_vps(V1, V2, f, W, Hh, V3=None) -> np.ndarray:
    """Rotācija (rindas – kameras asis pasaulē) no ceļa virziena VP un šķērsvirziena (V2) vai
    vertikāles (V3) VP; ja nav neviena – pieņem sasvērumu 0."""
    Ki = np.linalg.inv(Kmat(f, W, Hh))
    rY = Ki @ V1
    rY /= np.linalg.norm(rY)
    if rY[2] < 0:
        rY = -rY
    if V2 is not None:
        rX = Ki @ V2
        rX /= np.linalg.norm(rX)
        if rX[0] < 0:
            rX = -rX
        rX = rX - (rX @ rY) * rY
        rX /= np.linalg.norm(rX)
        rZ = np.cross(rX, rY)
    elif V3 is not None:
        rZ = Ki @ V3
        rZ /= np.linalg.norm(rZ)
        if rZ[1] > 0:
            rZ = -rZ
        rZ = rZ - (rZ @ rY) * rY
        rZ /= np.linalg.norm(rZ)
        rX = np.cross(rY, rZ)
    else:
        rZ = np.cross([1.0, 0.0, 0.0], rY)
        rZ /= np.linalg.norm(rZ)
        if rZ[1] > 0:
            rZ = -rZ
        rX = np.cross(rY, rZ)
    # kolonnas = pasaules asis kameras koordinātēs ⇒ tā ir pasaule→kamera rotācija (rindas = kameras asis)
    return _orthonormal(np.column_stack([rX, rY, rZ]))


def _G_from(f, R, h, W, Hh) -> np.ndarray:
    t = -R @ np.array([0.0, 0.0, h])
    return Kmat(f, W, Hh) @ np.column_stack([R[:, 0], R[:, 1], t])


def _region_from_px(Gi, pts_px) -> np.ndarray:
    q, w = apply_h(Gi, pts_px)
    q = q[(w > 0) & np.all(np.isfinite(q), axis=1)]
    if len(q) < 3:
        raise CalibError("region_empty")
    return q


def _core_vanishing(P: dict, W, Hh, o, origin=None) -> dict:
    V1 = vanishing_point([fit_line(p)[0] for p in P["road"]])
    V1p = _finite(V1, 60 * max(W, Hh))
    if V1p is None:
        raise CalibError("vp_at_infinity")
    pp = np.array([W / 2.0, Hh / 2.0])
    V2 = V2p = None
    if len(P["cross"]) >= 2:
        V2 = vanishing_point([fit_line(p)[0] for p in P["cross"]])
        V2p = _finite(V2, 1e4 * max(W, Hh))
    f = P["focal"]
    assumptions = ["principal_point_center", "square_pixels", "no_distortion"]
    if f is None:
        if V2p is None:
            raise CalibError("vp2_at_infinity")
        f2 = -float((V1p - pp) @ (V2p - pp))
        if f2 <= 0:
            raise CalibError("vp_not_orthogonal")
        f = math.sqrt(f2)
    else:
        assumptions.append("focal_given")
        if V2 is None:
            assumptions.append("roll_zero")
    if not 0.05 * W < f < 100 * W:
        raise CalibError("focal_implausible", focal_px=f)
    R = _rot_from_vps(V1, V2, f, W, Hh)
    G1 = _G_from(f, R, 1.0, W, Hh)
    Gi1 = np.linalg.inv(G1)
    if P["scale"] is not None:
        sc = P["scale"]
        q, w = apply_h(Gi1, [sc["a"], sc["b"]])
        if np.any(w <= 0):
            raise CalibError("scale_above_horizon")
        h = sc["dist"] / float(np.linalg.norm(q[0] - q[1]))
    else:
        h = P["height"][0]
    G = _G_from(f, R, h, W, Hh)
    Gi = np.linalg.inv(G)
    pts = np.vstack(P["road"] + P["cross"] + ([np.array([P["scale"]["a"], P["scale"]["b"]])] if P["scale"] else []))
    q = _region_from_px(Gi, pts)
    if origin is None:
        origin = (float(q[:, 0].min()), float(q[:, 1].min()))
    G = G @ _shift(*origin)
    region = _hull(q - np.array(origin))
    sres = None
    if P["scale"] is not None:
        qq, _ = apply_h(np.linalg.inv(G), [P["scale"]["a"], P["scale"]["b"]])
        sres = float(np.linalg.norm(qq[0] - qq[1])) - P["scale"]["dist"]
    return {"G": G, "region": region, "origin": origin,
            "camera": camera_params(f, R, [-origin[0], -origin[1], h], W, Hh),
            "fit": {"n": len(P["road"]) + len(P["cross"]), "dof": 0, "rms_m": abs(sres or 0.0),
                    "max_m": abs(sres or 0.0), "loo_m": None},
            "vp": [float(V1p[0]), float(V1p[1])], "vp2": None if V2p is None else [float(V2p[0]), float(V2p[1])],
            "assumptions": assumptions}


# =============================================================================== Monte Karlo samplētāji
def _sampler(method: str, P: dict, core: dict, W, Hh, o):
    c = o["click_px"]

    def jit(p, rng):
        return p + rng.normal(0.0, c, np.shape(p))

    if method == "points":
        pts = [p for p, m in zip(P["points"], core["mask"]) if m]
        img = np.array([p["img"] for p in pts])
        wld = np.array([p["world"] for p in pts])
        sw = np.array([p["sigma"] for p in pts])[:, None]

        def s(rng):
            G, _ = cv2.findHomography(wld + rng.normal(0.0, 1.0, wld.shape) * sw, jit(img, rng), 0)
            return G
        return s
    if method == "lanes":
        def s(rng):
            Q = dict(P)
            Q["lines"] = [jit(p, rng) for p in P["lines"]]
            ws = np.diff(P["offsets"]) + rng.normal(0.0, 1.0, len(P["offsets"]) - 1) * P["width_sigma"]
            Q["offsets"] = np.concatenate([[P["offsets"][0]], P["offsets"][0] + np.cumsum(ws)])
            Q["refs"] = [{**r, "a": jit(r["a"], rng), "b": jit(r["b"], rng),
                          "dist": r["dist"] + rng.normal(0.0, r["sigma"])} for r in P["refs"]]
            return _core_lanes(Q, W, Hh, o, x0=core["x"], ymin=core["ymin"])["G"]
        return s
    if method == "vanishing":
        def s(rng):
            Q = dict(P)
            Q["road"] = [jit(p, rng) for p in P["road"]]
            Q["cross"] = [jit(p, rng) for p in P["cross"]]
            if P["scale"] is not None:
                sc = P["scale"]
                Q["scale"] = {**sc, "a": jit(sc["a"], rng), "b": jit(sc["b"], rng),
                              "dist": sc["dist"] + rng.normal(0.0, sc["sigma"])}
            if P["height"] is not None:
                Q["height"] = (P["height"][0] + rng.normal(0.0, P["height"][1]), P["height"][1])
            return _core_vanishing(Q, W, Hh, o, origin=core["origin"])["G"]
        return s
    raise CalibError("bad_method")


def _mc(sampler, n: int, seed: int = 20260601) -> list[np.ndarray]:
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(n):
        try:
            G = sampler(rng)
        except (CalibError, np.linalg.LinAlgError, cv2.error, ValueError, OverflowError, ZeroDivisionError):
            continue
        if G is not None and np.all(np.isfinite(G)) and abs(np.linalg.det(G)) > 1e-30:
            out.append(np.asarray(G, dtype=np.float64))
    return out


# =============================================================================== homogrāfijas palīgi
def norm_h(G_px: np.ndarray, W, Hh, ref_norm) -> np.ndarray:
    """Pikseļu G (pasaule→attēls) → normalizēta H (attēls 0..1 → pasaule), w = 1 atskaites punktā."""
    Hn = np.linalg.inv(G_px) @ _S(W, Hh)
    w = float((Hn @ np.array([ref_norm[0], ref_norm[1], 1.0]))[2])
    if abs(w) < 1e-15:
        raise CalibError("solve_failed")
    return Hn / w


def to_world(Hn, pts_norm) -> tuple[np.ndarray, np.ndarray]:
    return apply_h(Hn, pts_norm)


def to_image(Hn, world) -> tuple[np.ndarray, np.ndarray]:
    """Pasaule → normalizēts attēls; w>0 ⇔ punkts redzams (priekšā kamerai)."""
    return apply_h(np.linalg.inv(Hn), world)


def _along_mpp(Gn, P, d, W, Hh) -> np.ndarray:
    """Metri uz pikseli gar braukšanas virzienu d pasaules punktos P (pilnas izšķirtspējas px)."""
    P = np.asarray(P, dtype=np.float64).reshape(-1, 2)
    e = 0.05
    a, _ = apply_h(Gn, P)
    b, _ = apply_h(Gn, P + e * np.asarray(d))
    px = np.linalg.norm((b - a) * np.array([W, Hh]), axis=1)
    with np.errstate(divide="ignore"):
        return e / px


def _poly_chord(poly: np.ndarray, c: np.ndarray, d: np.ndarray) -> tuple[float, float] | None:
    """Taisnes c + s·d krustojums ar daudzstūri → (s_min, s_max)."""
    ss = []
    n = len(poly)
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        e = b - a
        den = d[0] * e[1] - d[1] * e[0]
        if abs(den) < 1e-12:
            continue
        s = ((a[0] - c[0]) * e[1] - (a[1] - c[1]) * e[0]) / den
        u = ((a[0] - c[0]) * d[1] - (a[1] - c[1]) * d[0]) / den
        if -1e-9 <= u <= 1 + 1e-9:
            ss.append(s)
    if len(ss) < 2:
        return None
    return min(ss), max(ss)


def _poly_area(p: np.ndarray) -> float:
    x, y = p[:, 0], p[:, 1]
    return 0.5 * abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))


def _clip_poly(subject: np.ndarray, clip: np.ndarray) -> np.ndarray:
    """Sazerlenda–Hodžmena nogriešana (clip – izliekts daudzstūris)."""
    def ccw(p):
        a = 0.5 * float(np.dot(p[:, 0], np.roll(p[:, 1], -1)) - np.dot(p[:, 1], np.roll(p[:, 0], -1)))
        return p if a > 0 else p[::-1]
    out = [tuple(p) for p in ccw(np.asarray(subject, float))]
    cl = ccw(np.asarray(clip, float))
    for i in range(len(cl)):
        a, b = cl[i], cl[(i + 1) % len(cl)]
        inp, out = out, []
        if not inp:
            break

        def inside(p):
            return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]) >= -1e-12

        def inter(p, q):
            x1, y1, x2, y2 = p[0], p[1], q[0], q[1]
            dx, dy = x2 - x1, y2 - y1
            ex, ey = b[0] - a[0], b[1] - a[1]
            den = dx * ey - dy * ex
            if abs(den) < 1e-15:
                return q
            t = ((a[0] - x1) * ey - (a[1] - y1) * ex) / den
            return (x1 + t * dx, y1 + t * dy)
        s = inp[-1]
        for e in inp:
            if inside(e):
                if not inside(s):
                    out.append(inter(s, e))
                out.append(e)
            elif inside(s):
                out.append(inter(s, e))
            s = e
    return np.array(out, dtype=np.float64).reshape(-1, 2)


# =============================================================================== ātruma nenoteiktība
def _rand_speed(Gn, P0, P1, v_kmh, fps, sig_px, time_s, window_s, W, Hh) -> dict:
    """Gadījuma ātruma kļūda izpildlaika regresijai (Kinematics): nesvērtā mazāko kvadrātu slīpuma
    dispersija Σσ²(t−t̄)²/(Σ(t−t̄)²)², σ_k = σ_px·m/px(k) ⊕ v·σ_t; logu mediāna ≈ σ_logs/√(T/logs)."""
    v = v_kmh / 3.6
    L = float(np.linalg.norm(P1 - P0))
    if L <= 0 or fps <= 0:
        return {"kmh": v_kmh, "rel_pct": None, "samples": 0, "duration_s": 0.0}
    dt = 1.0 / fps
    T = L / v
    n = int(T / dt) + 1
    if n < 3:
        return {"kmh": v_kmh, "rel_pct": None, "samples": n, "duration_s": T}
    t = np.arange(n) * dt
    d = (P1 - P0) / L
    Pk = P0 + np.outer(v * t, d)
    mpp = _along_mpp(Gn, Pk, d, W, Hh)
    sk2 = (sig_px * mpp) ** 2 + (v * time_s) ** 2

    def ols(idx):
        tt = t[idx] - t[idx].mean()
        sxx = float(tt @ tt)
        return math.sqrt(float(sk2[idx] @ (tt * tt))) / sxx if sxx > 0 else float("inf")
    s_full = ols(np.arange(n))
    nw = max(5, int(window_s / dt) + 1)
    if nw < n:
        starts = range(0, n - nw + 1, max(1, nw // 3))
        s_win = math.sqrt(np.mean([ols(np.arange(s0, s0 + nw)) ** 2 for s0 in starts]))
        s_win /= math.sqrt(max(1.0, T / window_s))
    else:
        s_win = s_full
    sig = max(s_full, s_win)
    return {"kmh": v_kmh, "rel_pct": 100.0 * sig / v, "samples": n, "duration_s": T}


# =============================================================================== kvalitāte
def _major_axis(P: np.ndarray) -> np.ndarray:
    c = P - P.mean(0)
    _, _, vt = np.linalg.svd(c, full_matrices=False)
    d = vt[0]
    return d if d[1] >= 0 else -d


def travel_dir(o: dict, method: str, region, Hn=None, zone_img=None) -> np.ndarray:
    """Braukšanas virziens pasaules plaknē: norādīts → (0,1) joslu/VP metodēm (Y gar ceļu pēc
    konstrukcijas) → punktu metodei mērīšanas zonas vai kalibrētā apgabala galvenā ass."""
    d = o.get("travel_dir")
    if d is not None:
        d = np.asarray(d, dtype=np.float64).ravel()[:2]
        n = float(np.linalg.norm(d))
        if n > 0 and np.all(np.isfinite(d)):
            return d / n
    if method != "points":
        return np.array([0.0, 1.0])
    P = None
    if zone_img is not None and Hn is not None:
        zw, ww = apply_h(Hn, zone_img)
        if np.all(ww > 0) and np.all(np.isfinite(zw)):
            P = zw
    if P is None:
        P = np.asarray(region, dtype=np.float64)
    return _major_axis(P) if len(P) >= 3 else np.array([0.0, 1.0])


def _w(code: str, level: str, **params) -> dict:
    return {"code": code, "level": level, "params": params}


def _measure_sigma(Hn, Hs, a, b, click_norm) -> tuple[float, float, float]:
    """Attāluma starp diviem attēla punktiem (normalizēti) mērījums un nenoteiktība:
    (d, σ_kalibrācija no MC, σ_klikšķi)."""
    q, _ = apply_h(Hn, [a, b])
    d = float(np.linalg.norm(q[0] - q[1]))
    sc = 0.0
    if Hs:
        ds = []
        for H in Hs:
            qq, ww = apply_h(H, [a, b])
            if np.all(ww > 0):
                ds.append(float(np.linalg.norm(qq[0] - qq[1])))
        if len(ds) >= 10:   # 68 % pārklājuma intervāla pusplatums (JCGM 101) – noturīgs pret retiem izlēcējiem
            sc = float(np.percentile(ds, 84.135) - np.percentile(ds, 15.865)) / 2.0
    g = 0.0
    for k, (pt, ax) in enumerate(((a, 0), (a, 1), (b, 0), (b, 1))):
        aa, bb = list(map(float, a)), list(map(float, b))
        tgt = aa if k < 2 else bb
        tgt[ax] += click_norm[ax]
        qq, _ = apply_h(Hn, [aa, bb])
        g += (float(np.linalg.norm(qq[0] - qq[1])) - d) ** 2
    return d, sc, math.sqrt(g)


def _rating(warnings: list[dict]) -> str:
    lv = {w["level"] for w in warnings}
    return "red" if "red" in lv else ("amber" if "amber" in lv else "green")


def _finish(method: str, core: dict, Gs: list, W: int, Hh: int, checks, zone, o: dict,
            extra_warnings=None) -> dict:
    G = core["G"]
    region = np.asarray(core["region"], dtype=np.float64)
    rc = region.mean(0)
    rc_img, _ = apply_h(G, [rc])
    ref = rc_img[0] / np.array([W, Hh])
    Hn = norm_h(G, W, Hh, ref)
    Gn = np.linalg.inv(Hn)
    Hs = []
    for g in Gs:
        try:
            Hs.append(norm_h(g, W, Hh, ref))
        except (CalibError, np.linalg.LinAlgError):
            pass
    warnings = list(extra_warnings or [])
    fit = core["fit"]
    sx, sy = o["click_px"] / W, o["click_px"] / Hh
    # ------------------------------------------------ kalibrētais apgabals attēlā
    reg_img, reg_w = apply_h(Gn, region)
    region_img = reg_img.tolist() if np.all(reg_w > 0) else None
    # ------------------------------------------------ mērīšanas zona
    zone_info = None
    zpoly = np.asarray(zone, dtype=np.float64).reshape(-1, 2) if zone is not None and len(zone) >= 3 else None
    dvec = travel_dir(o, method, region, Hn, zpoly)
    zone_src = "measurement_zone" if zpoly is not None else "calibrated_region"
    if zpoly is None and region_img is not None:
        zpoly = np.asarray(region_img)
    speed = None
    chord = None
    if zpoly is not None:
        zw, zww = apply_h(Hn, zpoly)
        if np.any(zww <= 0) or not np.all(np.isfinite(zw)):
            warnings.append(_w("zone_beyond_horizon", "red"))
        else:
            zone_info = {"source": zone_src, "image": zpoly.tolist(), "world": zw.tolist()}
            inter = _clip_poly(zw, _hull(region)) if len(region) >= 3 else np.zeros((0, 2))
            za = _poly_area(zw)
            outside = 1.0 - (_poly_area(inter) / za if za > 0 and len(inter) >= 3 else 0.0)
            zone_info["outside_fraction"] = max(0.0, outside)
            if outside > 0.5:
                warnings.append(_w("zone_extrapolation", "red", pct=round(100 * outside)))
            elif outside > 0.1:
                warnings.append(_w("zone_extrapolation", "amber", pct=round(100 * outside)))
            cw = zw.mean(0)
            ch = _poly_chord(zw, cw, dvec)
            if ch:
                P0, P1 = cw + ch[0] * dvec, cw + ch[1] * dvec
                L = ch[1] - ch[0]
                p01, _ = apply_h(Gn, [P0, P1])
                mpp = _along_mpp(Gn, [P0, P1], dvec, W, Hh)
                chord = {"p0": p01[0].tolist(), "p1": p01[1].tolist(), "length_m": L,
                         "mpp_near": float(min(mpp)), "mpp_far": float(max(mpp))}
                zone_info["chord"] = chord
                if L < RATING["min_path_m"]:
                    warnings.append(_w("zone_too_short", "red", length_m=round(L, 1)))
                if chord["mpp_far"] > RATING["mpp_red"]:
                    warnings.append(_w("low_resolution_far", "red", mpp=round(chord["mpp_far"], 3)))
                elif chord["mpp_far"] > RATING["mpp_amber"]:
                    warnings.append(_w("low_resolution_far", "amber", mpp=round(chord["mpp_far"], 3)))
                # sistemātiskā (kalibrācijas) relatīvā nenoteiktība gar trajektoriju
                d0, sc, _ = _measure_sigma(Hn, Hs, chord["p0"], chord["p1"], (0.0, 0.0))
                rel_sys = sc / d0 if d0 > 0 else None
                scale = max(1.0, W / float(o.get("imgsz") or 960))
                sig_px = o["det_px"] * scale * math.sqrt(1.0 + 1.0 / 12.0)
                fps = float(o.get("fps") or 25.0)
                table = [_rand_speed(Gn, P0, P1, v, fps, sig_px, o["time_s"], float(o.get("window_s") or 1.2), W, Hh)
                         for v in sorted(set(SPEEDS_KMH) | {int(o.get("speed_kmh") or 90)})]
                for r in table:
                    if r["rel_pct"] is not None and rel_sys is not None:
                        r["total_pct"] = math.hypot(r["rel_pct"], 100 * rel_sys)
                        r["u95_pct"] = 2 * r["total_pct"]
                        r["u95_kmh"] = r["u95_pct"] * r["kmh"] / 100.0
                vref = int(o.get("speed_kmh") or 90)
                at = next(r for r in table if r["kmh"] == vref)
                speed = {"ref_kmh": vref, "fps": fps, "sigma_px": sig_px, "path_m": L,
                         "rel_systematic_pct": None if rel_sys is None else 100 * rel_sys,
                         "u95_systematic_pct": None if rel_sys is None else 200 * rel_sys,
                         "rel_random_pct": at["rel_pct"], "u95_pct": at.get("u95_pct"),
                         "u95_kmh": at.get("u95_kmh"), "samples": at["samples"], "table": table}
                if rel_sys is None or len(Hs) < 20:
                    warnings.append(_w("mc_unstable", "amber", n=len(Hs)))
                else:
                    u = 200 * rel_sys
                    if u > RATING["sys_u95_red"]:
                        warnings.append(_w("systematic_uncertainty", "red", u95_pct=round(u, 2)))
                    elif u > RATING["sys_u95_green"]:
                        warnings.append(_w("systematic_uncertainty", "amber", u95_pct=round(u, 2)))
                rp = at["rel_pct"]
                if rp is None:
                    warnings.append(_w("too_few_samples", "red", samples=at["samples"]))
                elif rp > RATING["rand_red"]:
                    warnings.append(_w("random_uncertainty", "red", pct=round(rp, 2), kmh=vref))
                elif rp > RATING["rand_green"]:
                    warnings.append(_w("random_uncertainty", "amber", pct=round(rp, 2), kmh=vref))
                if fit.get("loo_m") is not None and L > 0:
                    lr = 100 * fit["loo_m"] * math.sqrt(2) / L
                    fit["loo_rel_pct"] = lr
                    if lr > RATING["loo_red"]:
                        warnings.append(_w("loo_error", "red", pct=round(lr, 2)))
                    elif lr > RATING["loo_green"]:
                        warnings.append(_w("loo_error", "amber", pct=round(lr, 2)))
            else:
                warnings.append(_w("zone_invalid", "amber"))
    else:
        warnings.append(_w("no_zone", "amber"))
    # ------------------------------------------------ neatkarīgie kontroles attālumi
    chk_out = []
    for i, c in enumerate(checks or []):
        try:
            a = [_num(c["a"][0], -1, 2), _num(c["a"][1], -1, 2)]
            b = [_num(c["b"][0], -1, 2), _num(c["b"][1], -1, 2)]
            true = _num(c.get("dist_m"), 0.01, 20000)
        except (CalibError, KeyError, TypeError, IndexError):
            continue
        q, ww = apply_h(Hn, [a, b])
        if np.any(ww <= 0):
            chk_out.append({"i": i, "dist_m": true, "valid": False})
            warnings.append(_w("check_beyond_horizon", "red", i=i + 1))
            continue
        d, sc, sk = _measure_sigma(Hn, Hs, a, b, (sx, sy))
        st = c.get("sigma_m")
        st = _num(st, 1e-5, 100) if st not in (None, "") else o["ref_abs_m"] + o["ref_rel"] * true
        err = d - true
        sig = math.sqrt(sc ** 2 + sk ** 2 + st ** 2)
        pct = 100 * err / true
        z = err / sig if sig > 0 else float("inf")
        status = "ok"
        if abs(pct) > RATING["check_red"] and abs(z) > 2:
            status = "fail"
        elif abs(pct) > RATING["check_green"] and abs(z) > 2:
            status = "warn"
        chk_out.append({"i": i, "label": str(c.get("label") or "")[:60], "dist_m": true, "measured_m": d,
                        "err_m": err, "err_pct": pct, "sigma_m": sig, "z": z, "status": status, "valid": True})
        if status == "fail":
            warnings.append(_w("check_failed", "red", i=i + 1, pct=round(pct, 2)))
        elif status == "warn":
            warnings.append(_w("check_failed", "amber", i=i + 1, pct=round(pct, 2)))
    if not chk_out:
        warnings.append(_w("no_checks", "amber"))
    # ------------------------------------------------ redundance, izlēcēji, ģeometrija
    if fit.get("dof", 0) <= 0 and not chk_out:
        warnings.append(_w("no_redundancy", "amber"))
    if fit.get("outliers"):
        warnings.append(_w("outliers_excluded", "amber", points=[i + 1 for i in fit["outliers"]]))
    if fit.get("degeneracy") is not None and fit["degeneracy"] < 0.08:
        warnings.append(_w("points_nearly_collinear", "amber", value=round(fit["degeneracy"], 3)))
    if Hh < 720:
        warnings.append(_w("low_resolution", "amber", height=Hh))
    # ------------------------------------------------ kamera
    cam = core.get("camera")
    if cam is None:
        cam = camera_from_G(G, W, Hh, rc)
        if cam and cam.get("pinhole_consistency") is not None and cam["pinhole_consistency"] > 0.15:
            warnings.append(_w("pinhole_inconsistent", "amber", pct=round(100 * cam["pinhole_consistency"])))
    if cam and Hs:
        fs = []
        for g in Hs[:80]:
            cc = camera_from_G(np.linalg.inv(g @ np.linalg.inv(_S(W, Hh))), W, Hh, rc)
            if cc:
                fs.append(cc["focal_px"])
        if len(fs) >= 10:
            cam["focal_sigma_px"] = float(np.std(fs, ddof=1))
            if cam["focal_sigma_px"] / cam["focal_px"] > 0.1:
                warnings.append(_w("focal_ill_conditioned", "info",
                                   pct=round(100 * cam["focal_sigma_px"] / cam["focal_px"])))
    if cam and zone_info:
        zc = np.asarray(zone_info["world"]).mean(0)
        dh = float(np.hypot(zc[0] - cam["position_m"][0], zc[1] - cam["position_m"][1]))
        cam["zone_distance_m"] = dh
        cam["zone_slant_m"] = float(math.hypot(dh, cam["height_m"]))
    # ------------------------------------------------ h_cov (normalizētās H parametru kovariācija)
    h_cov = None
    if len(Hs) >= 20:
        h_cov = np.cov(np.array([h.ravel() for h in Hs]).T).tolist()
    hor = horizon(Hn)
    if zone_info and hor and hor["visible"]:
        pass
    quality = {"rms_m": fit.get("rms_m"), "max_m": fit.get("max_m"), "rms_px": fit.get("rms_px"),
               "loo_m": fit.get("loo_m"), "loo_max_m": fit.get("loo_max_m"), "loo_rel_pct": fit.get("loo_rel_pct"),
               "dof": fit.get("dof"), "n": fit.get("n"),
               "check_errors": [{k: c[k] for k in ("i", "dist_m", "measured_m", "err_m", "err_pct", "sigma_m",
                                                   "status") if k in c} for c in chk_out],
               "mpp_near": chord["mpp_near"] if chord else None, "mpp_far": chord["mpp_far"] if chord else None,
               "speed": speed, "mc_samples": len(Hs), "h_cov": h_cov,
               "uncertainty_model": {k: o[k] for k in UNC}}
    rating = _rating(warnings)
    quality["rating"] = rating
    quality["reasons"] = [w["code"] for w in warnings if w["level"] == rating and rating != "green"]
    synth = synthetic_points(Hn, region)
    return {"ok": True, "method": method, "frame_size": [W, Hh], "homography": Hn.tolist(),
            "image_points": synth["image_points"], "world_points": synth["world_points"],
            "camera": cam, "quality": quality, "warnings": warnings,
            "assumptions": core.get("assumptions", []), "region": {"world": region.tolist(), "image": region_img},
            "zone": zone_info, "checks": chk_out, "horizon": hor, "travel_dir": dvec.tolist(),
            "diagnostics": {k: core[k] for k in ("points", "lines", "refs", "vp", "vp2") if k in core},
            "_Hs": Hs}


# =============================================================================== publiskā saskarne
def solve(method: str, inputs: dict, frame_size, checks=None, zone=None, opts: dict | None = None,
          mc_n: int = 120, overlays: dict | None = None) -> dict:
    """Kalibrācijas aprēķins (bez blakusefektiem). Atgriež vārdnīcu ar ok=False un kļūdas kodu, ja
    ievades nepietiek; citādi homogrāfiju, sintētiskos punktus, kameru, kvalitāti un pārklājumus."""
    W, Hh = int(frame_size[0]), int(frame_size[1])
    if not (16 <= W <= 20000 and 16 <= Hh <= 20000):
        return {"ok": False, "method": method, "error": {"code": "bad_frame_size", "params": {}}}
    o = {**UNC, **{k: v for k, v in (opts or {}).items() if v is not None}}
    try:
        if method not in ("points", "lanes", "vanishing"):
            raise CalibError("bad_method")
        P = _prep(method, inputs, W, Hh, o)
        core = {"points": _core_points, "lanes": _core_lanes, "vanishing": _core_vanishing}[method](P, W, Hh, o)
        Gs = _mc(_sampler(method, P, core, W, Hh, o), max(0, min(int(mc_n), 2000)))
        res = _finish(method, core, Gs, W, Hh, checks, zone, o)
    except CalibError as e:
        return {"ok": False, "method": method, "frame_size": [W, Hh],
                "error": {"code": e.code, "params": _clean(e.params)}}
    except (np.linalg.LinAlgError, cv2.error, ValueError, ZeroDivisionError, OverflowError) as e:
        log.debug("kalibrācija neizdevās: %s", e)
        return {"ok": False, "method": method, "frame_size": [W, Hh], "error": {"code": "solve_failed", "params": {}}}
    _attach_overlays(res, overlays or {}, o)
    return _clean(res)


def _attach_overlays(res: dict, ov: dict, o: dict):
    Hn = np.asarray(res["homography"])
    Hs = res.pop("_Hs", [])
    region = np.asarray(res["region"]["world"])
    out = {"grid": grid(Hn, float(ov.get("grid_step") or 5.0), region) if ov.get("grid_step", 5) else [],
           "residuals": []}
    for p in (res.get("diagnostics") or {}).get("points") or []:
        W, Hh = res["frame_size"]
        out["residuals"].append({"i": p["i"], "from": [p["img_px"][0] / W, p["img_px"][1] / Hh],
                                 "to": [p["proj_px"][0] / W, p["proj_px"][1] / Hh], "outlier": p["outlier"]})
    try:
        sz = suggest_zone(Hn, region, res["frame_size"], {**o, "_dir": res.get("travel_dir")}, Hs)
    except (CalibError, np.linalg.LinAlgError, ValueError):
        sz = None
    res["suggested_zone"] = sz
    res["overlays"] = out


def _clean(o):
    """JSON drošs: numpy → python, NaN/inf → None."""
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items() if not str(k).startswith("_")}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, np.ndarray):
        return _clean(o.tolist())
    if isinstance(o, (np.floating, float)):
        x = float(o)
        return x if math.isfinite(x) else None
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    return o


def synthetic_points(Hn, region) -> dict:
    """≥4 sintētiski punktu pāri (kalibrētā apgabala taisnstūra stūri), kas precīzi atjauno
    homogrāfiju esošajā izpildlaikā (geometry.Calibration). Secība: tuvu-kr., tuvu-lab., tālu-lab., tālu-kr."""
    Hn = np.asarray(Hn, dtype=np.float64)
    Gn = np.linalg.inv(Hn)
    r = np.asarray(region, dtype=np.float64)
    x0, x1 = float(r[:, 0].min()), float(r[:, 0].max())
    y0, y1 = float(r[:, 1].min()), float(r[:, 1].max())
    if x1 - x0 < 0.5:
        x0, x1 = x0 - 1.0, x1 + 1.0
    if y1 - y0 < 0.5:
        y1 = y0 + 2.0
    for _ in range(40):
        wp = np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]])
        ip, w = apply_h(Gn, wp)
        if np.all(w > 0) and np.all(np.isfinite(ip)) and np.all(np.abs(ip) < 3):
            break
        y1 = y0 + 0.8 * (y1 - y0)
    else:
        raise CalibError("region_empty")
    return {"image_points": [[round(float(x), 9), round(float(y), 9)] for x, y in ip],
            "world_points": [[round(float(x), 5), round(float(y), 5)] for x, y in wp]}


def horizon(Hn) -> dict | None:
    """Ceļa plaknes horizonts normalizētās attēla koordinātēs (H 3. rinda: w = 0)."""
    h = np.asarray(Hn, dtype=np.float64)[2]
    if abs(h[1]) > 1e-12:
        xs = np.array([-0.05, 1.05])
        ys = -(h[0] * xs + h[2]) / h[1]
        pts = np.column_stack([xs, ys])
    elif abs(h[0]) > 1e-12:
        x = -h[2] / h[0]
        pts = np.array([[x, -0.05], [x, 1.05]])
    else:
        return None
    vis = bool(np.any((pts[:, 1] >= 0) & (pts[:, 1] <= 1)) or (pts[0, 1] < 0) != (pts[1, 1] < 0))
    # puse, kurā atrodas ceļš (w>0), lai saskarne var iekrāsot "debesis"
    g = 1.0 if (h @ np.array([0.5, 1.0, 1.0])) > 0 else -1.0
    return {"pts": pts.tolist(), "visible": vis, "ground_below": bool(g > 0)}


def grid(Hn, step: float, region, extend: float = 0.6, samples: int = 72) -> list[dict]:
    """Metriskā režģa līnijas (X = konst., Y = konst.) normalizētās attēla koordinātēs."""
    step = max(0.5, float(step))
    Hn = np.asarray(Hn, dtype=np.float64)
    Gn = np.linalg.inv(Hn)
    r = np.asarray(region, dtype=np.float64)
    x0, x1 = float(r[:, 0].min()), float(r[:, 0].max())
    y0, y1 = float(r[:, 1].min()), float(r[:, 1].max())
    px = max(3.5, 0.3 * (x1 - x0))
    ly = max(10.0, y1 - y0)
    xa, xb, ya, yb = x0 - px, x1 + px, y0 - 0.25 * ly, y1 + extend * ly
    while (xb - xa) / step + (yb - ya) / step > 260:
        step *= 2
    out = []

    def poly(wp, axis, val):
        ip, w = apply_h(Gn, wp)
        ok = (w > 1e-9) & np.all(np.isfinite(ip), axis=1) & np.all(np.abs(ip - 0.5) < 1.0, axis=1)
        seg = []
        for k in range(len(ip)):
            if ok[k]:
                seg.append([round(float(ip[k, 0]), 5), round(float(ip[k, 1]), 5)])
            elif seg:
                if len(seg) > 1:
                    out.append({"axis": axis, "value": val, "pts": seg})
                seg = []
        if len(seg) > 1:
            out.append({"axis": axis, "value": val, "pts": seg})
    for xv in np.arange(math.floor(xa / step) * step, xb + 1e-9, step):
        poly(np.column_stack([np.full(samples, xv), np.linspace(ya, yb, samples)]), "x", round(float(xv), 3))
    for yv in np.arange(math.floor(ya / step) * step, yb + 1e-9, step):
        poly(np.column_stack([np.linspace(xa, xb, samples // 3), np.full(samples // 3, yv)]), "y", round(float(yv), 3))
    return out


def project_world(Hn, world_pts) -> list:
    """Pasaules daudzstūris (m) → normalizēts attēls; neredzamie punkti → None."""
    ip, w = to_image(Hn, world_pts)
    return [[float(p[0]), float(p[1])] if wk > 0 and np.all(np.isfinite(p)) else None for p, wk in zip(ip, w)]


def suggest_zone(Hn, region, frame_size, o: dict | None = None, Hs=None) -> dict | None:
    """Ieteicamā mērīšanas zona: kalibrētajā apgabalā (bez ekstrapolācijas), pilnībā attēlā, ar
    mazāko paredzamo izpildlaika ātruma nenoteiktību atsauces ātrumā."""
    o = {**UNC, **(o or {})}
    W, Hh = int(frame_size[0]), int(frame_size[1])
    Hn = np.asarray(Hn, dtype=np.float64)
    u = np.asarray(o.get("_dir") if o.get("_dir") is not None else (0.0, 1.0), dtype=np.float64)
    u = u / (np.linalg.norm(u) or 1.0)
    pv = np.array([u[1], -u[0]])
    Bm = np.column_stack([pv, u])            # lokālās (l, s) → pasaule
    Gn = np.linalg.inv(Hn) @ np.array([[Bm[0, 0], Bm[0, 1], 0], [Bm[1, 0], Bm[1, 1], 0], [0, 0, 1.0]])
    Hn = np.linalg.inv(Gn)
    r = _hull(np.asarray(region, dtype=np.float64) @ Bm)
    if len(r) < 3:
        return None
    y_lo, y_hi = float(r[:, 1].min()), float(r[:, 1].max())
    xs = []
    ys = np.linspace(y_lo, y_hi, 36)
    for y in ys:
        ch = _poly_chord(r, np.array([0.0, y]), np.array([1.0, 0.0]))
        xs.append(ch)
    scale = max(1.0, W / float(o.get("imgsz") or 960))
    sig_px = o["det_px"] * scale * math.sqrt(1 + 1 / 12)
    fps = float(o.get("fps") or 25.0)
    vref = float(o.get("speed_kmh") or 90)
    win = float(o.get("window_s") or 1.2)
    m = 0.03
    best = None
    for i in range(len(ys)):
        for j in range(i + 1, len(ys)):
            if ys[j] - ys[i] < RATING["min_path_m"] or xs[i] is None or xs[j] is None:
                continue
            xl, xr = max(xs[i][0], xs[j][0]), min(xs[i][1], xs[j][1])
            if xr - xl < 1.0:
                continue
            xc = (xl + xr) / 2
            wp = np.array([[xl, ys[i]], [xr, ys[i]], [xr, ys[j]], [xl, ys[j]]])
            ip, w = apply_h(Gn, wp)
            if np.any(w <= 0) or ip[:, 1].max() > 1 - m or ip[:, 1].min() < m:
                continue
            if ip[:, 0].min() < 0 or ip[:, 0].max() > 1:
                for _ in range(12):        # sašaurina sāniski, līdz zona ir attēlā
                    xl, xr = xc - 0.4 * (xr - xl), xc + 0.4 * (xr - xl)
                    wp = np.array([[xl, ys[i]], [xr, ys[i]], [xr, ys[j]], [xl, ys[j]]])
                    ip, w = apply_h(Gn, wp)
                    if np.all(w > 0) and ip[:, 0].min() >= 0 and ip[:, 0].max() <= 1:
                        break
                else:
                    continue
            rs = _rand_speed(Gn, np.array([xc, ys[i]]), np.array([xc, ys[j]]), vref, fps, sig_px, o["time_s"], win,
                             W, Hh)
            if rs["rel_pct"] is None:
                continue
            if best is None or rs["rel_pct"] < best[0] - 1e-9:
                best = (rs["rel_pct"], wp, ip, rs)
    if best is None:
        return None
    rel, wp, ip, rs = best
    sys_pct = None
    if Hs:
        p0, _ = apply_h(Gn, [[wp[0, 0] / 2 + wp[1, 0] / 2, wp[0, 1]]])
        p1, _ = apply_h(Gn, [[wp[0, 0] / 2 + wp[1, 0] / 2, wp[2, 1]]])
        d, sc, _ = _measure_sigma(Hn, Hs, p0[0], p1[0], (0.0, 0.0))
        sys_pct = 100 * sc / d if d > 0 else None
    return {"image": ip.tolist(), "world": (wp @ Bm.T).tolist(), "length_m": float(wp[2, 1] - wp[0, 1]),
            "rel_random_pct": rel, "rel_systematic_pct": sys_pct, "ref_kmh": vref, "samples": rs["samples"]}


def measure(Hn, a, b, frame_size, h_cov=None, click_px: float = 1.0) -> dict:
    """Lineāls: attālums metros starp diviem attēla punktiem ± nenoteiktība (k=1)."""
    Hn = np.asarray(Hn, dtype=np.float64)
    W, Hh = frame_size
    a = [_num(a[0], -1, 2), _num(a[1], -1, 2)]
    b = [_num(b[0], -1, 2), _num(b[1], -1, 2)]
    q, w = apply_h(Hn, [a, b])
    if np.any(w <= 0) or not np.all(np.isfinite(q)):
        return {"valid": False, "reason": "beyond_horizon"}
    d, _, sk = _measure_sigma(Hn, None, a, b, (click_px / W, click_px / Hh))
    sc = 0.0
    if h_cov is not None:
        C = np.asarray(h_cov, dtype=np.float64)
        if C.shape == (9, 9):
            g = np.zeros(9)
            base = Hn.ravel()
            for k in range(9):
                e = 1e-7 * max(1.0, abs(base[k]))
                Hp = (base + np.eye(9)[k] * e).reshape(3, 3)
                qq, _ = apply_h(Hp, [a, b])
                g[k] = (float(np.linalg.norm(qq[0] - qq[1])) - d) / e
            sc = math.sqrt(max(0.0, float(g @ C @ g)))
    return {"valid": True, "distance_m": d, "sigma_m": math.hypot(sc, sk), "sigma_cal_m": sc, "sigma_click_m": sk,
            "a_world": q[0].tolist(), "b_world": q[1].tolist(),
            "mpp_a": float(_along_mpp(np.linalg.inv(Hn), [q[0]], (q[1] - q[0]) / (d or 1), W, Hh)[0])}


# =============================================================================== automātiskais ieteikums
def _area_resize(g: np.ndarray, s: float) -> np.ndarray:
    """Apgabala vidējošanas mērogošana (s ≤ 1) ar numpy – bez OpenCV paralēlās izpildes."""
    def mat(n_in: int) -> np.ndarray:
        n_out = max(1, int(round(n_in * s)))
        lo = np.arange(n_out)[:, None] / s
        i = np.arange(n_in)[None, :]
        w = np.clip(np.minimum(i + 1, lo + 1 / s) - np.maximum(i, lo), 0.0, None)
        return (w / w.sum(axis=1, keepdims=True)).astype(np.float32)
    return mat(g.shape[0]) @ g.astype(np.float32) @ mat(g.shape[1]).T


def _detect_segments(frame: np.ndarray) -> np.ndarray | None:
    """LSD līniju segmenti (x1, y1, x2, y2) kadra pikseļos vai None.
    Pelēktoņi un mērogošana (≤1600 px platums × LSD standarta 0,8) tiek veikti ar numpy, bet LSD – bez
    iekšējās mērogošanas: rezultāts ir atkārtojams neatkarīgi no OpenCV paralēlās izpildes stāvokļa
    (Windows: pavedienu izpildlaika konflikts ar citām bibliotēkām izraisa cv2.error cvtColor/resize)."""
    try:
        f = np.asarray(frame, dtype=np.float32)
        g = f if f.ndim == 2 else f[..., :3] @ np.array([0.114, 0.587, 0.299], np.float32)
        sc = min(1.0, 1600.0 / g.shape[1]) * 0.8
        gs = np.ascontiguousarray(np.clip(_area_resize(g, sc) + 0.5, 0, 255).astype(np.uint8))
        det = cv2.createLineSegmentDetector(cv2.LSD_REFINE_STD, 1.0).detect(gs)[0]
        return None if det is None else det.reshape(-1, 4).astype(np.float64) / sc
    except (cv2.error, ValueError, MemoryError) as e:
        log.warning("Līniju segmentu noteikšana neizdevās: %s", e)
        return None


def _seg_info(lines4: np.ndarray):
    """Segmenti (x1,y1,x2,y2) → taisnes, viduspunkti, vienības virzieni, garumi."""
    a, b = lines4[:, :2], lines4[:, 2:4]
    d = b - a
    ln = np.linalg.norm(d, axis=1)
    u = d / (ln[:, None] + 1e-12)
    L = np.cross(np.column_stack([a, np.ones(len(a))]), np.column_stack([b, np.ones(len(b))]))
    L /= np.linalg.norm(L[:, :2], axis=1, keepdims=True) + 1e-12
    return L, (a + b) / 2, u, ln


def _vp_angles(V, mid, u) -> np.ndarray:
    """Leņķis (grādos) starp segmenta virzienu un virzienu no tā viduspunkta uz VP."""
    if abs(V[2]) > 1e-12:
        to = V[:2] / V[2] - mid
    else:
        to = np.tile(V[:2], (len(mid), 1))
    n = np.linalg.norm(to, axis=1) + 1e-12
    c = np.abs(np.sum(to * u, axis=1)) / n
    return np.degrees(np.arccos(np.clip(c, 0, 1)))


def _ransac_vp(L, mid, u, wt, rng, iters=500, thr=1.5, accept=None):
    n = len(L)
    if n < 2:
        return None
    best = None
    for _ in range(iters):
        i, j = rng.choice(n, 2, replace=False)
        V = np.cross(L[i], L[j])
        nv = np.linalg.norm(V)
        if nv < 1e-12:
            continue
        V = V / nv
        if accept is not None and not accept(V):
            continue
        inl = _vp_angles(V, mid, u) < thr
        sc = float(wt[inl].sum())
        if best is None or sc > best[0]:
            best = (sc, V, inl)
    if best is None or best[2].sum() < 2:
        return None
    _, V, inl = best
    for _ in range(2):
        V = vanishing_point(L[inl], wt[inl])
        inl2 = _vp_angles(V, mid, u) < thr
        if inl2.sum() < 2:
            break
        inl = inl2
    if accept is not None and not accept(V):
        return None
    return V, inl


def _focal_from(V1p, V, W, Hh):
    p = _finite(V, 1e5 * max(W, Hh))
    if p is None:
        return None
    pp = np.array([W / 2.0, Hh / 2.0])
    f2 = -float((V1p - pp) @ (p - pp))
    return math.sqrt(f2) if f2 > 0 else None


def auto_calibrate(trajs: list, frame_size, frame=None, vehicle_boxes=None, zone=None, checks=None,
                   opts: dict | None = None, mc_n: int = 120, overlays: dict | None = None) -> dict:
    """Automātisks kalibrācijas IETEIKUMS no satiksmes trajektorijām (CameraWorker.traj_log).
    Atgriež arī godīgu ticamību (0..1) ar iemesliem. Nekad netiek piemērots automātiski."""
    W, Hh = int(frame_size[0]), int(frame_size[1])
    o = {**UNC, **{k: v for k, v in (opts or {}).items() if v is not None}}
    rng = np.random.default_rng(20260602)
    diag = math.hypot(W, Hh)
    reasons = []
    try:
        # ---------------- 1) VP1 no trajektorijām
        segs, tw = [], []
        for tr in trajs or []:
            pts = np.asarray(tr.get("pts") or [], dtype=np.float64).reshape(-1, 2) * np.array([W, Hh])
            if len(pts) < 5:
                continue
            l, rms, length = fit_line(pts)
            if length < 0.08 * diag or rms > max(3.0, 0.01 * length):
                continue
            c = pts.mean(0)
            d = pts[-1] - pts[0]
            d /= np.linalg.norm(d) + 1e-12
            segs.append(np.concatenate([c - d * length / 2, c + d * length / 2]))
            tw.append(length)
        if len(segs) < 6:
            raise CalibError("auto_few_tracks", n=len(segs), need=6)
        L, mid, u, ln = _seg_info(np.array(segs))
        r1 = _ransac_vp(L, mid, u, np.array(tw), rng, iters=400, thr=1.5)
        if r1 is None:
            raise CalibError("auto_no_vp")
        V1, inl1 = r1
        V1p = _finite(V1, 60 * max(W, Hh))
        if V1p is None or V1p[1] > float(np.median(mid[:, 1])):
            raise CalibError("auto_no_vp")
        resid = _vp_angles(V1, mid[inl1], u[inl1])
        c_vp1 = min(1.0, inl1.sum() / 20.0) * float(inl1.mean())
        reasons.append({"code": "auto_tracks", "params": {"used": int(inl1.sum()), "total": len(segs)}})
        # ---------------- 2) VP2 (šķērsvirziens) un VP3 (vertikāle) no līniju segmentiem
        fmin, fmax = W / (2 * math.tan(math.radians(70))), W / (2 * math.tan(math.radians(5)))
        V2 = V3 = None
        f2 = f3 = None
        sup2 = sup3 = 0.0
        if frame is not None:
            s4 = _detect_segments(frame)
            if s4 is not None and len(s4):
                s4 = s4[np.linalg.norm(s4[:, 2:] - s4[:, :2], axis=1) > 0.012 * diag]
                if vehicle_boxes:   # transportlīdzekļu malas ir uzticamāks šķērsvirziena avots
                    vb = np.asarray(vehicle_boxes, dtype=np.float64).reshape(-1, 4) * np.array([W, Hh, W, Hh])
                    m_ = (s4[:, :2] + s4[:, 2:]) / 2
                    inside = np.zeros(len(s4), bool)
                    for x1, y1, x2, y2 in vb:
                        inside |= (m_[:, 0] >= x1) & (m_[:, 0] <= x2) & (m_[:, 1] >= y1) & (m_[:, 1] <= y2)
                else:
                    inside = np.zeros(len(s4), bool)
                Ls, ms, us, ls = _seg_info(s4)
                to1 = _vp_angles(V1, ms, us)
                ang = np.degrees(np.arctan2(np.abs(us[:, 1]), np.abs(us[:, 0])))   # 0 = horizontāls
                vert = (ang > 70) & (to1 > 3)
                cross = (ang < 40) & (to1 > 3)

                def acc(fun):
                    def a(V):
                        f = fun(V)
                        return f is not None and fmin < f < fmax
                    return a
                fF = lambda V: _focal_from(V1p, V, W, Hh)  # noqa: E731
                wts = ls * np.where(inside, 3.0, 1.0)
                if cross.sum() >= 4:
                    r2 = _ransac_vp(Ls[cross], ms[cross], us[cross], wts[cross], rng, 600, 1.0, acc(fF))
                    if r2 is not None:
                        V2, i2 = r2
                        f2, sup2 = fF(V2), float(i2.sum())
                if vert.sum() >= 4:
                    r3 = _ransac_vp(Ls[vert], ms[vert], us[vert], wts[vert], rng, 600, 1.0, acc(fF))
                    if r3 is not None:
                        V3, i3 = r3
                        f3, sup3 = fF(V3), float(i3.sum())
        if f2 and f3 and abs(f2 - f3) / ((f2 + f3) / 2) < 0.15:
            f = (f2 * sup2 + f3 * sup3) / (sup2 + sup3)
            sf = max(abs(f2 - f3) / 2, 0.03 * f)
            c_f, fsrc = 1.0, "vp2+vp3"
        elif f2 and (not f3 or sup2 >= sup3):
            f, sf, fsrc = f2, 0.10 * f2, "vp2"
            c_f = 0.7 if sup2 >= 12 else 0.45
            if f3:
                reasons.append({"code": "auto_focal_disagree", "params": {"f2": round(f2), "f3": round(f3)}})
                c_f *= 0.7
        elif f3:
            f, sf, fsrc = f3, 0.10 * f3, "vp3"
            c_f = 0.65 if sup3 >= 12 else 0.4
        else:
            f = W / (2 * math.tan(math.radians(30)))
            sf, fsrc, c_f = 0.3 * f, "assumed", 0.15
            reasons.append({"code": "auto_focal_assumed", "params": {"hfov_deg": 60}})
        use2 = V2 if fsrc in ("vp2", "vp2+vp3") else None
        use3 = V3 if fsrc in ("vp3", "vp2+vp3") and use2 is None else None

        def build(V1_, f_, V2_, V3_, h_):
            R_ = _rot_from_vps(V1_, V2_, f_, W, Hh, V3_)
            return _G_from(f_, R_, h_, W, Hh), R_
        G1, R = build(V1, f, use2, use3, 1.0)
        Gi1 = np.linalg.inv(G1)
        # ---------------- 3) mērogs: ES numura zīmes platums / auto platums
        hp, hc = [], []

        def h_from(q, wpx, length, z=0.0):
            Q, w = apply_h(Gi1, [q])
            if w[0] <= 0:
                return None
            q2, _ = apply_h(G1, [Q[0] + np.array([0.05, 0.0])])
            e = q2[0] - q
            e /= np.linalg.norm(e) + 1e-12
            half = (wpx / 2.0) / max(abs(e[0]), 0.3)
            ab, ww = apply_h(Gi1, [q - half * e, q + half * e])
            if np.any(ww <= 0):
                return None
            d1 = float(np.linalg.norm(ab[0] - ab[1]))
            if d1 <= 0:
                return None
            h = length / d1
            if z:   # zīme ir augstāk par ceļu → tuvāk kamerai; 2 iterācijas
                depth_g = 1.0 / w[0] if w[0] > 0 else None
                rz = R[:, 2]   # pasaules Z kameras koordinātēs
                for _ in range(2):
                    if depth_g:
                        dg = depth_g * h
                        h = length * dg / (dg + z * rz[2]) / d1
            return h
        for tr in trajs or []:
            boxes = np.asarray(tr.get("boxes") or [], dtype=np.float64).reshape(-1, 4)
            for pb in tr.get("plate_boxes") or []:
                pb = np.asarray(pb, dtype=np.float64).ravel()
                if len(pb) >= 8:
                    vy2 = pb[7]
                elif len(pb) == 4 and len(boxes):
                    cx_, cy_ = (pb[0] + pb[2]) / 2, (pb[1] + pb[3]) / 2
                    cand = boxes[(boxes[:, 0] <= cx_) & (boxes[:, 2] >= cx_) & (boxes[:, 1] <= cy_) & (boxes[:, 3] >= cy_)]
                    if not len(cand):
                        continue
                    vy2 = float(cand[np.argmin(np.abs(cand[:, 3] - pb[3]))][3])
                else:
                    continue
                wpx = (pb[2] - pb[0]) * W
                if wpx < 12:
                    continue
                h = h_from(np.array([(pb[0] + pb[2]) / 2 * W, vy2 * Hh]), wpx, PLATE_W_M, PLATE_HEIGHT_M)
                if h:
                    hp.append(h)
            if tr.get("cls", "car") == "car":
                for x1, y1, x2, y2 in boxes:
                    wpx = (x2 - x1) * W
                    if wpx < 25 or x1 < 0.005 or x2 > 0.995 or y2 > 0.995:
                        continue
                    h = h_from(np.array([(x1 + x2) / 2 * W, y2 * Hh]), wpx, CAR_WIDTH_M)
                    if h:
                        hc.append(h)
        if len(hp) >= 5 or (len(hp) >= 2 and len(hc) < 8):
            h = float(np.median(hp))
            mad = float(np.median(np.abs(np.array(hp) - h))) * 1.4826
            sh = math.hypot(mad / math.sqrt(len(hp)), (0.03 if len(hp) >= 5 else 0.06) * h)
            c_s = min(1.0, len(hp) / 15.0) * max(0.1, 1.0 - 3.0 * mad / h)
            ssrc = "plates"
        elif len(hc) >= 8:
            h = float(np.percentile(hc, 25))       # sānskats palielina rāmi → apakšējā kvartile
            sh = 0.08 * h
            c_s, ssrc = 0.35 * min(1.0, len(hc) / 30.0), "car_width"
        else:
            raise CalibError("auto_no_scale", plates=len(hp), cars=len(hc))
        reasons.append({"code": "auto_scale_" + ssrc, "params": {"n": len(hp) if ssrc == "plates" else len(hc)}})
        G, R = build(V1, f, use2, use3, h)
        Gi = np.linalg.inv(G)
        allp = np.vstack([np.asarray(t.get("pts") or [], dtype=np.float64).reshape(-1, 2) for t in trajs or []
                          if t.get("pts")]) * np.array([W, Hh])
        q = _region_from_px(Gi, allp)
        lo = np.percentile(q, 3, axis=0)
        hi = np.percentile(q, 97, axis=0)
        origin = (float(lo[0]), float(lo[1]))
        G = G @ _shift(*origin)
        region = np.array([[0, 0], [hi[0] - lo[0], 0], [hi[0] - lo[0], hi[1] - lo[1]], [0, hi[1] - lo[1]]], float)
        # ---------------- 4) ātruma ticamība (saprātīguma pārbaude)
        Gi = np.linalg.inv(G)
        sp = []
        for tr in trajs or []:
            t_ = np.asarray(tr.get("t") or [], dtype=np.float64)
            pts = np.asarray(tr.get("pts") or [], dtype=np.float64).reshape(-1, 2) * np.array([W, Hh])
            if len(t_) != len(pts) or len(t_) < 4 or t_[-1] - t_[0] < 0.5:
                continue
            ww, w = apply_h(Gi, pts)
            if np.any(w <= 0):
                continue
            A = np.column_stack([t_ - t_[0], np.ones(len(t_))])
            vx = np.linalg.lstsq(A, ww[:, 0], rcond=None)[0][0]
            vy = np.linalg.lstsq(A, ww[:, 1], rcond=None)[0][0]
            sp.append(math.hypot(vx, vy) * 3.6)
        med_kmh = float(np.median(sp)) if sp else None
        sv1 = max(1.0, float(np.sqrt(np.mean(np.radians(resid) ** 2))) * float(np.linalg.norm(V1p - mid[inl1].mean(0))))
        conf_in = max(0.0, min(1.0, c_vp1 * c_f * c_s))
        o2 = dict(o)
        o2.setdefault("travel_dir", (0.0, 1.0))
        cam_extra = {"focal_source": fsrc}
        cam = camera_params(f, R, [-origin[0], -origin[1], h], W, Hh, **cam_extra)

        def sampler(rg):
            V1j = np.array([*(V1p + rg.normal(0, sv1, 2)), 1.0])
            fj = max(fmin, f + rg.normal(0, sf))
            V2j = None if use2 is None else np.array([*(_finite(use2, 1e9) + rg.normal(0, 3.0, 2)), 1.0]) \
                if _finite(use2, 1e9) is not None else use2
            V3j = None if use3 is None else np.array([*(_finite(use3, 1e9) + rg.normal(0, 3.0, 2)), 1.0]) \
                if _finite(use3, 1e9) is not None else use3
            Gj, _ = build(V1j, fj, V2j, V3j, max(0.3, h + rg.normal(0, sh)))
            return Gj @ _shift(*origin)
        core = {"G": G, "region": region, "camera": cam,
                "fit": {"n": int(inl1.sum()), "dof": 0, "rms_m": None, "max_m": None, "loo_m": None},
                "vp": [float(V1p[0]), float(V1p[1])],
                "vp2": None if use2 is None or _finite(use2, 1e9) is None else _finite(use2, 1e9).tolist(),
                "assumptions": ["principal_point_center", "square_pixels", "no_distortion"] +
                               (["roll_zero"] if use2 is None and use3 is None else [])}
        Gs = _mc(sampler, mc_n)
        extra = [_w("auto_unverified", "amber")]
        if med_kmh is not None and o.get("posted_kmh"):
            ratio = med_kmh / float(o["posted_kmh"])
            if not 0.4 <= ratio <= 1.8:
                extra.append(_w("auto_speed_implausible", "red", median_kmh=round(med_kmh), posted=o["posted_kmh"]))
        res = _finish("auto", core, Gs, W, Hh, checks, zone, o2, extra)
        # Ticamība = ievades faktoru reizinājums, ierobežots ar MC sistemātisko nenoteiktību (u95 ≥ 10 % → 0)
        u95 = ((res["quality"].get("speed") or {}).get("u95_systematic_pct"))
        conf = min(conf_in, max(0.0, 1.0 - u95 / 10.0)) if u95 is not None else 0.5 * conf_in
        label = "high" if conf >= 0.7 else ("medium" if conf >= 0.4 else "low")
        if label != "high":
            reasons.append({"code": "auto_confidence_" + label, "params": {"u95_pct": None if u95 is None else round(u95, 1)}})
    except CalibError as e:
        return {"ok": False, "method": "auto", "frame_size": [W, Hh], "error": {"code": e.code, "params": _clean(e.params)}}
    except (np.linalg.LinAlgError, cv2.error, ValueError, ZeroDivisionError, OverflowError) as e:
        log.debug("auto kalibrācija neizdevās: %s", e)
        return {"ok": False, "method": "auto", "frame_size": [W, Hh], "error": {"code": "solve_failed", "params": {}}}
    res["auto"] = {"confidence": conf, "label": label, "reasons": reasons, "focal_source": fsrc,
                   "scale_source": ssrc, "plates": len(hp), "cars": len(hc), "tracks_used": int(inl1.sum()),
                   "tracks_total": len(segs), "median_speed_kmh": med_kmh,
                   "vp1": [float(V1p[0]) / W, float(V1p[1]) / Hh],
                   "trajectories": [[[round(float(x), 5), round(float(y), 5)] for x, y in s.reshape(2, 2) /
                                     np.array([W, Hh])] for s, k in zip(np.array(segs), inl1) if k][:200]}
    # Ieteikums operatoram: sintētiskie punkti kā "points" metodes sākumpunkts (jāpārbauda ar kontroli)
    res["suggestion"] = {"method": "points", "inputs": {"points": [
        {"img": ip, "world": wp, "sigma_m": 0.25, "label": f"A{k + 1}"}
        for k, (ip, wp) in enumerate(zip(res["image_points"], res["world_points"]))]}}
    _attach_overlays(res, overlays or {}, o)
    return _clean(res)


# =============================================================================== izpildlaika palīgi
def _s(v, n: int = 60) -> str:
    return str(v if v is not None else "")[:n]


def _pt(p):
    return [float(p[0]), float(p[1])] if isinstance(p, (list, tuple)) and len(p) == 2 else None


def _f(v):
    try:
        x = float(v)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def _seg_in(r) -> dict | None:
    if not isinstance(r, dict):
        return None
    out = {"a": _pt(r.get("a")), "b": _pt(r.get("b")), "dist_m": _f(r.get("dist_m"))}
    for k in ("sigma_m",):
        if _f(r.get(k)) is not None:
            out[k] = _f(r[k])
    if r.get("measured") is not None:
        out["measured"] = bool(r["measured"])
    for k in ("label", "preset"):
        if r.get(k):
            out[k] = _s(r[k])
    return out


def sanitize_inputs(method: str, inp: dict | None) -> dict:
    """Saglabājamā ievade: tikai zināmie lauki ar pareiziem tipiem (klienta dati netiek glabāti neapstrādāti)."""
    inp = inp if isinstance(inp, dict) else {}
    lines = lambda key: [{"pts": [q for q in (_pt(x) for x in (ln.get("pts") if isinstance(ln, dict) else ln) or [])  # noqa: E731
                                  if q][:50], **({"label": _s(ln.get("label"))} if isinstance(ln, dict) and ln.get("label") else {})}
                         for ln in (inp.get(key) or [])[:60] if isinstance(ln, (dict, list))]
    if method == "points":
        pts = []
        for p in (inp.get("points") or [])[:200]:
            if not isinstance(p, dict):
                continue
            w = p.get("world") if isinstance(p.get("world"), (list, tuple)) else [None, None]
            q = {"img": _pt(p.get("img")), "world": [_f(w[0]) if len(w) > 0 else None, _f(w[1]) if len(w) > 1 else None]}
            if p.get("enabled") is False:
                q["enabled"] = False
            if _f(p.get("sigma_m")) is not None:
                q["sigma_m"] = _f(p["sigma_m"])
            if p.get("label"):
                q["label"] = _s(p["label"])
            pts.append(q)
        return {"points": pts}
    if method == "lanes":
        out = {"lines": lines("lines"), "widths": [_f(x) for x in (inp.get("widths") or [])[:59]],
               "refs": [x for x in (_seg_in(r) for r in (inp.get("refs") or [])[:40]) if x and x["a"] and x["b"]
                        and x["dist_m"]]}
        if inp.get("offsets_m"):
            out["offsets_m"] = [_f(x) for x in inp["offsets_m"][:60]]
        ws = inp.get("width_sigma_m")
        if isinstance(ws, (list, tuple)):
            out["width_sigma_m"] = [_f(x) for x in ws[:59]]
        elif _f(ws) is not None:
            out["width_sigma_m"] = _f(ws)
        if inp.get("roll") in ("auto", "zero", "free"):
            out["roll"] = inp["roll"]
        if inp.get("width_preset"):
            out["width_preset"] = _s(inp["width_preset"])
        return out
    if method == "vanishing":
        out = {"road_lines": lines("road_lines"), "cross_lines": lines("cross_lines")}
        sc = _seg_in(inp.get("scale"))
        if sc and sc["a"] and sc["b"] and sc["dist_m"]:
            out["scale"] = sc
        hv = inp.get("height_m")
        if isinstance(hv, dict):
            out["height_m"] = {"value": _f(hv.get("value")), "sigma_m": _f(hv.get("sigma_m"))}
        elif _f(hv) is not None:
            out["height_m"] = _f(hv)
        if _f(inp.get("focal_px")) is not None:
            out["focal_px"] = _f(inp["focal_px"])
        return out
    return {}


def sanitize_checks(checks) -> list[dict]:
    return [x for x in (_seg_in(c) for c in (checks or [])[:60]) if x and x["a"] and x["b"] and x["dist_m"]]


def traj_entry(cls: str, samples, plate_boxes=(), max_pts: int = 40) -> dict | None:
    """CameraWorker āķis: pabeigta celiņa trajektorija → traj_log ieraksts.
    samples: [(t, x, y, x1, y1, x2, y2)] normalizēti (atskaites punkts + rāmis); izretina līdz max_pts."""
    s = list(samples or [])
    if len(s) < 5:
        return None
    if len(s) > max_pts:
        idx = np.linspace(0, len(s) - 1, max_pts).round().astype(int)
        s = [s[i] for i in idx]
    r5 = lambda v: round(float(v), 5)  # noqa: E731
    return {"cls": str(cls), "t": [round(float(x[0]), 3) for x in s], "pts": [[r5(x[1]), r5(x[2])] for x in s],
            "boxes": [[r5(x[3]), r5(x[4]), r5(x[5]), r5(x[6])] for x in s],
            "plate_boxes": [[r5(v) for v in pb] for pb in list(plate_boxes or [])[:12]]}


def cite(cal_or_cam: dict | None) -> dict:
    """Pārkāpuma mērījumam pievienojamās kalibrācijas atsauces (versija + SHA-256)."""
    c = (cal_or_cam or {}).get("calibration", cal_or_cam) if isinstance(cal_or_cam, dict) else None
    if not isinstance(c, dict) or not c.get("hash"):
        return {}
    return {"calibration_version": c.get("version"), "calibration_hash": c.get("hash"),
            "calibration_method": c.get("method"),
            "calibration_rating": (c.get("quality") or {}).get("rating")}


def median_stack(frames: list) -> np.ndarray:
    """Laika mediāna ("tīrs fons" bez transportlīdzekļiem), apstrādāta joslās, lai ierobežotu atmiņu."""
    st = np.stack(frames)
    out = np.empty(st.shape[1:], np.uint8)
    for y in range(0, st.shape[1], 96):
        out[y:y + 96] = np.median(st[:, y:y + 96], axis=0).round().astype(np.uint8)
    return out


# =============================================================================== versiju vēsture
META = ("version", "hash", "prev_hash", "saved_at", "saved_ts", "saved_by", "comment", "rollback_of", "camera_id")


def canonical(o):
    """Kanoniska forma jaucējvērtībai: sakārtotas atslēgas, float → 10 zīmīgie cipari, veseli → int, -0 → 0."""
    if isinstance(o, dict):
        return {str(k): canonical(v) for k, v in sorted(o.items(), key=lambda kv: str(kv[0]))}
    if isinstance(o, (list, tuple)):
        return [canonical(v) for v in o]
    if isinstance(o, np.ndarray):
        return canonical(o.tolist())
    if isinstance(o, (bool, np.bool_)):
        return bool(o)
    if isinstance(o, (int, np.integer)):
        return int(o)
    if isinstance(o, (float, np.floating)):
        x = float(o)
        if not math.isfinite(x):
            return None
        x = float(f"{x:.10g}")
        return int(x) if x.is_integer() and abs(x) < 2 ** 53 else x   # 1.0 ≡ 1 (JS JSON neatšķir)
    return o


def canonical_json(o) -> str:
    return json.dumps(canonical(o), sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def record_hash(rec: dict) -> str:
    return hashlib.sha256(canonical_json({k: v for k, v in rec.items() if k != "hash"}).encode("utf-8")).hexdigest()


def _flatten(o, p="") -> dict:
    out = {}
    if isinstance(o, dict):
        for k, v in o.items():
            out.update(_flatten(v, f"{p}.{k}" if p else str(k)))
    elif isinstance(o, list) and o and all(isinstance(v, dict) for v in o):
        for i, v in enumerate(o):
            out.update(_flatten(v, f"{p}[{i}]"))
    else:
        out[p] = o
    return out


def diff_records(a: dict | None, b: dict | None, skip=("quality.h_cov",)) -> list[dict]:
    """Izmaiņas starp divām kalibrācijas versijām (lauka ceļš → vecā/jaunā vērtība)."""
    fa = {k: v for k, v in _flatten(canonical(a or {})).items() if k.split(".")[0] not in META and k not in skip}
    fb = {k: v for k, v in _flatten(canonical(b or {})).items() if k.split(".")[0] not in META and k not in skip}
    out = []
    for k in sorted(set(fa) | set(fb)):
        if fa.get(k) != fb.get(k):
            out.append({"path": k, "old": fa.get(k), "new": fb.get(k)})
    return out


class CalibStore:
    """Pievienošanas režīma (append-only) kalibrāciju vēsture: <data>/calibration/<cam>/v<N>.json.
    Katra versija satur iepriekšējās jaucējvērtību (prev_hash) – vēsturi nevar nemanāmi pārrakstīt."""

    def __init__(self, base: Path):
        self.base = Path(base)
        self._lock = threading.Lock()

    def _dir(self, cid: str) -> Path:
        if not CID_RE.match(cid or ""):
            raise CalibError("bad_camera_id")
        return self.base / cid

    def versions(self, cid: str) -> list[int]:
        d = self._dir(cid)
        if not d.exists():
            return []
        return sorted(int(m.group(1)) for p in d.glob("v*.json") if (m := re.fullmatch(r"v(\d+)\.json", p.name)))

    def get(self, cid: str, v: int) -> dict | None:
        p = self._dir(cid) / f"v{int(v)}.json"
        if not p.exists():
            return None
        return json.loads(p.read_text(encoding="utf-8"))

    def head(self, cid: str) -> dict | None:
        vs = self.versions(cid)
        return self.get(cid, vs[-1]) if vs else None

    def save(self, cid: str, rec: dict, user: str, comment: str, rollback_of: int | None = None) -> dict:
        d = self._dir(cid)
        with self._lock:
            d.mkdir(parents=True, exist_ok=True)
            vs = self.versions(cid)
            n = (vs[-1] + 1) if vs else 1
            prev = self.get(cid, vs[-1]) if vs else None
            now = time.time()
            body = {k: v for k, v in rec.items() if k not in META}
            out = canonical({**body, "schema": SCHEMA, "camera_id": cid, "version": n,
                             "prev_hash": (prev or {}).get("hash") or "0" * 64,
                             "saved_at": datetime.fromtimestamp(now, RIGA).isoformat(timespec="seconds"),
                             "saved_ts": round(now, 3), "saved_by": str(user)[:64], "comment": str(comment)[:2000],
                             **({"rollback_of": int(rollback_of)} if rollback_of else {})})
            out["hash"] = record_hash(out)
            p = d / f"v{n}.json"
            tmp = d / f".v{n}.json.tmp"
            tmp.write_text(json.dumps(out, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
            if p.exists():
                tmp.unlink(missing_ok=True)
                raise CalibError("version_conflict")
            os.replace(tmp, p)
            return out

    def history(self, cid: str) -> list[dict]:
        out, prev = [], "0" * 64
        for v in self.versions(cid):
            r = self.get(cid, v) or {}
            ok = record_hash(r) == r.get("hash")
            chain = r.get("prev_hash") == prev
            prev = r.get("hash") or ""
            q = r.get("quality") or {}
            out.append({"version": v, "hash": r.get("hash"), "saved_at": r.get("saved_at"),
                        "saved_ts": r.get("saved_ts"), "saved_by": r.get("saved_by"), "comment": r.get("comment"),
                        "method": r.get("method"), "rating": q.get("rating"), "rms_m": q.get("rms_m"),
                        "u95_pct": (q.get("speed") or {}).get("u95_pct"), "rollback_of": r.get("rollback_of"),
                        "hash_ok": ok, "chain_ok": chain})
        return out

    def verify(self, cid: str, current: dict | None = None) -> dict:
        """Vēstures integritāte (katras versijas SHA-256 un ķēde) + vai kameras konfigurācijā esošā
        kalibrācija atbilst vēstures ierakstam ar to pašu jaucējvērtību (nav labota ar roku)."""
        h = self.history(cid)
        problems = [{"code": "record_hash" if not x["hash_ok"] else "chain_broken", "version": x["version"]}
                    for x in h if not (x["hash_ok"] and x["chain_ok"])]
        if current and current.get("hash"):
            v = next((x["version"] for x in h if x["hash"] == current["hash"]), None)
            rec = self.get(cid, v) if v else None
            if rec is None:
                problems.append({"code": "config_not_in_history"})
            elif any(canonical(rec.get(k)) != canonical(current.get(k))
                     for k in ("image_points", "world_points", "homography")):
                problems.append({"code": "config_modified", "version": v})
        return {"ok": not problems, "problems": problems, "versions": len(h)}


# =============================================================================== Latvijas sagataves
# Avoti (pārbaudīti 2026-10):
#  [CSN]   MK noteikumi Nr. 279 "Ceļu satiksmes noteikumi" (2015), ceļa apzīmējumi 920–950 – svītru un
#          atstarpju ATTIECĪBAS ir noteiktas juridiski (922: 1:3, 923: 3:1, 924: 2:1, 925: 1:1).
#          https://likumi.lv/ta/id/274865 ; skaidrojums: https://credoautoprieks.lv/noderigi/mcibu-materiali/csn/27-cela-apzimejumi/
#  [LVS85] LVS 85:2016 "Ceļa apzīmējumi" (+A1:2018) nosaka absolūtos izmērus; standarts ir maksas
#          (https://www.lvs.lv/products/97916) – tālāk norādītie metri ir TIPISKI un JĀPĀRBAUDA UZ VIETAS.
#  [LVC]   VSIA "Latvijas Valsts ceļi": atstarojošie signālstabiņi "ik pa 100 m" reģionālajos autoceļos
#          https://lvceli.lv/aktuali/gar-regionalajiem-autoceliem-uzstada-atstarojosos-signalstabinus/ ;
#          LVS 93:2006 "Ceļa signālstabiņi. Lietošanas noteikumi" (līkumos atstarpe mazāka).
#  [LVS190] LVS 190-2 "Ceļu projektēšanas noteikumi" un LVC "Ieteikumi ceļu projektēšanai. Normālprofili"
#          (https://lvceli.lv/wp-content/uploads/2023/11/Ieteikumi-celu-projektesanai.-Normalprofili.pdf) –
#          joslu platumi atkarīgi no normālprofila; norādītās vērtības ir tipiskas – JĀIZMĒRA.
#  [EU]    Padomes Regula (EK) Nr. 2411/98, LV numura zīme 520 × 110 mm.
PRESETS = {
    "lane_widths": [
        {"id": "motorway", "value_m": 3.75, "tol_m": 0.10, "source": "LVS190", "verify": True},
        {"id": "state_main", "value_m": 3.75, "tol_m": 0.15, "source": "LVS190", "verify": True},
        {"id": "regional", "value_m": 3.50, "tol_m": 0.15, "source": "LVS190", "verify": True},
        {"id": "local", "value_m": 3.00, "tol_m": 0.25, "source": "LVS190", "verify": True},
        {"id": "urban_main", "value_m": 3.50, "tol_m": 0.20, "source": "LVS190", "verify": True},
        {"id": "urban", "value_m": 3.25, "tol_m": 0.25, "source": "LVS190", "verify": True},
        {"id": "urban_narrow", "value_m": 3.00, "tol_m": 0.25, "source": "LVS190", "verify": True},
        {"id": "bus_lane", "value_m": 3.50, "tol_m": 0.25, "source": "LVS190", "verify": True},
    ],
    "dash_patterns": [
        {"id": "m922_rural", "marking": "922", "ratio": "1:3", "dash_m": 3.0, "gap_m": 9.0, "source": "CSN+LVS85",
         "verify": True},
        {"id": "m922_short", "marking": "922", "ratio": "1:3", "dash_m": 1.5, "gap_m": 4.5, "source": "CSN+LVS85",
         "verify": True},
        {"id": "m923", "marking": "923", "ratio": "3:1", "dash_m": 6.0, "gap_m": 2.0, "source": "CSN+LVS85",
         "verify": True},
        {"id": "m924", "marking": "924", "ratio": "2:1", "dash_m": 3.0, "gap_m": 1.5, "source": "CSN+LVS85",
         "verify": True},
        {"id": "m925", "marking": "925", "ratio": "1:1", "dash_m": 1.0, "gap_m": 1.0, "source": "CSN+LVS85",
         "verify": True},
    ],
    "objects": [
        {"id": "eu_plate", "width_m": PLATE_W_M, "height_m": PLATE_H_M, "tol_m": 0.002, "source": "EU",
         "verify": False},
        {"id": "guide_posts", "spacing_m": 100.0, "tol_m": 2.0, "source": "LVC", "verify": True},
        {"id": "km_posts", "spacing_m": 1000.0, "tol_m": 10.0, "source": "LVC", "verify": True},
        {"id": "car_width", "width_m": CAR_WIDTH_M, "tol_m": 0.10, "source": "statistic", "verify": True},
    ],
    "sources": {
        "CSN": "MK noteikumi Nr. 279 \"Ceļu satiksmes noteikumi\", ceļa apzīmējumi 920–950 (likumi.lv/ta/id/274865)",
        "LVS85": "LVS 85:2016 \"Ceļa apzīmējumi\" (+A1:2018), www.lvs.lv/products/97916",
        "LVC": "VSIA \"Latvijas Valsts ceļi\"; LVS 93:2006 \"Ceļa signālstabiņi. Lietošanas noteikumi\"",
        "LVS190": "LVS 190-2 \"Ceļu projektēšanas noteikumi\"; LVC \"Ieteikumi ceļu projektēšanai. Normālprofili\" (2023)",
        "EU": "Padomes Regula (EK) Nr. 2411/98; LV numura zīme 520 × 110 mm",
        "statistic": "Vieglo automašīnu platuma mediāna ES (bez spoguļiem) ~1,8 m – tikai vāja atskaite",
    },
    "uncertainty": UNC,
    "rating": RATING,
}
