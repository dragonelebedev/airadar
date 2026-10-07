"""Ātrā iestatīšana (Quick Setup): kameras sagatavošana ātruma mērīšanai ar minimālu ievadi.

Plūsma nespeciālistam (profesionālā kalibrācijas studija paliek ekspertiem):
  1. Vieta – kameras punkts kartē (+ skatīšanās virziens) → tuvākais ceļš no OpenStreetMap Overpass
     (nosaukums/numurs, ceļa klase, maxspeed "LV:urban"/"LV:rural"/skaitlis, joslas, vienvirziena) →
     zonas tips un atļautais ātrums pēc config/legal_lv.yaml. Lietotājs tikai apstiprina vai labo.
  2. Automātiskā kalibrācija – no satiksmes trajektorijām (CameraWorker.traj_log vai pašu YOLO/ByteTrack
     analīze, ja žurnāla nav): calibration.auto_calibrate (VP no trajektorijām, mērogs no ES numura
     zīmes 0,520 m / auto platuma / zināma montāžas augstuma) → joslas un to braukšanas virzieni no
     trajektoriju blīvuma joslām, pieejas punkts, ieteicamā mērīšanas zona (labi nosacīta, m/px zem
     sliekšņa, prom no kadra malām) un vērtējums zaļš/dzeltens/sarkans ar iemesliem.
  3. Režīms pēc likuma – "Monitorings" (statistika, trauksmes, bez sodiem) uzreiz; "Sodi" ir BLOĶĒTI,
     līdz izpildīta viena pārbaude: (a) uz vietas ar mērlenti izmērīts kontrolattālums (kļūda ≤ 2 %) vai
     (b) kontrolbrauciens (GPS ātrums ↔ tuvākais caurbraukšanas notikums, |kļūda| ≤ ierīces pieļaujamā
     kļūda no legal_lv: 3 km/h līdz 100 km/h, 3 % virs).

Modulis ir bez FastAPI atkarības (REST – radar/api_autosetup.py); visas funkcijas ir testējamas ar
sintētiskiem datiem (tests/test_autosetup.py).
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import threading
import time
from collections import deque
from datetime import datetime

import numpy as np

from . import calibration as K

log = logging.getLogger("radar.autosetup")

# ------------------------------------------------------------------------------------- konstantes
OVERPASS_URL = "https://overpass-api.de/api/interpreter"
# Galvenais serveris mēdz būt pārslogots (taimauts/429/504) – vēl viens mēģinājums un rezerves spogulis.
OVERPASS_FALLBACKS = (("https://overpass-api.de/api/interpreter", 6.0),
                      ("https://overpass.private.coffee/api/interpreter", 6.0))
OVERPASS_TIMEOUT_S = 8.0
USER_AGENT = "AI-RADAR-Latvija/1.0 (quick setup; road lookup)"
HIGHWAYS = ("motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "residential",
            "living_street", "service", "road", "motorway_link", "trunk_link", "primary_link",
            "secondary_link", "tertiary_link")
HW_RANK = {"motorway": 9, "trunk": 8, "primary": 7, "secondary": 6, "tertiary": 5, "unclassified": 4,
           "residential": 3, "living_street": 2, "road": 2, "service": 1}
GRAVEL = {"gravel", "fine_gravel", "compacted", "unpaved", "dirt", "ground", "earth", "pebblestone", "grass",
          "sand", "mud", "rock"}
URBAN_PLACES = {"city", "town", "village", "suburb", "quarter", "neighbourhood", "borough", "hamlet"}
ZONE_TYPES = ("urban", "residential_zone", "rural_paved", "rural_gravel", "motorway")
MONTHS = {m: i + 1 for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct",
                                         "nov", "dec"))}
MONTH_END = {1: 31, 2: 29, 3: 31, 4: 30, 5: 31, 6: 30, 7: 31, 8: 31, 9: 30, 10: 31, 11: 30, 12: 31}

# Automātiskās mācīšanās sliekšņi
MIN_USABLE = 6              # calibration.auto_calibrate minimums (≥ 6 garas, taisnas trajektorijas)
TARGET_TRACKS = 40          # pietiekami labs rezultāts
TARGET_PLATES = 15
MAX_WAIT_S = 300            # 5 min darba režīmā (traj_log)
OWN_ANALYSIS_S = 120        # pašu kadru analīze, ja kamerai nav traj_log
ANALYSE_EVERY_S = 15.0

# Pārbaudes (sodu režīma atbloķēšana)
CONTROL_TOL_PCT = 2.0       # kontrolattāluma pieļaujamā kļūda
CONTROL_MIN_M = 5.0         # īsāks attālums nav jēgpilna pārbaude
DRIVE_MIN_KMH = 20.0
DRIVE_WINDOW_S = 180.0
CHECK_VALID_S = 7 * 86400   # pārbaude jāizmanto 7 dienu laikā pēc veikšanas

# Noteikumi, kas rada sodus (monitoringā izslēgti); trauksmes (stopped_vehicle, pedestrian_on_road) paliek
FINE_RULES = ("speeding", "red_light", "bus_lane", "wrong_way", "safe_distance", "no_stopping", "registry_checks")


def _r(v, n: int = 5):
    return None if v is None else round(float(v), n)


def _now_iso(ts: float | None = None) -> str:
    return datetime.fromtimestamp(ts or time.time(), K.RIGA).isoformat(timespec="seconds")


# =============================================================================== 1. OSM / Overpass
def overpass_query(lat: float, lon: float, radius_m: int = 70) -> str:
    """Overpass QL: ceļi ap punktu (ar ģeometriju) + apdzīvotās vietas, kurās punkts atrodas."""
    hw = "|".join(HIGHWAYS)
    p = f"{float(lat):.6f},{float(lon):.6f}"
    return (f'[out:json][timeout:{int(OVERPASS_TIMEOUT_S)}];'
            f'way(around:{int(radius_m)},{p})["highway"~"^({hw})$"];out tags geom;'
            f'is_in({p})->.a;'
            f'area.a["place"~"^(city|town|village|hamlet|suburb|quarter|neighbourhood|borough)$"];out tags;'
            f'area.a["landuse"~"^(residential|commercial|retail)$"];out tags;'
            f'node(around:900,{p})["place"~"^(city|town|village)$"];out tags;')


def fetch_overpass(lat: float, lon: float, url: str | None = None, timeout_s: float = OVERPASS_TIMEOUT_S,
                   radius_m: int = 70) -> dict:
    """Overpass pieprasījums. Kļūda/bezsaiste → izņēmums (izsaucējs to pārvērš "offline" atbildē)."""
    import httpx
    # Konkrēts url (konfigurācija/testi) – tikai tas; noklusējumā – galvenais + OVERPASS_FALLBACKS
    tries = [(url, timeout_s)] if url else [(OVERPASS_URL, timeout_s), *OVERPASS_FALLBACKS]
    q = {"data": overpass_query(lat, lon, radius_m)}
    last: Exception | None = None
    for u, to in tries:
        try:
            with httpx.Client(timeout=to, headers={"User-Agent": USER_AGENT}) as c:
                r = c.post(u, data=q)
                r.raise_for_status()
                return r.json()
        except (httpx.TransportError, httpx.HTTPStatusError, ValueError) as e:
            last = e
            log.info("Overpass %s: %s", u, type(e).__name__)
    raise last if last else ConnectionError("overpass")


def parse_maxspeed(v) -> dict:
    """OSM maxspeed → {"raw", "kmh", "implicit", "multiple"}.
    "50" → 50; "30 mph" → 48; "LV:urban" → implicit urban; "LV:rural" → rural; "LV:motorway";
    "LV:living_street"/"walk" → living_street; "LV:zone30" → 30; "none"/"signals"/"variable" → nezināms;
    "90;70" → 90 (vairākas vērtības – izvēlamies vadītājam labvēlīgāko, t.i., augstāko, un atzīmējam)."""
    s = str(v if v is not None else "").strip()
    out = {"raw": s or None, "kmh": None, "implicit": None, "multiple": False}
    if not s:
        return out
    low = s.lower()
    m = re.fullmatch(r"([a-z]{2}):([a-z_]+?)(\d+)?", low)
    if m:
        kind, num = m.group(2), m.group(3)
        if num and kind in ("zone", "zone_"):
            out["kmh"], out["implicit"] = int(num), "urban"
            return out
        out["implicit"] = {"urban": "urban", "rural": "rural", "motorway": "motorway", "trunk": "rural",
                           "living_street": "living_street", "nsl_single": "rural", "nsl_dual": "rural",
                           "nsl_restricted": "urban", "walk": "living_street"}.get(kind)
        return out
    if low == "walk":
        out["implicit"] = "living_street"
        return out
    if low in ("none", "signals", "variable", "unknown", "implicit"):
        return out
    vals = []
    for tok in re.split(r"[;|]", low):
        mm = re.fullmatch(r"\s*(\d+(?:[.,]\d+)?)\s*(mph|km/h|kmh|kph)?\s*", tok)
        if mm:
            x = float(mm.group(1).replace(",", "."))
            if mm.group(2) == "mph":
                x *= 1.609344
            vals.append(int(round(x)))
    if vals:
        out["kmh"] = max(vals)
        out["multiple"] = len(set(vals)) > 1
    return out


def parse_conditional(v) -> dict | None:
    """maxspeed:conditional, piem. "100 @ (Mar 01-Nov 30)", "110 @ (Dec-Feb)" → {"value","from","to"}."""
    s = str(v or "")
    m = re.search(r"(\d{2,3})\s*@\s*\(\s*([A-Za-z]{3})[a-z]*\.?\s*(\d{1,2})?\s*-\s*([A-Za-z]{3})[a-z]*\.?\s*(\d{1,2})?\s*\)", s)
    if not m:
        return None
    a, b = MONTHS.get(m.group(2).lower()), MONTHS.get(m.group(4).lower())
    if not a or not b:
        return None
    da = int(m.group(3) or 1)
    db = int(m.group(5) or MONTH_END[b])
    return {"value": int(m.group(1)), "from": f"{a:02d}-{min(da, MONTH_END[a]):02d}",
            "to": f"{b:02d}-{min(db, MONTH_END[b]):02d}"}


def _local_xy(lat0: float, lon0: float, lat, lon):
    k = math.cos(math.radians(lat0))
    return (np.asarray(lon, float) - lon0) * 111320.0 * k, (np.asarray(lat, float) - lat0) * 110540.0


def _nearest_on_way(geom: list, lat: float, lon: float) -> tuple[float, float] | None:
    """(attālums m, ceļa posma azimuts 0..180°) līdz polilīnijai."""
    pts = [(g.get("lat"), g.get("lon")) for g in geom or [] if isinstance(g, dict)
           and g.get("lat") is not None and g.get("lon") is not None]
    if not pts:
        return None
    x, y = _local_xy(lat, lon, [p[0] for p in pts], [p[1] for p in pts])
    if len(pts) == 1:
        return float(math.hypot(x[0], y[0])), 0.0
    best = None
    for i in range(len(pts) - 1):
        ax, ay, bx, by = x[i], y[i], x[i + 1], y[i + 1]
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy
        tt = 0.0 if L2 == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / L2))
        d = math.hypot(ax + tt * dx, ay + tt * dy)
        if best is None or d < best[0]:
            brg = math.degrees(math.atan2(dx, dy)) % 180.0 if L2 > 0 else 0.0
            best = (float(d), float(brg))
    return best


def _ang180(a: float, b: float) -> float:
    d = abs((a - b) % 180.0)
    return min(d, 180.0 - d)


def parse_overpass(js: dict, lat: float, lon: float, heading_deg: float | None = None) -> dict:
    """Overpass atbilde → tuvākais (piemērotākais) ceļš + apdzīvotības pazīmes + alternatīvas."""
    roads, places, near_places = [], [], []
    for e in (js or {}).get("elements") or []:
        if not isinstance(e, dict):
            continue
        tags = e.get("tags") or {}
        if e.get("type") == "way" and tags.get("highway"):
            hw = str(tags["highway"])
            nr = _nearest_on_way(e.get("geometry"), lat, lon)
            if nr is None:
                continue
            dist, brg = nr
            base = hw.replace("_link", "")
            rank = HW_RANK.get(base, 1) - (1 if hw.endswith("_link") else 0)
            score = dist + (9 - rank) * 1.5 + (15.0 if base == "service" else 0.0)
            if heading_deg is not None and math.isfinite(heading_deg):
                score += max(0.0, _ang180(brg, heading_deg) - 30.0) * 0.5
            ms = parse_maxspeed(tags.get("maxspeed"))
            cond = parse_conditional(tags.get("maxspeed:conditional"))
            lanes = None
            try:
                lanes = int(str(tags.get("lanes", "")).split(";")[0]) if tags.get("lanes") else None
            except ValueError:
                lanes = None
            ow = str(tags.get("oneway", "")).lower()
            roads.append({"osm_way": e.get("id"), "name": tags.get("name") or "", "ref": tags.get("ref") or "",
                          "highway": hw, "maxspeed": ms, "maxspeed_conditional": cond,
                          "lanes": lanes, "oneway": ow in ("yes", "true", "1", "-1") or hw.startswith("motorway"),
                          "surface": tags.get("surface") or "", "distance_m": round(dist, 1),
                          "bearing_deg": round(brg, 1), "_score": score})
        elif e.get("type") == "area":
            if str(tags.get("place", "")) in URBAN_PLACES:
                places.append({"kind": "place", "place": tags["place"], "name": tags.get("name") or ""})
            elif tags.get("landuse"):
                places.append({"kind": "landuse", "landuse": tags["landuse"], "name": tags.get("name") or ""})
        elif e.get("type") == "node" and tags.get("place"):
            if e.get("lat") is not None and e.get("lon") is not None:
                x, y = _local_xy(lat, lon, e["lat"], e["lon"])
                near_places.append({"place": tags["place"], "name": tags.get("name") or "",
                                    "distance_m": round(float(math.hypot(x, y)))})
    roads.sort(key=lambda r: r["_score"])
    seen, alts = set(), []
    for r_ in roads:
        key = (r_["name"], r_["ref"], r_["highway"])
        if key in seen:
            continue
        seen.add(key)
        alts.append({k: v for k, v in r_.items() if not k.startswith("_")})
    in_place = next((p for p in places if p["kind"] == "place" and p["place"] != "hamlet"), None)
    urban = "inside_place" if in_place else ("landuse" if any(p["kind"] == "landuse" for p in places) else None)
    return {"road": alts[0] if alts else None, "alternatives": alts[1:5], "urban_hint": urban,
            "place": (in_place or {}).get("name") or None, "places": places[:6],
            "near_places": sorted(near_places, key=lambda p: p["distance_m"])[:3]}


def _legal_limits() -> dict:
    try:
        from .legal import law
        return law.legal().get("speed_limits") or {}
    except Exception:  # pragma: no cover - likuma fails nav pieejams
        return {}


def default_limit(ztype: str, L: dict | None = None) -> int:
    """Atļautais ātrums vieglajiem pēc zonas tipa (legal_lv.yaml speed_limits)."""
    L = L if L is not None else _legal_limits()
    try:
        if ztype == "urban":
            return int(L.get("urban", 50))
        if ztype == "residential_zone":
            return int(L.get("residential_zone", 20))
        if ztype == "rural_gravel":
            return int((L.get("rural_gravel") or {}).get("light", 80))
        if ztype == "motorway":
            return int((L.get("motorway") or {}).get("car", 120))
        return int((L.get("rural_paved") or {}).get("light", 90))
    except (TypeError, ValueError):
        return {"urban": 50, "residential_zone": 20, "rural_gravel": 80, "motorway": 120}.get(ztype, 90)


def zone_types(L: dict | None = None) -> list[dict]:
    L = L if L is not None else _legal_limits()
    out = []
    for z in ZONE_TYPES:
        d = {"type": z, "default_kmh": default_limit(z, L)}
        if z == "motorway":
            mw = L.get("motorway") or {}
            d["winter_kmh"] = mw.get("car_winter")
            d["heavy_kmh"] = mw.get("heavy")
        out.append(d)
    return out


def propose_zone(lookup: dict | None) -> dict:
    """Ceļš (parse_overpass) → zonas tips + atļautais ātrums + sezonālais ierobežojums ar pamatojumu.
    Visas šaubas – lietotājam apstiprināšanai (confidence, basis)."""
    L = _legal_limits()
    road = (lookup or {}).get("road") or {}
    hint = (lookup or {}).get("urban_hint")
    hw = str(road.get("highway") or "").replace("_link", "")
    ms = road.get("maxspeed") or {}
    impl, kmh = ms.get("implicit"), ms.get("kmh")
    surface = str(road.get("surface") or "").lower()
    basis, conf = [], "medium"
    if hw == "living_street" or impl == "living_street":
        zt = "residential_zone"
        basis.append("osm_living_street")
        conf = "high"
    elif hw == "motorway" or impl == "motorway":
        zt = "motorway"
        basis.append("osm_motorway")
        conf = "medium"          # automaģistrāle tikai ar 552. zīmi – jāpārbauda
    elif impl == "urban":
        zt, conf = "urban", "high"
        basis.append("osm_maxspeed_urban")
    elif impl == "rural":
        zt, conf = ("rural_gravel" if surface in GRAVEL else "rural_paved"), "high"
        basis.append("osm_maxspeed_rural")
    elif hint:
        zt = "urban"
        basis.append("osm_inside_place" if hint == "inside_place" else "osm_landuse")
        conf = "medium" if hint == "inside_place" else "low"
    elif hw in ("residential",):
        zt, conf = "urban", "low"
        basis.append("osm_residential_road")
    elif road:
        zt = "rural_gravel" if surface in GRAVEL else "rural_paved"
        basis.append("osm_outside_place")
        conf = "low" if not surface else "medium"
    else:
        zt, conf = "urban", "low"
        basis.append("no_road_data")
    if zt in ("rural_paved", "rural_gravel") and surface in GRAVEL:
        basis.append("osm_surface_gravel")
    dflt = default_limit(zt, L)
    posted = None
    if kmh:
        if zt == "motorway" and kmh >= dflt:
            basis.append("osm_maxspeed_default")      # vispārējais ierobežojums, nevis zīme
        elif kmh != dflt:
            posted = int(kmh)
            basis.append("osm_maxspeed_sign")
        else:
            basis.append("osm_maxspeed_default")
        if ms.get("multiple"):
            basis.append("osm_maxspeed_multiple")
    seasonal = road.get("maxspeed_conditional")
    suggested = None
    if not seasonal and zt == "rural_paved" and (re.match(r"^A\d+", str(road.get("ref") or ""))
                                                  or hw in ("trunk", "primary")):
        for s in (L.get("seasonal") or []):
            if int(s.get("value", 0)) == 100:
                suggested = {"value": 100, "from": s.get("from", "03-01"), "to": s.get("to", "11-30")}
                break
        else:
            suggested = {"value": 100, "from": "03-01", "to": "11-30"}
    return {"type": zt, "posted": posted, "limit_kmh": posted or dflt, "default_kmh": dflt,
            "seasonal": seasonal, "seasonal_suggested": suggested, "basis": basis, "confidence": conf,
            "lanes": road.get("lanes"), "oneway": road.get("oneway")}


def road_lookup(lat: float, lon: float, heading_deg: float | None = None, fetch=None, url: str | None = None) -> dict:
    """Ceļa meklēšana ar bezsaistes rezerves variantu: kļūdas gadījumā ok=False, offline=True un
    noklusētais priekšlikums (lietotājs izvēlas zonu pats)."""
    if not (-90 <= float(lat) <= 90 and -180 <= float(lon) <= 180):
        raise ValueError("bad_coordinates")
    t0 = time.monotonic()
    try:
        if url == "":
            raise ConnectionError("overpass_disabled")
        js = (fetch or fetch_overpass)(lat, lon, url=url) if fetch is None else fetch(lat, lon)
        lk = parse_overpass(js, lat, lon, heading_deg)
        return {"ok": True, "offline": False, **lk, "zone": propose_zone(lk),
                "elapsed_s": round(time.monotonic() - t0, 2), "source": "OpenStreetMap (Overpass API)"}
    except Exception as e:  # tīkls, JSON, 429/504 – nekad neapturam plūsmu
        log.info("Overpass nav pieejams: %s", type(e).__name__)
        return {"ok": False, "offline": True, "error": type(e).__name__, "road": None, "alternatives": [],
                "urban_hint": None, "zone": propose_zone(None), "elapsed_s": round(time.monotonic() - t0, 2)}


# =============================================================================== 2. analīze
def homography_sha(H) -> str | None:
    if H is None:
        return None
    a = np.asarray(H, dtype=np.float64)
    if a.shape != (3, 3) or not np.all(np.isfinite(a)):
        return None
    a = a / (np.linalg.norm(a) or 1.0)
    return hashlib.sha256(K.canonical_json([[float(f"{v:.8g}") for v in row] for row in a.tolist()])
                          .encode("utf-8")).hexdigest()


def usable_count(trajs, frame_size) -> int:
    """Trajektorijas, ko izmantos auto risinātājs (≥5 punkti, garums ≥ 8 % no kadra diagonāles)."""
    W, Hh = frame_size
    n = 0
    for tr in trajs or []:
        p = np.asarray(tr.get("pts") or [], dtype=np.float64).reshape(-1, 2)
        if len(p) >= 5 and float(np.linalg.norm((p[-1] - p[0]) * [W, Hh])) >= 0.08 * math.hypot(W, Hh):
            n += 1
    return n


def plate_count(trajs) -> int:
    return int(sum(len(tr.get("plate_boxes") or []) for tr in trajs or []))


def _to_img(Gn, world) -> tuple[np.ndarray, np.ndarray]:
    return K.apply_h(Gn, np.asarray(world, dtype=np.float64).reshape(-1, 2))


def _clip01(p):
    return [round(min(1.0, max(0.0, float(p[0]))), 5), round(min(1.0, max(0.0, float(p[1]))), 5)]


def derive_lanes(Hn, trajs, lane_width_m: float | None = None, min_share: float = 0.06) -> dict:
    """Joslas no trajektoriju blīvuma joslām ceļa plaknē: katras trajektorijas sānu nobīde (X) →
    blīvuma (KDE) virsotnes = joslu centri; robežas – starp centriem; braukšanas virziens – Y izmaiņas
    zīme (Y > 0 = prom no kameras); daudzstūris un virziena bulta – normalizētā attēlā."""
    Hn = np.asarray(Hn, dtype=np.float64)
    Gn = np.linalg.inv(Hn)
    recs = []
    for tr in trajs or []:
        p = np.asarray(tr.get("pts") or [], dtype=np.float64).reshape(-1, 2)
        if len(p) < 5:
            continue
        q, w = K.apply_h(Hn, p)
        if np.any(w <= 0) or not np.all(np.isfinite(q)):
            continue
        ds = float(q[-1, 1] - q[0, 1])
        if abs(ds) < 3.0 or abs(ds) > 2000:
            continue
        recs.append({"x": float(np.median(q[:, 0])), "sign": 1 if ds > 0 else -1, "y": q[:, 1],
                     "start": p[0], "end": p[-1]})
    out = {"lanes": [], "lane_width_est_m": None, "approach_point": None, "n_used": len(recs),
           "directions": 0}
    if len(recs) < 4:
        return out
    xs = np.array([r_["x"] for r_ in recs])
    bw = 0.45
    grid = np.arange(xs.min() - 2.0, xs.max() + 2.0, 0.05)
    dens = np.exp(-0.5 * ((grid[:, None] - xs[None, :]) / bw) ** 2).sum(1)
    pk = [i for i in range(1, len(grid) - 1) if dens[i] >= dens[i - 1] and dens[i] > dens[i + 1]
          and dens[i] >= 0.12 * dens.max()]
    min_sep = 0.6 * lane_width_m if lane_width_m else 2.0
    kept = []
    for i in sorted(pk, key=lambda i: -dens[i]):
        if all(abs(grid[i] - grid[j]) >= min_sep for j in kept):
            kept.append(i)
    centres = sorted(float(grid[i]) for i in kept) or [float(np.median(xs))]
    need = max(3, int(math.ceil(min_share * len(recs))))
    for _ in range(3):          # mazās grupas izmetam un piešķiram no jauna
        lab = np.argmin(np.abs(xs[:, None] - np.array(centres)[None, :]), axis=1)
        cnt = np.bincount(lab, minlength=len(centres))
        keep = [c for c, n in zip(centres, cnt) if n >= need]
        if len(keep) == len(centres) or not keep:
            break
        centres = keep
    lab = np.argmin(np.abs(xs[:, None] - np.array(centres)[None, :]), axis=1)
    centres = [float(np.median(xs[lab == k])) if np.any(lab == k) else c for k, c in enumerate(centres)]
    spacing = float(np.median(np.diff(centres))) if len(centres) >= 2 else None
    lw = lane_width_m or (min(4.5, max(2.6, spacing)) if spacing else 3.5)
    lanes = []
    for k, c in enumerate(centres):
        mem = [r_ for r_, l_ in zip(recs, lab) if l_ == k]
        if not mem:
            continue
        left = c - lw / 2 if k == 0 else (centres[k - 1] + c) / 2
        right = c + lw / 2 if k == len(centres) - 1 else (c + centres[k + 1]) / 2
        ally = np.concatenate([m_["y"] for m_ in mem])
        s0, s1 = float(np.percentile(ally, 3)), float(np.percentile(ally, 97))
        if s1 - s0 < 2.0:
            continue
        signs = np.array([m_["sign"] for m_ in mem])
        sg = 1 if signs.sum() >= 0 else -1
        mixed = float(np.mean(signs != sg))
        wp = [[left, s0], [right, s0], [right, s1], [left, s1]]
        ip, w = _to_img(Gn, wp)
        if np.any(w <= 0):
            continue
        ya, yb = s0 + 0.3 * (s1 - s0), s0 + 0.7 * (s1 - s0)
        dp, _ = _to_img(Gn, [[c, ya], [c, yb]] if sg > 0 else [[c, yb], [c, ya]])
        lanes.append({"id": str(len(lanes) + 1), "polygon": [_clip01(p) for p in ip], "kind": "normal",
                      "direction": [_clip01(p) for p in dp], "dir_sign": sg,
                      "heading": "away" if sg > 0 else "toward", "tracks": len(mem), "mixed": round(mixed, 3),
                      "centre_m": round(c, 2), "width_m": round(right - left, 2), "range_m": [round(s0, 1), round(s1, 1)]})
    out["lanes"] = lanes
    out["lane_width_est_m"] = None if spacing is None else round(spacing, 2)
    out["directions"] = len({ln["dir_sign"] for ln in lanes})
    if lanes:
        dom = 1 if sum(ln["tracks"] * ln["dir_sign"] for ln in lanes) >= 0 else -1
        st = np.array([r_["start"] for r_ in recs if r_["sign"] == dom])
        if len(st):
            ap = np.median(st, axis=0)
            out["approach_point"] = [round(min(0.98, max(0.02, float(ap[0]))), 4),
                                     round(min(0.98, max(0.02, float(ap[1]))), 4)]
    return out


def _mpp_along(Gn, P, W, Hh, step: float = 0.5) -> float:
    """Metri uz pikseli gar ceļu (Y) punktā P."""
    ip, w = _to_img(Gn, [P, [P[0], P[1] + step]])
    if np.any(w <= 0):
        return float("inf")
    d = float(np.linalg.norm((ip[1] - ip[0]) * [W, Hh]))
    return step / d if d > 0 else float("inf")


def refine_zone(Hn, suggested: dict | None, frame_size, lanes: list | None = None,
                mpp_max: float | None = None, margin=(0.04, 0.05), min_len: float | None = None) -> dict | None:
    """Mērīšanas zona: sāk no calibration.suggest_zone (zemākā gadījuma nenoteiktība kalibrētajā
    apgabalā), sašaurina līdz joslu platumam, saīsina tālo malu, līdz m/px ≤ slieksnis, un tur prom
    no kadra malām. Atgriež normalizētu daudzstūri (tuvu-kr., tuvu-lab., tālu-lab., tālu-kr.)."""
    W, Hh = int(frame_size[0]), int(frame_size[1])
    mpp_max = mpp_max or K.RATING["mpp_amber"]
    min_len = min_len or K.RATING["min_path_m"]
    Hn = np.asarray(Hn, dtype=np.float64)
    Gn = np.linalg.inv(Hn)
    if suggested and suggested.get("world"):
        wz = np.asarray(suggested["world"], dtype=np.float64).reshape(-1, 2)
        xl, xr = float(wz[:, 0].min()), float(wz[:, 0].max())
        y0, y1 = float(wz[:, 1].min()), float(wz[:, 1].max())
    elif lanes:
        xl = min(min(p[0] for p in [[ln["centre_m"] - ln["width_m"] / 2]]) for ln in lanes)
        xr = max(ln["centre_m"] + ln["width_m"] / 2 for ln in lanes)
        y0 = float(np.median([ln["range_m"][0] for ln in lanes]))
        y1 = float(np.median([ln["range_m"][1] for ln in lanes]))
        y0, y1 = y0 + 0.15 * (y1 - y0), y0 + 0.75 * (y1 - y0)
    else:
        return None
    if lanes:
        ll = min(ln["centre_m"] - ln["width_m"] / 2 for ln in lanes)
        lr = max(ln["centre_m"] + ln["width_m"] / 2 for ln in lanes)
        if min(xr, lr) - max(xl, ll) >= 1.0:
            xl, xr = max(xl, ll), min(xr, lr)
    xc = (xl + xr) / 2
    mx, my = margin

    def inside(xl_, xr_, y0_, y1_):
        ip, w = _to_img(Gn, [[xl_, y0_], [xr_, y0_], [xr_, y1_], [xl_, y1_]])
        return (bool(np.all(w > 0)) and ip[:, 0].min() >= mx and ip[:, 0].max() <= 1 - mx
                and ip[:, 1].min() >= my and ip[:, 1].max() <= 1 - my), ip
    # tālā mala: m/px ≤ slieksnis
    while y1 - y0 > min_len and _mpp_along(Gn, [xc, y1], W, Hh) > mpp_max:
        y1 -= 0.5
    ok, ip = inside(xl, xr, y0, y1)
    for _ in range(40):
        if ok:
            break
        if y1 - y0 > min_len + 0.5:     # vispirms saīsina, tad sašaurina
            y0 += 0.25
            y1 -= 0.25
        else:
            half = (xr - xl) / 2 * 0.9
            if half < 0.75:
                break
            xl, xr = xc - half, xc + half
        ok, ip = inside(xl, xr, y0, y1)
    if not ok:
        return None
    mpp_far = _mpp_along(Gn, [xc, y1], W, Hh)
    mpp_near = _mpp_along(Gn, [xc, y0], W, Hh)
    return {"image": [[round(float(x), 5), round(float(y), 5)] for x, y in ip],
            "world": [[xl, y0], [xr, y0], [xr, y1], [xl, y1]], "length_m": round(y1 - y0, 2),
            "width_m": round(xr - xl, 2), "mpp_far": mpp_far, "mpp_near": mpp_near,
            "short": bool(y1 - y0 < min_len)}


def _rescale(res: dict, s: float) -> dict:
    """Pasaules mērogs × s (piem., mērogs no zināma montāžas augstuma): H' = diag(s,s,1)·H."""
    D = np.diag([s, s, 1.0])
    H = D @ np.asarray(res["homography"], dtype=np.float64)
    res["homography"] = H.tolist()
    res["world_points"] = [[float(x) * s, float(y) * s] for x, y in res.get("world_points") or []]
    reg = res.get("region") or {}
    if reg.get("world"):
        reg["world"] = (np.asarray(reg["world"], dtype=np.float64) * s).tolist()
    cam = res.get("camera") or {}
    for k in ("height_m", "zone_distance_m", "zone_slant_m"):
        if cam.get(k) is not None:
            cam[k] = float(cam[k]) * s
    if cam.get("position_m"):
        cam["position_m"] = [float(v) * s for v in cam["position_m"]]
    q = res.get("quality") or {}
    for k in ("mpp_near", "mpp_far"):
        if q.get(k) is not None:
            q[k] = float(q[k]) * s
    sp = q.get("speed") or {}
    if sp.get("path_m") is not None:
        sp["path_m"] = float(sp["path_m"]) * s
    if q.get("h_cov") is not None:
        d = np.array([s] * 6 + [1.0] * 3)
        q["h_cov"] = (np.asarray(q["h_cov"], dtype=np.float64) * np.outer(d, d)).tolist()
    z = res.get("zone") or {}
    if z.get("world"):
        z["world"] = (np.asarray(z["world"], dtype=np.float64) * s).tolist()
    sz = res.get("suggested_zone") or {}
    if sz.get("world"):
        sz["world"] = (np.asarray(sz["world"], dtype=np.float64) * s).tolist()
        if sz.get("length_m") is not None:
            sz["length_m"] = float(sz["length_m"]) * s
    return res


