"""Latvijas likumdošanas dzinējs: atļautais ātrums, mērījuma kļūda, sodu aprēķins.

Normatīvie avoti (sk. config/legal_lv.yaml → meta.sources):
  • Ceļu satiksmes noteikumi (MK 02.06.2015. not. Nr. 571, CSN) 101.–103. punkts – atļautais ātrums;
  • Ceļu satiksmes likums (CSL) IX nodaļa – sankcijas (55. pants – ātrums, 52., 54., 57., 71., 77. pants);
  • CSL 43.6 pants – ar tehniskajiem līdzekļiem, neapturot transportlīdzekli, fiksēts pārkāpums:
    atbild īpašnieks (turētājs), piemēro minimālo naudas sodu, punktus nepiešķir.

Visas šaubas tiek tulkotas par labu personai (in dubio pro reo): nezināma masa, neskaidra
sezonas robeža, mērījuma nenoteiktība – vienmēr labvēlīgākais variants vai skaidra piezīme
pārbaudītājam. Ieraksti ar `verified: false` UI un PDF tiek atzīmēti "juridiski jāpārbauda".
"""
from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

log = logging.getLogger("radar.legal")

LEGAL_PATH = Path(__file__).resolve().parents[2] / "config" / "legal_lv.yaml"
RIGA = ZoneInfo("Europe/Riga")

# Klases, kuras pēc video klasifikācijas uzskata par "smagajām", ja masa nav zināma
HEAVY_CLASSES = {"truck", "bus"}
BUS_CLASSES = {"bus"}
LIGHT_OTHER_CLASSES = {"motorcycle", "moped", "tricycle", "quadricycle"}

OWNER_LIABILITY_REF = "CSL 43.6 pants"


@lru_cache(maxsize=1)
def legal() -> dict:
    with open(LEGAL_PATH, encoding="utf-8") as f:
        return yaml.safe_load(f)


def reload() -> dict:
    legal.cache_clear()
    return legal()


def sources() -> dict:
    """Normatīvo aktu saraksts (nosaukums, URL), uz ko atsaucas konfigurācija."""
    return dict((legal().get("meta") or {}).get("sources") or {})


def format_ref(ref: str | None, act: str = "CSL") -> str:
    """"55(7)" → "CSL 55. panta 7. daļa"; "55(26.1)" → "CSL 55. panta 26.1 daļa"; "43.6" → "CSL 43.6 pants"."""
    if not ref:
        return ""
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*\(\s*(\d+(?:\.\d+)?)\s*\)\s*", str(ref))
    if m:
        art, part = m.groups()
        return f"{act} {art}. panta {part}{'' if '.' in part else '.'} daļa"
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*", str(ref))
    if m:
        art = m.group(1)
        return f"{act} {art}{'' if '.' in art else '.'} pants"
    return f"{act} {ref}"


@dataclass
class Sanction:
    code: str
    title: str
    fine_min: int
    fine_max: int
    fine_applied: int
    points: int = 0
    ban_months: tuple[int, int] | None = None
    warning_possible: bool = False
    verified: bool = True
    notes: list[str] = field(default_factory=list)
    # Juridiskais pamatojums un verifikācija
    legal_ref: str = ""                       # piem. "CSL 55. panta 7. daļa"
    liable: str = "owner"                     # owner | driver – kam adresē lēmumu
    owner_liability_ref: str = ""             # "CSL 43.6 pants", ja piemērota īpašnieka atbildība
    verification: str = "unverified"          # primary | secondary-verbatim | secondary | unverified
    sources: list[str] = field(default_factory=list)
    nsv: tuple[int, int] | None = None        # naudas soda vienības (1 NSV = 5 EUR)
    driver_points: int = 0                    # punkti, ja vadītājs tiek identificēts
    vehicle_category: str = ""                # light | heavy | bus – kurai tabulai piemērots
    camera_enforceable: str = "yes"           # yes | check

    def as_dict(self) -> dict:
        return {
            "code": self.code, "title": self.title, "fine_min": self.fine_min,
            "fine_max": self.fine_max, "fine_applied": self.fine_applied, "points": self.points,
            "ban_months": list(self.ban_months) if self.ban_months else None,
            "warning_possible": self.warning_possible, "verified": self.verified,
            "notes": self.notes,
            "legal_ref": self.legal_ref, "liable": self.liable,
            "owner_liability_ref": self.owner_liability_ref,
            "verification": self.verification, "sources": list(self.sources),
            "nsv": list(self.nsv) if self.nsv else None,
            "driver_points": self.driver_points, "vehicle_category": self.vehicle_category,
            "camera_enforceable": self.camera_enforceable,
        }


