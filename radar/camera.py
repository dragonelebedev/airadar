"""Kameras apstrādes plūsma: kadrs → detekcija/izsekošana → kinemātika → noteikumi →
pierādījumi. Viena darba pavediena instance uz kameru."""
from __future__ import annotations

import logging
import math
import threading
import time
import unicodedata
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime

import cv2
import numpy as np

from . import attr_hooks, calib_hooks
from . import metrology
from . import sources as SRC
from .engine import Services, near_plate
from .evidence import RIGA
from .legal import law, plates
from .training.collector import COLLECTOR
from .training.registry import REGISTRY
from .vision import models
from .vision.geometry import (Calibration, Kinematics, LineTimer, SpeedEstimate, denorm,
                              point_in_poly, side_of_line)

log = logging.getLogger("radar.camera")

DEFAULT_RULES = {"speeding": True, "red_light": False, "bus_lane": False, "wrong_way": True,
                 "safe_distance": False, "no_stopping": False, "stopped_vehicle": True,
                 "pedestrian_on_road": False, "registry_checks": True}
VEHICLE_LEN_M = {"car": 4.6, "motorcycle": 2.2, "bus": 12.0, "truck": 12.0}
# Trauksmju teksti visās saskarnes valodās (UI dod priekšroku text_i18n)
ALERT_TEXT = {
    "wrong_way": {"lv": "Transportlīdzeklis brauc pretējā virzienā!", "ru": "Транспорт движется во встречном направлении!",
                  "en": "Vehicle driving the wrong way!"},
    "stopped_vehicle": {"lv": "Apstājies transportlīdzeklis braukšanas joslā", "ru": "Остановившийся транспорт на полосе",
                        "en": "Stopped vehicle in a traffic lane"},
    "pedestrian_on_road": {"lv": "Gājējs uz brauktuves", "ru": "Пешеход на проезжей части", "en": "Pedestrian on the roadway"},
    "plate_mismatch": {"lv": "Numura zīme neatbilst transportlīdzekļa tipam (iespējami viltoti numuri)",
                       "ru": "Номер не соответствует типу ТС (возможны поддельные номера)",
                       "en": "Plate does not match the vehicle type (possible cloned plates)"},
    "wanted_vehicle": {"lv": "Meklēšanā esošs transportlīdzeklis", "ru": "Транспорт в розыске", "en": "Wanted vehicle"},
}


def _alert(kind: str, **data) -> dict:
    t = ALERT_TEXT[kind]
    return {**data, "text": t["lv"], "text_i18n": t}


# Saderībai: vecā `Source` klase aizstāta ar `radar.sources.open_source` (visi avotu tipi)
Source = SRC.open_source


# ---------------------------------------------------------------------------
@dataclass
class Candidate:
    vtype: str
    measured: dict
    frame: np.ndarray
    dets: list
    sanction_code: str | None = None
    extra_images: dict = field(default_factory=dict)


@dataclass
class Track:
    id: int
    first_t: float
    first_wall: float
    cls_votes: Counter = field(default_factory=Counter)
    last_t: float = 0.0
    last_seen_wall: float = 0.0
    last_det: models.Det | None = None
    kin: Kinematics = field(default_factory=Kinematics)
    prev_ref: tuple | None = None
    prev_t: float = 0.0
    loop_a: float | None = None
    loop_b: float | None = None
    plate_reads: list = field(default_factory=list)
    plate_crop: np.ndarray | None = None
    plate_score: float = 0.0
    plate_alts: list = field(default_factory=list)      # neatkarīgie nolasījumi (fast-alpr, LV OCR) pierādījumiem
    anpr_vehicle_crop: object = None                    # TL izgriezums ar labāko nolasījumu (apmācībai)
    anpr_plate_box: tuple | None = None                 # numura rāmis izgriezuma koordinātās
    anpr_pending: bool = False
    best_frame: np.ndarray | None = None
    best_dets: list = field(default_factory=list)
    best_area: float = 0.0
    color: str = "nezināma"
    speed: SpeedEstimate | None = None
    max_speed_seen: float = 0.0
    lane: str | None = None
    start_side_stop: float | None = None
    crossed_stop: bool = False
    bus_lane_s: float = 0.0
    bus_lane_frame: np.ndarray | None = None
    wrong_way_s: float = 0.0
    headway_low_s: float = 0.0
    headway_min: float = 99.0
    still_since: float | None = None
    dwell_zone: int | None = None
    alerted: set = field(default_factory=set)
    pending: list = field(default_factory=list)
    frames: int = 0
    img_motion: deque = field(default_factory=lambda: deque(maxlen=60))
    boxes: deque = field(default_factory=lambda: deque(maxlen=48))   # TL atribūtiem (pilni, neaizsegti rāmji)

    @property
    def cls(self) -> str:
        return self.cls_votes.most_common(1)[0][0] if self.cls_votes else "car"