def assess(res: dict, lanes: dict | None, zone: dict | None, height_m: float | None = None,
           lane_width_m: float | None = None, scale_note: dict | None = None) -> dict:
    """Vienkāršs vērtējums nespeciālistam: zaļš (der monitoringam), dzeltens (der ar piesardzību),
    sarkans (nederīgs) + iemesli (kodi; saskarne tos tulko vienkāršā valodā)."""
    reasons = []

    def add(code, level, **p):
        reasons.append({"code": code, "level": level, "params": p})
    if not res or not res.get("ok"):
        e = (res or {}).get("error") or {}
        add("no_result", "red", error=e.get("code"), **(e.get("params") or {}))
        return {"rating": "red", "reasons": reasons}
    au = res.get("auto") or {}
    lbl = au.get("label")
    if lbl == "low":
        add("uncertain", "red", confidence=_r(au.get("confidence"), 2))
    elif lbl == "medium":
        add("somewhat_uncertain", "amber", confidence=_r(au.get("confidence"), 2))
    codes = {w["code"]: w for w in res.get("warnings") or []}
    if "auto_speed_implausible" in codes:
        add("speeds_implausible", "red", **(codes["auto_speed_implausible"].get("params") or {}))
    sysu = codes.get("systematic_uncertainty")
    if sysu:
        add("scale_uncertain", sysu["level"], **(sysu.get("params") or {}))
    rnd = codes.get("random_uncertainty")
    if rnd:
        add("speed_noise", rnd["level"], **(rnd.get("params") or {}))
    if "zone_beyond_horizon" in codes:
        add("no_zone", "red")
    src = (scale_note or {}).get("source") or au.get("scale_source")
    if src == "car_width":
        add("scale_from_car_size", "amber", cars=au.get("cars"))
    cam = res.get("camera") or {}
    est_h = (scale_note or {}).get("estimated_height_m") or cam.get("height_m")
    if height_m and est_h and src != "mounting_height":
        d = abs(est_h - height_m) / height_m
        if d > 0.10:
            add("height_mismatch", "red" if d > 0.25 else "amber", given=round(height_m, 1), estimated=round(est_h, 1))
    if lanes is not None:
        if not lanes.get("lanes"):
            add("no_lanes", "amber")
        else:
            if any(ln["mixed"] > 0.25 for ln in lanes["lanes"]):
                add("mixed_lane", "amber")
            est = lanes.get("lane_width_est_m")
            if lane_width_m and est:
                d = abs(est - lane_width_m) / lane_width_m
                if d > 0.15:
                    add("lane_width_mismatch", "red" if d > 0.30 else "amber", given=round(lane_width_m, 2),
                        estimated=round(est, 2))
    if zone is None:
        add("no_zone", "red")
    else:
        if zone.get("short"):
            add("zone_short", "red", length_m=zone.get("length_m"))
        mf = zone.get("mpp_far")
        if mf is not None and mf > K.RATING["mpp_red"]:
            add("far_too_small", "red", mpp=round(mf, 3))
        elif mf is not None and mf > K.RATING["mpp_amber"]:
            add("far_too_small", "amber", mpp=round(mf, 3))
    seen, uniq = set(), []
    for x in reasons:
        if x["code"] not in seen:
            seen.add(x["code"])
            uniq.append(x)
    lv = {x["level"] for x in uniq}
    rating = "red" if "red" in lv else ("amber" if "amber" in lv else "green")
    return {"rating": rating, "reasons": uniq}


