"""Kopīgie servisi: pārkāpumu reģistrēšana ar pierādījumiem, vidējā ātruma posmu kontrole,
notikumu kopne, datu glabāšanas termiņu ievērošana."""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from . import evidence, integrations
from .config import data_dir, secret
from .legal import law
from .storage import DB

log = logging.getLogger("radar.engine")


class EventBus:
    def __init__(self):
        self.subs: list = []
        self.lock = threading.Lock()

    def subscribe(self, fn):
        with self.lock:
            self.subs.append(fn)

    def unsubscribe(self, fn):
        with self.lock:
            if fn in self.subs:
                self.subs.remove(fn)

    def publish(self, ev: dict):
        with self.lock:
            subs = list(self.subs)
        for fn in subs:
            try:
                fn(ev)
            except Exception as e:  # pragma: no cover
                log.debug("event sub err %s", e)


def banner(img: np.ndarray, lines: list[str]) -> np.ndarray:
    """Pierādījuma attēla informācijas josla ar latviešu diakritiskajām zīmēm (PIL)."""
    from PIL import Image, ImageDraw, ImageFont
    h, w = img.shape[:2]
    size = max(14, w // 70)
    pad = size // 2
    bar_h = (size + pad) * len(lines) + pad
    out = np.zeros((h + bar_h, w, 3), np.uint8)
    out[:h] = img
    out[h:] = (40, 30, 30)
    pil = Image.fromarray(cv2.cvtColor(out, cv2.COLOR_BGR2RGB))
    dr = ImageDraw.Draw(pil)
    font = None
    for fp in ("C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        try:
            font = ImageFont.truetype(fp, size)
            break
        except Exception:
            continue
    font = font or ImageFont.load_default()
    for i, ln in enumerate(lines):
        dr.text((pad, h + pad + i * (size + pad)), ln, fill=(255, 255, 255), font=font)
    return cv2.cvtColor(np.asarray(pil), cv2.COLOR_RGB2BGR)


def near_plate(a: str, b: str) -> bool:
    """Levenšteina attālums ≤ 1 (garākiem par 4 simboliem) vai pilna sakritība."""
    if a == b:
        return True
    if min(len(a), len(b)) < 5 or abs(len(a) - len(b)) > 1:
        return False
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1] <= 1


class Services:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.base = data_dir(cfg)
        self.db = DB(self.base / "radar.db")
        self.bus = EventBus()
        self.registry, self.notifier = integrations.build(cfg)
        self.sign_key = secret(cfg, "evidence_hmac")
        self.pseudo_key = secret(cfg, "plate_pseudonym")
        self.vlock = threading.Lock()  # ķēdes secībai
        self.sections = cfg.get("sections", []) or []
        self.device_id = cfg["system"].get("device_id", "LV-AIR-0001")
        self.plate_reader = None
        # Pierādījumu paketes (klips, PDF dati, paraksts) rakstām atsevišķā pavedienā,
        # lai kameras apstrāde nebremzētu; viens pavediens saglabā ķēdes secību
        self._writer = ThreadPoolExecutor(1, thread_name_prefix="evidence")
        self._dedup_lock = threading.Lock()
        self._stop = threading.Event()
        threading.Thread(target=self._housekeeping, daemon=True).start()

    # ------------------------------------------------------------------
    def plate_hash(self, plate: str) -> str:
        return hmac.new(self.pseudo_key, plate.encode(), hashlib.sha256).hexdigest()

    def transient_dir(self) -> Path:
        p = self.base / "transient"
        p.mkdir(parents=True, exist_ok=True)
        return p

    # ------------------------------------------------------------------
    # Viens transportlīdzeklis – viena lieta: OCTA/TA pārbaude reizi diennaktī (visas kameras),
    # pārējie pārkāpumi – ne biežāk kā reizi 'dedup_s' sekundēs vienā kamerā
    DAILY_CHECKS = ("no_insurance", "no_inspection")

    def is_duplicate(self, cam_id: str, vtype: str, plate: str | None, ts: float) -> bool:
        if not plate:
            return False
        with self._dedup_lock:
            if vtype in self.DAILY_CHECKS:
                return self.db.recent_violation(plate, vtype, ts - 86400)
            win = float(self.cfg.get("review", {}).get("dedup_s", 300))
            # OCR svārstības: tas pats TL tajā pašā kamerā īsā laikā ar ≤1 atšķirīgu simbolu
            return any(near_plate(plate, p) for p in self.db.recent_plates(vtype, ts - win, cam_id))

    def submit_violation(self, **kw):
        def run():
            try:
                self.create_violation(**kw)
            except Exception:
                log.exception("pierādījumu pakete")
        self._writer.submit(run)

    def create_violation(self, *, cam: dict, vtype: str, ts: float, plate, plate_conf: float,
                         vclass: str, color: str, measured: dict, sanction: law.Sanction | None,
                         images: dict, clip: list | None, clip_fps: float, flags: list[str],
                         registry: dict | None) -> dict:
        priv = self.cfg.get("privacy", {})
        review = self.cfg.get("review", {})
        min_conf = self.cfg.get("anpr", {}).get("min_confidence", 0.6)
        if not plate:
            flags.append("no_plate")
        elif plate_conf < min_conf:
            flags.append("plate_low_confidence")
        if sanction and not sanction.verified:
            flags.append("sanction_unverified")
        if vtype in ("speeding", "section_speeding"):
            # Ātruma mērījumam vajag derīgu (izturētu, termiņā esošu) metroloģisko pārbaudi
            mref = evidence.metrology_reference(self.base, cam.get("id"))
            day = datetime.fromtimestamp(ts, evidence.RIGA).date().isoformat()
            if not mref or not mref.get("passed") or (mref.get("valid_until") and str(mref["valid_until"]) < day):
                flags.append("metrology_not_valid")
        loc = cam.get("location", {})
        measured.setdefault("location", ", ".join(str(x) for x in (loc.get("road"), loc.get("km") and
                                                                   f"{loc.get('km')} km",
                                                                   loc.get("direction")) if x))
        measured.setdefault("lat", loc.get("lat"))
        measured.setdefault("lon", loc.get("lon"))
        uid = evidence.new_uid(cam["id"], ts)
        t_local = datetime.fromtimestamp(ts, evidence.RIGA).strftime("%d.%m.%Y %H:%M:%S")
        if "overview" in images and images["overview"] is not None:
            lines = [f"{evidence.TYPE_LV.get(vtype, vtype)}   |   {t_local}   |   {cam.get('name', cam['id'])}",
                     f"Nr.: {plate.display if plate else '—'}   {measured.get('location', '')}"]
            if "speed_kmh" in measured:
                lines.append(f"Ātrums: {measured['speed_kmh']:.0f} km/h   Atļauts: {measured.get('limit_kmh')} km/h"
                             f"   Inkriminējams: {measured.get('chargeable_kmh')} km/h   Lieta: {uid}")
            else:
                lines.append(f"Lieta: {uid}   Ierīce: {self.device_id}")
            images["overview"] = banner(images["overview"], lines)
        record = {
            "device_id": self.device_id, "camera_id": cam["id"], "type": vtype, "ts": ts,
            "plate": plate.text if plate else None, "plate_conf": plate_conf,
            "measured": measured, "sanction": sanction.as_dict() if sanction else None,
            "registry_source": (registry or {}).get("source"), "flags": flags,
        }
        status = "review"
        if review.get("auto_approve") and not flags and sanction:
            status = "approved"
        with self.vlock:
            prev = self.db.last_record_hash()
            pkg = evidence.build_package(self.base, uid, images, clip, clip_fps, record, prev,
                                         self.sign_key)
            row = {
                "uid": uid, "camera_id": cam["id"], "type": vtype, "status": status, "ts": ts,
                "plate": plate.text if plate else None,
                "plate_display": plate.display if plate else None,
                "plate_conf": round(plate_conf, 3), "plate_kind": plate.kind if plate else None,
                "vclass": vclass, "color": color, "measured": measured,
                "sanction": sanction.as_dict() if sanction else None,
                "registry": registry, "flags": flags,
                "evidence_dir": pkg["evidence_dir"], "manifest_hash": pkg["manifest_hash"],
                "prev_hash": prev, "record_hash": pkg["record_hash"], "signature": pkg["signature"],
                "created_at": time.time(),
            }
            vid = self.db.insert_violation(row)
        row["id"] = vid
        ev = {"kind": "violation", "id": vid, "uid": uid, "type": vtype, "camera_id": cam["id"],
              "plate": row["plate_display"], "ts": ts, "measured": measured,
              "fine": sanction.fine_applied if sanction else None, "flags": flags}
        self.bus.publish(ev)
        self.notifier.webhook(ev)
        log.info("Pārkāpums %s %s", uid, vtype)        # numurs žurnālā netiek rakstīts (VDAR)
        return row

    def create_alert(self, cam_id: str, atype: str, severity: str, data: dict,
                     snapshot: np.ndarray | None = None):
        snap_path = None
        if snapshot is not None:
            d = self.base / "alerts" / datetime.now(evidence.RIGA).strftime("%Y/%m/%d")
            d.mkdir(parents=True, exist_ok=True)
            snap_path = str(d / f"{cam_id}_{atype}_{int(time.time() * 1000)}.jpg")
            cv2.imwrite(snap_path, snapshot, [cv2.IMWRITE_JPEG_QUALITY, 85])
        aid = self.db.insert_alert({"camera_id": cam_id, "type": atype, "ts": time.time(),
                                    "severity": severity, "data": data, "snapshot": snap_path})
        ev = {"kind": "alert", "id": aid, "type": atype, "camera_id": cam_id, "severity": severity,
              "data": data, "ts": time.time()}
        self.bus.publish(ev)
        self.notifier.webhook(ev)

    # ------------------------------------------------------------------
    def section_check(self, cam: dict, ts: float, plate, plate_conf: float, vclass: str,
                      mass_kg: int | None):
        """Vidējā ātruma kontrole: meklē ieejas caurbraucienu un aprēķina vidējo ātrumu."""
        min_conf = float(self.cfg.get("anpr", {}).get("min_confidence", 0.6))
        if not plate or not plate.valid or plate_conf < min_conf:
            return None
        ph = self.plate_hash(plate.text)
        for sec in self.sections:
            if sec.get("exit_camera") != cam["id"]:
                continue
            dist = float(sec["distance_m"])
            max_h = self.cfg.get("privacy", {}).get("section_match_window_hours", 2)
            entry = self.db.find_entry(ph, sec["entry_camera"], ts - max_h * 3600, ts - 1)
            # Ieejas numurs ar zemu ticamību var būt cita TL kļūdains nolasījums (īsāks dt → lielāks ātrums)
            if not entry or (entry.get("plate_conf") or 0) < min_conf:
                continue
            dt = ts - entry["ts"]
            v = dist / dt * 3.6
            if v > float(sec.get("max_plausible_kmh", 250)):
                log.warning("Posms %s: neticams vidējais ātrums %.0f km/h – iespējama numuru sajaukšana",
                            sec.get("id"), v)
                continue
            # Pulksteņu sinhronizācijas nenoteiktība (NTP/PTP) → σ
            sync = float(sec.get("clock_sync_s", 0.1))
            sigma = v * (sync * 1.41) / dt
            zone = sec.get("zone", {"type": "rural_paved"})
            limit = law.speed_limit(zone, vclass, datetime.fromtimestamp(ts, evidence.RIGA), mass_kg)
            charge = law.chargeable_speed(v, sigma)
            excess = charge - limit
            yield {
                "section": {"id": sec["id"], "name": sec.get("name"), "distance_m": dist,
                            "duration_s": round(dt, 2), "entry_camera": sec["entry_camera"],
                            "entry_ts": entry["ts"]},
                "speed_kmh": round(v, 2), "sigma_kmh": round(sigma, 3), "method": "section_average",
                "deduction_kmh": round(law.measurement_deduction(v), 2),
                "chargeable_kmh": charge, "limit_kmh": limit, "excess_kmh": excess,
                "entry_evidence": entry.get("evidence"),
                "zone": zone,
            }

    # ------------------------------------------------------------------
    def _housekeeping(self):
        """VDAR: nepārkāpēju caurbraucienu un pagaidu attēlu dzēšana pēc termiņa."""
        while not self._stop.wait(60):
            try:
                for p in self.db.purge_expired():
                    try:
                        Path(p).unlink(missing_ok=True)
                    except Exception:
                        pass
                days = self.cfg.get("privacy", {}).get("rejected_retention_days", 30)
                old = self.db.q("SELECT id,evidence_dir FROM violations WHERE status='rejected' "
                                "AND reviewed_at<?", (time.time() - days * 86400,))
                for r in old:
                    import shutil
                    shutil.rmtree(r["evidence_dir"], ignore_errors=True)
                    # Arī OCR alternatīvas (numuru teksti), TL apraksts un pārbaudītāja piezīme
                    m = (self.db.violation(r["id"]) or {}).get("measured")
                    if isinstance(m, dict):
                        m = {k: x for k, x in m.items() if k not in ("ocr_alternatives", "vehicle")}
                    self.db.update_violation(r["id"], status="purged", plate=None,
                                             plate_display=None, registry=None, review_note=None,
                                             measured=json.dumps(m, ensure_ascii=False)
                                             if isinstance(m, dict) and m else None)
                # Trauksmes (t.sk. meklēto/klonēto numuru dati un momentuzņēmumi) – ierobežots glabāšanas laiks
                cut = time.time() - float(self.cfg.get("privacy", {}).get("alert_retention_days", 30)) * 86400
                for r in self.db.q("SELECT snapshot FROM alerts WHERE ts<? AND snapshot IS NOT NULL", (cut,)):
                    try:
                        Path(r["snapshot"]).unlink(missing_ok=True)
                    except Exception:
                        pass
                self.db.x("DELETE FROM alerts WHERE ts<?", (cut,))
                from . import metrology, attr_hooks
                metrology.purge(self.db)
                attr_hooks.purge(self)
            except Exception as e:  # pragma: no cover
                log.warning("housekeeping: %s", e)

    def stop(self):
        self._stop.set()
        self._writer.shutdown(wait=True)