# ---------------------------------------------------------------- sezonas
def _md(s: str) -> tuple[int, int]:
    m, d = map(int, str(s).split("-"))
    if not (1 <= m <= 12 and 1 <= d <= 31):
        raise ValueError(f"nederīgs datums MM-DD: {s!r}")
    return m, d


def _in_season(d: date, frm: str, to: str) -> bool:
    """Vai datums ir sezonā [frm; to] (abas robežas ieskaitot). Atbalsta gadu mijas sezonas,
    piem. "12-01" … "02-29" (ziema)."""
    a, b, x = _md(frm), _md(to), (d.month, d.day)
    if a <= b:
        return a <= x <= b
    return x >= a or x <= b


# ---------------------------------------------------------------- transportlīdzekļa kategorija
def _heavy_mass_kg() -> int:
    cfg = legal()
    return int((cfg.get("speed_limits") or {}).get("heavy_mass_kg") or cfg.get("heavy_speed_mass_kg", 7500))


def vehicle_category(vehicle_class: str, mass_kg: int | None = None, towing: bool = False,
                     purpose: str = "speed") -> tuple[str, list[str]]:
    """Ātruma ierobežojuma / soda tabulas kategorija un piezīmes.

    Atgriež ("car"|"light"|"bus"|"heavy", piezīmes).
      car   – vieglie automobiļi (M1, N1 kā vieglie ierobežojumiem);
      light – motocikli, tricikli, kvadricikli, kravas ≤ 7,5 t (atšķiras no "car" tikai automaģistrālē);
      bus   – autobusi (CSN 101.1., 103.4.; sodiem – smago tabula);
      heavy – kravas > 7,5 t vai ar piekabi (CSN 101.2.).
    """
    cfg = legal()
    notes: list[str] = []
    limit_kg = int(cfg.get("heavy_fine_mass_kg", 7500)) if purpose == "fine" else _heavy_mass_kg()
    policy = str(cfg.get("unknown_mass_policy", "class"))
    cls = (vehicle_class or "car").lower()
    if towing:
        return "heavy", ["Transportlīdzeklis ar piekabi (CSN 101.2.)"]
    if cls in BUS_CLASSES:
        return "bus", notes
    if mass_kg is not None:
        try:
            mass = int(mass_kg)
        except (TypeError, ValueError):
            mass = None
        if mass is not None:
            if mass > limit_kg:
                return "heavy", notes
            return ("light" if cls in LIGHT_OTHER_CLASSES or cls == "truck" else "car"), notes
    if cls == "truck":
        if policy == "class":
            notes.append("Smagā TL kategorija noteikta pēc video klasifikācijas – pirms lēmuma "
                         "jāpārbauda pilnā masa reģistrā (> 7,5 t)")
            return "heavy", notes
        notes.append("Pilnā masa nav zināma – piemērota vadītājam labvēlīgākā (vieglo TL) kategorija")
        return "light", notes
    if cls in LIGHT_OTHER_CLASSES:
        return "light", notes
    return "car", notes


