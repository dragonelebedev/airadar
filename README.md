# AI RADAR Latvija

**English** · [Русский](README.ru.md)

AI RADAR turns **cameras that are already installed** into speed meters, automatic number-plate
recognition (ANPR) and traffic-violation detectors. It runs on a single GPU workstation or edge
server and accepts almost any video source: IP cameras (RTSP/ONVIF), Google Nest, USB cameras,
a smartphone, a window or screen on the PC, or a video file.

The rules, fines, evidence format and privacy model are built around **Latvian law and public-sector
processes** (CSDD, Valsts policija, e-adrese, GDPR/VDAR). The operator console is available in
Latvian, Russian and English.

> **Status: working prototype (v2).** Detection, tracking, speed measurement, ANPR with a trained
> Latvian OCR, vehicle attributes, evidence packages, metrology checks, quick setup, on-site model
> training, audit log and 250+ tests all work. Integrations with state registries are **mock
> adapters** — real ones require agreements with the agencies (see [Path to production](#path-to-production)).
>
> This is **not** a type-approved measuring instrument. Do not use it to issue real fines.
>
> Independent personal project. It is **not** affiliated with or endorsed by Valsts policija, CSDD or any other Latvian authority; agency names describe the intended integration targets only.

For a technical deep-dive into the algorithms (timing, calibration, speed, ANPR, evidence, training loop), see [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md).

---

## Why this exists

Latvia's current enforcement network is roughly 100 fixed speed cameras and 33 average-speed
sections, and every point needs its own expensive radar or lidar. Meanwhile thousands of ordinary
cameras already watch the roads. AI RADAR explores how far software alone can go:

| | Today (dedicated radar) | AI RADAR |
|---|---|---|
| Hardware | A radar/lidar unit per location | Any existing camera + a GPU server |
| Violations | Speed, average speed, partly insurance/inspection | Speed, section speed, red light, bus lane, wrong way, following distance, no-stopping, missing OCTA insurance, missing roadworthiness test |
| Live alerts | — | Stopped vehicle, pedestrian on motorway, wrong-way driver, wanted vehicle, **cloned plate** (registry mismatch in class/colour/size, or "impossible travel" between cameras via ReID) |
| Plate reading | — | Two independent readers (fast-alpr + a custom Latvian OCR), multi-frame voting, Latvian plate grammar |
| Speed measurement | One sensor | Trajectory regression on a road-plane homography **and** virtual loops, cross-checked |
| False-fine protection | Device tolerance | Device tolerance **minus 2σ**, plausibility checks; sources with unreliable frame timing (screen, MJPEG, snapshots) never produce speed fines |
| Evidence | Photo | Photos, crops, video clip, Latvian PDF with QR authenticity check, SHA-256 manifest, hash chain, HMAC signature, calibration version |
| Privacy | — | HMAC pseudonyms, retention-based deletion, face and bystander-plate blurring, access log, ready-made DPIA |
| Decision | Automatic | Always a human; four-eyes approval above €300; read-only auditor role |
| Self-improvement | — | Collects hard frames from live cameras, operator labels them, models retrain and are promoted only if they beat the current one on the same validation set |

---

## Features

- **Video sources** — RTSP/ONVIF (with network discovery and URL templates for Hikvision, Dahua,
  Axis, Reolink and others), HTTP/HLS/MJPEG, USB/capture cards, Google Nest (SDM API, WebRTC via
  bundled go2rtc), phone camera over HTTPS via QR code, desktop window/screen capture, video files.
- **Perception** — YOLO11 + ByteTrack for vehicles and pedestrians, hot-swappable models.
- **Speed** — homography calibration, kinematic regression with uncertainty, virtual loops.
- **ANPR** — fast-alpr plus a Latvian OCR (ONNX) trained on synthetic LV plates.
- **Vehicle attributes** — size, EU category (M1/N1/N2/N3/M2-M3/L), body type, colour; ReID.
- **Calibration studio** — point, lane, vanishing-point and automatic methods, quality metrics,
  versioned history with hashes, control-drive verification.
- **Quick setup** — place the camera on a map, the road and its speed limit are pulled from
  OpenStreetMap, the system self-calibrates from traffic and the EU plate size (0.520 m).
- **Legal engine** — limits and fines in [`config/legal_lv.yaml`](config/legal_lv.yaml) with
  references to likumi.lv; owner liability; tolerance and rounding rules.
- **Evidence & review** — case queue, PDF protocol, tamper-evident storage, roles
  `operator` / `supervisor` / `auditor` / `admin`.
- **Metrology** — field-test module comparing against a reference device or GPS drive, PDF protocol.
- **Training** — data collection, labelling UI, synthetic plates, OCR/YOLO training, model registry
  with one-click rollback.
- **Integrations** — registry adapters with mTLS/OAuth2, retries and circuit breaker; e-adrese;
  webhooks for VMS (Milestone, Genetec). See [`docs/INTEGRATIONS_LV.md`](docs/INTEGRATIONS_LV.md).

---

## Requirements

- Python **3.11+**
- An NVIDIA GPU is strongly recommended (CPU works, but slowly). The demo ran on a laptop RTX 5060:
  ~11 fps on 4K and ~5 fps on 1080p at the same time.
- Windows 10/11 is the primary target (`start.bat`); Linux and macOS work with manual setup.
- Internet access on first run to download model weights (YOLO11, fast-alpr, optional ReID/go2rtc).

## Quick start

### Windows

```bat
start.bat
```

On first run this creates a virtual environment in `%USERPROFILE%\.venvs\airadar`, installs
PyTorch (CUDA 12.8) and the dependencies, opens http://localhost:8080 and starts the server.
If `requirements.txt` changes, dependencies are updated automatically on the next start.

### Linux / macOS

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install --upgrade pip
# Pick the PyTorch build for your hardware: https://pytorch.org/get-started/locally/
pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128
pip install -r requirements.txt
python run.py            # options: --host 0.0.0.0 --port 8080 --https-port 8443 (0 = off)
```

### First login

- The console is at **http://localhost:8080**. A second HTTPS server on **https://&lt;PC-IP&gt;:8443**
  serves the phone-camera page (self-signed certificate).
- On first start an `admin` user is created. Its random password is written to
  `<data dir>/INITIAL_ADMIN_PASSWORD.txt`. **Log in, change the password and delete that file.**

### Where data lives

Database (SQLite), evidence, signing keys, datasets and models are stored in the directory set by
`AIRADAR_DATA` (default `./data`). If the project sits inside OneDrive, `%USERPROFILE%\AIRadarData`
is used automatically — file sync can corrupt SQLite. The `data/` folder is git-ignored; never
commit it, it contains the device's private keys.

### Demo cameras

`config/cameras/demo_a1.yaml` and `demo_riga.yaml` expect videos in `data/demo/`
(`traffic_4k.mp4`, `plates.mp4`). The videos are **not** shipped with the repository. Put any
road-traffic clip there, or set `enabled: false` in those files.

---

## Connect a camera in 3 steps

1. **Camera.** *Kameras → Pievienot kameru*, choose the type. For popular brands only IP, login and
   password are needed — the stream URL is filled in automatically.
2. **Location.** *Ātrā iestatīšana* (quick setup): drop the camera on the map and point the arrow
   where it looks. The road, its type and speed limit come from OpenStreetMap — you only confirm.
   The system then watches traffic for a few minutes, finds lanes, direction and the best
   measurement zone, and shows a green / yellow / red quality grade with an explanation.
3. **Mode.**
   - **Monitoring** works immediately: statistics and alerts, no fines.
   - **Enforcement** stays locked until one verification passes: a tape-measured control distance
     (≤ 2 % error) or a GPS control drive (within device tolerance: 3 km/h up to 100 km/h, 3 % above).
     Any recalibration re-locks it.

Experts can open the full calibration studio with *Kalibrēt* directly on the live image.

---

## Configuration

| File | Purpose |
|---|---|
| [`config/system.yaml`](config/system.yaml) | Device ID, model, GPU, ports, ANPR thresholds, privacy retention, review rules, integrations |
| `config/cameras/*.yaml` | One file per camera: source, location, speed zone, calibration, lanes, enabled rules |
| [`config/legal_lv.yaml`](config/legal_lv.yaml) | Speed limits, fines and penalty points with legal references |

**Secrets never go into YAML.** Registry tokens, OAuth client secrets and key passwords are read
from environment variables or files (`token_env`, `client_secret_env`, `key_password_file`, …).
Camera passwords are masked in the UI and API. Cameras added through the UI are saved to
`config/cameras/<id>.yaml` (or `$AIRADAR_CONFIG/cameras/`) and may contain stream credentials, so
`.gitignore` excludes everything there except the `demo_*.yaml` files.

---

## Architecture

How each part works and which algorithms it uses is described in [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md).

```
Sources (sources.py): RTSP/ONVIF · HTTP/HLS/MJPEG · USB · Nest (SDM API, go2rtc) · phone (WSS 8443) · window/screen · file
        │  frame time = capture time (PTS / phone clock), not arrival time
        ▼
CameraWorker (one thread per camera)
  ├─ YOLO11 + ByteTrack (GPU, hot model swap from registry)  → vehicles, pedestrians
  ├─ homography → Kinematics                                  → speed ± σ, plausibility checks
  ├─ virtual loops (LineTimer)                                → second independent speed
  ├─ fast-alpr + LV OCR (ONNX) + LV plate grammar              → plate, voting, both reads in the case
  ├─ vehicle attributes + ReID                                 → class for limit/fine, cloned plates
  ├─ per-frame rules                                           → red light, bus lane, wrong way, distance…
  ├─ training data collection                                  → <data>/datasets
  └─ track finalisation → registry (CSDD/OCTA/TA) → sanction by law → metrology log
        ▼
Services: evidence queue → evidence/YYYY/MM/DD/<UID>/ + SQLite (WAL); EventBus → WebSocket, webhooks
FastAPI: REST, MJPEG, roles; /api/sources, /api/calib, /api/autosetup, /api/training,
         /api/attributes, /api/legal, /api/metrology
Web: operator console (LV/RU/EN, light/dark theme, keyboard-first, mobile layout)
```

| Path | Contents |
|---|---|
| `radar/sources.py`, `nest.py`, `go2rtc.py`, `onvif.py`, `pushhub.py`, `wincap.py`, `tls.py` | Camera sources |
| `radar/calibration.py`, `calib_hooks.py` | Calibration solvers, quality, versions |
| `radar/autosetup.py` | Quick setup: OSM lookup, auto-calibration, enforcement lock |
| `radar/training/` | Data collection, labelling, synthetic LV plates, OCR/YOLO training, model registry |
| `radar/vision/` | Detection, LV OCR, attributes, ReID, geometry |
| `radar/legal/`, `config/legal_lv.yaml` | Limits, fines, plate grammar |
| `radar/metrology.py` | Field tests and protocol |
| `radar/evidence.py`, `radar/integrations.py` | Evidence, PDF, registry adapters, e-adrese |
| `web/` | Operator console (vanilla JS, no build step) |
| `docs/` | DPIA (LV/RU), government integration spec |

---

## Tests

```bash
python -m pytest -q tests/test_core.py      # run files one by one to keep memory low
```

| File | Covers |
|---|---|
| `test_core.py` | Core pipeline |
| `test_sources.py` | Video sources, secret masking |
| `test_calibration.py` | Calibration |
| `test_autosetup.py` | Quick setup |
| `test_training.py` | Training |
| `test_attributes.py` | Vehicle attributes and ReID |
| `test_legal.py` | Law engine, integrations, metrology |

---

## Legal principles built in

- **Owner liability** for camera-detected offences: minimum fine, no penalty points until the driver
  is identified.
- **Measured speed** minus device tolerance (3 km/h up to 100 km/h, 3 % above) and 2σ, rounded
  down. Only excesses of 11 km/h or more are penalised.
- **Uncertain measurement → no fine**: too few points, short baseline, occlusion, uneven motion,
  method disagreement or unreliable frame timing.
- **Heavy-vehicle limits** apply only when registry or measurement confirm it with confidence; in
  doubt the driver gets the benefit.
- **Registry offences** (no OCTA / inspection) require plate confidence ≥ 0.8 and a vehicle-class
  match with the registry. A suspected clone raises an alert, not a fine.
- **Foreign vehicles** are flagged "not in LV registry"; owners are found via EUCARIS
  (Directive (EU) 2015/413).
- Amounts marked `verified: false` in `config/legal_lv.yaml` **must be checked by a lawyer**.

---

## Path to production

1. **Metrology** — type approval and periodic verification of software and cameras as a speed
   measuring instrument (LNMC). The built-in *Metroloģija* module prepares the field-test data.
2. **Data access** — agreements with CSDD (vehicle registry, OCTA via LTAB), VDVP (e-adrese),
   Valsts policija, and EUCARIS. Adapters are ready, see [`docs/INTEGRATIONS_LV.md`](docs/INTEGRATIONS_LV.md).
3. **DPIA** — drafts in [`docs/DPIA_LV.md`](docs/DPIA_LV.md) / [`docs/DPIA_RU.md`](docs/DPIA_RU.md); approval with the Data State Inspectorate.
   Note: law-enforcement use may be a high-risk AI system under the EU AI Act (Regulation (EU) 2024/1689).
4. **Legal review** of all amounts and PDF wording.
5. **Infrastructure** — server-grade GPU, network to cameras, UPS, NTP/PTP for section control.
6. **Security** — a CA-issued certificate, password rotation, keys in an HSM, backups of the data
   directory. See [SECURITY.md](SECURITY.md).

---

## Contributing

Issues and pull requests are welcome. Please run the tests for the files you touch, keep secrets
out of commits, and never commit real footage or plates of identifiable people.

## License

AI RADAR is released under the [GNU Affero General Public License v3.0](LICENSE). It depends on
[Ultralytics YOLO](https://github.com/ultralytics/ultralytics), which is itself AGPL-3.0: if you run
a modified version as a network service you must publish your changes, and closed-source commercial
use requires an Ultralytics Enterprise licence. Third-party components are listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
