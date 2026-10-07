"""Pierādījumu pakete: attēli, video klips, manifests ar SHA-256, jaucējvērtību ķēde
(nemaināms žurnāls) un HMAC paraksts. PDF pierādījumu protokols latviešu valodā.

Manifestā (un līdz ar to parakstītajā ķēdē) tiek iekļauts arī:
  • kalibrācijas nospiedums (versija + SHA-256 vai konfigurācijas jaucējvērtība),
  • programmatūras un modeļu versijas (koda SHA-256, modeļu failu SHA-256),
  • pēdējais metroloģiskās lauka pārbaudes protokols kamerai (ja ir).
PDF satur QR kodu un īsu verifikācijas kodu, ko pārbauda /api/legal/verify.
"""
from __future__ import annotations

import hashlib
import hmac
import io
import json
import logging
import os
import platform
import re
import time
import uuid
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

import cv2
import numpy as np

log = logging.getLogger("radar.evidence")
RIGA = ZoneInfo("Europe/Riga")
ROOT = Path(__file__).resolve().parents[1]
SOFTWARE_NAME = "AI RADAR Latvija"


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def new_uid(camera_id: str, ts: float) -> str:
    d = datetime.fromtimestamp(ts, RIGA).strftime("%Y%m%d-%H%M%S")
    return f"LV-{camera_id[:12].upper()}-{d}-{uuid.uuid4().hex[:6].upper()}"


def verification_code(record_hash: str | None) -> str:
    """Īss verifikācijas kods (80 biti no ieraksta jaucējvērtības), piem. 'D81F-B21F-A2EB-73C9-D157'."""
    h = re.sub(r"[^0-9a-fA-F]", "", record_hash or "").upper()[:20]
    return "-".join(h[i:i + 4] for i in range(0, len(h), 4))


def normalize_code(code: str | None) -> str:
    return re.sub(r"[^0-9a-fA-F]", "", code or "").lower()


_CLIP_CODEC: tuple[str, str] | None = None     # pirmais strādājošais (fourcc, paplašinājums) – kešs


def write_clip(frames: list[tuple[float, bytes]], path: Path, fps: float) -> Path | None:
    """JPEG kadru buferis → video, ko atskaņo pārlūks: H.264 MP4, ja pieejams; citādi VP8 WebM;
    pēdējā iespēja – MPEG-4 Part 2 (MP4, pārlūkos neatskaņojas). Atgriež faktisko ceļu (paplašinājums
    atbilst kodekam)."""
    global _CLIP_CODEC
    if not frames:
        return None
    first = cv2.imdecode(np.frombuffer(frames[0][1], np.uint8), cv2.IMREAD_COLOR)
    h, w = first.shape[:2]
    # Tikai FFMPEG aizmugure: ja H.264 (openh264) nav pieejams, OpenCV noklusējumā mēģina MSMF, kas uz
    # Windows (OpenCV 5 + torch) nogāž visu procesu ar vietējo izņēmumu (0xc000070a) – reproducēts
    cands = [_CLIP_CODEC] if _CLIP_CODEC else [("avc1", ".mp4"), ("VP80", ".webm"), ("mp4v", ".mp4")]
    vw = out = None
    for fourcc, ext in cands:
        out = Path(path).with_suffix(ext)
        vw = cv2.VideoWriter(str(out), cv2.CAP_FFMPEG, cv2.VideoWriter_fourcc(*fourcc), max(1.0, fps), (w, h))
        if vw.isOpened():
            _CLIP_CODEC = (fourcc, ext)
            break
        vw.release()
        vw = None
    if vw is None:
        _CLIP_CODEC = None
        return None
    for _, jpg in frames:
        img = cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR)
        if img is not None:
            if img.shape[:2] != (h, w):
                img = cv2.resize(img, (w, h))
            vw.write(img)
    vw.release()
    return out if out.exists() and out.stat().st_size > 0 else None


# ---------------------------------------------------------------------------
# Kalibrācija, programmatūra, metroloģija (manifestam)