def analyse(trajs: list, frame_size, frame=None, vehicle_boxes=None, opts: dict | None = None,
            height_m: float | None = None, lane_width_m: float | None = None, mc_n: int = 80) -> dict:
    """Pilna automātiskā analīze: auto risinātājs → (mērogs no montāžas augstuma, ja mērogs tikai no
    auto platuma) → joslas → mērīšanas zona → otrā kārta ar zonu (kvalitāte zonā) → vērtējums."""
    fs = (int(frame_size[0]), int(frame_size[1]))
    o = dict(opts or {})
    res = K.auto_calibrate(trajs, fs, frame=frame, vehicle_boxes=vehicle_boxes, opts=o, mc_n=mc_n,
                           overlays={"grid_step": 5})
    if not res.get("ok"):
        return {"ok": False, "error": res.get("error"), "frame_size": list(fs),
                "assessment": assess(res, None, None)}
    s, note = 1.0, {"source": res["auto"]["scale_source"], "estimated_height_m": (res.get("camera") or {}).get("height_m")}
    eh = note["estimated_height_m"]
    if height_m and eh and res["auto"]["scale_source"] == "car_width":
        s = float(height_m) / float(eh)
        note.update({"source": "mounting_height", "factor": s})
    if s != 1.0:
        _rescale(res, s)
    Hn = np.asarray(res["homography"], dtype=np.float64)
    lanes = derive_lanes(Hn, trajs, lane_width_m)
    zone = refine_zone(Hn, res.get("suggested_zone"), fs, lanes["lanes"])
    final = res
    if zone is not None:
        r2 = K.auto_calibrate(trajs, fs, frame=frame, vehicle_boxes=vehicle_boxes, zone=zone["image"], opts=o,
                              mc_n=mc_n, overlays={"grid_step": 0})
        if r2.get("ok"):
            if s != 1.0:
                _rescale(r2, s)
            r2["overlays"] = res.get("overlays")
            final = r2
    final["auto"]["scale_source"] = note["source"]
    asm = assess(final, lanes, zone, height_m, lane_width_m, note)
    region = np.asarray((final.get("region") or {}).get("world") or [[0, 0], [1, 0], [1, 1], [0, 1]], float)
    try:
        grid = K.grid(final["homography"], 5.0, region)
    except Exception:  # pragma: no cover
        grid = []
    sp = (final.get("quality") or {}).get("speed") or {}
    cam = final.get("camera") or {}
    return K._clean({
        "ok": True, "frame_size": list(fs), "homography": final["homography"],
        "image_points": final["image_points"], "world_points": final["world_points"], "camera": cam,
        "quality": final.get("quality"), "warnings": final.get("warnings"), "assumptions": final.get("assumptions"),
        "region": final.get("region"), "travel_dir": final.get("travel_dir"), "horizon": final.get("horizon"),
        "auto": {k: v for k, v in (final.get("auto") or {}).items() if k != "trajectories"},
        "trajectories": ((res.get("auto") or {}).get("trajectories") or [])[:120],
        "scale": note, "lanes": lanes["lanes"], "lane_width_est_m": lanes["lane_width_est_m"],
        "directions": lanes["directions"], "approach_point": lanes["approach_point"], "zone": zone,
        "grid": grid, "assessment": asm,
        "estimate": {"height_m": cam.get("height_m"), "tilt_deg": cam.get("tilt_deg"), "hfov_deg": cam.get("hfov_deg"),
                     "focal_px": cam.get("focal_px"), "median_speed_kmh": (final.get("auto") or {}).get("median_speed_kmh"),
                     "confidence": (final.get("auto") or {}).get("confidence"),
                     "label": (final.get("auto") or {}).get("label"), "u95_pct": sp.get("u95_pct"),
                     "u95_systematic_pct": sp.get("u95_systematic_pct"), "plates": (final.get("auto") or {}).get("plates"),
                     "zone_length_m": (zone or {}).get("length_m"), "mpp_far": (zone or {}).get("mpp_far"),
                     "lanes": len(lanes["lanes"]), "scale_source": note["source"]},
    })


