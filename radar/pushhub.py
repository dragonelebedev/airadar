"""Kadru "push" kanāli (telefons/pārlūks caur WebSocket) un attālā pulksteņa piesaiste.

Telefons katram kadram pievieno savu uzņemšanas laiku (performance.timeOrigin + now(), ms).
Tīkla aizkave mainās (Wi-Fi, TCP atkārtojumi), tāpēc saņemšanas laiks nav derīgs ātruma
mērīšanai. ClockMapper pārvērš sūtītāja laiku lokālajā time.monotonic() ar minimālās aizkaves
filtru (apakšējā aploce) un lineāru drifta modeli; izmaiņas tiek slīdinātas ar ierobežotu
ātrumu, tāpēc laika STARPĪBAS (no kurām rēķina ātrumu) paliek precīzas arī pie lielas tīkla
nestabilitātes. To pašu klasi izmanto RTSP straumēm (PTS → monotoniskais laiks).
"""
from __future__ import annotations

import logging
import math
import threading
import time
from collections import deque

import numpy as np

log = logging.getLogger("radar.pushhub")


class ClockMapper:
    """Attālā pulksteņa laiks (s) → lokālais monotoniskais laiks (s).

    offset_i = arrival_i - sender_i = θ(t) + d_i, kur d_i ≥ d_min. θ(t) ir lēni mainīgs
    (pulksteņu drifts ≤ ~100 ppm). Novērtējums: minimumi pa `bucket_s` spaiņiem pēdējās
    `window_s` sekundēs → robusta lineāra regresija → mērķa nobīde. Piemērotā nobīde seko
    mērķim ne ātrāk kā `max_slew` s/s (500 ppm → ātruma kļūda ≤ 0,05 %), izņemot iesildīšanos.
    """

    def __init__(self, window_s: float = 60.0, bucket_s: float = 1.0, max_slew: float = 5e-4,
                 warmup_s: float = 3.0, reset_s: float = 1.0):
        self.window_s, self.bucket_s, self.max_slew = window_s, bucket_s, max_slew
        self.warmup_s, self.reset_s = warmup_s, reset_s
        self.resets = 0
        self.reset()
        self.resets = 0

    def reset(self):
        self._b: deque = deque()          # [bucket_id, sender_s, min_offset]
        self._off: float | None = None    # piemērotā nobīde
        self._s_prev: float | None = None
        self._s0: float | None = None
        self._last_out: float | None = None
        self._hi_since: float | None = None
        self._fit = None                  # (s_ref, a, b)
        self._dirty = True
        self.n = 0
        self.resets += 1

    # ------------------------------------------------------------------
    def _target(self, s: float) -> float:
        if self._dirty:
            self._dirty = False
            pts = np.array([(x[1], x[2]) for x in self._b], float)
            span = pts[-1, 0] - pts[0, 0] if len(pts) else 0.0
            if len(pts) >= 5 and span >= 5.0:
                xs, ys = pts[:, 0] - pts[-1, 0], pts[:, 1]
                keep = np.ones(len(xs), bool)
                b, a = 0.0, float(ys.min())
                for _ in range(3):
                    b, a = np.polyfit(xs[keep], ys[keep], 1)
                    r = ys - (a + b * xs)
                    mad = float(np.median(np.abs(r[keep] - np.median(r[keep])))) + 1e-4
                    nk = r < np.median(r[keep]) + 2.5 * mad
                    if nk.sum() < 4 or (nk == keep).all():
                        break
                    keep = nk
                b = float(np.clip(b, -1e-3, 1e-3))
                r = ys - (a + b * xs)
                a = float(a + np.min(r[keep]))   # atbalsta taisne zem minimumiem
                self._fit = (float(pts[-1, 0]), a, b)
            else:
                self._fit = (s, float(min(x[2] for x in self._b)), 0.0)
        s_ref, a, b = self._fit
        return a + b * (s - s_ref)

    def map(self, sender_s: float, arrival_s: float) -> float:
        """Atgriež sūtītāja laika zīmei atbilstošo lokālo monotonisko laiku."""
        o = arrival_s - sender_s
        if self._s_prev is not None:
            jump = (sender_s < self._s_prev - 1e-3 or sender_s - self._s_prev > 30.0
                    or (self._off is not None and o < self._off - self.reset_s))
            if self._off is not None and o > self._off + self.reset_s:
                self._hi_since = self._hi_since if self._hi_since is not None else sender_s
                jump = jump or sender_s - self._hi_since > 3.0  # pulkstenis pārlēca atpakaļ
            else:
                self._hi_since = None
            if jump:
                last = self._last_out
                self.reset()
                self._last_out = last
        self.n += 1
        if self._s0 is None:
            self._s0 = sender_s
        bid = math.floor(sender_s / self.bucket_s)
        if self._b and self._b[-1][0] == bid:
            if o < self._b[-1][2]:
                self._b[-1][1], self._b[-1][2] = sender_s, o
                self._dirty = True
        else:
            self._b.append([bid, sender_s, o])
            self._dirty = True
        while self._b and sender_s - self._b[0][1] > self.window_s:
            self._b.popleft()
            self._dirty = True
        target = self._target(sender_s)
        if self._off is None or sender_s - self._s0 < self.warmup_s:
            self._off = min(target, o)
        else:
            lim = self.max_slew * max(0.0, sender_s - self._s_prev)
            self._off += max(-lim, min(lim, target - self._off))
        self._s_prev = sender_s
        out = sender_s + self._off
        if self._last_out is not None and out <= self._last_out:
            out = self._last_out + 1e-6
        self._last_out = out
        return out

    @property
    def offset(self) -> float | None:
        return self._off

    @property
    def settled(self) -> bool:
        """Iesildīšanās beigusies: nobīde vairs nelec, mainās tikai ar ≤ max_slew (laika starpības precīzas).
        Iesildīšanās laikā (pēc savienojuma/atiestatīšanas) nobīde var lēkt – tādu kadru laika zīmes
        NEDRĪKST izmantot ātruma mērīšanai."""
        return self._s0 is not None and self._s_prev is not None and self._s_prev - self._s0 >= self.warmup_s

    def drift_ppm(self) -> float | None:
        return round(self._fit[2] * 1e6, 1) if self._fit else None