# ---------------------------------------------------------------- atļautais ātrums
def speed_limit_info(zone: dict, vehicle_class: str, when: datetime | None = None,
                     mass_kg: int | None = None, towing: bool = False) -> dict:
    """Atļautais ātrums ar pamatojumu.

    zone: {"type": urban|rural_paved|rural_gravel|residential_zone|motorway,
           "posted": int|None,          – ceļa zīmē norādītais (CSN 102.; attiecas uz visiem TL)
           "posted_heavy": int|None,    – tikai, ja ir papildzīme smagajiem TL
           "seasonal": {"value":100,"from":"03-01","to":"11-30", "value_heavy": int|None}|None}
    """
    L = legal()["speed_limits"]
    when = when or datetime.now(RIGA)
    cat, notes = vehicle_category(vehicle_class, mass_kg, towing, "speed")
    heavy = cat == "heavy"
    ztype = zone.get("type", "urban")
    basis = ""

    if ztype == "residential_zone":
        limit, basis = int(L["residential_zone"]), "CSN 101. punkts (dzīvojamā zona)"
    elif ztype == "urban":
        limit, basis = int(L["urban"]), "CSN 101. punkts (apdzīvota vieta)"
    elif ztype == "rural_gravel":
        limit, basis = int(L["rural_gravel"]["heavy" if heavy else "light"]), "CSN 103.5. apakšpunkts"
    elif ztype == "motorway" and L.get("motorway"):
        mw = L["motorway"]
        winter = _in_season(when.date(), mw.get("winter_from", "12-01"), mw.get("winter_to", "02-29"))
        key = {"car": "car", "light": "light", "bus": "bus", "heavy": "heavy"}[cat]
        val = mw.get(f"{key}_winter") if winter and key != "heavy" else None
        limit = int(val if val is not None else mw[key])
        basis = "CSN 101.2. apakšpunkts" if heavy else \
            f"CSN 103.4. apakšpunkts (552. zīme{', ziemas periods' if winter else ''})"
    else:
        limit, basis = int(L["rural_paved"]["heavy" if heavy else "light"]), \
            "CSN 101.2. apakšpunkts" if heavy else "CSN 101.1. apakšpunkts"

    if zone.get("posted"):
        limit, basis = int(zone["posted"]), "CSN 102. punkts (ceļa zīme)"
    seas = zone.get("seasonal")
    if seas:
        try:
            if _in_season(when.date(), seas["from"], seas["to"]):
                limit = int(seas.get("value_heavy") or seas["value"]) if heavy else int(seas["value"])
                basis = "CSN 102. punkts (sezonāla ceļa zīme)"
        except (KeyError, ValueError) as e:
            log.warning("nederīgs sezonālais ierobežojums %r: %s", seas, e)
    if heavy and zone.get("posted_heavy"):
        ph = int(zone["posted_heavy"])
        if ph < limit:
            limit, basis = ph, "CSN 102. punkts (ceļa zīme ar papildzīmi smagajiem TL)"
    return {"limit": limit, "category": cat, "basis": basis, "notes": notes, "zone_type": ztype}


def speed_limit(zone: dict, vehicle_class: str, when: datetime | None = None,
                mass_kg: int | None = None, towing: bool = False) -> int:
    """Atļautais ātrums konkrētam transportlīdzeklim konkrētā zonā (km/h)."""
    return speed_limit_info(zone, vehicle_class, when, mass_kg, towing)["limit"]


# ---------------------------------------------------------------- mērījums
def measurement_deduction(measured_kmh: float) -> float:
    """Ierīces pieļaujamās kļūdas atskaitījums: līdz 100 km/h – fiksēti km/h, virs – procenti."""
    me = legal()["measurement_error"]
    if measured_kmh <= 100:
        return float(me["below_100_kmh"])
    return measured_kmh * float(me["above_100_pct"]) / 100.0


def chargeable_speed(measured_kmh: float, uncertainty_kmh: float = 0.0) -> int:
    """Ātrums, ko drīkst inkriminēt: mērījums − ierīces kļūda − k·σ statistiskā nenoteiktība
    (k no konfigurācijas, noklusēti 2), noapaļots uz leju (par labu vadītājam)."""
    me = legal().get("measurement_error") or {}
    k = float(me.get("sigma_k", 2.0))
    if uncertainty_kmh is not None and not math.isfinite(uncertainty_kmh):
        return 0      # nenoteiktība nav zināma → inkriminēt nedrīkst (in dubio pro reo)
    sigma = uncertainty_kmh or 0.0
    v = measured_kmh - measurement_deduction(measured_kmh) - k * max(0.0, sigma)
    if not math.isfinite(v):
        return 0
    return max(0, math.floor(v))


