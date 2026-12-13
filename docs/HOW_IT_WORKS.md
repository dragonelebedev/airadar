# How AI RADAR works

**English** · [Русский](HOW_IT_WORKS.ru.md)

A technical walkthrough of the pipeline: what each subsystem does, which algorithms it uses, the
constants that control it, and why it was built that way. Every claim links to the code that
implements it. Paths are relative to this file, and line numbers are approximate.

> AI RADAR is a working prototype. It is **not** a type-approved measuring instrument, the
> state-registry integrations are **mock adapters** by default, and the fine amounts in
> `config/legal_lv.yaml` are not legally verified. See [Known limitations](#4-known-limitations).

**Contents**

1. [Overview](#1-overview)
2. Subsystems
   - [2.1 Video sources & timing](#21-video-sources--timing)
   - [2.2 Detection & tracking](#22-detection--tracking)
   - [2.3 Camera calibration & quick setup](#23-camera-calibration--quick-setup)
   - [2.4 Speed measurement](#24-speed-measurement)
   - [2.5 Plate recognition (ANPR)](#25-plate-recognition-anpr)
   - [2.6 Vehicle attributes & ReID](#26-vehicle-attributes--reid)
   - [2.7 Rules & legal engine](#27-rules--legal-engine)
   - [2.8 Evidence integrity & privacy](#28-evidence-integrity--privacy)
   - [2.9 Metrology](#29-metrology)
   - [2.10 Self-improving training loop](#210-self-improving-training-loop)
   - [2.11 Integrations](#211-integrations)
3. [Engineering highlights](#3-engineering-highlights)
4. [Known limitations](#4-known-limitations)
5. [Adapting the pipeline to other domains](#5-adapting-the-pipeline-to-other-domains)

---

## 1. Overview

Each camera has its own worker thread ([radar/camera.py](../radar/camera.py), `CameraWorker`).
The worker reads frames from a video source. Every frame carries a timestamp from the capture
clock (media PTS or the phone's capture clock, mapped onto local monotonic time), not the time it
arrived. The worker runs YOLO11 with ByteTrack and keeps a `Track` for each vehicle. While a
vehicle is fully visible inside the calibrated measurement zone, the bottom-centre of its box is
projected onto the road plane with a homography, and a sliding-window least-squares fit gives its
speed with a propagated standard error. Plate reads run on a separate thread pool, and per-frame
rules queue candidate violations. When a track has been missing for longer than `track_lost_s`,
it is finalised. At that point the code votes on the plate, looks up the registry, estimates
vehicle attributes, runs the speed plausibility checks, applies the Latvian law engine (limit,
tolerance minus 2σ, fine table) and emits cases. A single-writer service turns each case into a
hash-chained, HMAC-signed evidence package, and a person must review it before anything is sent.
Frames and plate crops that the models found hard go into a training loop. That loop retrains the
detectors and OCR and promotes a new model only if it beats the active one on the same held-out set.

```mermaid
flowchart TD
    subgraph SRC["Sources (radar/sources.py, pushhub.py)"]
        S1["RTSP / ONVIF / HTTP / HLS / Nest / go2rtc<br/>FFmpeg PTS → ClockMapper"]
        S2["Phone (WSS)<br/>capture clock → ClockMapper"]
        S3["File (media time) · USB (capture)"]
        S4["MJPEG · snapshot · screen · window<br/>speed_grade = False"]
    end
    SRC -->|"(BGR frame, t) — latest-frame slot"| W

    subgraph W["CameraWorker._process (one thread per camera)"]
        D["YOLO11 + ByteTrack<br/>class voting, hot model swap"]
        G["Gating: frame edge, occlusion,<br/>measurement zone"]
        K["Homography → Kinematics<br/>windowed OLS speed ± σ"]
        L["LineTimer (virtual loops)<br/>second speed"]
        A["ANPR thread pool<br/>fast-alpr + LV CRNN-CTC, fusion"]
        R["Per-frame rules → Candidates<br/>red light, wrong way, bus lane, no-stopping"]
        C["Training collector<br/>(non-blocking offer)"]
        D --> G --> K
        G --> L
        D --> A
        D --> R
        D --> C
    end

    W -->|"track lost > track_lost_s"| F

    subgraph F["CameraWorker._finalize"]
        F1["Attributes (3-D fit, EU category, colour)"]
        F2["plates.vote → registry lookup"]
        F3["Kinematics.final + plausibility flags<br/>loop cross-check"]
        F4["law: limit → chargeable = ⌊v − tol − 2σ⌋ → fine table"]
        F5["passage log (HMAC pseudonym), metrology, ReID queue"]
    end

    F -->|"Services.submit_violation (1-thread executor)"| E
    subgraph E["Evidence (radar/engine.py, evidence.py)"]
        E1["JPEGs + clip → SHA-256 per file"]
        E2["manifest (calibration, code, model hashes, metrology)"]
        E3["record_hash = SHA256(prev_hash ‖ manifest_hash)<br/>signature = HMAC-SHA256(device key)"]
        E1 --> E2 --> E3
    end
    E --> Q["SQLite + review queue<br/>four-eyes ≥ €300, PDF with QR"]
    Q --> N["Notifier: e-adrese (mock by default), webhooks"]
    C --> T["Training loop: label → train → evaluate → registry → hot swap"]
    T -. "REGISTRY.version" .-> D
    T -. "REGISTRY.version" .-> A
```

The REST API and web console sit on top of this: [radar/server.py](../radar/server.py) and the
`radar/api_*.py` routers (FastAPI), plus `web/` (vanilla JavaScript). They are not covered here.

---

## 2. Subsystems

### 2.1 Video sources & timing

**Problem.** Speed is distance divided by time, so the time between two frames must be the time
between their *captures*. Arrival time on a network stream includes Wi-Fi and TCP jitter of tens
to hundreds of milliseconds. A source whose timing cannot be trusted must not produce a speeding
case at all.

**Code:** [radar/sources.py](../radar/sources.py), [radar/pushhub.py](../radar/pushhub.py),
[radar/api_sources.py](../radar/api_sources.py), [radar/onvif.py](../radar/onvif.py),
[radar/nest.py](../radar/nest.py), [radar/go2rtc.py](../radar/go2rtc.py),
[radar/tls.py](../radar/tls.py), [radar/wincap.py](../radar/wincap.py), [web/ingest.html](../web/ingest.html).

#### Source factory

`open_source()` turns a string or dict spec into a `VideoSource`. There are 13 types: `file`,
`rtsp`, `http`, `hls`, `mjpeg`, `http_snapshot`, `usb`, `screen`, `window`, `phone`, `nest`,
`go2rtc` and `onvif`. `parse_spec()` classifies a pasted URL automatically:

- `rtsp://`, `rtsps://` → `rtsp`. `rtmp://`, `srt://`, `udp://`, `tcp://` → `http` (FFmpeg, base options).
- For `http(s)`: a path ending `.m3u8` → `hls`. Then a regex for MJPEG markers (`mjpe?g`,
  `video.cgi`, `faststream`, trailing `/video`, `action=stream`, `nphmotionjpeg`) → `mjpeg`.
  Then a regex for still images (`.jpg`, `snapshot`, `getimage`, …) → `http_snapshot`. Otherwise `http`.
- Prefixes `usb:`, `window:`, `phone:`, `go2rtc:`, `nest:`, `screen[:N]`; an int or digit string
  is a USB index; anything else is a file path.

Sources that need a fresh URL (ONVIF, Nest, go2rtc) use a *provider* that runs inside `_connect()`,
so the URL is resolved again on every reconnect. The API layer validates more strictly (allowed
URL schemes, host and id regexes, existing file with a known video extension).

#### Threaded sources: latest-frame slot and decode-on-demand

`ThreadedSource` runs a daemon thread that loops `_connect()` → `_grab()`. `_publish()` overwrites
a single slot under a `Condition`; there is no queue. Consumers always get the newest frame, and
when processing is slow, frames are dropped rather than queued. Each frame keeps its own timestamp.

- **Decode-on-demand** (FFmpeg, USB, MJPEG): every frame is grabbed or parsed, but only
  `retrieve()`d or `imdecode`d while a reader is waiting. At most about one frame is decoded per
  `read()`, which matters on 4K streams.
- **Monotonic time:** if `t <= last_t`, then `t = last_t + 1e-6`.
- **Reconnect:** backoff starts at 0.5 s and doubles to a 30 s cap. It resets to 0.5 s if the
  previous session lasted more than 10 s. `read()` times out after 1.0 s.

#### Timing classes and `speed_grade`

Every source carries a `timing` label and a `speed_grade` flag
([sources.py ~251-284](../radar/sources.py)):

| Source | `timing` | `speed_grade` | Timestamp |
|---|---|---|---|
| file | `media` | True | `CAP_PROP_POS_MSEC` + loop offset; real-time pacing optional |
| rtsp, http, hls, onvif, nest, go2rtc | `pts` | True | FFmpeg position → ClockMapper |
| (same, after 30 bad PTS) | `arrival` | **False** | local `monotonic()` |
| usb | `capture` | True | `monotonic()` right after `grab()` |
| phone | `sender_clock` | True | browser capture time → ClockMapper |
| mjpeg, http_snapshot | `arrival` | False | arrival time |
| screen, window | `display` | False | midpoint of the capture call |

`CameraWorker._finalize` creates a speeding case only if `getattr(source, "speed_grade", True)`
is true ([camera.py ~612-616](../radar/camera.py)). Speeds from other sources still go into
statistics and passage logs.

#### ClockMapper: remote clock → local monotonic time

`ClockMapper` ([pushhub.py ~23-133](../radar/pushhub.py)) is used for both FFmpeg PTS and the
phone's capture clock. Its model:

```
offset_i = arrival_i − sender_i = θ(t) + d_i,     d_i ≥ d_min
```

θ(t) is the slowly drifting clock offset and d_i is the one-way network delay. Only the *lower
envelope* of the delay is stable, so the estimator tracks minima:

1. **Jump detection.** Reset if the sender clock goes back by more than 1 ms, jumps forward by
   more than 30 s, the offset drops more than `reset_s` (1.0 s) below the current estimate, or
   stays more than `reset_s` above it for 3 s. The last output is kept, so output stays monotonic.
2. **Bucketing.** One bucket per second of sender time keeps the minimum offset (and the sender
   time at which it occurred) over a 60 s window.
3. **Target line.** With at least 5 buckets spanning at least 5 s, fit a line to the bucket minima
   with up to 3 rounds of one-sided robust rejection:
   ```
   fit  = polyfit(xs[keep], ys[keep], 1)
   r    = ys − fit(xs)
   MAD  = median(|r_keep − median(r_keep)|) + 1e-4
   keep = r < median(r_keep) + 2.5·MAD          # reject only points that sit high (delayed)
   ```
   The slope is clipped to ±1e-3 (±1000 ppm), and the line is lowered by `min(r[keep])` so it
   supports the minima from below. With less data the target is simply the minimum offset.
4. **Slew limiting.** During warm-up the applied offset is `min(target, o)`. After warm-up it may
   move towards the target by at most `max_slew · Δsender`, with `max_slew = 5e-4` (500 ppm). The
   docstring states that this bounds the speed error from offset corrections to 0.05 %.
5. **Output** `sender + offset`, forced strictly increasing. `settled` becomes true once
   `warmup_s` of sender time has passed (2.0 s for FFmpeg, 3.0 s for the phone).

While `settle=True` (the default for workers), frames whose mapping is not yet settled are
dropped before decoding. This covers the burst of buffered frames FFmpeg delivers at connect time.
Only the setup-wizard probe sets `settle=False`.

The repository's stochastic test ([tests/test_sources.py ~171-193](../tests/test_sources.py))
uses 80 ppm drift, a 1000 s offset, and a delay of 15 ms + Exp(mean 25 ms) with 5 % spikes of
150-600 ms. It asserts monotonic output, a steady-state error spread below 5 ms, a 1-second
interval error below 1 ms and a drift estimate within 30 ppm of the truth. A re-run of the same
simulation gave a 1.07 ms spread, a 0.39 ms worst 1-s interval error and −81.2 ppm. The absolute
times carried a constant +15 ms bias, which equals `d_min`: a one-way estimator cannot see the
minimum delay, so only time *differences* are accurate. Differences are all that speed needs.

#### FFmpeg sources

- Options go into `OPENCV_FFMPEG_CAPTURE_OPTIONS` (`fflags=nobuffer`, `flags=low_delay`,
  `max_delay=500000`, RTSP transport default TCP, 10 s socket timeouts,
  `reorder_queue_size=0`). The environment variable is process-global, so it is set under a lock.
- `cv2.VideoCapture` is opened on a worker thread with a hard deadline (`open_ms/1000 + 5 s`),
  so a camera that never answers cannot hang the worker or the setup wizard.
- `_stamp()`: a PTS that is missing, NaN, negative or equal to the previous one counts as bad.
  After 30 bad PTS in a row the connection switches to arrival time and sets
  `speed_grade=False`. A PTS gap outside (0, 10000) ms resets the ClockMapper (a discontinuity
  such as a camera reboot).

#### Phone as a camera

- **Pairing:** an admin creates `key = secrets.token_urlsafe(24)`. The server stores only
  `sha256(key)` with a 30-minute expiry. The QR code holds
  `https://<lan-ip>:8443/ingest?cam=<id>#k=<key>`; the key is in the URL *fragment*, so it is not
  sent in the HTTP request. The page moves it to `sessionStorage` and strips it from the URL.
- **TLS:** `getUserMedia` needs a secure context, so a second uvicorn server serves HTTPS with a
  self-signed certificate (RSA-2048, 397 days, SANs = LAN IPs and host names). The pairing
  response shows the SHA-256 fingerprint of the certificate actually being served.
- **Timestamps:** the page prefers `requestVideoFrameCallback`'s `captureTime`, then
  `receiveTime`, `expectedDisplayTime` or `now`. Values outside a −2000/+50 ms window around
  `performance.now()` are replaced. Each WebSocket message is an 8-byte little-endian float64
  capture time followed by a JPEG.
- **Adaptive quality:** if `ws.bufferedAmount` exceeds a budget (`max(60000, 1.5 × last message)`),
  the frame is skipped and JPEG quality drops by 0.05 (minimum 0.35). When the buffer is empty,
  quality rises by 0.01 (maximum 0.85).
- **Server side:** key checked with `hmac.compare_digest`; per-IP lockout after 10 failures in
  300 s; one sender per channel; a token bucket of 60 frames/s; 4 MiB message cap. Before
  decoding, the JPEG SOF header is parsed and frames above 4096×4096 pixels are rejected, because
  a small JPEG can declare a huge size and OpenCV allocates before decoding.

#### Other connectors

- **ONVIF** ([onvif.py](../radar/onvif.py)): a plain SOAP client with no onvif-zeep dependency.
  WS-UsernameToken `PasswordDigest = Base64(SHA1(nonce + created + password))`, with the camera
  clock offset taken from `GetSystemDateAndTime`. Media1 and Media2 profiles. XAddrs are rebased
  onto the host the user entered (NAT). Responses with `<!DOCTYPE`/`<!ENTITY` or a non-UTF-8
  encoding are rejected before parsing (XXE hardening). A stream URI is accepted only if its
  scheme is rtsp(s) and its host equals the configured host, so a camera reply cannot redirect
  credentials to another host. WS-Discovery is a single multicast Probe
  ([server.py ~409-435](../radar/server.py)).
- **Google Nest** ([nest.py](../radar/nest.py)): OAuth with a one-time `state`, a cached access
  token, automatic choice between RTSP and WebRTC. SDM RTSP URLs expire after about 5 minutes, so a
  background thread extends them every 240 s. WebRTC-only cameras are routed through go2rtc.
- **go2rtc** ([go2rtc.py](../radar/go2rtc.py)): a managed gateway for exotic sources. The
  generated config binds to loopback and has a random API password. The installer follows
  redirects manually against a GitHub host allowlist and checks the download size and, when GitHub
  publishes it, the SHA-256. Source strings using `exec`, `echo`, `expr` or `#raw=` are refused.
  On Windows the child process is put in a Job Object so it dies with the parent.
- **MJPEG** cuts frames on JPEG SOI/EOI markers; **HTTP snapshot** polls at 0.1-15 fps and
  skips unchanged images by a 16-byte BLAKE2b digest; **USB** tries DirectShow then MSMF on
  Windows; **screen/window** capture uses GDI `BitBlt` / `PrintWindow`, de-duplicates identical
  frames and sends a 0.5 s heartbeat for static scenes.
- **Vendor URL templates:** 17 templates (Hikvision, Dahua, Axis, Reolink, …, plus VMS gateways,
  the Android IP Webcam app and a generic ONVIF/RTSP entry) filled from host, port, channel and
  credentials.
- **Probe:** the setup wizard opens a source on a bounded thread with a hard deadline, reports
  resolution, measured fps, timing class and a snapshot, and never hangs. At most 3 probes run at
  once.
- **Secret masking:** URL passwords and 17 secret field/query keys are masked in logs, errors,
  API responses and audit records. A stored password is restored from `***` only if the endpoint
  (URL, host, port) is unchanged, so changing a camera's address forces the password to be
  entered again.

---

### 2.2 Detection & tracking

**Code:** [radar/vision/models.py](../radar/vision/models.py), [radar/camera.py](../radar/camera.py).

**Algorithm.**

1. Each `CameraWorker` builds its own `VehicleTracker`, because Ultralytics stores the
   `persist=True` tracker state on the model object. Per frame:
   `model.track(frame, persist=True, classes=[0,1,2,3,5,7], tracker="bytetrack.yaml")`.
   Defaults: `yolo11s.pt`, `imgsz=960`, `det_conf=0.3`; FP16 on CUDA.
2. **Class voting:** `Track.cls_votes[cls] += conf`, and the track class is the argmax. This
   smooths per-frame flicker such as car vs truck. Only car, motorcycle, bus and truck create
   tracks. Persons go to the pedestrian-on-road check; bicycles are used only for privacy blurring.
3. **Reference point:** the bottom-centre of the box, `((x1+x2)/2, y2)`, is taken as the road
   contact point.
4. **Measurement gating** ([camera.py ~301-316, 518-530](../radar/camera.py)). A detection feeds
   the speed estimator only if all of the following hold:
   - calibration exists;
   - the box is not within 3 px of the frame edge (a truncated box moves its bottom-centre);
   - its bottom edge is not occluded. Another vehicle box *o* occludes box *d* if
     `oy2 > y2+2 and oy1 < y2−2` and their horizontal overlap is more than `0.2·width(d)`. In queues
     the nearer vehicle hides the far vehicle's contact point and the box bottom jumps;
   - the reference point is inside the measurement-zone polygon.
5. **Hot model swap** ([camera.py ~256-272](../radar/camera.py)): every 2 s the worker compares
   `REGISTRY.version`. If the active detector changed, it loads the new weights and **clears all
   tracks**. A new ByteTrack numbers IDs from 1 again, and two vehicles' trajectories would
   otherwise merge into one track. Unfinished measurements are dropped, which favours the driver.

The per-frame order in `_process` is: tracker → training collector → signal state → for each
detection (track update, gating, kinematics, loops, best evidence frame, ANPR scheduling,
per-frame rules) → headway check → finalise lost tracks → clip ring buffer → preview render.

---

### 2.3 Camera calibration & quick setup

**Problem.** One monocular camera must give metric positions on the road, with a known
uncertainty, and it should be possible to set up without a survey crew.

**Code:** [radar/calibration.py](../radar/calibration.py), [radar/calib_hooks.py](../radar/calib_hooks.py),
[radar/api_calib.py](../radar/api_calib.py), [radar/autosetup.py](../radar/autosetup.py),
[radar/api_autosetup.py](../radar/api_autosetup.py), runtime use in
[radar/vision/geometry.py](../radar/vision/geometry.py).

#### Conventions

Image points are normalised to 0..1. The road plane is in metres (X across, Y along the road).
Solvers estimate `G` (world → pixels) and store `H = inv(G_px)·diag(W, H, 1)`, normalised so that
`w = 1` at the mean of the region vertices. A normalised H works at any stream resolution, and
fixing the projective scale makes Monte-Carlo samples comparable. The pinhole model used by the
solvers is

```
G = K [r1 r2 t],   t = −R·C,   C = (xc, yc, h),   K = [[f,0,W/2],[0,f,H/2],[0,0,1]]
```

(principal point at the centre, square pixels, no distortion). At runtime,
`Calibration.from_config` rebuilds `H` with `cv2.findHomography` from the stored points, and uses
the stored normalised homography only if it reproduces those points within 1 cm.
`metres_per_pixel(pt)` is a 1-px finite difference of the mapping.

#### Four solvers, one quality pipeline

| Method | Input | Algorithm |
|---|---|---|
| `points` | ≥ 4 image↔world pairs | `cv2.findHomography` with RANSAC (n ≥ 6, threshold `max(3, 4·click_px)` px), then a least-squares refit on inliers. Leave-one-out world error (n ≥ 5). Degeneracy check from SVD singular-value ratios (collinear < 0.02 is an error, < 0.08 a warning). |
| `lanes` | ≥ 2 lane lines, lane widths, ≥ 1 longitudinal reference | Hand-written **Levenberg-Marquardt** over `[log f, pan, tilt, (roll), log h, xc]`. Residuals: pixel distance of each click to the projected lane line, and reference-length error / σ. Initialised by a 140-value focal grid over `[0.25W, 8W]` using the lane vanishing point. |
| `vanishing` | road lines, cross lines (or known focal), one scale | Closed form: `f² = −(V1−pp)·(V2−pp)`, rotation from `K⁻¹V1`, `K⁻¹V2` (Gram-Schmidt, SVD re-orthonormalisation), scale from a segment or the mounting height. |
| `auto` | tracked traffic + one frame | See below. |

For homographies without a camera model (the `points` method), `_finish` recovers a pinhole
camera with Zhang-style constraints (`r1·r2 = 0`, `|r1| = |r2|`) as a plausibility check. If the
two single-constraint focal estimates differ by more than 15 %, it warns `pinhole_inconsistent`,
a hint of a bad survey or lens distortion.

#### Monte-Carlo uncertainty

Each solver has a sampler that perturbs its inputs (clicks by `click_px = 1.0`, world points by
`0.05 m`, lane widths by `0.03 m`, references by `0.02 m + 0.1 %`) and re-runs the full
non-linear solver. This is in the style of JCGM 101 and avoids linearisation. The RNG uses a
fixed seed (`20260601`), so results are reproducible. From the samples:

- systematic distance σ = `(P84.135 − P15.865)/2` of the chord length through the zone (≥ 10 samples);
- a 9×9 covariance of the normalised `H` (≥ 20 samples), reused by the on-screen ruler for
  first-order uncertainty: `σ_cal = sqrt(gᵀ·Σ_H·g)` with `g` the gradient of distance w.r.t. `H`.

#### A-priori speed uncertainty and grading

The solver predicts the speed uncertainty that the runtime regression will see in the zone. It
simulates a vehicle along the chord at the camera fps, with per-sample position noise
`σ_k² = (σ_px·mpp_k)² + (v·σ_time)²`, `σ_px = det_px·max(1, W/imgsz)·sqrt(1 + 1/12)`, and
computes the OLS slope σ over full and windowed fits. Total `U95 = 2·hypot(random, systematic)`.

`_finish` assigns a green/amber/red grade from about 20 warning codes. Thresholds sit inside the
legal 3 km/h / 3 % tolerance. Examples: systematic U95 > 1 % amber / > 2 % red; random > 2.5 %
/ > 5 %; zone chord < 8 m red; far-end resolution > 0.25 / > 0.5 m/px; more than 10 % / 50 % of the
zone extrapolated outside the calibrated region. A tape-measured check fails only if
`|err %| > 2 **and** |z| > 2`, where `z = err / sqrt(σ_MC² + σ_click² + σ_tape²)`, so an imprecise
tape alone cannot fail a good calibration. `suggest_zone` searches pairs of along-road cuts of the
calibrated region (36 positions, ≥ 8 m apart, all corners visible) and picks the one with the
lowest predicted random speed uncertainty.

#### Automatic calibration from traffic (`auto_calibrate`)

1. **Road vanishing point (VP1).** Each straight track (TLS line fit, extent ≥ 8 % of the
   diagonal, RMS ≤ `max(3 px, 1 % extent)`) gives a weighted segment. RANSAC over pairs
   (400 iterations, 1.5° inlier angle) then two weighted SVD refits. At least 6 tracks are needed.
2. **Second/third VP.** OpenCV LSD on a numpy-resized greyscale frame. Segments more than 3° from
   the VP1 direction are split into "cross" (< 40° from horizontal) and "vertical" (> 70°).
   Edges inside vehicle boxes are weighted ×3. RANSAC (600 iterations, 1.0°) rejects hypotheses
   whose implied focal gives a horizontal field of view outside 10°..140°.
3. **Focal.** If the VP2 and VP3 focals agree within 15 %, use their weighted mean; otherwise use
   the better-supported one with a lower confidence; with neither, assume HFOV 60° (σ 30 %).
4. **Scale.** Preferred: the EU plate width **0.520 m**. The plate is projected as a segment along
   the world X direction at the vehicle's ground contact, and a 2-iteration correction accounts for
   the plate centre being about 0.50 m above the road. Fallback: car width 1.80 m (25th percentile).
5. **Plausibility.** The median per-track speed must be within 0.4..1.8× the posted limit.
6. **Confidence** = `c_vp1 · c_focal · c_scale`, capped by `max(0, 1 − U95_sys/10 %)`. An `auto`
   result is never better than amber (`auto_unverified` is always added).

#### Versioning

Saved calibrations are an append-only chain in `data/calibration/<cam>/v<N>.json`
([calibration.py ~1849-1987](../radar/calibration.py)). Each record is serialised as canonical
JSON (sorted keys, floats at 10 significant digits) and carries
`hash = SHA-256(record without hash)` and `prev_hash`. `history()` re-verifies every link,
`verify()` detects a camera YAML that was hand-edited away from its recorded version, and rollback
refuses a version whose own hash fails. Every speeding case and passage event cites the
calibration version, hash, method and rating.

#### Quick setup

1. **OSM lookup** ([autosetup.py ~86-382](../radar/autosetup.py)): an Overpass query for roads
   within 70 m and the surrounding place. The nearest way is chosen by distance plus penalties
   for road rank, service roads and heading mismatch. `maxspeed` tags are parsed (mph, lists,
   `LV:urban`, `zone30`, conditional seasonal limits). The proposed zone type carries a confidence
   level and basis codes. Offline, it falls back to "urban, low confidence".
2. **Learning session:** the live worker's trajectory log, or its own YOLO feed at ≤ 6 fps for
   120 s. Every 15 s it re-runs `auto_calibrate`, stopping when it has ≥ 40 usable tracks (or
   ≥ 15 plates and ≥ 20 tracks) and an amber or green grade, or after 300 s.
   - **Lanes:** a Gaussian KDE (bandwidth 0.45 m) of the median lateral position of each
     ground-projected track, with peak NMS (separation 0.6 × lane width), minimum-share pruning and
     a direction vote. No paint detection is involved.
   - **Zone refinement:** pull the far edge back while along-road resolution is worse than
     0.25 m/px, keep the zone at least 8 m long, and keep 4-5 % margins from the frame border.
3. **Apply and verify:** apply always sets the camera to `monitoring` and turns off the
   fine-producing rules. Switching to `enforcement` requires a passed check:
   - a tape-measured control distance (≥ 5 m, ≤ 2 % error), or
   - a GPS drive (≥ 20 km/h) whose measured passage is within the device tolerance.

   The check stores `homography_sha` = SHA-256 of the Frobenius-normalised `H` rounded to 8
   significant digits. `speeding_allowed()` in the hot path requires that hash to match the
   current `H` ([autosetup.py ~1242-1265](../radar/autosetup.py)), so any recalibration
   automatically stops speeding cases until a new check passes.

---

### 2.4 Speed measurement

**Code:** [radar/vision/geometry.py](../radar/vision/geometry.py) (`Kinematics`, `LineTimer`),
[radar/camera.py](../radar/camera.py) (`_finalize`), [radar/legal/law.py](../radar/legal/law.py),
[radar/engine.py](../radar/engine.py) (`section_check`).

#### Windowed regression with propagated σ

Accepted samples `(t, X, Y, mpp)` go into `Kinematics.hist` (up to 400). On each sample,
`update()` fits the rows of the last `window_s` (default 1.2 s); a fit needs ≥ 5 rows and a span
of ≥ 0.25 s ([geometry.py ~120-154](../radar/vision/geometry.py)):

```
X(t) = vx·t + x0,  Y(t) = vy·t + y0            # OLS per axis, design [t, 1]
se_axis = sqrt( SSR / max(n−2, 1) / Σ(t − t̄)² )
v       = hypot(vx, vy)
σ_v     = sqrt((vx·sx)² + (vy·sy)²) / v        # delta method (x/y covariance ignored)
σ       = hypot(σ_v, 0.5·median(mpp) / duration)  # pixel quantisation term
km/h    = ×3.6
```

A constant-velocity fit over about a second averages per-frame detector jitter and tolerates
irregular sampling (skipped occluded frames, dropped frames).

#### Final aggregation and plausibility flags

`Kinematics.final()` ([geometry.py ~156-216](../radar/vision/geometry.py)) drops the first
quarter of the window estimates (entry phase), then:

```
med = median(kmh_i)
MAD = 1.4826 · median|kmh_i − med|
σ   = hypot(median(σ_i), MAD / sqrt(N))
full = OLS over the whole retained trajectory
σ   = max(σ, |full − med| / 2)
```

It returns `valid = False` with a reason for each of seven failure modes:

| Flag | Condition |
|---|---|
| `few_samples` | fewer than 8 samples |
| `short_path` | displacement < 8 m |
| `no_fit` | the full-trajectory fit failed |
| `fit_disagree` | `|full − med| > max(8 %, 4 km/h)` |
| `nonuniform_motion` | constant-velocity residual RMS > `max(0.9 m, 4 % of path, 3·mpp)` |
| `inconsistent_halves` | n ≥ 10 and first/second-half speeds differ by > `max(12 %, 5 km/h)` |
| `high_uncertainty` | `σ > 5 %·med + 1 km/h` |

These catch the typical computer-vision failures: ID switches, occlusion jumps, stop-and-go
traffic and short observations. A synthetic test projects a known trajectory through a homography
with 1-px Gaussian noise at 25 fps and asserts that the speed error is within `max(2 km/h, 3 %)`
at 30-130 km/h and that the chargeable speed never exceeds the true speed. Other tests check that
a 12 m track jump and stop-and-go motion are rejected
([tests/test_core.py ~94-140](../tests/test_core.py)).

#### Second method: virtual loops (`LineTimer`)

Two image lines and a hand-entered distance between them. For consecutive reference points,
`crossing_time()` intersects the motion step with the line segment and interpolates the crossing
time to sub-frame precision:

```
t_cross = t0 + u·(t1 − t0),    0 ≤ u ≤ 1,  −0.05 ≤ w ≤ 1.05
v       = distance_m / |tb − ta|                 (|tb − ta| ≥ 0.05 s)
σ_t     = frame_dt / √6                          # two interpolated times, each uniform: frame_dt²/12
σ_v     = v·σ_t / dt
```

This does not use the homography. When both methods are available, a relative difference above
10 % adds `speed_methods_disagree` and blocks the speeding case. Otherwise the **lower** value is
charged.

#### Chargeable speed

[law.py ~231-250](../radar/legal/law.py):

```
deduction(v)  = 3 km/h            if v ≤ 100
              = 3 % of v          otherwise
chargeable    = max(0, floor(v − deduction(v) − k·σ)),  k = 2
                0 if σ is not finite
excess        = chargeable − limit;   no case if excess < 11 km/h
```

Example: 87.4 km/h with σ = 0.6 → `87.4 − 3 − 1.2 = 83.2 → 83`. Against a 50 km/h urban limit the
excess is 33 km/h, which falls in the 31-40 band: €160 (owner liability, minimum fine).

A speeding case is created only if all of these hold ([camera.py ~612-639](../radar/camera.py)):
the rule is enabled, `speed.valid`, the source's `speed_grade` is true, `speeding_allowed(cam)`
(verified homography), and the two methods do not disagree.

#### Section (average) speed

At an exit camera, `Services.section_check` ([engine.py ~229-267](../radar/engine.py)) finds the
last passage with the same HMAC plate pseudonym at the entry camera within 2 h. Both plate reads
must have confidence ≥ 0.6, `v = distance/Δt · 3.6` must be ≤ 250 km/h, and
`σ = v · (clock_sync_s·√2) / Δt` (default `clock_sync_s = 0.1`). The result goes through the
same `chargeable_speed()`. No section is configured by default.

---

### 2.5 Plate recognition (ANPR)

**Code:** [radar/vision/models.py](../radar/vision/models.py) (`PlateReader`),
[radar/vision/lvocr.py](../radar/vision/lvocr.py), [radar/training/ocr_model.py](../radar/training/ocr_model.py),
[radar/legal/plates.py](../radar/legal/plates.py), [radar/camera.py ~352-389](../radar/camera.py).

#### Scheduling

Each camera has a single-thread ANPR pool. A job runs for a track only if no job is pending, it
has fewer than 8 reads, the box is at least 60×40 px, and `frames % anpr_every_n == 0` (default 3).
The crop is the vehicle box plus a 5 % margin. The camera thread is never blocked.

#### Two readers and fusion

1. **fast-alpr** (YOLOv9-t plate detector + CCT OCR `cct-s-v2`). Crops whose long side is under
   480 px are upscaled (bicubic). `conf = mean(char conf) · (0.5 + 0.5·det_conf)`.
2. **Latvian CRNN-CTC** (ONNX, CPU), used only when a trained model has been promoted in the
   registry. It reads the same plate box.
3. **`lvocr.fuse`** ([lvocr.py ~265-298](../radar/vision/lvocr.py)), where "valid" means the text
   parses as a Latvian plate without correction:

| Situation | Result |
|---|---|
| both texts equal | `1 − (1−c₁)(1−c₂)`, source `agree` |
| one reader only | `c` if valid, `0.5·c` if not |
| both present, exactly one valid | the valid one, `0.8·c` |
| both valid, different | higher confidence, `0.6·c` |
| both invalid | higher confidence, `0.5·c` |

Both raw reads are stored as `ocr_alternatives` in the evidence.

#### LV OCR model

- **Preprocessing:** greyscale; two-row plates (aspect < 2.0) are split into overlapping top
  (0-56 %) and bottom (44-100 %) halves, resized to 64×32 each and placed side by side, so a
  single-line CTC model reads top row then bottom row with no architecture change. Then resize to
  128×32 and standardise `(x − mean)/(std + 8)`. The model metadata stores a preprocessing version
  and charset; the loader refuses a mismatch.
- **Architecture (`crnn-m1`):** five Conv-BN-ReLU blocks. Pooling is 2×2 twice and then height
  only, which keeps T = 32 time steps for at most 10 characters. Then Dropout 0.1, a BiLSTM
  (hidden 112) and a linear layer to 37 classes (36 characters + CTC blank). About 539k
  parameters. Exported to ONNX opset 17.
- **Decoding:** a CTC prefix beam search in probability space (beam 8, top-5 classes per frame).
  It runs three times: unconstrained, and with two templates that allow letters only in the first
  `n` positions and digits after them (`standard` = 2 letters + 1-4 digits, `trailer` = 1 letter
  + 3-4 digits). The strict result wins if it equals the free text or
  `P_strict ≥ 0.05 · P_free`; otherwise the free result is kept, which lets personalised plates
  through. Confidence is the summed prefix probability `P(text|x)`. Per-character confidence comes
  from a Viterbi forced alignment.
- **Calibration:** after training, a temperature `T ∈ [0.5, 3.0]` is chosen by grid search to
  minimise CTC negative log-likelihood on a separate calibration set, and decoding uses
  `softmax(logits/T)`.

#### Grammar and multi-frame voting

`plates.parse` cleans the text (uppercase, Latvian diacritics folded) and coerces characters by
position: letters in the first two positions (`0→O`, `1→I`, `8→B`, …) and digits after them
(`O→0`, `I→1`, `S→5`, …). Then it matches the standard, trailer and personalised formats and
detects taxi (`TX`/`TQ`) and diplomatic (`CD`) plates.

`plates.vote` ([plates.py ~83-117](../radar/legal/plates.py)) combines all reads of a track:

```
w_i      = conf_i · (1.0 if valid else 0.4)
length   = argmax over lengths of Σ w_i
char[j]  = argmax over characters of Σ w_i         (per position)
conf     = mean(agree_j) · mean(min(w_i,1)) · (0.55 + 0.45·min(1, (n−1)/3)) · (1 if valid else 0.5)
```

A single read cannot exceed 0.55, which is below the 0.6 threshold for registry lookup and
enforcement, so **at least two agreeing frames** are required. Registry-based cases (no insurance,
no inspection) need 0.8, which takes about four agreeing reads at 0.9 each.

---

### 2.6 Vehicle attributes & ReID

**Problem.** The speed limit and fine depend on the vehicle category (a van vs a > 7.5 t truck),
which a COCO detector cannot tell apart. Registry data may be missing or belong to a cloned plate.

**Code:** [radar/vision/attributes.py](../radar/vision/attributes.py), [radar/vision/reid.py](../radar/vision/reid.py),
[radar/attr_hooks.py](../radar/attr_hooks.py), [radar/api_attributes.py](../radar/api_attributes.py).
Runs once per finished track with at least 5 frames.

#### Camera from the road homography

The road homography is enough to recover a full pinhole camera (K, R, t)
([attributes.py ~185-269](../radar/vision/attributes.py)). With `A = T·inv(H)` normalised and a
candidate normalised focal `fn`, let `m1 = [A₀:₂,₀/fn, A₂,₀]` and `m2 = [A₀:₂,₁/fn, A₂,₁]`. The
residuals are

```
r(fn) = [ cos∠(m1, m2),  ln(|m1| / |m2|) ]       # orthogonality and equal norm of r1, r2
```

They are minimised by a 1-D search over `ln fn ∈ [ln 0.2, ln 40]`: a 321-point grid, then three
101-point refinements. The focal's relative σ comes from the residual sensitivity, and the result
is rejected if the problem is ill-conditioned, the camera height is outside 0.3-300 m or the mean
reprojection error exceeds 3 % of the image size. A configured focal length is used instead when
one is set.

#### Multi-view 3-D silhouette fit

Up to 8 detector boxes per track (not touching the frame edge, ≥ 12×8 px) are fitted jointly
([attributes.py ~344-620](../radar/vision/attributes.py)):

- **Shape models:** "car" is two boxes (body up to 58 % of H, cabin over the middle), "van" a
  taller cabin, and everything else a single cuboid. If a car fit gives H > 1.85 m, the van shape
  is tried too and the lower cost wins.
- **Parameters:** `[L, W, H, cx₁, cy₁, …, cxₙ, cyₙ]`: dimensions plus one ground position per
  frame. The heading comes from the SVD of the ground track.
- **Residuals:** the min/max of the projected shape corners vs each detected box, divided by
  `σ_px = 1.5 + 0.025·max(w, h)`, plus three class-specific prior residuals `(θ − μ)/σ`.
- **Solver:** hand-written Levenberg-Marquardt (λ₀ = 1e-2, ÷3 on accept, ×4 on reject, ≤ 30
  iterations, bounds L 0.8-25, W 0.4-3.4, H 0.5-4.8 m). The finite-difference Jacobian exploits
  block sparsity: frame *i*'s residuals depend only on `(cxᵢ, cyᵢ)`, so one batched residual call
  with 5 perturbed vectors (L, W, H, all cx, all cy) gives all `3 + 2n` columns.

A single box confuses length with height. Several viewpoints along the track change the box
differently for L and for H, which can make length observable.

**Uncertainty budget per dimension:**

```
σ_total² = σ_cov² + σ_focal² + σ_boxbias² + (0.04·p)²
σ_cov    = sqrt(diag((JᵀJ)⁻¹)) · sqrt(max(1, χ²_red))
σ_focal  = |J⁺·Δr| when the focal is perturbed by +σ_rel
σ_boxbias: systematic box errors (top +4 % h, bottom +3 % h, sides +2.5 % w) propagated via J⁺
```

Detector biases are correlated across frames and do not average out, so they are propagated
explicitly. A dimension counts as **measured** only if `σ_total < 0.5 × prior σ` and it is not at
a bound. Unmeasured dimensions do not affect any decision.

#### EU category, body type and the "in dubio pro reo" decision table

- **Category** (naive Bayes over L, M1, N1, M2/M3, N2, N3, N+O): a prior, plus the COCO class votes
  through a likelihood table, plus each measured dimension through a robust mixture
  `0.97·N(v; μ_c, sqrt(s_c² + σ²)) + 0.03·Uniform`. The uniform part stops one outlier dimension
  from dominating.
- **Body type:** 12 types weighted by category, optionally fused with an ONNX classifier (none
  ships with the repo).
- **Enforcement class** ([attributes.py ~701-737](../radar/vision/attributes.py)): attributes may
  make the class *stricter* (heavier) only when `P(heavy) ≥ 0.90` and the dimensions are measured.
  A COCO truck/bus whose measured size gives `P(heavy) < 0.5` is downgraded to car
  (`doubt_lenient`). The fine class "truck" also needs `P(> 7.5 t) ≥ 0.90`.

#### Colour

Deterministic k-means (no RNG, farthest-point seeding) in CIE Lab on a geometrically masked crop,
with pure-numpy colour conversions ([attributes.py ~835-1079](../radar/vision/attributes.py)).
The asphalt next to the vehicle is used as a grey reference for white balance. Clusters that look
like glass or glare are penalised. The result is the nearest of 47 prototypes over 12 colour names.
Infrared/monochrome scenes and most night scenes return "undeterminable".

#### ReID and cloned-plate detection

- **Embedding** ([reid.py](../radar/vision/reid.py)): an ImageNet-pretrained MobileNetV3-small or
  ResNet18 trunk with GeM pooling (p = 3) and horizontal-flip TTA, or a fallback of HSV histograms
  (3 bands) and HOG (1980-d in total). Each vector is tagged with its kind, so vectors from different
  spaces are never compared. Embedding runs on a background worker with a bounded queue.
- **Clone check:** sightings of the same HMAC plate pseudonym in the last 24 h (both reads at
  ≥ 0.85) are compared. An alert is raised only on physical or high-confidence contradictions:
  - *impossible travel*: haversine distance ≥ 1 km and implied speed > 250 km/h, with a 2 s clock
    tolerance;
  - a *category-group conflict* with both dimension sets measured and confidence ≥ 0.85;
  - a *colour conflict*, but only if appearance cosine similarity is also below 0.35.

  Alerts are hints only (`hint_only = true`), deduplicated per plate for 6 h.
- **Fleet self-check:** the median measured size of confident M1 cars is compared with reference
  values (4.45 × 1.92 × 1.55 m). A bias above 10 % in length or 7 % in width/height flags a
  probably mis-calibrated camera.

---

### 2.7 Rules & legal engine

**Code:** [radar/camera.py](../radar/camera.py) (per-frame rules, `_finalize`),
[radar/legal/law.py](../radar/legal/law.py), [config/legal_lv.yaml](../config/legal_lv.yaml),
[radar/engine.py](../radar/engine.py).

#### Per-frame rules

Per-frame rules only queue `Candidate`s on the track. Cases are emitted at finalisation, so each
case carries one voted plate.

| Rule | Algorithm (key constants) |
|---|---|
| Red light | Signal state from a fixed cycle or from an HSV ROI classifier (bright pixels V > 150, S > 90; hue bins red/yellow/green; winner > 30 %). Stop-line crossing is a sign change of `side_of_line` relative to an approach point. Fires if red for ≥ 0.5 s. |
| Bus lane | Time accumulated inside a `bus` lane during its schedule (`HH:MM-HH:MM`, optional weekdays) by a class that is not allowed. Case at ≥ 2.0 s unless the plate kind is allowed (taxi). |
| Wrong way | Image-space motion over ≥ 8 samples, displacement > 3 % of frame height, `cos(motion, lane direction) < −0.5` for > 1 s. Also raises a critical alert. No calibration needed. |
| Stopped / no-stopping | Not moving = latest speed ≤ 3 km/h (or a small image displacement without calibration). Stationary > `max_dwell_s` (60 s) inside a no-stopping polygon gives a case; > 20 s in a lane gives an alert. |
| Following distance | `gap = projected distance − vehicle length`, `headway = gap / v`. **Currently cannot fire**, see [Known limitations](#4-known-limitations). |

#### Track finalisation

`_finalize` runs in the camera thread for tracks with ≥ 5 frames
([camera.py ~533-708](../radar/camera.py)):

1. attributes → `limit_class`, `fine_class`;
2. `plates.vote`; registry lookup if the plate is valid with confidence ≥ 0.6;
3. speed limit and consistency flags. If the registry class contradicts the video class, the
   camera flags a possible clone, raises an alert, applies the **most favourable** of the
   candidate limits and discards the registry mass;
4. regression speed and loop cross-check;
5. statistics and the passage log (HMAC pseudonym, 24 h retention), metrology log;
6. cases in order: speeding, section speeding, queued per-frame candidates, bus lane,
   no insurance / no inspection.

Deduplication: an in-memory 120 s window per camera, then a DB check. OCTA/inspection cases are
emitted once per 24 h across all cameras; other types once per 300 s per camera, matching plates
that are equal or, for plates of 5+ characters, within Levenshtein distance 1 (`near_plate`).

#### Law engine

- **Speed limits** (CSN 101-103): base limits by zone type (residential 20, urban 50, rural 90 /
  80 gravel, motorway 120 / winter 110 for cars, 90 for heavy). Winter is the 1 December - end of
  February window. `vehicle_category` uses class, mass (> 7500 kg = heavy) and towing; unknown
  truck mass follows `unknown_mass_policy`. Camera zone overrides (`posted`, `seasonal`,
  `posted_heavy`) are applied on top.
- **Sanctions** ([law.py ~271-370](../radar/legal/law.py)): versioned YAML bands
  (11-20, 21-30, … 71+ km/h) for light/heavy × urban/rural, each with fine range, penalty points,
  optional ban and a CSL article reference. Camera offences use **owner liability** (CSL 43.6):
  the applied fine is the band minimum, with no penalty points. Other offences (red light, bus
  lane, wrong way, no insurance, no inspection, …) come from `other_fines`.
- **Provenance:** every row in `legal_lv.yaml` has a `verified` level and sources.
  `verification_summary()` exposes the coverage, and an unverified sanction adds the flag
  `sanction_unverified` to the case.
- **Registry-based cases** require plate confidence ≥ 0.8, no clone flag and an *explicit*
  `valid: false` from the registry. Missing data or an error never becomes a negative finding.

---

### 2.8 Evidence integrity & privacy

**Code:** [radar/evidence.py](../radar/evidence.py), [radar/engine.py](../radar/engine.py),
[radar/api_legal.py](../radar/api_legal.py), [radar/server.py](../radar/server.py),
[radar/storage.py](../radar/storage.py).

#### Evidence package and hash chain

`Services.create_violation` runs on a single-thread executor and holds a lock around
"read last hash → build package → insert", so the chain stays strictly ordered
([engine.py ~105, 187-203](../radar/engine.py)). `build_package`
([evidence.py ~215-259](../radar/evidence.py)):

```
files          = overview.jpg, vehicle.jpg, plate.jpg, [entry.jpg], clip.(mp4|webm)
manifest       = {uid, created_utc, device_id, record, files: {name: sha256}, prev_record_hash,
                  calibration, software, metrology}
manifest_hash  = SHA256(json.dumps(manifest, sort_keys=True))
record_hash    = SHA256(prev_record_hash_hex + manifest_hash_hex)     # genesis: "0"·64
signature      = HMAC-SHA256(device key, record_hash)
```

- `calibration` is a fingerprint of the camera's calibration and geometry config.
- `software` is a SHA-256 over every `radar/**/*.py` file plus the model weight hashes.
- `metrology` is the camera's latest field-test result.

Each signed record is therefore bound to the code, models and calibration that produced it.

#### Verification

`verify_violation` checks the manifest hash against the database, every file hash, that the
database fields equal the signed record, the chain link, the recomputed record hash and the HMAC
(constant-time compare). The review endpoint re-runs it before *approve* or *send* and returns 409
on failure. `verify_chain` walks the whole table. The PDF carries a QR code with the first 80 bits
of `record_hash` as a short verification code. An optional public endpoint, rate-limited to 20
requests per minute per IP, confirms integrity without exposing case details.

#### PDF and review workflow

- **PDF:** a Latvian protocol built with ReportLab. Sections: time, vehicle, the speed derivation
  in words, legal basis and fine, images (only files listed in the signed manifest), calibration,
  code and model hashes, metrology, hashes, and reviewers.
- **Roles:** operator < supervisor = auditor < admin; auditors are read-only.
- **Passwords:** PBKDF2-SHA256 with 200,000 iterations. Sessions are 12 h, sent in an httponly
  SameSite=Strict cookie, with an Origin check on mutations. Login throttling blocks after 10
  failures per IP and user, or 50 per IP, within 15 minutes.
- **Four-eyes:** cases with an applied fine ≥ €300 need two different approvers. Correcting the
  plate resets earlier approvals. Every action is audited.

#### Privacy

- **Pseudonyms:** passages, section matching, metrology and the integration log store plates as
  `HMAC-SHA256(pseudonym key, plate)`.
- **Retention:** a housekeeping thread runs every 60 s. Passages are deleted after 24 h (2 h at
  section entries). Rejected cases are purged after 30 days, keeping only the chain hashes and
  minimal fields. Alerts are kept 30 days, metrology passages 72 h, the integration log 730 days.
- **Blurring:** in overview images, persons, bicycles and a fixed lower-central region of every
  *other* vehicle's box are pixelated (1/12 downscale).
- **Training data:** collected frames get face/person blurring, and exported datasets are deleted
  when the job ends.

---

### 2.9 Metrology

**Problem.** Show, against an independent reference, that the speeds the system *charges* are
never higher than the true speed.

**Code:** [radar/metrology.py](../radar/metrology.py), [radar/api_metrology.py](../radar/api_metrology.py).

1. **Session:** a supervisor opens a field test per camera (reference device, operator,
   conditions, clock offset, match window). While it is open, every measured passage is logged
   with speed, σ, method, validity, lane and plate pseudonym.
2. **Reference runs:** entered as JSON or CSV. The CSV importer sniffs the delimiter, accepts
   LV/EN/RU headers and decimal commas, and parses epoch, ISO or `dd.mm.yyyy` timestamps.
3. **Matching** ([metrology.py ~253-299](../radar/metrology.py)): candidates are passages within
   the match window (default 2 s) after the clock offset. A lane or plate mismatch excludes a
   candidate. A run is marked *ambiguous* and excluded if its two nearest candidates are less
   than 1 s apart and the nearest is not a plate match. Assignment is greedy one-to-one, plate
   matches first.
4. **Statistics:** for each pair, `err = measured − reference`. The module reports mean, SD, max
   |err|, RMSE, and a Student-t 95 % CI of the mean bias (t table interpolated in 1/df).
   `overcharge = chargeable_speed(measured, σ) > reference`.
5. **Acceptance:** n ≥ 30, match rate ≥ 90 %, 100 % of runs within tolerance (3 km/h ≤ 100,
   3 % above), |mean bias| ≤ 1 km/h, **zero overcharges**.
6. **Protocol:** `protocol.json` and a PDF (error vs reference plot, run table), bound together by
   `HMAC(key, id ‖ sha256(json) ‖ sha256(pdf))`. The latest result is cited in every evidence
   manifest. A speed case from a camera without a valid protocol is flagged
   `metrology_not_valid`.

This is an internal field comparison, not LNMC type approval.

---

### 2.10 Self-improving training loop

**Code:** [radar/training/](../radar/training/) (`collector.py`, `dataset.py`, `relabel.py`,
`synth.py`, `ocr_train.py`, `det_train.py`, `evaluate.py`, `registry.py`, `jobs.py`).

```
live cameras ──offer_frame / offer_plate──▶ collector (off-thread: pHash dedup, blur, write)
      ▲                                              │
      │                                      SQLite labelling queue ◀── teacher relabel (yolo11l @1280 + TTA)
 hot swap (REGISTRY.version)                         │
      │                                      export (time-block split, ambiguity masking)
 registry: promote only if better on the same eval_hash ◀── evaluate ◀── train (subprocess jobs)
```

#### Collection (active learning)

`offer_frame` runs on the camera thread and only enqueues. Hardness is
`s = 1 − Π(1 − p_i)` over these triggers:

- ambiguous detections (confidence 0.25-0.55);
- class flips inside a track;
- rare classes;
- night (luma < 55).

A routine frame is taken every 10 s per camera; hard frames (s ≥ 0.45) at most every 2 s. A writer
thread drops near-duplicates with a 64-bit DCT perceptual hash (Hamming ≤ 6, or ≤ 2 for very hard
frames), blurs people, and stores the image with pseudo-labels and a priority. Quota and retention
(20 GB; 30 days unverified, 365 days verified) are enforced off-thread.

Plate crops are offered once per track at finalisation. A pseudo-label is trusted (confidence
boosted) only when the single best read agrees with the multi-frame vote; otherwise its
confidence is halved.

#### Leak-resistant split and labelling

- **Split** ([dataset.py ~71-83](../radar/training/dataset.py)): time is cut into 600 s blocks.
  A block is validation if `(block + phase(group)) % 5 == 0`, where the phase is a hash of the
  camera group, so validation covers all hours of the day. Validation items within 5 s of a block
  edge are marked `gap` and never exported. Adjacent near-identical frames therefore never land on
  both sides.
- **Labelling queue:** items are locked to a user for 300 s. Validation items come first until
  there are 50 verified ones, then items are ordered by priority. Every action is logged.
- **Export:** in *training* images, pseudo-boxes below the confidence threshold are painted grey
  (114). They are neither positives nor false negatives.
- **Teacher relabelling:** a larger model (yolo11l, imgsz 1280, TTA) re-predicts unverified frames.
  It keeps the original student boxes and raises labelling priority where the two disagree.

#### OCR training

- **Synthetic plates** ([synth.py](../radar/training/synth.py)): a procedural Latvian plate
  renderer (EU band with 12 stars, taxi/diplomatic/trailer/old/personalised formats, two-row
  layouts) with a long degradation chain: perspective, IR night, glare, dirt, rain, motion and
  defocus blur, noise and JPEG. A pool of 150k images is generated in seeded chunks and cached,
  so it can be resumed and reproduced.
- **Training** ([ocr_train.py](../radar/training/ocr_train.py)): CTC loss, AdamW + OneCycle, fp16
  on CUDA, GPU augmentation, up to 25 % real pseudo-labelled crops per batch. On CUDA
  out-of-memory the batch is halved and the step retried.
- **Release checks:** temperature calibration, ONNX export, and a torch-vs-ONNX parity check
  (max |diff| ≤ 1e-2) that fails the job.

#### Detector training

`det_train.py` fine-tunes YOLO (vehicles from the active model; plates from `yolo11n.pt`, with
optional synthetic plates composited into real crops with brightness and sharpness matching).
CUDA OOM halves the batch and retries. Plate detectors are scored by a custom AP implementation
(Ultralytics-style interpolation) so that the YOLO candidate and the built-in fast-alpr detector
are measured the same way.

#### Model registry and promotion rule

[registry.py](../radar/training/registry.py):

- Metrics are stored per `eval_hash`, a hash of the exact held-out set. Promotion compares the
  candidate and the active model **only on the same `eval_hash`**, and requires
  `cand − active ≥ 0.002` on the primary metric (`map50_95` for detectors, `seq_acc` for OCR).
  A missing or non-finite value on either side fails closed.
- Detectors are auto-promoted only when the validation set is human-verified (≥ 50 items), because
  comparing on pseudo-labels the active model produced is circular. A forced promotion needs a
  written reason and is audited.
- Rollback keeps a history of 20 models. Writes go through an `O_EXCL` lock file and an atomic
  fsync + `os.replace`. A corrupt registry file is never overwritten.
- Consumers poll `REGISTRY.version` (every 2 s or per frame) and hot-swap.

#### Jobs

Each job is a subprocess with JSON progress files. At most one GPU job runs at a time, guarded by
a lock whose holder is checked by PID **and** process create time (protection against PID reuse).
On Windows jobs run at below-normal priority so they do not starve live cameras. Cancellation is a
flag file, with a process-tree kill after 45 s. Dataset exports are deleted on finish or crash.

---

### 2.11 Integrations

**Code:** [radar/integrations.py](../radar/integrations.py), [docs/INTEGRATIONS_LV.md](INTEGRATIONS_LV.md).

- **Adapters:** CSDD vehicles, OCTA (LTAB), inspection, wanted vehicles, EUCARIS and e-adrese.
  Each one is `mock | http | disabled`; the shipped default is `mock`.
- **Transport:** httpx with TLS ≥ 1.2, optional mTLS client certificates, no redirects and
  HTTPS-only URLs. Secrets come from environment variables or files.
  Auth: bearer or OAuth2 client credentials, with the token cached until `expires_in − 60 s` and
  one refresh on 401.
- **Resilience** ([integrations.py ~190-448](../radar/integrations.py)):
  - exponential backoff `min(max, base·2^(n−1)) · U(0.5, 1.0)` with a `Retry-After` floor and a
    per-call deadline budget (6 s);
  - a three-state circuit breaker (opens after 5 consecutive failures, one half-open probe after
    30 s);
  - per-adapter LRU caches with TTLs (3600 s, 300 s for "not found"; errors are not cached).
- **Fail-safe semantics:** a registry error, timeout or 404 never becomes "no insurance". The
  OCTA and inspection adapters require an explicit boolean in the answer.
- **Accountability:** every non-cached query is logged asynchronously with purpose, legal basis,
  case id, user, outcome and latency against an HMAC-pseudonymised subject (GDPR Art. 30). The log
  can be searched by plate without storing plates.
- **Delivery:** `Notifier` sends approved decisions to e-adrese (mock by default). Violation and
  alert events are published on an in-process `EventBus` (WebSocket to the console) and POSTed to
  configured webhook URLs on daemon threads (3 s timeout).

---

## 3. Engineering highlights

- **One-way clock synchronisation for evidence-grade timing.** `ClockMapper` combines per-second
  minimum-offset bucketing, iterative one-sided MAD rejection with a support-line drift fit,
  500 ppm slew limiting, jump detection and strictly monotonic output. It is tested under 80 ppm
  drift and network-delay spikes of 150-600 ms
  ([pushhub.py](../radar/pushhub.py), [tests/test_sources.py](../tests/test_sources.py)).
- **Timing fitness as a first-class property.** Every source declares `timing` and
  `speed_grade`; FFmpeg streams downgrade themselves after 30 bad PTS; warm-up frames are withheld;
  and the speeding rule checks the flag
  ([sources.py](../radar/sources.py), [camera.py](../radar/camera.py)).
- **Uncertainty carried through to the legal decision.** Per-axis OLS standard errors (delta
  method) plus pixel quantisation, robust aggregation, seven plausibility flags, and then
  `floor(v − tolerance − 2σ)`. A synthetic test checks that the chargeable speed never exceeds the
  truth, and the metrology module checks the same property against a reference device
  ([geometry.py](../radar/vision/geometry.py), [law.py](../radar/legal/law.py),
  [metrology.py](../radar/metrology.py)).
- **Four calibration solvers sharing one Monte-Carlo and grading pipeline**, including a
  hand-written Levenberg-Marquardt pinhole fit and automatic calibration from vehicle trajectories,
  LSD vanishing points and the 0.520 m EU plate width ([calibration.py](../radar/calibration.py)).
- **Speed fines bound to an exact homography.** A SHA-256 fingerprint of the verified `H` is
  checked on the hot path, so any recalibration stops speeding cases until a new physical check
  passes; calibration history is a hash chain ([autosetup.py](../radar/autosetup.py)).
- **Multi-view 3-D vehicle sizing from a road homography alone**: focal self-calibration from
  Zhang constraints, a block-sparse Levenberg-Marquardt silhouette fit, and an uncertainty budget
  that keeps prior-dominated dimensions out of every decision
  ([attributes.py](../radar/vision/attributes.py)).
- **Grammar-constrained CTC beam search** with an explicit prior margin, Viterbi per-character
  confidence, a two-row-plate trick in preprocessing, temperature calibration and an ONNX parity
  gate ([lvocr.py](../radar/vision/lvocr.py), [ocr_train.py](../radar/training/ocr_train.py)).
- **Tamper-evident evidence.** Per-file SHA-256 hashes, a manifest hash chain and an HMAC bind
  each case to the code hash, model hashes, calibration and metrology. Records are written by a
  single serialised writer, and integrity is re-verified before approval and sending
  ([evidence.py](../radar/evidence.py), [engine.py](../radar/engine.py)).
- **A training loop that cannot promote a model on biased evidence.** Leak-resistant time-block
  splits, masked ambiguous boxes, comparison only on the same `eval_hash`, fail-closed metrics,
  and a human-verified validation requirement for detectors
  ([dataset.py](../radar/training/dataset.py), [registry.py](../radar/training/registry.py)).
- **Production-style integration plumbing.** Jittered backoff with a deadline budget, a circuit
  breaker, TTL caches, OAuth2/mTLS, fail-safe registry semantics and a purpose-of-processing log
  ([integrations.py](../radar/integrations.py)).

---

## 4. Known limitations

**Status and scope**

- Not a type-approved measuring instrument. The metrology module is an internal field comparison;
  type approval and verification by LNMC would be needed before real use.
- Registry and delivery adapters default to `mock`. `MockRegistry` derives make, model, mass,
  insurance and inspection status from a hash of the plate, so in the demo OCTA/inspection cases,
  wanted alerts and registry-mismatch flags come from **synthetic data**. The HTTP adapters target
  assumed API paths and have not been run against a real agency.
- No fine amount is legally verified: every `speeding_fines` and `other_fines` row is
  `verified: false` (sourced from a secondary site). Every case with a sanction therefore carries
  `sanction_unverified`, and `review.auto_approve` can never trigger with the shipped config.
- No trained Latvian OCR or custom plate detector ships with the repository. Until one is trained
  on a GPU and promoted, only fast-alpr reads plates. No accuracy figures on real footage are
  recorded in the repo.
- The test suite has 233 test functions (some parametrized). The geometry, calibration and
  attribute tests use synthetic data generated from the same projection models they test. There is
  no benchmark on real footage with ground truth.

**Known bugs**

- **Following-distance rule cannot fire.** `_process` sets `tr.prev_t = t` inside the detection
  loop ([camera.py ~331](../radar/camera.py)) before `_check_headways` computes
  `dt = t − follower.prev_t` (~506), so `dt` is always 0. The demo camera enables `safe_distance`.
- **Trailer plates parse as standard plates.** `plates.parse` tries the 2-letter pattern first and
  coerces position 1 to a letter, so `A123` becomes `AI23` (standard, corrected). Only trailers
  whose first digit is 3 or 9 parse correctly. This also skews the synthetic generator and the LV
  OCR's trailer template ([plates.py ~59-68](../radar/legal/plates.py)).
- A **loop-only speed** (no calibration) keeps `valid=True` and skips the plausibility checks, and
  its σ reflects only nominal frame quantisation. In loop mode the PDF's recomputed uncertainty
  statement can differ from the recorded chargeable speed.

**Measurement model**

- The homography assumes a flat road, and the box bottom-centre is used as the contact point. On
  an oblique 3-D vehicle that point slides along the body as the viewpoint changes. Both speed
  methods share this point, so they are not fully independent.
- All solvers assume the principal point at the centre, square pixels and no lens distortion.
- The σ model ignores x/y covariance and the correlation between overlapping windows.
- `Kinematics.hist` is capped at 400 samples, while `estimates` is unbounded.
- Tracks are finalised only when a later frame shows them missing. Open tracks are lost at end of
  file, on worker stop and on a model hot swap.
- Phone timestamps depend on the browser's `requestVideoFrameCallback` support, and nothing records
  which fallback was used. USB timestamps are taken after `grab()`, not at exposure.
- Section speed uses the wall time at finalisation, not frame time.
- Finalisation, including the registry lookup, runs synchronously in the camera thread.

**Calibration and enforcement lock**

- The enforcement lock gates only **speeding**. Other rules depend only on their rule flags. The
  7-day validity of a verification is checked only when switching mode, not on the hot path.
  Legacy cameras without a `mode` key bypass the lock.
- The verification and its `homography_sha` live in the mutable camera YAML. It is a
  change-detection binding, not a signature.
- With car-width scale, auto-calibration confidence is always "low", and quick-setup `auto`
  versions store no inputs, so they cannot be re-solved from the record.

**Training and ReID**

- OCR checkpoint selection and promotion both use the same (mostly synthetic) LV evaluation set,
  and OCR auto-promotion is not gated on human-verified data. This favours the in-house OCR over
  fast-alpr in-distribution.
- The synthetic renderer depends on Windows fonts (Bahnschrift); on Linux it falls back to DejaVu,
  which changes both the data and the evaluation-set hash.
- ReID uses generic ImageNet backbones with hand-set thresholds and no retrieval evaluation. All
  attribute probability tables (priors, likelihoods, size models) are hand-specified, not fitted.

**Security and privacy**

- Evidence signatures are symmetric HMAC with an unencrypted key file: there is no qualified
  e-seal, no RFC 3161 timestamp and no external anchoring of the chain head, so truncating the
  newest records is not detectable. The PDF is regenerated on demand and registry details printed
  in it are not part of the signed record.
- Bystander-plate blurring uses a fixed region of each box rather than plate detection, and the
  offending vehicle's occupants are not blurred. Approved and sent cases and the audit log are
  kept indefinitely.
- Login throttling, ingest lockout and rate limits are in-process memory. The go2rtc installer
  always picks the `linux_amd64` binary on non-Windows platforms.

---

## 5. Adapting the pipeline to other domains

The module boundaries separate generic video-measurement infrastructure from the road- and
Latvia-specific parts. A port to another domain (for example, conveyor or rail monitoring, port or
yard logistics, or traffic enforcement in another country) would keep the first group and replace
the second.

**Domain-agnostic (reusable as is or with configuration)**

| Part | Modules | What it provides |
|---|---|---|
| Video acquisition & timing | `sources.py`, `pushhub.py`, `onvif.py`, `go2rtc.py`, `nest.py`, `tls.py`, `wincap.py` | 13 source types, capture-clock timestamps, `speed_grade` timing classes, reconnects, secret masking |
| Tracking | `vision/models.py` (`VehicleTracker`) | YOLO + ByteTrack with per-camera state; the class list is a parameter |
| Planar geometry & calibration | `vision/geometry.py`, `calibration.py`, `calib_hooks.py` | Homography, Monte-Carlo uncertainty, grading, versioned hash-chained calibrations. Valid for any planar surface. The auto solver's metric scale (plate and car width) is road-specific. |
| Kinematics | `vision/geometry.py` (`Kinematics`, `LineTimer`) | Windowed regression speed with σ, plausibility flags, two-line timing |
| Evidence & integrity | `evidence.py`, `engine.py` (`Services`), `storage.py` | Hash-chained, HMAC-signed packages, verification, review workflow, roles, audit, retention |
| Training loop | `training/collector.py`, `dataset.py`, `relabel.py`, `det_train.py`, `evaluate.py`, `registry.py`, `jobs.py` | Hard-example mining, leak-resistant splits, labelling queue, teacher relabelling, YOLO fine-tuning, registry with same-set promotion and hot swap |
| Integration plumbing | `integrations.py` (`HttpTransport`, retry, `CircuitBreaker`, `TTLCache`, `ProcessingLog`) | Resilient, accountable calls to external registries |
| Metrology | `metrology.py` | Matching against a reference device and acceptance statistics (tolerance parameters are configurable) |

**Domain-specific (must be replaced)**

| Part | Where | What a new domain supplies |
|---|---|---|
| Detector classes | `vision/models.py` (COCO class map, `VEHICLES`), `camera.py` | Object classes and trained weights (the training loop can produce them) |
| Identifier recognition | `vision/lvocr.py` (charset, `TEMPLATES`), `legal/plates.py` (grammar, coercion tables), `training/synth.py` | Charset, format grammar and a synthetic renderer for the new identifier (another country's plates, container codes, wagon numbers) |
| Rules | `camera.py` (`_rules_on_frame`, `_finalize`) | The events to detect. Rules are currently methods on `CameraWorker` rather than plug-ins, so this is the largest change. |
| Legal / policy config | `legal/law.py`, `config/legal_lv.yaml` | Limits, tolerances, sanction tables and liability rules. `chargeable_speed` and the YAML provenance pattern can be kept. |
| Attributes | `vision/attributes.py` | Size priors, category tables and shape models are vehicle-specific. The camera-from-homography and LM fitting code is generic. |
| Registry adapters | `integrations.py` (`CsddVehicleRegistry`, `OctaRegistry`, `InspectionRegistry`, …) | Concrete endpoints and schemas; the transport underneath is reusable |
| Evidence PDF and quick setup | `evidence.py` (`render_pdf`), `autosetup.py` (OSM lookup, enforcement lock) | Document wording and layout; site lookup and the verification checks |