def _canon(o) -> str:
    return json.dumps(o, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def calibration_fingerprint(cam: dict | None) -> dict:
    """Kalibrācijas atsauce mērījumam: versija un SHA-256 no kalibrācijas vēstures, ja tāda ir;
    citādi – mērīšanai būtisko kameras konfigurācijas daļu (kalibrācija, zona, joslas, cilpas)
    kanoniskā JSON jaucējvērtība."""
    if not isinstance(cam, dict):
        return {}
    cal = cam.get("calibration") if isinstance(cam.get("calibration"), dict) else {}
    out: dict = {}
    if cal.get("hash"):
        q = cal.get("quality") or {}
        out = {"calibration_version": cal.get("version"), "calibration_hash": cal.get("hash"),
               "calibration_method": cal.get("method"), "calibration_rating": q.get("rating"),
               "calibration_rms_m": q.get("rms_m"), "calibration_saved_at": cal.get("saved_at"),
               "calibration_u95_pct": (q.get("speed") or {}).get("u95_pct")}
    relevant = {k: cam.get(k) for k in ("calibration", "zone", "lanes", "speed_lines", "loops",
                                         "measurement_zone", "speed_window_s") if cam.get(k) is not None}
    if relevant:
        out["config_sha256"] = hashlib.sha256(_canon(relevant).encode()).hexdigest()
        if "calibration_hash" not in out and cal:
            out["calibration_hash"] = hashlib.sha256(_canon(cal).encode()).hexdigest()
            out["calibration_version"] = cal.get("version") or "nav versiju vēstures"
            out["calibration_method"] = cal.get("method") or ("4 punktu homogrāfija"
                                                              if cal.get("image_points") else None)
    return {k: v for k, v in out.items() if v is not None}


def _camera_cfg(camera_id: str | None) -> dict | None:
    if not camera_id:
        return None
    try:
        from .config import load_cameras
        return load_cameras().get(camera_id)
    except Exception as e:
        log.debug("kameras konfigurācija nav pieejama: %s", e)
        return None


@lru_cache(maxsize=1)
def _system_cfg() -> dict:
    try:
        from .config import load_system
        return load_system()
    except Exception:
        return {}


def _find_model_file(name: str) -> Path | None:
    """Modeļa fails projektā vai lietotāja kešatmiņā (ultralytics / open-image-models / fast-plate-ocr)."""
    if not name:
        return None
    p = Path(name)
    if p.is_absolute() and p.exists():
        return p
    for cand in (ROOT / name, ROOT / "models" / name):
        if cand.exists():
            return cand
    home = Path.home() / ".cache"
    for sub in ("open-image-models", "fast-plate-ocr"):
        d = home / sub
        if d.exists():
            for f in sorted(d.rglob("*.onnx")):
                if name in str(f.parent) or name in f.name:
                    return f
    return None


@lru_cache(maxsize=1)
def software_info() -> dict:
    """Programmatūras un modeļu identifikācija (aprēķina vienreiz procesā)."""
    h = hashlib.sha256()
    n = 0
    for p in sorted((ROOT / "radar").rglob("*.py")):
        if "__pycache__" in p.parts:
            continue
        h.update(p.relative_to(ROOT).as_posix().encode())
        h.update(p.read_bytes())
        n += 1
    cfg = _system_cfg()
    s, a = cfg.get("system", {}) or {}, cfg.get("anpr", {}) or {}
    models = []
    for role, name in (("detector", s.get("model", "yolo11s.pt")),
                       ("plate_detector", a.get("detector_model")), ("plate_ocr", a.get("ocr_model"))):
        if not name:
            continue
        f = _find_model_file(str(name))
        m = {"role": role, "name": str(name)}
        if f is not None:
            try:
                m["sha256"] = sha256_file(f)
                m["file"] = f.name
            except OSError:
                pass
        models.append(m)
    return {"name": SOFTWARE_NAME, "code_sha256": h.hexdigest(), "code_files": n,
            "python": platform.python_version(), "models": models}


def metrology_reference(base: Path, camera_id: str | None) -> dict | None:
    """Pēdējais metroloģiskās lauka pārbaudes protokols kamerai (raksta radar.metrology)."""
    if not camera_id or not re.fullmatch(r"[A-Za-z0-9_\-]{1,64}", camera_id):
        return None
    p = Path(base) / "metrology" / f"latest_{camera_id}.json"
    try:
        if p.exists():
            d = json.loads(p.read_text(encoding="utf-8"))
            return {k: d.get(k) for k in ("protocol_id", "created_at", "passed", "pdf_sha256",
                                          "json_sha256", "runs", "max_abs_error_kmh", "valid_until")}
    except Exception as e:
        log.debug("metroloģijas atsauce: %s", e)
    return None


def build_package(base: Path, uid: str, images: dict[str, np.ndarray], clip: list | None,
                  clip_fps: float, record: dict, prev_hash: str, key: bytes) -> dict:
    """Saglabā failus un atgriež {evidence_dir, manifest_hash, record_hash, signature, files}."""
    day = datetime.now(RIGA).strftime("%Y/%m/%d")
    d = base / "evidence" / day / uid
    d.mkdir(parents=True, exist_ok=True)
    files = {}
    for name, img in images.items():
        if img is None:
            continue
        p = d / f"{name}.jpg"
        cv2.imwrite(str(p), img, [cv2.IMWRITE_JPEG_QUALITY, 92])
        files[p.name] = sha256_file(p)
    if clip:
        p = write_clip(clip, d / "clip.mp4", clip_fps)
        if p:
            files[p.name] = sha256_file(p)
    cam_id = record.get("camera_id")
    calib = record.get("calibration") if isinstance(record.get("calibration"), dict) else None
    if calib is None and cam_id:
        calib = calibration_fingerprint(_camera_cfg(cam_id))
    try:
        sw = software_info()
    except Exception as e:  # nekad nebloķē pierādījumu saglabāšanu
        log.warning("programmatūras identifikācija: %s", e)
        sw = {"name": SOFTWARE_NAME}
    manifest = {
        "uid": uid,
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "device_id": record.get("device_id"),
        "record": record,
        "files": files,
        "prev_record_hash": prev_hash,
        "calibration": calib or {},
        "software": sw,
        "metrology": metrology_reference(base, cam_id),
    }
    mbytes = json.dumps(manifest, ensure_ascii=False, sort_keys=True, default=str).encode()
    (d / "manifest.json").write_bytes(mbytes)
    manifest_hash = hashlib.sha256(mbytes).hexdigest()
    record_hash = hashlib.sha256((prev_hash + manifest_hash).encode()).hexdigest()
    signature = hmac.new(key, record_hash.encode(), hashlib.sha256).hexdigest()
    (d / "signature.txt").write_text(f"{record_hash}\n{signature}\n", encoding="utf-8")
    return {"evidence_dir": str(d), "manifest_hash": manifest_hash, "record_hash": record_hash,
            "signature": signature, "files": files}


def verify_violation(v: dict, key: bytes) -> dict:
    """Pārbauda failu jaucējvērtības, manifestu, ķēdi un parakstu vienam ierakstam."""
    d = Path(v["evidence_dir"])
    problems = []
    mpath = d / "manifest.json"
    if not mpath.exists():
        return {"ok": False, "problems": ["manifest.json nav atrasts"]}
    mbytes = mpath.read_bytes()
    if hashlib.sha256(mbytes).hexdigest() != v["manifest_hash"]:
        problems.append("Manifests ir mainīts")
    manifest = json.loads(mbytes)
    for name, digest in manifest.get("files", {}).items():
        p = d / name
        if not p.exists():
            problems.append(f"Trūkst fails {name}")
        elif sha256_file(p) != digest:
            problems.append(f"Fails {name} ir mainīts")
    # DB lauki, no kuriem veido PDF/eksportu, jāsakrīt ar parakstīto ierakstu (numurs drīkst
    # tikt labots pārskatīšanā – tas tiek auditēts, tāpēc šeit netiek salīdzināts)
    rec = manifest.get("record") if isinstance(manifest.get("record"), dict) else {}
    canon = lambda x: json.dumps(x, ensure_ascii=False, sort_keys=True, default=str)  # noqa: E731
    diff = [k for k in ("camera_id", "type", "ts", "measured", "sanction")
            if k in rec and k in v and canon(rec[k]) != canon(v[k])]
    if diff:
        problems.append("Ieraksta lauki neatbilst parakstītajam manifestam: " + ", ".join(diff))
    if manifest.get("prev_record_hash") != v["prev_hash"]:
        problems.append("Ķēdes saite nesakrīt")
    rh = hashlib.sha256((v["prev_hash"] + v["manifest_hash"]).encode()).hexdigest()
    if rh != v["record_hash"]:
        problems.append("Ieraksta jaucējvērtība nesakrīt")
    sig = hmac.new(key, rh.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, v["signature"] or ""):
        problems.append("Paraksts nav derīgs")
    return {"ok": not problems, "problems": problems}


def verify_chain(rows: list[dict], key: bytes) -> dict:
    """rows – visi pārkāpumi pēc id augošā secībā."""
    prev = "0" * 64
    bad = []
    for v in rows:
        if v.get("status") == "purged":  # VDAR dzēsts: pārbaudām tikai ķēdes saiti un parakstu
            rh = hashlib.sha256((v["prev_hash"] + v["manifest_hash"]).encode()).hexdigest()
            sig_ok = hmac.compare_digest(hmac.new(key, rh.encode(), hashlib.sha256).hexdigest(),
                                         v["signature"] or "")
            r = {"ok": rh == v["record_hash"] and sig_ok, "problems": [] if sig_ok else ["Paraksts nav derīgs"]}
        else:
            r = verify_violation(v, key)
        if v["prev_hash"] != prev:
            r["ok"] = False
            r["problems"].append("Ķēde pārtraukta (dzēsts vai ievietots ieraksts)")
        if not r["ok"]:
            bad.append({"id": v["id"], "uid": v["uid"], "problems": r["problems"]})
        prev = v["record_hash"]
    return {"ok": not bad, "checked": len(rows), "bad": bad, "verified_at": time.time()}


# ---------------------------------------------------------------------------
# PDF

TYPE_LV = {
    "speeding": "Ātruma pārsniegšana (momentānais ātrums)",
    "section_speeding": "Ātruma pārsniegšana (vidējais ātrums posmā)",
    "red_light": "Braukšana pie sarkanā luksofora signāla",
    "bus_lane": "Braukšana pa sabiedriskā transporta joslu",
    "wrong_way": "Braukšana pretējā virzienā",
    "safe_distance": "Drošas distances neievērošana",
    "no_stopping": "Apstāšanās aizliegtā vietā",
    "no_insurance": "Nav spēkā esošas OCTA polises",
    "no_inspection": "Nav derīgas valsts tehniskās apskates",
}

METHOD_LV = {"regression": "trajektorijas regresija (homogrāfija)",
             "virtual_loops": "virtuālās cilpas", "section": "posma vidējais ātrums",
             "section_average": "posma vidējais ātrums"}

METHOD_TEXT_LV = {
    "regression": (
        "Transportlīdzekļa atskaites punkta attēla koordinātas katrā kadrā ar kameras kalibrācijas "
        "homogrāfiju pārveidotas ceļa plaknes metriskajās koordinātās; ātrums noteikts ar mazāko kvadrātu "
        "regresiju (pozīcija pret laiku) slīdošos logos, galīgā vērtība – logu mediāna. Mērījums derīgs "
        "sodam tikai, ja izietas ticamības pārbaudes: pietiekams punktu skaits un ceļa garums, "
        "trajektorijas pušu ātrumu sakritība, vienmērīgas kustības modeļa atlikumi un relatīvā "
        "nenoteiktība ≤ 5 %. σ ietver regresijas standartkļūdu, logu izkliedi un pikseļu kvantizāciju; "
        "kalibrācijas nenoteiktība ir novērtēta atsevišķi kalibrācijas protokolā."),
    "virtual_loops": (
        "Ātrums noteikts pēc laika starp divu virtuālo cilpu (līniju ar izmērītu savstarpējo attālumu) "
        "šķērsošanu ar kadra daļas laika interpolāciju."),
    "section_average": (
        "Vidējais ātrums posmā: posma garums dalīts ar laiku starp ieejas un izejas kameru fiksācijām; "
        "kameru pulksteņi sinhronizēti (NTP/PTP), sinhronizācijas nenoteiktība iekļauta σ."),
}
METHOD_TEXT_LV["section"] = METHOD_TEXT_LV["section_average"]

VCLASS_LV = {"car": "vieglais automobilis", "truck": "kravas automobilis", "bus": "autobuss",
             "motorcycle": "motocikls", "bicycle": "velosipēds", "van": "furgons"}

FLAGS_LV = {
    "plate_low_confidence": "Zema numura zīmes atpazīšanas ticamība – numurs jāpārbauda vizuāli",
    "no_plate": "Numura zīme nav nolasīta",
    "not_in_lv_registry": "Numurs nav atrasts LV reģistrā (ārvalstu TL – vaicājums caur EUCARIS)",
    "class_mismatch_possible_clone": "TL tips neatbilst reģistra datiem (iespējami viltoti numuri)",
    "speed_methods_disagree": "Neatkarīgās ātruma mērīšanas metodes nesaskan (> 10 %)",
    "sanction_unverified": "Sankcijas apmērs nav verificēts pret likumi.lv konsolidēto redakciju",
}

STATUS_LV = {"review": "Gaida pārbaudi", "approved": "Apstiprināts", "rejected": "Noraidīts",
             "sent": "Nosūtīts", "purged": "Dzēsts (VDAR)"}

MEASURED_LV = {"signal_state": "Luksofora signāls", "red_duration_s": "Sarkanā signāla ilgums, s",
               "headway_s": "Laika intervāls līdz priekšā braucošajam, s", "dwell_s": "Stāvēšanas ilgums, s",
               "lane": "Josla", "duration_s": "Ilgums, s", "registry_checked": "Reģistrs pārbaudīts",
               "inspection_valid_until": "Tehniskā apskate derīga līdz", "distance_m": "Distance, m"}

OWNER_LIABILITY_LV = (
    "Pārkāpums fiksēts ar tehnisko līdzekli (fotoiekārtu vai videoiekārtu), neapturot transportlīdzekli. "
    "Saskaņā ar Ceļu satiksmes likuma 43.6 pantu administratīvā atbildība iestājas transportlīdzekļa "
    "īpašniekam (turētājam), kas reģistrēts Transportlīdzekļu un to vadītāju valsts reģistrā; piemēro "
    "attiecīgajā normā paredzēto minimālo naudas sodu, pārkāpumu uzskaites punktus nepiešķir un "
    "transportlīdzekļa vadīšanas tiesības neatņem.")
OWNER_OFFENCE_LV = (
    "Pārkāpuma subjekts ir transportlīdzekļa īpašnieks (turētājs) – sankcija paredzēta pašam īpašniekam; "
    "piemērots normā paredzētais minimālais naudas sods.")
DISCLAIMER_LV = ("Šis ir automātiski sagatavots pierādījumu protokols, nevis lēmums. Lēmumu administratīvā "
                 "pārkāpuma lietā pieņem pilnvarota amatpersona pēc pierādījumu pārbaudes.")

_FONTS: dict | None = None


def _fonts() -> dict:
    """Unikoda fonti ar latviešu diakritiku (Arial/DejaVu); Courier/Helvetica tikai kā pēdējā iespēja."""
    global _FONTS
    if _FONTS is not None:
        return _FONTS
    from reportlab.lib.fonts import addMapping
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    win = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    dv = [Path("/usr/share/fonts/truetype/dejavu")]
    try:
        import matplotlib
        dv.append(Path(matplotlib.get_data_path()) / "fonts" / "ttf")
    except Exception:
        pass
    sets = [(win / "arial.ttf", win / "arialbd.ttf", win / "ariali.ttf")] + \
           [(d / "DejaVuSans.ttf", d / "DejaVuSans-Bold.ttf", d / "DejaVuSans-Oblique.ttf") for d in dv]
    out = {"regular": "Helvetica", "bold": "Helvetica-Bold", "italic": "Helvetica-Oblique", "mono": "Courier"}
    for reg, bold, ital in sets:
        if reg.exists():
            pdfmetrics.registerFont(TTFont("LV", str(reg)))
            out["regular"] = "LV"
            pdfmetrics.registerFont(TTFont("LV-Bold", str(bold if bold.exists() else reg)))
            pdfmetrics.registerFont(TTFont("LV-Italic", str(ital if ital.exists() else reg)))
            out["bold"], out["italic"] = "LV-Bold", "LV-Italic"
            addMapping("LV", 0, 0, "LV")
            addMapping("LV", 1, 0, "LV-Bold")
            addMapping("LV", 0, 1, "LV-Italic")
            addMapping("LV", 1, 1, "LV-Bold")
            break
    for mono in [win / "consola.ttf"] + [d / "DejaVuSansMono.ttf" for d in dv]:
        if mono.exists():
            pdfmetrics.registerFont(TTFont("LVMono", str(mono)))
            out["mono"] = "LVMono"
            break
    _FONTS = out
    return out


def _font():
    """Atpakaļsaderība: pamatfonta nosaukums."""
    return _fonts()["regular"]


def _verify_base() -> str | None:
    env = os.environ.get("AIRADAR_VERIFY_URL")
    if env:
        return env.rstrip("/")
    u = ((_system_cfg().get("legal") or {}).get("verify_base_url") or "").strip()
    return u.rstrip("/") if u.startswith(("https://", "http://")) else None


def _num(x, fmt="{:.1f}", dash="—"):
    try:
        return fmt.format(float(x))
    except (TypeError, ValueError):
        return dash


def _manifest(v: dict) -> dict:
    try:
        return json.loads((Path(v["evidence_dir"]) / "manifest.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


def render_pdf(v: dict, out: Path, system_name: str, verify_base_url: str | None = None) -> Path:
    """A4 pierādījumu protokols (latviešu val.), 1–3 lapas: dati, mērījums un nenoteiktība, juridiskā
    kvalifikācija, attēli (oriģinālā izšķirtspējā), kalibrācija/programmatūra, integritāte ar QR."""
    from reportlab.graphics.barcode.qr import QrCodeWidget
    from reportlab.graphics.shapes import Drawing
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas as rl_canvas
    from reportlab.platypus import (Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table,
                                    TableStyle)
    from xml.sax.saxutils import escape as xesc

    F = _fonts()
    CARMINE = colors.HexColor("#9E3039")
    INK = colors.HexColor("#1D1F23")
    MUTED = colors.HexColor("#5B6068")
    LINE = colors.HexColor("#D5D8DD")
    SOFT = colors.HexColor("#F4F5F7")
    AMBER_BG, AMBER = colors.HexColor("#FFF4D6"), colors.HexColor("#B07A00")
    GREEN = colors.HexColor("#2E7D32")

    W, H = A4
    LM = RM = 16 * mm
    CW = W - LM - RM

    st = {
        "body": ParagraphStyle("body", fontName=F["regular"], fontSize=8.8, leading=11.6, textColor=INK),
        "small": ParagraphStyle("small", fontName=F["regular"], fontSize=7.6, leading=9.8, textColor=MUTED),
        "label": ParagraphStyle("label", fontName=F["regular"], fontSize=7.8, leading=10, textColor=MUTED),
        "value": ParagraphStyle("value", fontName=F["bold"], fontSize=8.8, leading=11.4, textColor=INK),
        "mono": ParagraphStyle("mono", fontName=F["mono"], fontSize=7.2, leading=9.2, textColor=INK),
        "h1": ParagraphStyle("h1", fontName=F["bold"], fontSize=15, leading=19, textColor=INK),
        "h2": ParagraphStyle("h2", fontName=F["bold"], fontSize=10.5, leading=13, textColor=CARMINE,
                             spaceBefore=7, spaceAfter=3),
        "kicker": ParagraphStyle("kicker", fontName=F["regular"], fontSize=8, leading=10, textColor=MUTED),
        "big": ParagraphStyle("big", fontName=F["bold"], fontSize=11.5, leading=14.5, textColor=INK),
        "warn": ParagraphStyle("warn", fontName=F["regular"], fontSize=8.4, leading=11, textColor=INK),
        "cap": ParagraphStyle("cap", fontName=F["regular"], fontSize=7.4, leading=9.4, textColor=MUTED),
        "right": ParagraphStyle("right", fontName=F["regular"], fontSize=7.6, leading=9.6, textColor=MUTED,
                                alignment=TA_RIGHT),
    }

    def P(text, style="body"):
        return Paragraph(text, st[style])

    def E(x) -> str:
        return xesc(str(x)) if x is not None and x != "" else "—"

    m = v.get("measured") or {}
    s = v.get("sanction") or {}
    reg = v.get("registry") or {}
    flags = list(v.get("flags") or [])
    man = _manifest(v)
    calib = man.get("calibration") or {}
    sw = man.get("software") or {}
    metro = man.get("metrology") or None
    files = man.get("files") or v.get("files") or {}
    ts = datetime.fromtimestamp(float(v["ts"]), RIGA)
    uid = str(v.get("uid", ""))
    code = verification_code(v.get("record_hash"))
    base_url = verify_base_url or _verify_base()
    qr_data = (f"{base_url}/api/legal/verify?uid={uid}&code={code}" if base_url
               else f"AIRADAR-VERIFY|{uid}|{code}")
    generated = datetime.now(RIGA)

    def kv_table(rows: list[tuple[str, str]], cols: int = 2) -> Table:
        """Etiķete/vērtība pāri, `cols` pāri rindā."""
        data, line = [], []
        for lab, val in rows:
            line += [P(E(lab), "label"), P(val if isinstance(val, str) else E(val), "value")]
            if len(line) == 2 * cols:
                data.append(line)
                line = []
        if line:
            data.append(line + [""] * (2 * cols - len(line)))
        lw = 30 * mm if cols == 2 else 46 * mm
        vw = (CW - cols * lw) / cols
        t = Table(data, colWidths=[lw, vw] * cols, hAlign="LEFT")
        t.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE),
            ("TOPPADDING", (0, 0), (-1, -1), 2.2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.4),
            ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ]))
        return t

    def section(title: str, *flow) -> KeepTogether:
        return KeepTogether([P(E(title), "h2"), *flow])

    def box(paragraphs: list, bg, border) -> Table:
        t = Table([[paragraphs]], colWidths=[CW])
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), bg), ("BOX", (0, 0), (-1, -1), 0.8, border),
                               ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                               ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
        return t

    story: list = []

    # ---- galva: nosaukums, lieta, statuss + QR
    qr = QrCodeWidget(qr_data, barLevel="M")
    b = qr.getBounds()
    qs = 29 * mm
    qd = Drawing(qs, qs, transform=[qs / (b[2] - b[0]), 0, 0, qs / (b[3] - b[1]), 0, 0])
    qd.add(qr)
    status = STATUS_LV.get(v.get("status"), v.get("status") or "—")
    left = [P("PIERĀDĪJUMU PROTOKOLS · TEHNISKAIS LĪDZEKLIS BEZ TRANSPORTLĪDZEKĻA APTURĒŠANAS", "kicker"),
            Spacer(1, 1.5 * mm),
            P(E(TYPE_LV.get(v.get("type"), v.get("type"))), "h1"),
            Spacer(1, 1 * mm),
            P(f"Lietas Nr. <font name='{F['mono']}'>{E(uid)}</font>", "big"),
            Spacer(1, 1 * mm),
            P(f"Statuss: <b>{E(status)}</b> &nbsp;·&nbsp; Ierīce: {E(v.get('device_id') or man.get('device_id'))}"
              f" &nbsp;·&nbsp; Kamera: {E(v.get('camera_id'))}", "small")]
    right = [qd, Spacer(1, 1 * mm),
             P(f"Verifikācijas kods<br/><font name='{F['mono']}' size='7.6' color='#1D1F23'>{E(code)}</font>",
               "right")]
    head = Table([[left, right]], colWidths=[CW - 46 * mm, 46 * mm])
    head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("ALIGN", (1, 0), (1, 0), "RIGHT"),
                              ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                              ("LINEBELOW", (0, 0), (-1, 0), 1.2, CARMINE),
                              ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    story += [head, Spacer(1, 2 * mm)]

    # ---- brīdinājumi
    warns = [FLAGS_LV.get(f, f) for f in flags]
    if s and not s.get("verified", False) and "sanction_unverified" not in flags:
        warns.append(FLAGS_LV["sanction_unverified"])
    if warns:
        story.append(box([P("<b>Pirms lēmuma jāpārbauda:</b>", "warn")] +
                         [P(f"•&nbsp;{E(w)}", "warn") for w in dict.fromkeys(warns)], AMBER_BG, AMBER))
        story.append(Spacer(1, 1 * mm))

    # ---- 1. pārkāpuma dati
    loc = m.get("location") or "—"
    gps = (f"{_num(m.get('lat'), '{:.5f}')}, {_num(m.get('lon'), '{:.5f}')}"
           if m.get("lat") is not None and m.get("lon") is not None else "—")
    off = ts.utcoffset()
    tz = f"UTC{'+' if off.total_seconds() >= 0 else '-'}{abs(int(off.total_seconds())) // 3600:02d}:00" if off else ""
    story.append(section("1. Pārkāpuma dati", kv_table([
        ("Datums un laiks", f"{ts.strftime('%d.%m.%Y %H:%M:%S')}.{ts.microsecond // 1000:03d} (Rīgas laiks, {tz})"),
        ("Vieta", E(loc)),
        ("GPS koordinātas", gps),
        ("Pārkāpuma veids", E(TYPE_LV.get(v.get("type"), v.get("type")))),
    ], cols=1)))

    # ---- 2. transportlīdzeklis
    pconf = v.get("plate_conf")
    veh_rows = [("Valsts reģistrācijas Nr.", f"<font name='{F['mono']}' size='10'>{E(v.get('plate_display'))}</font>"
                 f" &nbsp;<font color='#5B6068'>(atpazīšanas ticamība {_num((pconf or 0) * 100, '{:.0f}')} %)</font>"),
                ("Video analīze", E(", ".join(x for x in (VCLASS_LV.get(v.get("vclass"), v.get("vclass")),
                                                          v.get("color")) if x)))]
    if reg:
        mass = reg.get("mass_kg")
        veh_rows += [("Reģistra dati", E(" ".join(str(x) for x in (reg.get("make"), reg.get("model")) if x)
                                         + (f", {reg.get('color')}" if reg.get("color") else "")
                                         + (f", kat. {reg.get('category')}" if reg.get("category") else "")
                                         + (f", pilnā masa {mass} kg" if mass else ""))),
                     ("Datu avots", E(reg.get("source")))]
    else:
        veh_rows.append(("Reģistra dati", "Nav saņemti (reģistrā nav vaicāts vai numurs nav atrasts)"))
    story.append(section("2. Transportlīdzeklis", kv_table(veh_rows, cols=1)))

    # ---- 3. mērījums
    if "speed_kmh" in m:
        meth = m.get("method", "")
        sig = float(m.get("sigma_kmh") or 0)
        try:
            from .legal import law
            k = float((law.legal().get("measurement_error") or {}).get("sigma_k", 2))
            unc = law.uncertainty_statement(float(m["speed_kmh"]), sig)
        except Exception:
            k, unc = 2.0, ""
        rows = [("Izmērītais ātrums", f"{_num(m['speed_kmh'])} km/h"),
                ("Standartnenoteiktība σ", f"{_num(sig, '{:.2f}')} km/h"),
                ("Mērīšanas metode", E(METHOD_LV.get(meth, meth))),
                ("Punkti / ceļš / laiks",
                 f"{E(m.get('samples'))} / {_num(m.get('path_m'))} m / {_num(m.get('duration_s'), '{:.2f}')} s")]
        if m.get("speed_verify_kmh") is not None:
            rows.append(("Neatkarīga pārbaude", f"{_num(m['speed_verify_kmh'])} km/h (virtuālās cilpas)"))
        if m.get("section"):
            sec = m["section"]
            rows.append(("Kontroles posms", f"{E(sec.get('name') or sec.get('id'))}: "
                                            f"{_num((sec.get('distance_m') or 0) / 1000, '{:.3f}')} km, "
                                            f"{_num(sec.get('duration_s'))} s"))
        rows += [("Kļūdas atskaitījums", f"− {_num(m.get('deduction_kmh'), '{:.2f}')} km/h"),
                 (f"Statistiskā rezerve {k:g}σ", f"− {_num(k * sig, '{:.2f}')} km/h"),
                 ("Inkriminējamais ātrums", f"{E(m.get('chargeable_kmh'))} km/h"),
                 ("Atļautais ātrums", f"{E(m.get('limit_kmh'))} km/h"),
                 ("Pārsniegums", f"<font color='#9E3039'>{E(m.get('excess_kmh'))} km/h</font>")]
        flow = [kv_table(rows, cols=2), Spacer(1, 1.5 * mm)]
        if unc:
            flow.append(P(f"<b>Nenoteiktība.</b> {E(unc)}", "small"))
        if METHOD_TEXT_LV.get(meth):
            flow += [Spacer(1, 1 * mm), P(f"<b>Metode.</b> {E(METHOD_TEXT_LV[meth])}", "small")]
        story.append(section("3. Ātruma mērījums", *flow))
    else:
        rows = [(MEASURED_LV.get(k_, k_), E(val)) for k_, val in m.items()
                if k_ not in ("location", "lat", "lon", "zone") and not isinstance(val, (dict, list))]
        if rows:
            story.append(section("3. Fiksētie apstākļi", kv_table(rows, cols=2)))

    # ---- 4. juridiskā kvalifikācija
    if s:
        owner_offence = not s.get("owner_liability_ref") and s.get("liable") == "owner" and \
            v.get("type") in ("no_insurance",)
        rng = (f"{E(s.get('fine_min'))} EUR" if s.get("fine_min") == s.get("fine_max")
               else f"{E(s.get('fine_min'))}–{E(s.get('fine_max'))} EUR")
        nsv = s.get("nsv")
        rows = [("Pārkāpums", E(s.get("title"))),
                ("Tiesību norma", E(s.get("legal_ref") or "Ceļu satiksmes likums")),
                ("Sankcija normā", rng + (f" ({nsv[0]}–{nsv[1]} NSV)" if nsv and nsv[0] != nsv[1]
                                          else f" ({nsv[0]} NSV)" if nsv else "")
                 + (" vai brīdinājums" if s.get("warning_possible") else "")),
                ("Piemērojamais naudas sods", f"<font size='11'>{E(s.get('fine_applied'))} EUR</font>"),
                ("Atbildīgā persona", "Transportlīdzekļa īpašnieks (turētājs)"
                 + (f" — {E(s.get('owner_liability_ref'))}" if s.get("owner_liability_ref") else ""))]
        flow = [kv_table(rows, cols=1), Spacer(1, 1.5 * mm),
                P(E(OWNER_OFFENCE_LV if owner_offence else OWNER_LIABILITY_LV), "small")]
        notes = [n for n in (s.get("notes") or []) if n and not n.startswith("Soda apmērs juridiski")]
        if notes:
            flow += [Spacer(1, 1 * mm)] + [P(f"•&nbsp;{E(n)}", "small") for n in notes]
        ver = s.get("verification")
        flow.append(Spacer(1, 1 * mm))
        flow.append(P(("<font color='#2E7D32'>Sankcijas apmērs verificēts pret likumi.lv.</font>"
                       if s.get("verified") else
                       f"<font color='#B07A00'>Sankcijas apmēra verifikācija: {E(ver or 'nav veikta')} — "
                       "pirms lēmuma jāsalīdzina ar likumi.lv konsolidēto redakciju.</font>"), "small"))
        story.append(section("4. Juridiskā kvalifikācija", *flow))

    # ---- 5. fotoattēli
    d = Path(v["evidence_dir"])
    imgs = []
    ov = d / "overview.jpg"
    if ov.exists() and "overview.jpg" in files:     # tikai manifestā parakstītie attēli
        im = cv2.imread(str(ov))
        if im is not None:
            ih, iw = im.shape[:2]
            w_ = CW
            h_ = w_ * ih / iw
            if h_ > 118 * mm:
                h_ = 118 * mm
                w_ = h_ * iw / ih
            img = Image(str(ov), w_, h_)
            img.hAlign = "LEFT"
            imgs += [img, P(f"Pārskata kadrs (oriģināls {iw}×{ih} px, SHA-256 {E(files.get('overview.jpg', '')[:16])}…). "
                            "Citu personu sejas un citu transportlīdzekļu numuri aizmiglināti.", "cap"),
                     Spacer(1, 2 * mm)]
    cells, caps = [], []
    for name, cap in (("vehicle.jpg", "Transportlīdzeklis"), ("plate.jpg", "Numura zīme"),
                      ("entry.jpg", "Posma ieejas kadrs")):
        p = d / name
        if not p.exists() or name not in files:     # nepiederošs (neparakstīts) fails netiek attēlots
            continue
        im = cv2.imread(str(p))
        if im is None:
            continue
        ih, iw = im.shape[:2]
        box_w, box_h = (CW - 8 * mm) / 3, 38 * mm
        scale = min(box_w / iw, box_h / ih)
        src: object = str(p)
        note = f"{iw}×{ih} px"
        if scale > 1.5 and max(iw, ih) < 400:
            # Mazs izgriezums: attēlojumam palielinām ar bikubisko interpolāciju (oriģināls nemainās)
            f_ = int(min(6, max(2, round(scale))))
            up = cv2.resize(im, (iw * f_, ih * f_), interpolation=cv2.INTER_CUBIC)
            ok, buf = cv2.imencode(".png", up)
            if ok:
                src = io.BytesIO(buf.tobytes())
                note += f", attēlots palielināts ×{f_}"
        cells.append(Image(src, iw * scale, ih * scale))
        caps.append(P(f"{cap} ({note})", "cap"))
    if cells:
        n = len(cells)
        t = Table([cells, caps], colWidths=[(CW) / 3] * n, hAlign="LEFT")
        t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "BOTTOM"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                               ("RIGHTPADDING", (0, 0), (-1, -1), 4), ("TOPPADDING", (0, 0), (-1, -1), 1)]))
        imgs.append(t)
    if imgs:
        story.append(KeepTogether([P("5. Fotoattēli", "h2"), *imgs[:2]]))
        story += imgs[2:]

    # ---- 6. kalibrācija, programmatūra, metroloģija
    mono = lambda x: f"<font name='{F['mono']}'>{E(x)}</font>"  # noqa: E731
    rows = []
    if calib:
        rows += [("Kalibrācijas versija", E(calib.get("calibration_version"))
                  + (f" · {E(calib.get('calibration_method'))}" if calib.get("calibration_method") else "")
                  + (f" · novērtējums {E(calib.get('calibration_rating'))}" if calib.get("calibration_rating") else "")),
                 ("Kalibrācijas SHA-256", mono(calib.get("calibration_hash")))]
        if calib.get("config_sha256"):
            rows.append(("Mērīšanas konfig. SHA-256", mono(calib.get("config_sha256"))))
    else:
        rows.append(("Kalibrācija", "Nav fiksēta manifestā (ieraksts izveidots pirms šīs funkcijas)"))
    if sw.get("code_sha256"):
        rows.append(("Programmatūra", f"{E(sw.get('name'))} · koda SHA-256 {mono(sw['code_sha256'][:32])}…"))
    for mdl in sw.get("models") or []:
        role = {"detector": "TL detektors", "plate_detector": "Numura zīmes detektors",
                "plate_ocr": "Numura OCR"}.get(mdl.get("role"), mdl.get("role"))
        rows.append((role, f"{E(mdl.get('name'))}"
                     + (f" · SHA-256 {mono(mdl['sha256'][:16])}…" if mdl.get("sha256") else " · fails nav atrasts")))
    if metro:
        # "atbilst" tikai tad, ja pārbaude izturēta UN pārkāpuma dienā vēl bija spēkā
        vu = metro.get("valid_until")
        expired = bool(vu) and str(vu) < datetime.fromtimestamp(float(v.get("ts") or 0), RIGA).date().isoformat()
        rows.append(("Metroloģiskā pārbaude", f"Protokols {mono(metro.get('protocol_id'))}, "
                                              f"{E(metro.get('created_at'))}, rezultāts: "
                                              f"{'atbilst' if metro.get('passed') and not expired else 'NEATBILST'}"
                                              + (f", derīga līdz {E(vu)}" if vu else "")
                                              + (" – TERMIŅŠ BEIDZIES" if expired else "")))
    else:
        rows.append(("Metroloģiskā pārbaude", "<font color='#B07A00'>Nav reģistrēta – ierīce nav metroloģiski "
                                              "verificēta (LNMC); mērījums nav izmantojams sodīšanai</font>"))
    story.append(section("6. Kalibrācija, programmatūra un metroloģija", kv_table(rows, cols=1)))

    # ---- 7. integritāte
    rows = [("Manifesta SHA-256", mono(v.get("manifest_hash"))),
            ("Ieraksta jaucējvērtība", mono(v.get("record_hash"))),
            ("Iepriekšējais ieraksts", mono(v.get("prev_hash"))),
            ("HMAC-SHA256 paraksts", mono(v.get("signature")))]
    flist = [(f"Fails {n}", mono(h)) for n, h in sorted(files.items())]
    how = (f"Pārbaude: noskenējiet QR kodu vai atveriet {E(base_url)}/api/legal/verify un ievadiet lietas numuru "
           f"un verifikācijas kodu {mono(code)}." if base_url else
           f"Pārbaude: AI RADAR konsolē sadaļā “Integritāte” vai ar API /api/legal/verify?uid=…&amp;code=… "
           f"(verifikācijas kods {mono(code)}). Ieraksts ir daļa no jaucējvērtību ķēdes – jebkura faila, "
           "manifesta vai iepriekšējā ieraksta izmaiņas tiek atklātas.")
    story.append(section("7. Integritāte un pārbaude", kv_table(rows + flist, cols=1), Spacer(1, 1.5 * mm),
                         P(how, "small")))

    # ---- 8. izskatīšana
    def _t(x):
        try:
            return datetime.fromtimestamp(float(x), RIGA).strftime("%d.%m.%Y %H:%M")
        except (TypeError, ValueError):
            return ""
    rows = [("Statuss", E(status)),
            ("Pārbaudītājs", E(" ".join(x for x in (v.get("reviewer") or "", _t(v.get("reviewed_at"))) if x) or None)),
            ("Otrais pārbaudītājs", E(" ".join(x for x in (v.get("reviewer2") or "", _t(v.get("reviewed2_at"))) if x)
                                      or None))]
    if v.get("review_note"):
        rows.append(("Piezīme", E(v.get("review_note"))))
    story.append(section("8. Lietas izskatīšana", kv_table(rows, cols=1), Spacer(1, 2 * mm),
                         P(E(DISCLAIMER_LV), "small")))

    # ---- lapas noformējums ar "Lapa X no Y"
    class NumberedCanvas(rl_canvas.Canvas):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            self._pages = []

        def showPage(self):
            self._pages.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            n = len(self._pages)
            for state in self._pages:
                self.__dict__.update(state)
                self._decor(n)
                super().showPage()
            super().save()

        def _decor(self, total: int):
            self.saveState()
            self.setFillColor(CARMINE)
            self.rect(0, H - 11 * mm, W, 11 * mm, fill=1, stroke=0)
            self.setFillColor(colors.white)
            self.setFont(F["bold"], 10.5)
            self.drawString(LM, H - 7.2 * mm, system_name)
            self.setFont(F["regular"], 8.5)
            self.drawRightString(W - RM, H - 7.2 * mm, "Pārkāpuma fiksācijas pierādījumu protokols")
            self.setStrokeColor(LINE)
            self.setLineWidth(0.5)
            self.line(LM, 13 * mm, W - RM, 13 * mm)
            self.setFillColor(MUTED)
            self.setFont(F["regular"], 7)
            self.drawString(LM, 9.2 * mm, f"Lieta {uid} · verifikācijas kods {code}")
            self.drawString(LM, 5.8 * mm, f"Sagatavots {generated.strftime('%d.%m.%Y %H:%M')} (Rīgas laiks) · "
                                          "automātiski sagatavots pierādījumu protokols, nevis lēmums")
            self.setFont(F["bold"], 7.5)
            self.drawRightString(W - RM, 9.2 * mm, f"Lapa {self._pageNumber} no {total}")
            self.restoreState()

    doc = SimpleDocTemplate(str(out), pagesize=A4, leftMargin=LM, rightMargin=RM, topMargin=16 * mm,
                            bottomMargin=17 * mm, title=f"Pierādījumu protokols {uid}", author=system_name,
                            subject=TYPE_LV.get(v.get("type"), str(v.get("type"))), creator=SOFTWARE_NAME)
    doc.build(story, canvasmaker=NumberedCanvas)
    return out