def uncertainty_statement(measured_kmh: float, sigma_kmh: float = 0.0) -> str:
    """Teksts pierādījumu dokumentam par mērījuma nenoteiktību un atskaitījumiem."""
    me = legal().get("measurement_error") or {}
    k = float(me.get("sigma_k", 2.0))
    ded = measurement_deduction(measured_kmh)
    rule = (f"{me.get('below_100_kmh', 3)} km/h (mērījums līdz 100 km/h)" if measured_kmh <= 100
            else f"{me.get('above_100_pct', 3)} % (mērījums virs 100 km/h)")
    return (f"Izmērītais ātrums {measured_kmh:.1f} km/h; standartnenoteiktība σ = {max(0.0, sigma_kmh):.2f} km/h. "
            f"Par labu vadītājam atskaitīta ierīces pieļaujamā kļūda {rule} = {ded:.2f} km/h un "
            f"{k:g}σ = {k * max(0.0, sigma_kmh):.2f} km/h (pārklājuma koeficients k = {k:g}, ≈ 95 %); "
            f"rezultāts noapaļots uz leju līdz veselam km/h: {chargeable_speed(measured_kmh, sigma_kmh)} km/h.")


def _is_urban(zone: dict) -> bool:
    return zone.get("type", "urban") in ("urban", "residential_zone")


# ---------------------------------------------------------------- sankcijas
def _owner(cfg: dict) -> dict:
    ol = dict(cfg.get("owner_liability") or {})
    ol.setdefault("use_min_fine", True)
    ol.setdefault("assign_points", False)
    ol.setdefault("apply_ban", False)
    ol.setdefault("legal_ref", OWNER_LIABILITY_REF)
    return ol


def speeding_sanction(excess_kmh: int, zone: dict, vehicle_class: str,
                      mass_kg: int | None = None, towing: bool = False) -> Sanction | None:
    """Sankcija par atļautā ātruma pārsniegšanu (CSL 55. pants) īpašnieka atbildības režīmā."""
    cfg = legal()
    if excess_kmh is None or excess_kmh < cfg["enforcement_min_excess_kmh"]:
        return None
    cat, cat_notes = vehicle_category(vehicle_class, mass_kg, towing, "fine")
    heavy = cat in ("heavy", "bus")
    table = f"{'heavy' if heavy else 'light'}_{'urban' if _is_urban(zone) else 'rural'}"
    ol = _owner(cfg)
    for row in cfg["speeding_fines"][table]:
        lo, hi = row["band"]
        if lo <= excess_kmh <= hi:
            fmin, fmax = row["fine"]
            pts = int(row.get("points", 0) or 0)
            s = Sanction(
                code=f"speeding.{table}.{lo}-{hi}",
                title=f"Atļautā braukšanas ātruma pārsniegšana par {lo}–{hi if hi < 999 else '…'} km/h",
                fine_min=fmin, fine_max=fmax,
                fine_applied=fmin if ol["use_min_fine"] else fmax,
                points=pts if ol["assign_points"] else 0,
                ban_months=tuple(row["ban_months"]) if row.get("ban_months") else None,
                warning_possible=bool(row.get("warning_possible", False)),
                verified=bool(row.get("verified", False)),
                legal_ref=format_ref(row.get("ref")),
                liable="owner",
                owner_liability_ref=ol["legal_ref"],
                verification=str(row.get("verification", "unverified")),
                sources=["CSL", "parkapums"] if row.get("verification") == "secondary" else ["CSL"],
                nsv=tuple(row["nsv"]) if row.get("nsv") else None,
                driver_points=pts,
                vehicle_category=cat,
            )
            s.notes.extend(cat_notes)
            if cat == "bus" and mass_kg is None:
                s.notes.append("Autobuss noteikts pēc video – pirms lēmuma jāpārbauda kategorija (M2/M3) reģistrā")
            if pts and not ol["assign_points"]:
                s.notes.append(f"Ja vadītājs tiek identificēts: {pts} pārkāpumu uzskaites punkti")
            if s.ban_months:
                s.notes.append("Tiesību atņemšana iespējama tikai pēc vadītāja identificēšanas")
            if not s.verified:
                s.notes.append("Soda apmērs juridiski jāpārbauda pret likumi.lv konsolidēto redakciju")
            return s
    return None