# ---------------------------------------------------------------------------
def clean_info(d) -> dict:
    """Telefona metadati: tikai galīgi skaitļi un īsas virknes (NaN/Infinity salauztu visas JSON atbildes)."""
    out = {}
    for k, x in (d or {}).items():
        if isinstance(x, bool) or x is None:
            continue
        if isinstance(x, (int, float)) and math.isfinite(x):
            out[k] = x
        elif isinstance(x, str):
            out[k] = x[:160]
    return out


class PushChannel:
    """Viena kamera (telefons). Glabā tikai jaunāko JPEG; dekodē patērētājs (CameraWorker)."""

    def __init__(self, cid: str):
        self.cid = cid
        self.cond = threading.Condition()
        self.mapper = ClockMapper()
        self.jpeg: bytes | None = None
        self.t: float | None = None
        self.seq = 0
        self.session = 0
        self.connected = False
        self.info: dict = {}
        self.peer = ""
        self.frames = 0
        self.bytes = 0
        self.dropped = 0
        self.last_arrival = 0.0
        self.fps = 0.0
        self.kbps = 0.0
        self.delay_ms = 0.0        # saņemšana mīnus piesaistītais laiks (aizkave virs minimuma)
        self.settled = False       # jaunākā kadra laiks piesaistīts pēc iesildīšanās
        self.rtt_ms: float | None = None
        self.connected_at = 0.0
        self._unread = False

    def begin_session(self, peer: str = "", info: dict | None = None) -> int:
        with self.cond:
            self.session += 1
            self.connected, self.peer, self.info = True, peer, clean_info(info)
            self.rtt_ms = None
            self.mapper.reset()
            self.connected_at = time.monotonic()
            self.cond.notify_all()
            return self.session

    def end_session(self, sid: int):
        with self.cond:
            if sid == self.session:
                self.connected = False
                self.cond.notify_all()

    def push(self, jpeg: bytes, sender_ms: float, arrival: float | None = None) -> float:
        arrival = time.monotonic() if arrival is None else arrival
        with self.cond:
            t = self.mapper.map(sender_ms / 1000.0, arrival)
            if self.jpeg is not None and self.t is not None and self.seq and self._unread:
                self.dropped += 1          # patērētājs nepaspēja – vecais kadrs tiek aizstāts
            self.jpeg, self.t = jpeg, t
            self.settled = self.mapper.settled
            self.seq += 1
            self._unread = True
            self.frames += 1
            self.bytes += len(jpeg)
            dt = arrival - self.last_arrival if self.last_arrival else 0.0
            self.last_arrival = arrival
            if 0 < dt < 5:
                a = 0.1
                self.fps = (1 - a) * self.fps + a * (1.0 / dt) if self.fps else 1.0 / dt
                self.kbps = (1 - a) * self.kbps + a * (len(jpeg) * 8 / 1000.0 / dt) if self.kbps else len(jpeg) * 8 / 1000.0 / dt
            self.delay_ms = 0.9 * self.delay_ms + 0.1 * (arrival - t) * 1000.0
            self.cond.notify_all()
            return t

    def wait(self, last_seq: int, timeout: float) -> tuple[bytes, float, int, bool] | None:
        end = time.monotonic() + timeout
        with self.cond:
            while self.seq == last_seq or self.jpeg is None:
                rem = end - time.monotonic()
                if rem <= 0:
                    return None
                self.cond.wait(rem)
            self._unread = False
            return self.jpeg, self.t, self.seq, self.settled

    def stats(self) -> dict:
        age = time.monotonic() - self.last_arrival if self.last_arrival else None
        return {"connected": self.connected, "peer": self.peer, "frames": self.frames,
                "dropped": self.dropped, "fps": round(self.fps, 1), "kbps": round(self.kbps),
                "delay_ms": round(self.delay_ms, 1), "rtt_ms": self.rtt_ms,
                "last_frame_age_s": round(age, 2) if age is not None else None,
                "clock_offset_s": round(self.mapper.offset, 4) if self.mapper.offset is not None else None,
                "clock_drift_ppm": self.mapper.drift_ppm(), "clock_resets": self.mapper.resets,
                "clock_settled": self.mapper.settled,
                "info": {k: v for k, v in self.info.items() if k in ("w", "h", "fps", "ua", "label")}}


class PushHub:
    def __init__(self):
        self._ch: dict[str, PushChannel] = {}
        self._lock = threading.Lock()

    def channel(self, cid: str) -> PushChannel:
        with self._lock:
            ch = self._ch.get(cid)
            if ch is None:
                ch = self._ch[cid] = PushChannel(cid)
            return ch

    def get(self, cid: str) -> PushChannel | None:
        return self._ch.get(cid)

    def stats(self) -> dict:
        return {k: v.stats() for k, v in list(self._ch.items())}


PUSH = PushHub()