# =============================================================================== 2b. trajektoriju avoti
class WorkerFeed:
    """Trajektorijas no darbojošās kameras (CameraWorker.traj_log – radar/calib_hooks.py)."""
    kind = "worker"

    def __init__(self, get_worker):
        self.get_worker = get_worker
        self.finished = False

    def worker(self):
        return self.get_worker()

    def trajs(self) -> list:
        w = self.worker()
        return list(getattr(w, "traj_log", None) or []) if w is not None else []

    def frame(self):
        w = self.worker()
        return getattr(w, "latest_raw", None) if w is not None else None

    def frame_size(self):
        w = self.worker()
        fs = getattr(w, "frame_size", None) if w is not None else None
        return tuple(fs) if fs and fs[0] else None

    def vehicle_boxes(self) -> list:
        w = self.worker()
        fs = self.frame_size()
        boxes = []
        if w is None or not fs:
            return boxes
        try:
            for tr in list(getattr(w, "tracks", {}).values())[:80]:
                d = getattr(tr, "last_det", None)
                if d is not None:
                    x1, y1, x2, y2 = d.box
                    boxes.append([x1 / fs[0], y1 / fs[1], x2 / fs[0], y2 / fs[1]])
        except (TypeError, ValueError, AttributeError):
            return []
        return boxes

    def start(self):
        pass

    def stop(self):
        pass