def other_sanction(code: str, mass_kg: int | None = None, vehicle_class: str | None = None) -> Sanction:
    """Sankcija citiem kamerā fiksētiem pārkāpumiem (sk. legal_lv.yaml → other_fines)."""
    cfg = legal()
    row = dict(cfg["other_fines"][code])
    ol = _owner(cfg)
    notes: list[str] = []
    title = row["title"]
    fine, nsv, ref = row["fine"], row.get("nsv"), row.get("ref")
    hv = row.get("heavy_owner")
    if hv:
        try:
            over = mass_kg is not None and int(mass_kg) > int(hv.get("mass_kg_over", 12000))
        except (TypeError, ValueError):
            over = False
        if over:
            fine, nsv, ref = hv["fine"], hv.get("nsv"), hv.get("ref", ref)
            title = hv.get("title", title)
        elif mass_kg is None and (vehicle_class or "").lower() in HEAVY_CLASSES:
            notes.append("Pilnā masa nav zināma – piemērots mazākais (vieglo TL) sankcijas apmērs")
    fmin, fmax = fine
    liable = str(row.get("liable", "driver"))
    pts = int(row.get("points", 0) or 0)
    s = Sanction(code=code, title=title, fine_min=fmin, fine_max=fmax,
                 fine_applied=fmin if ol["use_min_fine"] else fmax,
                 points=pts if (ol["assign_points"] and liable == "driver") else 0,
                 warning_possible=bool(row.get("warning_possible", False)),
                 verified=bool(row.get("verified", False)),
                 legal_ref=format_ref(ref),
                 liable="owner",
                 owner_liability_ref=ol["legal_ref"] if liable == "driver" else "",
                 verification=str(row.get("verification", "unverified")),
                 sources=["CSL", "parkapums"] if row.get("verification") == "secondary" else ["CSL"],
                 nsv=tuple(nsv) if nsv else None,
                 driver_points=pts if liable == "driver" else 0,
                 camera_enforceable=str(row.get("camera_enforceable", "yes")),
                 notes=notes)
    if liable == "owner":
        s.notes.append("Pārkāpuma subjekts – transportlīdzekļa īpašnieks (turētājs)")
    elif pts and not ol["assign_points"]:
        s.notes.append(f"Ja vadītājs tiek identificēts: {pts} pārkāpumu uzskaites punkti")
    if s.camera_enforceable != "yes":
        s.notes.append("Fiksēšanas bez apturēšanas pieļaujamība jāsaskaņo (CSL 43.6 pants, MK not. Nr. 200)")
    if not s.verified:
        s.notes.append("Soda apmērs juridiski jāpārbauda pret likumi.lv konsolidēto redakciju")
    return s


def verification_summary() -> dict:
    """Cik konfigurācijas ierakstu ir/nav juridiski pārbaudīti (UI un auditam)."""
    cfg = legal()
    rows: list[dict] = []
    for table, items in (cfg.get("speeding_fines") or {}).items():
        for r in items:
            rows.append({"key": f"speeding_fines.{table}.{r['band'][0]}-{r['band'][1]}",
                         "ref": format_ref(r.get("ref")), "verified": bool(r.get("verified", False)),
                         "verification": r.get("verification", "unverified")})
    for code, r in (cfg.get("other_fines") or {}).items():
        rows.append({"key": f"other_fines.{code}", "ref": format_ref(r.get("ref")),
                     "verified": bool(r.get("verified", False)),
                     "verification": r.get("verification", "unverified")})
    for key in ("speed_limits", "measurement_error", "owner_liability"):
        r = cfg.get(key) or {}
        rows.append({"key": key, "ref": "", "verified": bool(r.get("verified", False)),
                     "verification": r.get("verification", "unverified")})
    return {"revision": (cfg.get("meta") or {}).get("revision"),
            "checked": (cfg.get("meta") or {}).get("checked"),
            "total": len(rows), "verified": sum(1 for r in rows if r["verified"]),
            "unverified": sum(1 for r in rows if not r["verified"]), "items": rows}