# ---------------------------------------------------------------------------
class CameraWorker:
    def __init__(self, cam: dict, svc: Services):
        self.cam = cam
        self.svc = svc
        self.id = cam["id"]
        self.status = "starting"
        self.error = ""
        self.fps = 0.0
        self.latest_jpeg: bytes | None = None
        self.latest_raw: np.ndarray | None = None
        self.frame_size = (0, 0)
        self.tracks: dict[int, Track] = {}
        self.counters = Counter()
        self.signal = "unknown"
        self.signal_since = 0.0
        self._cfg_lock = threading.Lock()
        self._stop = threading.Event()
        self._anpr_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"anpr-{self.id}")
        self.ring: deque = deque()
        calib_hooks.init(self)          # self.traj_log = deque(maxlen=600) – auto kalibrācijas ieteikumam
        self.source = None
        self._model_ver = -1
        self._weights = None
        self._emitted: dict[tuple[str, str], float] = {}
        self.thread = threading.Thread(target=self._run, name=f"cam-{self.id}", daemon=True)

    # ---------------- konfigurācija
    def start(self):
        self.thread.start()

    def stop(self):
        self._stop.set()

    def reconfigure(self, cam: dict):
        with self._cfg_lock:
            self.cam = cam
            if self.frame_size[0]:
                self._build_geometry(*self.frame_size)

    def _build_geometry(self, w: int, h: int):
        c = self.cam
        self.frame_size = (w, h)
        self.rules = {**DEFAULT_RULES, **(c.get("rules") or {})}
        self.zone = c.get("zone") or {"type": "urban"}
        self.calib = None
        cal = c.get("calibration") or {}
        if cal.get("image_points") and cal.get("world_points"):
            try:
                self.calib = Calibration.from_config(cal, w, h)
                if self.calib.aspect_mismatch:
                    log.warning("[%s] kalibrācija veikta citam kadra malu attiecībai – pārkalibrējiet", self.id)
            except Exception as e:
                log.warning("[%s] kalibrācija nederīga: %s", self.id, e)
        mz = c.get("measurement_zone")
        self.mzone = denorm(mz, w, h) if mz else (self.calib.image_px if self.calib else None)
        sl = c.get("speed_lines")
        self.loops = None
        if sl and sl.get("a") and sl.get("b") and sl.get("distance_m"):
            self.loops = LineTimer(denorm(sl["a"], w, h), denorm(sl["b"], w, h), sl["distance_m"])
        st = c.get("stop_line")
        self.stop_line = denorm(st, w, h) if st else None
        ap = c.get("approach_point") or [0.5, 0.98]
        self.approach_px = denorm([ap], w, h)[0]
        tl = c.get("traffic_light_roi")
        self.tl_roi = (tl[0] * w, tl[1] * h, tl[2] * w, tl[3] * h) if tl else None
        self.signal_cfg = c.get("signal") or {"type": "vision"}
        self.lanes = []
        for ln in c.get("lanes") or []:
            poly = denorm(ln["polygon"], w, h)
            d = ln.get("direction")  # [[x0,y0],[x1,y1]] normalizēti – braukšanas virziens
            dvec = None
            if d:
                p = denorm(d, w, h)
                v = p[1] - p[0]
                dvec = v / (np.linalg.norm(v) + 1e-9)
            self.lanes.append({"id": str(ln.get("id")), "poly": poly, "dir": dvec,
                               "kind": ln.get("kind", "normal"),
                               "allowed_classes": set(ln.get("allowed_classes", ["bus"])),
                               "allowed_plates": set(ln.get("allowed_plate_kinds", ["taxi"])),
                               "schedule": ln.get("schedule")})
        self.nostop = [{"poly": denorm(z["polygon"], w, h), "max_dwell_s": z.get("max_dwell_s", 60),
                        "name": z.get("name", "")} for z in c.get("no_stopping_zones") or []]

    # ---------------- galvenais cikls
    def _run(self):
        sysc = self.svc.cfg["system"]
        try:
            self.source = SRC.open_source(self.cam["source"], self.cam.get("loop", True),
                                          self.cam.get("realtime", True), cam_id=self.id)
            if not self.source.cap.isOpened() and not self.source.is_live:
                raise RuntimeError(f"Nevar atvērt avotu: {SRC.describe_spec(self.cam['source'])}")
            # Aktīvais TL detektors no modeļu reģistra (apmācības modulis); citādi – system.yaml
            self._model_ver = REGISTRY.version if REGISTRY.base else -1
            self._weights = (REGISTRY.active_path("vehicle_detector") if REGISTRY.base else None) \
                or sysc.get("model", "yolo11s.pt")
            self.tracker = models.VehicleTracker(self._weights, sysc.get("device", "auto"),
                                                 int(sysc.get("imgsz", 960)), float(sysc.get("det_conf", 0.3)))
        except Exception as e:
            self.status, self.error = "error", SRC.mask_text(str(e))
            log.error("[%s] start: %s", self.id, self.error)
            if self.source is not None:
                self.source.close()
            return
        self.status = "running"
        n, t_fps = 0, time.monotonic()
        t_reg = t_fps
        while not self._stop.is_set():
            try:
                frame, t = self.source.read()
            except Exception as e:      # avota kļūda (piem., dekodēšana) nedrīkst nogalināt kameras pavedienu
                log.warning("[%s] avota nolasīšana: %s", self.id, SRC.mask_text(str(e)))
                self._stop.wait(0.2)
                frame, t = None, None
            if frame is None:
                if not self.source.is_live:
                    self.status = "ended"
                    break
                self.status = "reconnecting"
                continue
            self.status = "running"
            if REGISTRY.base and time.monotonic() - t_reg >= 2.0:
                t_reg = time.monotonic()
                self._maybe_swap_detector(sysc)
            try:
                with self._cfg_lock:
                    if self.frame_size != (frame.shape[1], frame.shape[0]):
                        self._build_geometry(frame.shape[1], frame.shape[0])
                    self._process(frame, t)
            except Exception as e:  # pragma: no cover
                log.exception("[%s] kadra apstrādes kļūda: %s", self.id, e)
            n += 1
            if time.monotonic() - t_fps >= 2.0:
                self.fps = n / (time.monotonic() - t_fps)
                n, t_fps = 0, time.monotonic()
        self.source.close()
        self._anpr_pool.shutdown(wait=False)

    def _maybe_swap_detector(self, sysc: dict):
        """Karstā nomaiņa pēc promote/rollback reģistrā (ByteTrack celiņi sāksies no jauna)."""
        if REGISTRY.version == self._model_ver:
            return
        self._model_ver = REGISTRY.version
        try:
            w = REGISTRY.active_path("vehicle_detector") or self._weights
            if w != self._weights:
                new = models.VehicleTracker(w, sysc.get("device", "auto"), int(sysc.get("imgsz", 960)),
                                            float(sysc.get("det_conf", 0.3)))
                self.tracker, self._weights = new, w
                # Jaunais ByteTrack numurē celiņus no 1 – vecos celiņus atmetam (citādi divu TL kinemātika
                # sajauktos vienā celiņā; nepabeigtie mērījumi netiek izmantoti – par labu vadītājam)
                self.tracks.clear()
                log.info("[%s] detektors nomainīts: %s", self.id, w)
        except Exception:
            log.exception("[%s] modeļa nomaiņa neizdevās – paliek iepriekšējais", self.id)

    # ---------------- apstrāde
    def _process(self, frame: np.ndarray, t: float):
        wall = time.time()
        self.latest_raw = frame
        H, W = frame.shape[:2]
        dets = self.tracker(frame)
        try:    # apmācības datu vākšana: kadru kopē tikai, ja tas tiešām iekļauts izlasē (fona rakstītājs)
            COLLECTOR.offer_frame(self.id, frame, dets, t=t, wall=wall)
        except Exception:
            pass
        self._update_signal(frame, t)
        seen = set()
        vehicles = []
        for d in dets:
            if d.cls not in models.VEHICLES:
                if d.cls == "person" and self.rules["pedestrian_on_road"]:
                    self._check_pedestrian(d, frame, dets)
                continue
            seen.add(d.track_id)
            tr = self.tracks.get(d.track_id)
            if tr is None:
                tr = self.tracks[d.track_id] = Track(d.track_id, t, wall)
                tr.kin = Kinematics(window_s=float(self.cam.get("speed_window_s", 1.2)))
            tr.cls_votes[d.cls] += d.conf
            tr.frames += 1
            tr.last_det, tr.last_t, tr.last_seen_wall = d, t, wall
            vehicles.append(tr)
            ref = d.ref_point
            x1, y1, x2, y2 = d.box
            edge = x1 < 3 or y1 < 3 or x2 > W - 3 or y2 > H - 3
            occl = self._bottom_occluded(d, dets)
            tr.img_motion.append((t, ref))
            calib_hooks.sample(tr, d, W, H, t)
            if not edge and not occl:
                tr.boxes.append(tuple(d.box))
            tr.lane = self._lane_of(ref)
            # Kinemātika (tikai mērīšanas zonā un ar pilnu rāmi)
            if self.calib is not None and not edge and not occl and                     (self.mzone is None or point_in_poly(ref, self.mzone)):
                tr.kin.add(t, self.calib.to_world([ref])[0], self.calib.metres_per_pixel(ref))
                est = tr.kin.update()
                if est:
                    tr.speed = est
                    tr.max_speed_seen = max(tr.max_speed_seen, est.kmh)
            # Virtuālās cilpas
            if self.loops and tr.prev_ref is not None and not edge and not occl:
                if tr.loop_a is None:
                    tr.loop_a = self.loops.crossing_time(self.loops.a, tr.prev_ref, tr.prev_t, ref, t)
                if tr.loop_b is None:
                    tr.loop_b = self.loops.crossing_time(self.loops.b, tr.prev_ref, tr.prev_t, ref, t)
            # Labākais pierādījuma kadrs (lielākais rāmis mērīšanas zonā)
            area = (x2 - x1) * (y2 - y1)
            in_zone = self.mzone is None or point_in_poly(ref, self.mzone)
            if in_zone and area > tr.best_area and not edge:
                tr.best_area, tr.best_frame, tr.best_dets = area, frame, dets
                tr.color = models.vehicle_color(frame[int(y1):int(y2), int(x1):int(x2)])
            self._schedule_anpr(tr, frame, d)
            self._rules_on_frame(tr, frame, dets, t)
            tr.prev_ref, tr.prev_t = ref, t
        if self.rules["safe_distance"] and self.calib is not None:
            self._check_headways(vehicles, frame, dets, t)
        # Pazudušo celiņu pabeigšana
        lost_s = float(self.cam.get("track_lost_s", 1.0))
        for tid in [k for k, v in self.tracks.items() if k not in seen and t - v.last_t > lost_s]:
            tr = self.tracks.pop(tid)
            try:
                self._finalize(tr, wall)
            except Exception:
                log.exception("[%s] finalize", self.id)
        self._ring_push(frame, t, wall)
        self._render(frame, dets, t)

    def _lane_of(self, ref):
        for ln in self.lanes:
            if point_in_poly(ref, ln["poly"]):
                return ln["id"]
        return None

    # ---------------- ANPR
    def _schedule_anpr(self, tr: Track, frame, d: models.Det):
        pr = self.svc.plate_reader
        if pr is None or tr.anpr_pending or len(tr.plate_reads) >= 8:
            return
        x1, y1, x2, y2 = d.box
        if (x2 - x1) < 60 or (y2 - y1) < 40:  # pārāk tālu
            return
        if tr.frames % int(self.cam.get("anpr_every_n", 3)):
            return
        H, W = frame.shape[:2]
        mx, my = 0.05 * (x2 - x1), 0.05 * (y2 - y1)
        ox, oy = max(0, int(x1 - mx)), max(0, int(y1 - my))
        crop = frame[max(0, int(y1 - my)):min(H, int(y2 + my)), max(0, int(x1 - mx)):min(W, int(x2 + mx))].copy()
        tr.anpr_pending = True

        def job():
            try:
                # read_ex: fast-alpr + LV OCR apvienošana (abi nolasījumi saglabājas pierādījumiem)
                rd = pr.read_ex(crop) if hasattr(pr, "read_ex") else \
                    [{"text": a, "conf": b, "box": c, "alternatives": []} for a, b, c in pr.read(crop)]
                for r in rd:
                    text, conf, box = r["text"], r["conf"], r["box"]
                    p = plates.parse(text)
                    score = conf * (1.0 if p.valid else 0.5)
                    tr.plate_reads.append((text, conf))
                    calib_hooks.plate_box(tr, ox, oy, box, W, H)
                    if score > tr.plate_score:
                        bx1, by1, bx2, by2 = box
                        tr.plate_crop = crop[max(0, by1 - 4):by2 + 4, max(0, bx1 - 6):bx2 + 6].copy()
                        tr.plate_score = score
                        tr.plate_alts = r.get("alternatives") or []
                        tr.anpr_vehicle_crop, tr.anpr_plate_box = crop, box
                    break  # viena zīme uz transportlīdzekli
            except Exception:
                log.debug("[%s] ANPR", self.id, exc_info=True)
            finally:
                tr.anpr_pending = False
        self._anpr_pool.submit(job)

    # ---------------- luksofors
    def _update_signal(self, frame, t):
        sc = self.signal_cfg
        new = "unknown"
        if sc.get("type") == "cycle":  # fiksēta cikla kontrolieris (sinhronizēts)
            red, green, amber = sc.get("red_s", 30), sc.get("green_s", 30), sc.get("amber_s", 3)
            ph = (t + sc.get("offset_s", 0)) % (red + green + amber)
            new = "green" if ph < green else ("yellow" if ph < green + amber else "red")
        elif self.tl_roi is not None:
            new = models.traffic_light_state(frame, self.tl_roi)
        if new != self.signal:
            self.signal, self.signal_since = new, t

    # ---------------- noteikumi kadrā
    def _rules_on_frame(self, tr: Track, frame, dets, t):
        d = tr.last_det
        ref = d.ref_point
        dt = max(0.0, t - tr.prev_t) if tr.prev_ref is not None else 0.0
        # Sarkanā gaisma
        if self.rules["red_light"] and self.stop_line is not None and tr.prev_ref is not None and not tr.crossed_stop:
            a, b = self.stop_line
            s_app = side_of_line(self.approach_px, a, b)
            s0, s1 = side_of_line(tr.prev_ref, a, b), side_of_line(ref, a, b)
            if s0 * s_app > 0 and s1 * s_app <= 0:
                tr.crossed_stop = True
                red_for = t - self.signal_since
                grace = float(self.cam.get("red_grace_s", 0.5))
                if self.signal == "red" and red_for >= grace:
                    tr.pending.append(Candidate("red_light", {
                        "signal_state": "red", "red_duration_s": round(red_for, 2)}, frame, dets,
                        "red_light"))
        # Sabiedriskā transporta josla
        if self.rules["bus_lane"] and tr.lane:
            ln = next(x for x in self.lanes if x["id"] == tr.lane)
            if ln["kind"] == "bus" and tr.cls not in ln["allowed_classes"] and _schedule_active(ln["schedule"]):
                tr.bus_lane_s += dt
                if tr.bus_lane_frame is None and tr.bus_lane_s > 0.5:
                    tr.bus_lane_frame = frame
        # Pretējā virzienā
        if self.rules["wrong_way"] and tr.lane and len(tr.img_motion) >= 8:
            ln = next(x for x in self.lanes if x["id"] == tr.lane)
            if ln["dir"] is not None:
                (t0, p0), (t1, p1) = tr.img_motion[0], tr.img_motion[-1]
                mv = np.asarray(p1) - np.asarray(p0)
                if np.linalg.norm(mv) > 0.03 * self.frame_size[1]:
                    cos = float(mv @ ln["dir"]) / (np.linalg.norm(mv) + 1e-9)
                    tr.wrong_way_s = tr.wrong_way_s + dt if cos < -0.5 else 0.0
                    if tr.wrong_way_s > 1.0 and "wrong_way" not in tr.alerted:
                        tr.alerted.add("wrong_way")
                        tr.pending.append(Candidate("wrong_way", {"lane": tr.lane}, frame, dets, "wrong_way"))
                        self.svc.create_alert(self.id, "wrong_way", "critical",
                                              {"track": tr.id, "lane": tr.lane,
                                               "text": "Transportlīdzeklis brauc pretējā virzienā!"},
                                              self._mark(frame, d))
        # Stāvēšana / apstājies transportlīdzeklis
        moving = self._is_moving(tr)
        if not moving:
            tr.still_since = tr.still_since or t
            still = t - tr.still_since
            for i, z in enumerate(self.nostop):
                if self.rules["no_stopping"] and point_in_poly(ref, z["poly"]) and still > z["max_dwell_s"] \
                        and tr.dwell_zone is None:
                    tr.dwell_zone = i
                    tr.pending.append(Candidate("no_stopping", {"dwell_s": round(still, 1),
                                                                "zone": z["name"]}, frame, dets,
                                                "no_stopping"))
            lim = float(self.cam.get("stopped_alert_s", 20))
            if self.rules["stopped_vehicle"] and still > lim and "stopped" not in tr.alerted and \
                    (tr.lane or (self.mzone is not None and point_in_poly(ref, self.mzone))):
                tr.alerted.add("stopped")
                self.svc.create_alert(self.id, "stopped_vehicle", "warning",
                                      {"track": tr.id, "seconds": round(still),
                                       "text": "Apstājies transportlīdzeklis braukšanas joslā"},
                                      self._mark(frame, d))
        else:
            tr.still_since = None

    def _is_moving(self, tr: Track) -> bool:
        if tr.speed is not None and self.calib is not None:
            return tr.speed.kmh > 3.0
        if len(tr.img_motion) < 10:
            return True
        (t0, p0), (t1, p1) = tr.img_motion[-10], tr.img_motion[-1]
        return math.dist(p0, p1) > 0.004 * self.frame_size[1] * max(t1 - t0, 0.1) * 10

    def _check_pedestrian(self, d: models.Det, frame, dets):
        ref = d.ref_point
        on_road = any(point_in_poly(ref, ln["poly"]) for ln in self.lanes)
        key = f"ped-{d.track_id}"
        if on_road and key not in self.counters:
            self.counters[key] = 1
            self.svc.create_alert(self.id, "pedestrian_on_road", "critical",
                                  {"text": "Gājējs uz brauktuves"}, self._mark(frame, d))

    def _check_headways(self, vehicles: list[Track], frame, dets, t):
        by_lane: dict[str, list[Track]] = {}
        for tr in vehicles:
            if tr.lane and tr.speed and tr.speed.kmh > 50:
                by_lane.setdefault(tr.lane, []).append(tr)
        for lane, trs in by_lane.items():
            if len(trs) < 2:
                continue
            head = np.array(trs[0].speed.heading)
            pos = {tr.id: self.calib.to_world([tr.last_det.ref_point])[0] for tr in trs}
            order = sorted(trs, key=lambda x: float(pos[x.id] @ head))
            # Vai brauc uz kameru (atsauces punkts = priekša) vai prom (atsauces punkts = aizmugure)?
            towards = float(np.asarray(trs[0].img_motion[-1][1])[1] - np.asarray(trs[0].img_motion[0][1])[1]) > 0
            for follower, leader in zip(order, order[1:]):
                dist = float((pos[leader.id] - pos[follower.id]) @ head)
                body = VEHICLE_LEN_M.get(leader.cls if towards else follower.cls, 4.6)
                gap = dist - body
                v = follower.speed.kmh / 3.6
                if gap <= 0 or v <= 0:
                    continue
                hw = gap / v
                dt = t - follower.prev_t if follower.prev_t else 0
                follower.headway_min = min(follower.headway_min, hw)
                thr = float(self.cam.get("min_headway_s", 1.0))
                follower.headway_low_s = follower.headway_low_s + dt if hw < thr else 0.0
                if follower.headway_low_s > float(self.cam.get("headway_duration_s", 2.0)) and \
                        "headway" not in follower.alerted:
                    follower.alerted.add("headway")
                    follower.pending.append(Candidate("safe_distance", {
                        "headway_s": round(hw, 2), "gap_m": round(gap, 1),
                        "speed_kmh": round(follower.speed.kmh, 1),
                        "leader_track": leader.id}, frame, dets, "safe_distance"))

    @staticmethod
    def _bottom_occluded(d, dets) -> bool:
        """Rāmja apakšmalu aizsedz tuvāks transportlīdzeklis – saskares punkts nav uzticams,
        tāpēc šo kadru ātruma mērīšanā neizmantojam (novērš viltus lēcienus sastrēgumā)."""
        x1, y1, x2, y2 = d.box
        w = max(x2 - x1, 1.0)
        for o in dets:
            if o is d or o.cls not in models.VEHICLES:
                continue
            ox1, oy1, ox2, oy2 = o.box
            if oy2 > y2 + 2 and oy1 < y2 - 2 and min(x2, ox2) - max(x1, ox1) > 0.2 * w:
                return True
        return False

    # ---------------- celiņa pabeigšana
    def _finalize(self, tr: Track, wall: float):
        if tr.frames < 5:
            return
        cls = tr.cls
        calib_hooks.on_finalize(self, tr, cls)           # trajektorija → traj_log (automātiskā kalibrācija)
        attr_hooks.on_finalize(self, tr)                 # TL atribūti vienreiz celiņam; izņēmumus nemet
        # Ierobežojuma/soda klase: atribūtu kategoriju izmanto tikai, ja tā ir droša (in dubio pro reo)
        ec = attr_hooks.classes(self, tr, cls)
        lcls = ec.get("limit_class") or cls
        fcls = ec.get("fine_class") or cls
        tr.color = attr_hooks.colour_name(tr, tr.color)  # LV krāsu vārdnīca; IR/nakts → "nenosakāma"
        plate, pconf = plates.vote(tr.plate_reads)
        voted_text = plate.text if plate is not None else ""
        if not plate.text:
            plate = None
        if tr.anpr_vehicle_crop is not None:
            try:    # apmācības datu kolektors: tikai rindā ielikšana (nebloķē)
                COLLECTOR.offer_plate(self.id, tr.anpr_vehicle_crop, tr.anpr_plate_box, list(tr.plate_reads),
                                      voted_text or "", pconf, track_id=tr.id, t=None, wall=wall,
                                      vehicle_cls=cls)
            except Exception as e:
                log.debug("kolektors (numurs): %s", e)
        reg = None
        min_conf = self.svc.cfg.get("anpr", {}).get("min_confidence", 0.6)
        if plate and plate.valid and pconf >= min_conf:
            try:
                reg = self.svc.registry.lookup(plate.text)
            except Exception as e:
                log.warning("reģistrs: %s", e)
        mass = reg.get("mass_kg") if reg else None
        when = datetime.fromtimestamp(wall, RIGA)
        limit = law.speed_limit(self.zone, lcls, when, mass)
        flags = []
        if ec.get("basis", "coco") != "coco" and lcls != cls:
            flags.append("vehicle_class_from_attributes")
        flags += attr_hooks.registry_flags(tr, reg, self.svc)
        if plate and plate.valid and pconf >= min_conf and reg is None:
            # Ārvalstu vai nereģistrēts TL – īpašnieku noskaidro caur EUCARIS (Direktīva (ES) 2015/413)
            flags.append("not_in_lv_registry")
        if reg:
            if reg.get("vclass") and reg["vclass"] != cls and {reg["vclass"], cls} != {"car", "truck"} or \
                    (reg.get("vclass") in ("bus", "truck") and cls == "car"):
                flags.append("class_mismatch_possible_clone")
                self.svc.create_alert(self.id, "plate_mismatch", "warning",
                                      _alert("plate_mismatch", plate=plate.display,
                                             registry=f"{reg.get('make')} {reg.get('model')}", seen=cls),
                                      self._mark(tr.best_frame, tr.last_det) if tr.best_frame is not None else None)
                # Iespējami viltoti numuri: reģistra dati par masu nav ticami – piemērojam
                # vadītājam labvēlīgāko (augstāko) atļauto ātrumu
                limit = max(limit, law.speed_limit(self.zone, cls, when, None),
                            law.speed_limit(self.zone, lcls, when, None))
                mass = None     # ... un arī sankcijai/posmam neizmanto neticamo reģistra masu
            if reg.get("stolen"):
                self.svc.create_alert(self.id, "wanted_vehicle", "critical",
                                      _alert("wanted_vehicle", plate=plate.display),
                                      self._mark(tr.best_frame, tr.last_det) if tr.best_frame is not None else None)

        if mass is None and "heavy" in (law.vehicle_category(lcls)[0], law.vehicle_category(fcls, purpose="fine")[0]):
            flags.append("heavy_class_unverified")    # smagā TL kategorija tikai pēc video – jāpārbauda masa
        speed = tr.kin.final() if self.calib is not None else None
        verify = None
        if self.loops and tr.loop_a is not None and tr.loop_b is not None:
            verify = self.loops.speed(tr.loop_a, tr.loop_b, 1.0 / max(self.source.fps, 1))
            if speed is None and verify is not None:
                speed, verify = verify, None

        # Statistika un caurbrauciens (pseidonimizēts; skaitītāji – pēc COCO klases)
        good = speed if speed is not None and speed.valid else None
        over = bool(good and good.kmh > limit)
        # Skaitām tikai mērīšanas zonu šķērsojušos (tāli/īslaicīgi celiņi nedublē skaitu)
        if self.calib is None or len(tr.kin.hist) >= 3:
            self.svc.db.add_stat(self.id, wall, cls, good.kmh if good else None, over)
            self.counters[cls] += 1
        self._log_passage(tr, plate, pconf, cls, speed, wall)
        try:    # metroloģiskā salīdzināšana (raksta tikai atvērtas pārbaudes sesijas laikā)
            metrology.record_passage(self.svc, self.cam, tr, speed, verify, cls, wall, plate)
        except Exception:
            log.exception("metroloģija")

        # 1) Ātrums. Avotiem ar neuzticamu kadru laiku (ekrāns, MJPEG, momentuzņēmumi, FFmpeg bez PTS)
        #    speed_grade=False – ātruma lietas neveido vispār
        if self.rules["speeding"] and speed is not None and speed.valid and \
                getattr(self.source, "speed_grade", True) and \
                __import__("autosetup", globals(), None, ("speeding_allowed",), 1).speeding_allowed(self.cam):
            # ↑ Ātrās iestatīšanas režīms: "monitoring" vai pārbaude neatbilst homogrāfijai → bez lietas
            measured_kmh = speed.kmh
            m = {"speed_kmh": round(speed.kmh, 2), "sigma_kmh": round(speed.sigma_kmh, 3),
                 "method": speed.method, "limit_kmh": limit, "zone": self.zone,
                 "samples": speed.samples, "path_m": round(speed.path_m, 1),
                 "duration_s": round(speed.duration_s, 2)}
            timing = getattr(self.source, "timing", None)
            if timing:
                m["timing"] = timing
            m.update(calib_hooks.cite(self))   # calibration_version / _hash / _method / _rating
            if verify is not None:
                m["speed_verify_kmh"] = round(verify.kmh, 2)
                rel = abs(verify.kmh - speed.kmh) / max(speed.kmh, 1)
                if rel > 0.10:
                    flags.append("speed_methods_disagree")
                measured_kmh = min(speed.kmh, verify.kmh)
            charge = law.chargeable_speed(measured_kmh, speed.sigma_kmh)
            m["deduction_kmh"] = round(law.measurement_deduction(measured_kmh), 2)
            m["chargeable_kmh"] = charge
            m["excess_kmh"] = charge - limit
            s = law.speeding_sanction(charge - limit, self.zone, fcls, mass)
            if s and "speed_methods_disagree" not in flags:
                self._emit(tr, "speeding", m, s, plate, pconf, reg, list(flags), tr.best_frame, tr.best_dets)

        # 2) Vidējais ātrums posmā
        for m in self.svc.section_check(self.cam, wall, plate, pconf, lcls, mass) or []:
            s = law.speeding_sanction(m["excess_kmh"], m["zone"], fcls, mass)
            if s:
                extra = {}
                if m.get("entry_evidence"):
                    img = cv2.imread(m["entry_evidence"])
                    if img is not None:
                        extra["entry"] = img
                self._emit(tr, "section_speeding", m, s, plate, pconf, reg, list(flags),
                           tr.best_frame, tr.best_dets, extra)

        # 3) Kadru noteikumi
        for c in tr.pending:
            if c.vtype == "bus_lane":
                continue
            self._emit(tr, c.vtype, c.measured, law.other_sanction(c.sanction_code) if c.sanction_code else None,
                       plate, pconf, reg, list(flags), c.frame, c.dets, c.extra_images)
        if self.rules["bus_lane"] and tr.bus_lane_s >= float(self.cam.get("bus_lane_min_s", 2.0)):
            ln_kinds = {ln["id"]: ln for ln in self.lanes}
            allowed = set().union(*(ln["allowed_plates"] for ln in ln_kinds.values() if ln["kind"] == "bus")) \
                if self.lanes else set()
            if not (plate and plate.kind in allowed):
                self._emit(tr, "bus_lane", {"duration_s": round(tr.bus_lane_s, 1)},
                           law.other_sanction("bus_lane"), plate, pconf, reg, list(flags),
                           tr.bus_lane_frame if tr.bus_lane_frame is not None else tr.best_frame, tr.best_dets)

        # 4) Reģistra pārbaudes (OCTA, tehniskā apskate). Lieta balstās tikai uz numuru, tāpēc
        #    prasām augstāku ANPR ticamību un TL tipa atbilstību reģistram (citādi – tikai trauksme)
        reg_conf = float(self.svc.cfg.get("anpr", {}).get("registry_min_confidence", 0.8))
        if self.rules["registry_checks"] and reg and pconf >= reg_conf and \
                "class_mismatch_possible_clone" not in flags:
            if not (reg.get("insurance") or {}).get("valid", True):
                self._emit(tr, "no_insurance", {"registry_checked": True},
                           law.other_sanction("no_insurance", mass_kg=mass, vehicle_class=cls),
                           plate, pconf, reg, list(flags), tr.best_frame, tr.best_dets)
            if not reg.get("inspection_valid", True):
                self._emit(tr, "no_inspection", {"inspection_valid_until": reg.get("inspection_valid_until")},
                           law.other_sanction("no_inspection"), plate, pconf, reg, list(flags),
                           tr.best_frame, tr.best_dets)

    def _log_passage(self, tr: Track, plate, pconf, cls, speed, wall):
        priv = self.svc.cfg.get("privacy", {})
        ph = self.svc.plate_hash(plate.text) if plate and plate.valid else None
        ev_path = None
        is_entry = any(s.get("entry_camera") == self.id for s in self.svc.sections)
        if is_entry and ph and tr.best_frame is not None:
            x1, y1, x2, y2 = [int(v) for v in tr.last_det.box]
            ev_path = str(self.svc.transient_dir() / f"{self.id}_{int(wall * 1000)}_{tr.id}.jpg")
            cv2.imwrite(ev_path, self._mark(tr.best_frame, tr.last_det, tr.best_dets),
                        [cv2.IMWRITE_JPEG_QUALITY, 85])
        hours = priv.get("section_match_window_hours", 2) if is_entry else priv.get("passage_retention_hours", 24)
        pid = self.svc.db.insert_passage({
            "camera_id": self.id, "track_id": tr.id, "ts": wall, "plate_hash": ph,
            "plate_conf": round(pconf, 3), "vclass": cls, "color": tr.color,
            "speed_kmh": round(speed.kmh, 2) if speed else None,
            "speed_sigma": round(speed.sigma_kmh, 3) if speed else None,
            "lane": tr.lane, "evidence": ev_path, "expires_at": wall + hours * 3600})
        # Notikums tiešraidei/kontrolbraucienam (bez numura – privātums) + īss TL apraksts
        try:
            ev = calib_hooks.passage_event(self, tr, cls, speed, wall)
        except Exception:
            ev = {"kind": "passage", "camera_id": self.id, "vclass": cls,
                  "speed": round(speed.kmh, 1) if speed else None, "ts": wall}
        ev["vehicle"] = attr_hooks.compact(tr)
        self.svc.bus.publish(ev)
        # ReID / klonēto numuru pārbaude fona pavedienā (nebloķē kadru plūsmu)
        attr_hooks.on_passage(self, tr, plate, pconf, pid, wall)

    def _emit(self, tr: Track, vtype, measured, sanction, plate, pconf, reg, flags, frame, dets, extra=None):
        ts = tr.first_wall + (tr.last_t - tr.first_t) / 2
        # Vēl neierakstītās (rindā esošās) lietas – īss atmiņas logs; pārējo pārbauda DB
        self._emitted = {k: v for k, v in self._emitted.items() if ts - v < 120}
        if plate and (any(k[1] == vtype and near_plate(k[0], plate.text) for k in self._emitted) or
                      self.svc.is_duplicate(self.id, vtype, plate.text, ts)):
            return
        if plate:
            self._emitted[(plate.text, vtype)] = ts
        # TL atribūti un abi neatkarīgie numura nolasījumi kļūst par parakstītā mērījuma daļu
        measured = dict(measured or {})
        vd = attr_hooks.vehicle_dict(tr)
        if vd is not None:
            measured["vehicle"] = vd
        if tr.plate_alts:
            measured["ocr_alternatives"] = list(tr.plate_alts)
        if frame is None:
            frame = self.latest_raw
            dets = []
        priv = self.svc.cfg.get("privacy", {})
        d = tr.last_det
        # Pierādījuma rāmis: celiņa rāmis no konkrētā kadra
        box = next((x.box for x in dets if x.track_id == tr.id), d.box)
        overview = models.anonymize(frame, dets, tr.id, priv.get("blur_persons", True),
                                    priv.get("blur_other_plates", True))
        x1, y1, x2, y2 = [int(v) for v in box]
        cv2.rectangle(overview, (x1, y1), (x2, y2), (0, 0, 255), max(2, frame.shape[1] // 400))
        if self.stop_line is not None and vtype == "red_light":
            a, b = self.stop_line.astype(int)
            cv2.line(overview, tuple(a), tuple(b), (0, 0, 255), 3)
        H, W = frame.shape[:2]
        pad = int(0.1 * max(x2 - x1, y2 - y1))
        vehicle = frame[max(0, y1 - pad):min(H, y2 + pad), max(0, x1 - pad):min(W, x2 + pad)].copy()
        images = {"overview": overview, "vehicle": vehicle, "plate": tr.plate_crop}
        images.update(extra or {})
        clip = self._clip_for(tr)
        self.svc.submit_violation(cam=self.cam, vtype=vtype, ts=ts,
                                  plate=plate, plate_conf=pconf, vclass=tr.cls, color=tr.color,
                                  measured=measured, sanction=sanction, images=images, clip=clip,
                                  clip_fps=self._clip_fps(), flags=flags, registry=reg)
        self.counters["violations"] += 1

    # ---------------- video buferis
    def _clip_fps(self) -> float:
        return min(self.source.fps, float(self.cam.get("clip_fps", 12)))

    def _ring_push(self, frame, t, wall):
        step = 1.0 / self._clip_fps()
        if self.ring and t - self.ring[-1][0] < step * 0.95:
            return
        w = frame.shape[1]
        small = frame if w <= 1280 else cv2.resize(frame, (1280, int(frame.shape[0] * 1280 / w)))
        ok, jpg = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 75])
        if ok:
            self.ring.append((t, jpg.tobytes()))
        keep = float(self.cam.get("clip_buffer_s", 12))
        while self.ring and t - self.ring[0][0] > keep:
            self.ring.popleft()

    def _clip_for(self, tr: Track):
        pre = float(self.cam.get("clip_pre_s", 1.5))
        return [(t, j) for t, j in self.ring if tr.first_t - pre <= t <= tr.last_t + 0.5]

    # ---------------- vizualizācija
    def _mark(self, frame, d: models.Det, dets=None):
        if frame is None:
            return None
        img = models.anonymize(frame, dets or [], d.track_id) if dets else frame.copy()
        x1, y1, x2, y2 = [int(v) for v in d.box]
        cv2.rectangle(img, (x1, y1), (x2, y2), (0, 0, 255), 3)
        return img

    def _render(self, frame, dets, t):
        # Zīmējam jau samazinātā kadrā (4K kadra kopēšana/sapludināšana ir dārga)
        H0, W0 = frame.shape[:2]
        out_w = int(self.cam.get("stream_width", 1280))
        k = min(1.0, out_w / W0)
        img = cv2.resize(frame, (int(W0 * k), int(H0 * k)), interpolation=cv2.INTER_AREA) if k < 1 else frame.copy()
        H, W = img.shape[:2]
        th = max(1, W // 640)
        fs = 0.5 * th
        P = lambda a: (np.asarray(a) * k).astype(np.int32)  # noqa: E731
        ov = img.copy()
        if self.mzone is not None:
            cv2.fillPoly(ov, [P(self.mzone)], (255, 160, 0))
        for ln in self.lanes:
            col = (0, 140, 255) if ln["kind"] == "bus" else (200, 200, 200)
            cv2.polylines(img, [P(ln["poly"])], True, col, th)
        for z in self.nostop:
            cv2.fillPoly(ov, [P(z["poly"])], (0, 0, 200))
        img = cv2.addWeighted(ov, 0.15, img, 0.85, 0)
        if self.loops:
            for ln in (self.loops.a, self.loops.b):
                cv2.line(img, tuple(P(ln[0])), tuple(P(ln[1])), (255, 255, 0), th)
        if self.stop_line is not None:
            col = {"red": (0, 0, 255), "yellow": (0, 200, 255), "green": (0, 220, 0)}.get(self.signal, (180, 180, 180))
            a, b = P(self.stop_line)
            cv2.line(img, tuple(a), tuple(b), col, th * 3)
        for d in dets:
            x1, y1, x2, y2 = [int(v * k) for v in d.box]
            if d.cls == "person":
                cv2.rectangle(img, (x1, y1), (x2, y2), (255, 200, 0), th)
                continue
            tr = self.tracks.get(d.track_id)
            label = f"#{d.track_id} {d.cls}"
            col = (60, 220, 60)
            if tr:
                if tr.speed:
                    lim = law.speed_limit(self.zone, tr.cls)
                    label += f" {tr.speed.kmh:.0f}km/h"
                    if tr.speed.kmh - law.measurement_deduction(tr.speed.kmh) > lim + 10:
                        col = (0, 0, 255)
                    elif tr.speed.kmh > lim:
                        col = (0, 170, 255)
                if tr.plate_reads:
                    p, c = plates.vote(tr.plate_reads)
                    if p.text:
                        label += f" {p.display}"
                if tr.pending:
                    col = (0, 0, 255)
            cv2.rectangle(img, (x1, y1), (x2, y2), col, th * 2)
            (tw, tht), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, fs, th)
            cv2.rectangle(img, (x1, max(0, y1 - tht - 8)), (x1 + tw + 6, y1), col, -1)
            cv2.putText(img, label, (x1 + 3, y1 - 5), cv2.FONT_HERSHEY_SIMPLEX, fs, (0, 0, 0), th, cv2.LINE_AA)
        hdr = f"{self.cam.get('name', self.id)[:40]}  |  {datetime.now(RIGA).strftime('%Y-%m-%d %H:%M:%S')}  |  {self.fps:.1f} FPS"
        hdr = unicodedata.normalize("NFKD", hdr.replace("–", "-")).encode("ascii", "ignore").decode()
        cv2.rectangle(img, (0, 0), (W, int(28 * th)), (40, 30, 30), -1)
        cv2.putText(img, hdr, (8, int(20 * th)), cv2.FONT_HERSHEY_SIMPLEX, fs * 1.1, (255, 255, 255), th, cv2.LINE_AA)
        ok, jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 72])
        if ok:
            self.latest_jpeg = jpg.tobytes()

    def info(self) -> dict:
        return {"id": self.id, "name": self.cam.get("name", self.id), "status": self.status,
                "error": self.error, "fps": round(self.fps, 1), "tracks": len(self.tracks),
                "counters": dict(self.counters), "signal": self.signal,
                "calibrated": getattr(self, "calib", None) is not None,
                "calib_error_m": round(self.calib.reprojection_error_m(), 3) if getattr(self, "calib", None) else None,
                "location": self.cam.get("location", {}), "zone": self.cam.get("zone", {}),
                "rules": {**DEFAULT_RULES, **(self.cam.get("rules") or {})},
                "frame_size": self.frame_size,
                "source": self.source.describe() if hasattr(getattr(self, "source", None), "describe") else None,
                "models_version": getattr(self, "_model_ver", None)}


def _schedule_active(sched) -> bool:
    """'07:00-10:00,16:00-19:00' (darba dienās, ja 'weekdays' prefikss) vai None = vienmēr."""
    if not sched:
        return True
    now = datetime.now(RIGA)
    s = sched
    if s.startswith("weekdays "):
        if now.weekday() >= 5:
            return False
        s = s[len("weekdays "):]
    cur = now.hour * 60 + now.minute
    for part in s.split(","):
        a, b = part.strip().split("-")
        ha, ma = map(int, a.split(":"))
        hb, mb = map(int, b.split(":"))
        if ha * 60 + ma <= cur <= hb * 60 + mb:
            return True
    return False