class OwnFeed:
    """Rezerves variants, ja kamerai vēl nav traj_log: ~60–120 s kadru analīze pašiem (YOLO + ByteTrack
    fona pavedienā ar mērenu GPU slodzi: imgsz 640, ≤ fps_cap kadri/s). Kadri – no darbojošās kameras
    `latest_raw` (bez otra savienojuma), citādi no avota (radar/sources.py open_source)."""
    kind = "own"
    LOST_S = 1.5

    def __init__(self, cam: dict, get_worker=None, tracker_factory=None, plate_reader=None,
                 duration_s: float = OWN_ANALYSIS_S, fps_cap: float = 6.0, model: str = "yolo11s.pt",
                 device: str = "auto", frames=None):
        self.cam, self.get_worker = cam, get_worker or (lambda: None)
        self.tracker_factory = tracker_factory
        self.plate_reader = plate_reader
        self.duration_s, self.fps_cap = float(duration_s), float(fps_cap)
        self.model, self.device = model, device
        self.frames_iter = frames          # testiem: [(t, frame), ...]
        self.log: deque = deque(maxlen=600)
        self.tracks: dict[int, dict] = {}
        self._frame = None
        self._fs = None
        self._stop = threading.Event()
        self._thr = None
        self.finished = False
        self.error = None
        self.processed = 0
        self._last_boxes = []

    # ---- publiskā saskarne (tāda pati kā WorkerFeed)
    def trajs(self) -> list:
        return list(self.log)

    def frame(self):
        return self._frame

    def frame_size(self):
        return self._fs

    def vehicle_boxes(self) -> list:
        return list(self._last_boxes)

    def start(self):
        if self._thr is None:
            self._thr = threading.Thread(target=self._run, name="autosetup-own", daemon=True)
            self._thr.start()

    def stop(self):
        self._stop.set()

    # ---- iekšējā daļa
    def step(self, frame, t: float, dets) -> None:
        """Viens kadrs: detekcijas → celiņu paraugi; pazudušie celiņi → traj_log ieraksts."""
        Hh, W = frame.shape[:2]
        self._frame, self._fs = frame, (W, Hh)
        boxes = []
        for d in dets or []:
            if d.cls not in ("car", "truck", "bus", "motorcycle"):
                continue
            x1, y1, x2, y2 = d.box
            tr = self.tracks.setdefault(int(d.track_id), {"cls": d.cls, "s": [], "pb": [], "seen": t})
            tr["seen"] = t
            if len(tr["s"]) < 400:
                tr["s"].append((t, (x1 + x2) / 2 / W, y2 / Hh, x1 / W, y1 / Hh, x2 / W, y2 / Hh))
            boxes.append([x1 / W, y1 / Hh, x2 / W, y2 / Hh])
            if (self.plate_reader is not None and len(tr["pb"]) < 12 and self.processed % 3 == 0
                    and x2 - x1 >= 80 and len(tr["s"]) % 2 == 0):
                self._plate(frame, tr, d.box)
        self._last_boxes = boxes
        self.processed += 1
        for tid in [k for k, v in self.tracks.items() if t - v["seen"] > self.LOST_S]:
            self._finalize(tid)

    def _plate(self, frame, tr, box):
        try:
            Hh, W = frame.shape[:2]
            x1, y1, x2, y2 = (int(v) for v in box)
            ox, oy = max(0, x1), max(0, y1 + (y2 - y1) // 3)
            crop = frame[oy:min(Hh, y2), ox:min(W, x2)]
            for _text, conf, pb in self.plate_reader.read(crop) or []:
                if conf >= 0.5 and pb[2] - pb[0] >= 4:
                    tr["pb"].append([(ox + pb[0]) / W, (oy + pb[1]) / Hh, (ox + pb[2]) / W, (oy + pb[3]) / Hh])
                    break
        except Exception:  # pragma: no cover - ANPR nav obligāts
            log.debug("autosetup plate", exc_info=True)

    def _finalize(self, tid):
        tr = self.tracks.pop(tid, None)
        if not tr:
            return
        e = K.traj_entry(tr["cls"], tr["s"], tr["pb"])
        if e is not None:
            self.log.append(e)

    def flush(self):
        for tid in list(self.tracks):
            self._finalize(tid)

    def _frames(self):
        if self.frames_iter is not None:
            yield from self.frames_iter
            return
        w = self.get_worker()
        if w is not None and getattr(w, "status", "") not in ("error", "ended"):
            last = None
            t_end = time.monotonic() + self.duration_s + 30
            while not self._stop.is_set() and time.monotonic() < t_end:
                f = getattr(w, "latest_raw", None)
                if f is not None and f is not last:
                    last = f
                    yield time.monotonic(), f
                else:
                    time.sleep(0.02)
            return
        from . import sources as SRC
        src = SRC.open_source(self.cam.get("source"), self.cam.get("loop", True), True, self.cam.get("id"))
        try:
            t_end = time.monotonic() + self.duration_s + 30
            while not self._stop.is_set() and time.monotonic() < t_end:
                f, ts = src.read()
                if f is None:
                    if not getattr(src, "is_live", True) and getattr(src, "opened", True) is False:
                        break
                    time.sleep(0.05)
                    continue
                yield (ts if ts is not None else time.monotonic()), f
        finally:
            try:
                src.close()
            except Exception:  # pragma: no cover
                pass

    def _make_tracker(self):
        if self.tracker_factory is not None:
            return self.tracker_factory()
        from .vision import models
        return models.VehicleTracker(self.model, self.device, imgsz=640, conf=0.3)

    def _run(self):
        try:
            tracker = self._make_tracker()
            t0, t_last = None, -1e9
            for t, f in self._frames():
                if self._stop.is_set():
                    break
                if t0 is None:
                    t0 = t
                if t - t_last < 1.0 / self.fps_cap:
                    continue
                t_last = t
                self.step(f, t, tracker(f))
                if t - t0 >= self.duration_s:
                    break
        except Exception as e:
            self.error = type(e).__name__
            log.warning("Ātrās iestatīšanas kadru analīze neizdevās: %s", e)
        finally:
            self.flush()
            self.finished = True


# =============================================================================== 2c. sesija
class Session:
    """Viena kameras "mācīšanās" sesija fona pavedienā: vāc trajektorijas, ik ANALYSE_EVERY_S veic
    analīzi un beidz, kad rezultāts ir pietiekami labs, vai pēc laika ierobežojuma (maz satiksmes)."""

    def __init__(self, cid: str, feed, opts: dict | None = None, height_m: float | None = None,
                 lane_width_m: float | None = None, max_s: float = MAX_WAIT_S, every_s: float = ANALYSE_EVERY_S,
                 target_tracks: int = TARGET_TRACKS, min_s: float = 0.0, frame_size=None, mc_n: int = 80):
        self.cid, self.feed, self.opts = cid, feed, dict(opts or {})
        self.height_m, self.lane_width_m = height_m, lane_width_m
        self.max_s, self.every_s, self.target, self.min_s = float(max_s), float(every_s), int(target_tracks), float(min_s)
        self.fs_hint = tuple(frame_size) if frame_size else None
        self.mc_n = mc_n
        self.started = time.time()
        self._t0 = time.monotonic()
        self.status = "collecting"
        self.busy = False
        self.tracks = self.usable = self.plates = 0
        self.result: dict | None = None
        self.last_error: dict | None = None
        self.analyses = 0
        self._last_t = -1e9
        self._last_n = -1
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thr: threading.Thread | None = None

    @property
    def elapsed(self) -> float:
        return time.monotonic() - self._t0

    def start(self):
        self.feed.start()
        self._thr = threading.Thread(target=self._run, name=f"autosetup-{self.cid}", daemon=True)
        self._thr.start()
        return self

    def stop(self):
        with self._lock:                    # kopā ar _set_status: fona pavediens "stopped" vairs nepārraksta
            self._stop.set()
            if self.status in ("collecting", "analysing"):
                self.status = "stopped"
        self.feed.stop()

    def _set_status(self, st: str) -> bool:
        """Statusa maiņa no fona pavediena – tikai, ja stop() vēl nav izsaukts (citādi paliek "stopped")."""
        with self._lock:
            if self._stop.is_set():
                return False
            self.status = st
            return True

    def extend(self, s: float):
        self.max_s = self.elapsed + float(s)

    def alive(self) -> bool:
        return self._thr is not None and self._thr.is_alive()

    def join(self, timeout: float | None = None):
        if self._thr is not None:
            self._thr.join(timeout)

    def _fs(self):
        return self.feed.frame_size() or self.fs_hint

    def analyse_now(self) -> dict | None:
        trajs = self.feed.trajs()
        fs = self._fs()
        if not fs:
            return None
        self.busy = True
        try:
            r = analyse(trajs, fs, frame=self.feed.frame(), vehicle_boxes=self.feed.vehicle_boxes(), opts=self.opts,
                        height_m=self.height_m, lane_width_m=self.lane_width_m, mc_n=self.mc_n)
        except Exception as e:  # pragma: no cover - nekad neapturam sesiju
            log.exception("autosetup analīze neizdevās")
            r = {"ok": False, "error": {"code": "solve_failed", "params": {"type": type(e).__name__}}}
        finally:
            self.busy = False
        self.analyses += 1
        r["n_tracks"] = len(trajs)
        r["at_s"] = round(self.elapsed, 1)
        with self._lock:
            if r.get("ok"):
                self.result = r
                self.last_error = None
            else:
                self.last_error = r.get("error")
        return r

    def _count(self):
        trajs = self.feed.trajs()
        fs = self._fs()
        self.tracks = len(trajs)
        self.usable = usable_count(trajs, fs) if fs else 0
        self.plates = plate_count(trajs)

    def _good(self) -> bool:
        r = self.result
        if not r or not r.get("ok"):
            return False
        rating = (r.get("assessment") or {}).get("rating")
        enough = self.usable >= self.target or (self.plates >= TARGET_PLATES and self.usable >= self.target // 2)
        return enough and rating in ("green", "amber") and self.elapsed >= self.min_s

    def _run(self):
        try:
            while not self._stop.is_set():
                self._count()
                due = (self.elapsed - self._last_t >= self.every_s and self.usable >= MIN_USABLE
                       and self.usable != self._last_n)
                if due:
                    if not self._set_status("analysing"):
                        break
                    self._last_t, self._last_n = self.elapsed, self.usable
                    self.analyse_now()
                    if not self._set_status("collecting"):
                        break
                if self._good():
                    self._set_status("ready")
                    return
                if self.elapsed >= self.max_s or getattr(self.feed, "finished", False):
                    self._count()
                    if self.usable >= MIN_USABLE and self.usable != self._last_n:
                        self.analyse_now()
                    self._set_status(self._final_status())
                    return
                self._stop.wait(1.0)
        finally:
            self.feed.stop()
            with self._lock:                # pavediens beidzies – "dzīvs" statuss vairs nav patiess
                if self.status in ("collecting", "analysing"):
                    self.status = "stopped" if self._stop.is_set() else "failed"

    def _final_status(self) -> str:
        if self.result and self.result.get("ok"):
            return "ready"
        code = (self.last_error or {}).get("code")
        if self.usable < MIN_USABLE or code in ("auto_few_tracks", "auto_no_vp", "auto_no_scale"):
            return "low_traffic"
        return "failed"

    def snapshot(self, full: bool = False) -> dict:
        r = self.result
        out = {"camera_id": self.cid, "status": self.status, "busy": self.busy, "source": self.feed.kind,
               "elapsed_s": round(self.elapsed, 1), "max_s": round(self.max_s), "started_at": _now_iso(self.started),
               "tracks": self.tracks, "usable": self.usable, "plates": self.plates, "target": self.target,
               "min_usable": MIN_USABLE, "analyses": self.analyses, "error": self.last_error,
               "feed_error": getattr(self.feed, "error", None), "frame_size": list(self._fs() or ()) or None}
        if r and r.get("ok"):
            out.update({"estimate": r.get("estimate"), "assessment": r.get("assessment"),
                        "overlays": {"grid": r.get("grid"), "horizon": r.get("horizon"), "lanes": r.get("lanes"),
                                     "zone": (r.get("zone") or {}).get("image"),
                                     "approach_point": r.get("approach_point"),
                                     "trajectories": r.get("trajectories")}})
            if full:
                out["result"] = r
        return out


# =============================================================================== 3. pārbaudes un režīms
def check_control_distance(Hn, a, b, true_m: float, frame_size, tol_pct: float = CONTROL_TOL_PCT,
                           min_m: float = CONTROL_MIN_M) -> dict:
    """(a) Uz vietas ar mērlenti izmērīts attālums starp diviem ceļa punktiem ↔ kalibrācija."""
    true_m = float(true_m)
    out = {"method": "control_distance", "a": [_r(a[0]), _r(a[1])], "b": [_r(b[0]), _r(b[1])],
           "distance_m": true_m, "tolerance_pct": tol_pct, "passed": False}
    if not math.isfinite(true_m) or true_m < min_m:
        out["reason"] = "too_short"
        out["min_m"] = min_m
        return out
    m = K.measure(np.asarray(Hn, dtype=np.float64), a, b, frame_size)
    if not m.get("valid"):
        out["reason"] = "beyond_horizon"
        return out
    d = float(m["distance_m"])
    err = d - true_m
    pct = 100.0 * err / true_m
    out.update({"measured_m": round(d, 3), "error_m": round(err, 3), "error_pct": round(pct, 3),
                "sigma_click_m": _r(m.get("sigma_click_m"), 4), "passed": abs(pct) <= tol_pct})
    if not out["passed"]:
        out["reason"] = "error_too_large"
    return out


def device_tolerance_kmh(ref_kmh: float) -> float:
    """Ierīces pieļaujamā kļūda pēc legal_lv (3 km/h līdz 100 km/h, 3 % virs)."""
    try:
        from .legal import law
        return float(law.measurement_deduction(float(ref_kmh)))
    except Exception:  # pragma: no cover
        return 3.0 if ref_kmh <= 100 else 0.03 * ref_kmh


def match_passage(passages: list, ts: float | None = None, window_s: float = DRIVE_WINDOW_S,
                  track: int | None = None, calibration_hash: str | None = None) -> dict | None:
    """Tuvākais (laikā) derīgais caurbraukšanas notikums ar ātrumu. `track` – lietotāja izvēlētais."""
    ts = float(ts if ts is not None else time.time())
    cands = []
    for p in passages or []:
        sp = p.get("speed")
        if sp is None or not math.isfinite(float(sp)):
            continue
        if track is not None and p.get("track") is not None and int(p["track"]) != int(track):
            continue
        dt = abs(float(p.get("ts") or 0) - ts)
        if track is None and dt > window_s:
            continue
        if calibration_hash and p.get("calibration_hash") and p["calibration_hash"] != calibration_hash:
            continue
        cands.append((0 if p.get("valid", True) else 1, dt, p))
    if not cands:
        return None
    cands.sort(key=lambda c: (c[0], c[1]))
    return cands[0][2]


def check_drive(gps_kmh: float, passage: dict | None) -> dict:
    """(b) Kontrolbrauciens: GPS ātrums ↔ sistēmas izmērītais; |kļūda| ≤ ierīces pieļaujamā kļūda."""
    g = float(gps_kmh)
    out = {"method": "verification_drive", "gps_kmh": g, "passed": False}
    if not math.isfinite(g) or g < DRIVE_MIN_KMH:
        out["reason"] = "too_slow"
        out["min_kmh"] = DRIVE_MIN_KMH
        return out
    if passage is None:
        out["reason"] = "no_passage"
        return out
    meas = float(passage["speed"])
    tol = device_tolerance_kmh(g)
    err = meas - g
    out.update({"measured_kmh": round(meas, 2), "error_kmh": round(err, 2), "error_pct": round(100 * err / g, 2),
                "tolerance_kmh": round(tol, 2), "passage": {k: passage.get(k) for k in
                                                             ("ts", "track", "speed", "sigma", "valid", "cls",
                                                              "calibration_version", "calibration_hash")},
                "passed": abs(err) <= tol and passage.get("valid", True) is not False})
    if not out["passed"]:
        out["reason"] = "error_too_large" if abs(err) > tol else "passage_not_valid"
    return out


def enforcement_status(cam: dict, now: float | None = None) -> dict:
    """Vai kamerai drīkst būt ieslēgti sodi: režīms "enforcement" + pārbaude, kas attiecas uz PAŠREIZĒJO
    homogrāfiju (pēc jebkuras pārkalibrēšanas pārbaude jāatkārto)."""
    cal = (cam or {}).get("calibration") or {}
    mode = (cam or {}).get("mode") or ("enforcement" if ((cam or {}).get("rules") or {}).get("speeding") else "monitoring")
    v = cal.get("verification") or {}
    cur = homography_sha(cal.get("homography"))
    valid = bool(v.get("passed") and cur and v.get("homography_sha") == cur)
    reason = None
    if not cal.get("homography"):
        reason = "not_calibrated"
    elif not v:
        reason = "not_verified"
    elif not v.get("passed"):
        reason = "verification_failed"
    elif v.get("homography_sha") != cur:
        reason = "calibration_changed"
    return {"mode": mode, "verified": valid, "enforcement_allowed": valid, "reason": None if valid else reason,
            "verification": v or None, "homography_sha": cur, "legacy": "mode" not in (cam or {})}


def monitoring_rules(rules: dict | None) -> tuple[dict, dict]:
    """Monitorings: visi sodu noteikumi izslēgti (trauksmes paliek). Atgriež (jaunie, saglabātie)."""
    r = dict(rules or {})
    saved = {k: r[k] for k in FINE_RULES if k in r}
    for k in FINE_RULES:
        r[k] = False
    return r, saved


def enforcement_rules(rules: dict | None, saved: dict | None) -> dict:
    """Sodi: ātrums ieslēgts; pārējie sodu noteikumi – kā pirms monitoringa."""
    r = dict(rules or {})
    for k, v in (saved or {}).items():
        if k in FINE_RULES:
            r[k] = bool(v)
    r["speeding"] = True
    return r


def check_record(chk: dict, cal: dict, user: str) -> dict:
    """Pārbaudes ieraksts (žurnālam, auditam un kameras konfigurācijai)."""
    now = time.time()
    rec = {**chk, "id": hashlib.sha256(f"{now}:{user}:{json.dumps(chk, sort_keys=True, default=str)}"
                                        .encode()).hexdigest()[:16],
           "ts": round(now, 3), "at": _now_iso(now), "by": str(user)[:64],
           "calibration_version": cal.get("version"), "calibration_hash": cal.get("hash"),
           "homography_sha": homography_sha(cal.get("homography"))}
    return K._clean(rec)


# =============================================================================== 4. karstā ceļa vārti
_SA_CACHE: dict = {}
_SA_MAX = 64


def speeding_allowed(cam: dict | None) -> bool:
    """Vārti camera._finalize: vai drīkst veidot ātruma pārkāpuma lietu.
    Kamerām bez `mode` (iepriekšējā konfigurācija) – kā līdz šim (True). "monitoring" – nekad.
    "enforcement" – tikai ar sekmīgu pārbaudi, kas attiecas uz PAŠREIZĒJO homogrāfiju (pēc jebkuras
    pārkalibrēšanas – bloķēts). Rezultāts kešots pēc homogrāfijas un pārbaudes – lēts katram celiņam."""
    if not cam or "mode" not in cam:
        return True
    if cam.get("mode") != "enforcement":
        return False                     # monitorings vai nezināma vērtība – drošā puse
    cal = cam.get("calibration") or {}
    v = cal.get("verification") or {}
    H = cal.get("homography")
    try:
        hk = tuple(float(x) for row in H for x in row) if H else None
    except (TypeError, ValueError):
        hk = None
    key = (hk, v.get("homography_sha"), v.get("passed") is True)
    hit = _SA_CACHE.get(key)
    if hit is None:
        hit = bool(hk) and v.get("passed") is True and homography_sha(H) == v.get("homography_sha")
        if len(_SA_CACHE) >= _SA_MAX:
            _SA_CACHE.clear()
        _SA_CACHE[key] = hit
    return hit
