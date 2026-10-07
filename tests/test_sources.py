"""Universālā kameru pieslēgšana: avotu apraksti, maskēšana, veidnes, ONVIF paraksts, pulksteņa
piesaiste, probe noildze, FileSource saderība ar veco camera.Source un reāli testi (USB saraksts,
loga/ekrāna uztveršana TIKAI paša izveidotā logā, telefona WebSocket ceļš caur savu serveri)."""
from __future__ import annotations

import base64
import hashlib
import json
import socket
import struct
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from radar import sources as S  # noqa: E402
from radar.pushhub import PUSH, ClockMapper  # noqa: E402

WIN = sys.platform == "win32"
SECRET = "S3cr@t!pw"


# ============================================================================ avotu apraksti
@pytest.mark.parametrize("spec,typ,key,val", [
    (0, "usb", "index", 0),
    ("2", "usb", "index", 2),
    ("usb:Logitech BRIO", "usb", "name", "Logitech BRIO"),
    ("rtsp://cam/stream", "rtsp", "url", "rtsp://cam/stream"),
    ("rtsps://cam:322/s", "rtsp", "url", "rtsps://cam:322/s"),
    ("rtmp://srv/live/x", "http", "url", "rtmp://srv/live/x"),
    ("srt://srv:9000", "http", "url", "srt://srv:9000"),
    ("https://x/live/index.m3u8", "hls", "url", "https://x/live/index.m3u8"),
    ("http://192.168.1.5:8080/video", "mjpeg", "url", "http://192.168.1.5:8080/video"),
    ("http://cam/axis-cgi/mjpg/video.cgi", "mjpeg", "url", "http://cam/axis-cgi/mjpg/video.cgi"),
    ("http://cam/snapshot.jpg", "http_snapshot", "url", "http://cam/snapshot.jpg"),
    ("http://cam/ISAPI/Streaming/channels/101/picture", "http", "url", "http://cam/ISAPI/Streaming/channels/101/picture"),
    ("window:Google Home", "window", "title", "Google Home"),
    ("screen", "screen", "monitor", 1),
    ("screen:2", "screen", "monitor", 2),
    ("phone:cam_a", "phone", "channel", "cam_a"),
    ("go2rtc:nest1", "go2rtc", "stream", "nest1"),
    ("nest:enterprises/p/devices/d", "nest", "device", "enterprises/p/devices/d"),
    ("C:/video/a.mp4", "file", "path", "C:/video/a.mp4"),
    ("file://C:/video/b.mkv", "file", "path", "C:/video/b.mkv"),
])
def test_parse_spec_strings(spec, typ, key, val):
    d = S.parse_spec(spec)
    assert d["type"] == typ and d[key] == val


def test_parse_spec_dicts():
    assert S.parse_spec({"type": "RTSP", "url": "rtsp://a/b"})["type"] == "rtsp"
    d = S.parse_spec({"url": "rtsp://a/b", "transport": "udp"})
    assert d["type"] == "rtsp" and d["transport"] == "udp"
    for bad in (None, "", True, {"type": "rtsp"}, {"type": "file"}, {"type": "nope", "url": "x"}, {"x": 1}):
        with pytest.raises(ValueError):
            S.parse_spec(bad)


def test_describe_spec_has_no_secrets():
    txt = S.describe_spec(f"rtsp://admin:{SECRET}@10.0.0.5:554/Streaming/Channels/101")
    assert SECRET not in txt and "10.0.0.5" in txt
    assert S.describe_spec({"type": "file", "path": "C:/x/y/demo.mp4"}).endswith("demo.mp4")


# ============================================================================ maskēšana
@pytest.mark.parametrize("raw", [
    f"rtsp://admin:{SECRET}@192.168.1.64:554/Streaming/Channels/101",
    f"Nevar atvērt avotu: rtsp://admin:{SECRET}@cam.local/live (timeout)",
    f"http://u:{SECRET}@host/video?x=1",
    f"https://host/stream?token={SECRET}&x=1",
    f"http://host/cgi?user=admin&password={SECRET}",
    f"rtsp://192.168.1.1:7441/x?enableSrtp&auth={SECRET}",
])
def test_mask_text(raw):
    m = S.mask_text(raw)
    assert SECRET not in m and "***" in m


def test_mask_text_password_with_raw_at_and_colon():
    m = S.mask_text("rtsp://admin:p@ss:w@rd@10.1.1.1/stream")
    assert "p@ss" not in m and "w@rd" not in m and "10.1.1.1/stream" in m


def test_mask_spec_nested():
    spec = {"type": "onvif", "host": "h", "username": "admin", "password": SECRET, "client_secret": SECRET,
            "nested": {"refresh_token": SECRET, "url": f"rtsp://a:{SECRET}@h/x"}, "list": [f"?key={SECRET}"]}
    out = json.dumps(S.mask_spec(spec))
    assert SECRET not in out and '"username": "admin"' in out
    assert spec["password"] == SECRET    # oriģināls nav mainīts


def test_restore_secrets_roundtrip():
    old = {"type": "rtsp", "url": f"rtsp://admin:{SECRET}@10.0.0.1/x", "username": "admin", "password": SECRET,
           "transport": "tcp"}
    masked = S.mask_spec(old)
    assert SECRET not in json.dumps(masked)
    assert S.restore_secrets(dict(masked, transport="udp"), old) == dict(old, transport="udp")
    assert S.restore_secrets(dict(masked, password="jauna"), old)["password"] == "jauna"
    moved = dict(masked, url="rtsp://admin:***@10.0.0.2/x")            # cits resursdators – neatjauno
    assert S.restore_secrets(moved, old)["url"] == "rtsp://admin:***@10.0.0.2/x"
    assert S.restore_secrets(moved, old)["password"] == "***"           # parole netiek nodota citam resursdatoram
    assert S.restore_secrets(masked, None) == masked
    onv = {"type": "onvif", "host": "10.0.0.1", "port": 80, "username": "admin", "password": SECRET,
           "extra": {"token": SECRET}}
    m = S.mask_spec(onv)
    assert S.restore_secrets(dict(m, port="80"), onv)["password"] == SECRET    # tas pats galapunkts
    r = S.restore_secrets(dict(m, host="10.0.0.9"), onv)
    assert r["password"] == "***" and r["extra"]["token"] == "***" and SECRET not in json.dumps(r)


def test_inject_credentials_encodes():
    u = S.inject_credentials("rtsp://10.0.0.2:554/live", "ad min", "p@ss:w/rd")
    assert u == "rtsp://ad%20min:p%40ss%3Aw%2Frd@10.0.0.2:554/live"
    assert S.inject_credentials("rtsp://x:y@h/live", "a", "b") == "rtsp://x:y@h/live"   # jau ir
    assert S.inject_credentials("rtsp://h/live", "", "b") == "rtsp://h/live"


# ============================================================================ ražotāju veidnes
def test_templates_hikvision_reolink():
    r = S.fill_template("hikvision", "main", host="192.168.1.64", username="admin", password="p@ss:w/rd")
    assert r["url"] == "rtsp://admin:p%40ss%3Aw%2Frd@192.168.1.64:554/Streaming/Channels/101"
    assert "p%40ss" not in r["url_masked"] and r["type"] == "rtsp"
    r = S.fill_template("hikvision", "sub", host="10.0.0.9", channel=3, embed_credentials=False, username="admin")
    assert r["url"] == "rtsp://10.0.0.9:554/Streaming/Channels/302"
    r = S.fill_template("reolink", "main", host="10.0.0.7", username="admin", password="x")
    assert r["url"].endswith("/h264Preview_01_main")


def test_templates_all_render():
    for t in S.TEMPLATES:
        for v in t["variants"]:
            r = S.fill_template(t["id"], v["id"], host="10.0.0.1", username="u", password="p", token="tok123",
                                camera_id="0a1b2c3d-0000-1111-2222-333344445555")
            assert "{" not in r["url"] and "10.0.0.1" in r["url"], (t["id"], v["id"], r["url"])
            assert S.parse_spec(r["url"])["type"] in ("rtsp", "http", "mjpeg", "http_snapshot", "hls")


@pytest.mark.parametrize("kw", [{"host": "evil host"}, {"host": "a/b"}, {"host": "h", "token": "x/../y"},
                                {"host": "h", "camera_id": "a b"}])
def test_templates_reject_bad_input(kw):
    with pytest.raises(ValueError):
        S.fill_template("unifi" if "token" in kw else "milestone" if "camera_id" in kw else "hikvision", **kw)


def test_catalogue():
    cat = {c["type"]: c for c in S.catalogue()}
    assert set(cat) >= {"usb", "rtsp", "onvif", "nest", "phone", "screen", "window", "file", "mjpeg",
                        "http_snapshot", "hls", "http", "go2rtc"}
    assert cat["screen"]["speed_grade"] is False and cat["rtsp"]["speed_grade"] is True


# ============================================================================ ONVIF WS-Security
def test_onvif_password_digest_vector():
    from radar.onvif import password_digest, security_header
    nonce = base64.b64decode("LKqI6G/AikKCQrN0zqZFlg==")
    assert password_digest(nonce, "2010-09-16T07:50:45Z", "userpassword") == "tuOSpGlFlIXsozq4HFNeeGeFLEI="
    from datetime import datetime, timezone
    hdr = security_header("user", "userpassword", datetime(2010, 9, 16, 7, 50, 45, tzinfo=timezone.utc), nonce)
    assert "tuOSpGlFlIXsozq4HFNeeGeFLEI=" in hdr and "userpassword" not in hdr


# ============================================================================ pulksteņa piesaiste
def test_clock_mapper_jitter_under_5ms():
    """Sūtītāja pulkstenis ar 80 ppm driftu un 1000 s nobīdi; tīkla aizkave = 15 ms + eksponenciāla
    (vid. 25 ms) + 5 % lēcieni 150–600 ms. Piesaistītajam laikam jāseko patiesajam ar < 5 ms svārstību."""
    rng = np.random.default_rng(7)
    cm = ClockMapper()
    fps, dur = 30.0, 150.0
    true_t = np.arange(0, dur, 1 / fps) + 500.0
    sender = 1000.0 + true_t * (1 + 80e-6)
    delay = 0.015 + rng.exponential(0.025, len(true_t))
    spikes = rng.random(len(true_t)) < 0.05
    delay[spikes] += rng.uniform(0.15, 0.6, spikes.sum())
    arrival = true_t + delay
    out = np.array([cm.map(s, a) for s, a in zip(sender, arrival)])
    err = out - true_t
    steady = err[true_t - true_t[0] > 10.0]
    assert np.all(np.diff(out) > 0)                                   # monotonisks
    assert steady.max() - steady.min() < 0.005, (steady.max() - steady.min())
    # laika starpības (ātrumam): 1 s intervāls ar kļūdu < 1 ms
    d1 = (out[30:] - out[:-30]) - (true_t[30:] - true_t[:-30])
    assert np.abs(d1[int(10 * fps):]).max() < 0.001
    assert abs(cm.drift_ppm() + 80) < 30          # nobīdes slīpums: sūtītāja pulkstenis 80 ppm ātrāks
    raw = arrival - true_t
    assert raw.max() - raw.min() > 0.15                               # bez piesaistes – simtiem ms


def test_clock_mapper_sender_reset():
    cm = ClockMapper()
    for i in range(300):
        cm.map(1000 + i / 30, 50 + i / 30 + 0.02)
    r0 = cm.resets
    a = cm.map(10.0, 50 + 300 / 30 + 0.02)            # telefona pulkstenis pārlēca atpakaļ
    assert cm.resets == r0 + 1 and a > 50 + 299 / 30


# ============================================================================ probe noildze
@pytest.fixture
def blackhole():
    """TCP serveris, kas pieņem savienojumu, bet nekad neatbild."""
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(16)
    conns = []
    stop = threading.Event()

    def acc():
        srv.settimeout(0.2)
        while not stop.is_set():
            try:
                conns.append(srv.accept()[0])
            except OSError:
                pass
    th = threading.Thread(target=acc, daemon=True)
    th.start()
    yield srv.getsockname()[1]
    stop.set()
    for c in conns:
        c.close()
    srv.close()


@pytest.mark.parametrize("scheme,typ", [("rtsp", "rtsp"), ("http", "mjpeg"), ("http", "http_snapshot")])
def test_probe_never_hangs(blackhole, scheme, typ):
    spec = {"type": typ, "url": f"{scheme}://user:{SECRET}@127.0.0.1:{blackhole}/stream"}
    t0 = time.monotonic()
    r = S.probe(spec, timeout_s=3)
    el = time.monotonic() - t0
    assert not r["ok"] and r["error"]
    assert el < 3 + 2.5, el
    assert SECRET not in json.dumps(r, default=str)


def test_probe_refused_port_fast():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    t0 = time.monotonic()
    r = S.probe(f"rtsp://127.0.0.1:{port}/x", timeout_s=4)
    assert not r["ok"] and time.monotonic() - t0 < 6.5


def test_probe_bad_spec():
    r = S.probe({"type": "go2rtc", "stream": "bad name!"}, timeout_s=2)
    assert not r["ok"] and r["error"]


# ============================================================================ FileSource ≡ vecais Source
class LegacySource:
    """Vecā camera.Source faila zars (kopija salīdzināšanai)."""

    def __init__(self, src, loop=True, realtime=True):
        self.src, self.loop, self.realtime = src, loop, realtime
        self.offset, self.last_media_t, self.fps = 0.0, 0.0, 25.0
        self.cap = cv2.VideoCapture(src)
        f = self.cap.get(cv2.CAP_PROP_FPS)
        self.fps = f if f and 1 < f < 240 else 25.0
        self.t0_wall = time.monotonic()

    def read(self):
        if self.realtime and self.last_media_t:
            behind = time.monotonic() - (self.t0_wall + self.last_media_t)
            skip = min(int(behind * self.fps) - 1, int(self.fps))
            for _ in range(max(skip, 0)):
                if not self.cap.grab():
                    break
        ok, fr = self.cap.read()
        if not ok:
            if not self.loop:
                return None, None
            self.offset = self.last_media_t + 1.0 / self.fps
            self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, fr = self.cap.read()
            if not ok:
                return None, None
            self.t0_wall = time.monotonic() - self.offset
        t = self.cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0 + self.offset
        if t <= self.last_media_t:
            t = self.last_media_t + 1.0 / self.fps
        self.last_media_t = t
        if self.realtime:
            lag = (self.t0_wall + t) - time.monotonic()
            if lag > 0:
                time.sleep(min(lag, 0.5))
        return fr, t

    def close(self):
        self.cap.release()


@pytest.fixture(scope="module")
def clip(tmp_path_factory):
    p = tmp_path_factory.mktemp("vid") / "clip.avi"
    w = cv2.VideoWriter(str(p), cv2.VideoWriter_fourcc(*"MJPG"), 25.0, (160, 120))
    for i in range(40):
        fr = np.full((120, 160, 3), (i * 6) % 256, np.uint8)
        cv2.putText(fr, str(i), (40, 80), cv2.FONT_HERSHEY_SIMPLEX, 1.5, (0, 0, 255), 3)
        w.write(fr)
    w.release()
    assert p.stat().st_size > 1000
    return str(p)


def test_filesource_parity_with_legacy(clip):
    a = LegacySource(clip, loop=True, realtime=False)
    b = S.open_source(clip, loop=True, realtime=False)
    assert isinstance(b, S.FileSource) and not b.is_live and b.opened and b.cap.isOpened()
    assert b.fps == pytest.approx(a.fps) == pytest.approx(25.0)
    for _ in range(100):                                    # ietver 2 cikla pārlēcienus
        fa, ta = a.read()
        fb, tb = b.read()
        assert ta == pytest.approx(tb, abs=1e-9)
        assert np.array_equal(fa, fb)
    assert tb > 3.9                                         # 100 kadri / 25 fps (+ cikla atstarpes)
    a.close()
    b.close()


def test_filesource_no_loop_ends(clip):
    b = S.open_source({"type": "file", "path": clip, "loop": False}, realtime=False)
    n = 0
    while True:
        fr, t = b.read()
        if fr is None:
            break
        n += 1
    assert n == 40 and t is None
    b.close()


def test_filesource_realtime_pacing(clip):
    b = S.open_source(clip, loop=True, realtime=True)
    b.read()                       # FFMPEG dekodera starts (noslogotā CPU var aizņemt sekundes)
    b.t0_wall = time.monotonic() - b.last_media_t           # tempa atskaite pēc iesildīšanās
    t0 = time.monotonic()
    ts = [b.read()[1] for _ in range(15)]
    el = time.monotonic() - t0
    assert 0.4 < el < 1.3, el                               # 15 kadri × 40 ms ≈ 0,6 s
    assert all(y > x for x, y in zip(ts, ts[1:]))
    # mediju laiks seko sienas pulkstenim (noslogotā CPU kadri tiek izlaisti, nevis kavēti)
    assert ts[-1] - ts[0] == pytest.approx(el, abs=0.3)
    d = b.describe()
    assert d["type"] == "file" and d["resolution"] == [160, 120] and d["timing"] == "media"
    b.close()


def test_filesource_missing_file():
    b = S.open_source("C:/does/not/exist.mp4", realtime=False)
    assert not b.opened and not b.cap.isOpened() and "exist.mp4" in b.last_error
    assert b.read() == (None, None)


def test_probe_file(clip):
    r = S.probe(clip, timeout_s=5)
    assert r["ok"] and (r["width"], r["height"]) == (160, 120) and r["timing"] == "media"
    jpg = base64.b64decode(r["snapshot_jpeg_b64"])
    assert jpg[:2] == b"\xff\xd8"


# ============================================================================ MJPEG / momentuzņēmums (lokāls serveris)
def _jpeg(color, size=(64, 48)):
    fr = np.full((size[1], size[0], 3), color, np.uint8)
    return cv2.imencode(".jpg", fr)[1].tobytes()


@pytest.fixture(scope="module")
def http_cam():
    auth_ok = "Basic " + base64.b64encode(f"admin:{SECRET}".encode()).decode()
    stop = threading.Event()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path.startswith("/video"):
                if self.headers.get("Authorization") != auth_ok:
                    self.send_response(401)
                    self.send_header("WWW-Authenticate", 'Basic realm="cam"')
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                self.end_headers()
                i = 0
                try:
                    while not stop.is_set() and i < 400:
                        j = _jpeg((0, 0, 200), (64, 48))
                        self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(j)
                                         + j + b"\r\n")
                        self.wfile.flush()
                        i += 1
                        time.sleep(0.05)
                except OSError:
                    pass
            elif self.path.startswith("/snapshot.jpg"):
                j = _jpeg((200, 0, 0), (80, 60))
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(j)))
                self.end_headers()
                self.wfile.write(j)
            else:
                self.send_response(404)
                self.end_headers()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_address[1]
    stop.set()
    srv.shutdown()
    srv.server_close()


def _first_frame(src, timeout=6.0):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        fr, t = src.read()
        if fr is not None:
            return fr, t
    return None, None


def test_mjpeg_source_with_auth(http_cam):
    src = S.open_source({"type": "mjpeg", "url": f"http://127.0.0.1:{http_cam}/video", "username": "admin",
                         "password": SECRET})
    try:
        fr, t = _first_frame(src)
        assert fr is not None and fr.shape == (48, 64, 3) and fr[24, 32, 2] > 150
        fr2, t2 = _first_frame(src)
        assert t2 > t and src.is_live and src.speed_grade is False
        assert SECRET not in json.dumps(src.describe(), default=str)
    finally:
        src.close()


def test_mjpeg_wrong_password(http_cam):
    r = S.probe({"type": "mjpeg", "url": f"http://127.0.0.1:{http_cam}/video", "username": "admin",
                 "password": "nepareiza"}, timeout_s=3)
    assert not r["ok"] and "nepareiza" not in json.dumps(r, default=str)


def test_http_snapshot_source(http_cam):
    src = S.open_source({"type": "http_snapshot", "url": f"http://127.0.0.1:{http_cam}/snapshot.jpg", "fps": 5})
    try:
        fr, _ = _first_frame(src)
        assert fr is not None and fr.shape == (60, 80, 3) and fr[30, 40, 0] > 150
    finally:
        src.close()


# ============================================================================ reāli: USB
@pytest.mark.skipif(not WIN, reason="DirectShow tikai Windows")
def test_list_usb_cameras():
    cams = S.list_usb_cameras()
    assert isinstance(cams, list)
    for c in cams:
        assert isinstance(c["index"], int) and isinstance(c["name"], str)
    assert [c["index"] for c in cams] == sorted({c["index"] for c in cams})


# ============================================================================ reāli: logs un ekrāns (tikai savs logs!)
TK_SCRIPT = r'''
import sys, tkinter as tk, ctypes
try: ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception: pass
title = sys.argv[1]
r = tk.Tk(); r.title(title); r.geometry("640x480+60+60"); r.configure(bg="#10C020")
r.attributes("-topmost", True)
t2 = tk.Toplevel(r); t2.title(title + " password vault"); t2.geometry("320x200+760+60"); t2.configure(bg="#2040E0")
r.after(90000, r.destroy); r.mainloop()
'''


@pytest.fixture(scope="module")
def test_window():
    if not WIN:
        pytest.skip("tikai Windows")
    from radar import wincap
    title = f"AIRADAR-PYTEST-{int(time.time() * 1000) % 10**8}"
    p = subprocess.Popen([sys.executable, "-c", TK_SCRIPT, title])
    try:
        hwnd = None
        for _ in range(100):
            hwnd = wincap.find_window(title)
            if hwnd and any(w["hwnd"] == hwnd for w in wincap.list_windows()):
                break
            time.sleep(0.1)
        assert hwnd, "testa logs neparādījās"
        time.sleep(0.6)
        wins = {w["title"]: w for w in wincap.list_windows() if w["title"].startswith(title)}
        assert wincap.find_window(title) == wins[title]["hwnd"]          # precīza sakritība pirmā
        yield SimpleNamespace(title=title, hwnd=wins[title]["hwnd"], info=wins[title],
                              secret=wins.get(title + " password vault"))
    finally:
        p.kill()
        p.wait(5)


def test_window_capture(test_window):
    src = S.open_source({"type": "window", "title": test_window.title, "fps": 10, "client_only": True})
    try:
        fr, t = _first_frame(src)
        assert fr is not None, src.last_error
        b, g, r = fr[fr.shape[0] // 2, fr.shape[1] // 2].astype(int)
        assert abs(b - 32) < 20 and abs(g - 192) < 20 and abs(r - 16) < 20, (b, g, r)
        assert fr.shape[0] > 300 and fr.shape[1] > 450
        d = src.describe()
        assert d["timing"] == "display" and d["speed_grade"] is False
    finally:
        src.close()


def test_window_crop(test_window):
    src = S.open_source({"type": "window", "title": test_window.title, "fps": 10, "client_only": True,
                         "crop": [0.25, 0.25, 0.5, 0.5]})
    try:
        fr, _ = _first_frame(src)
        full = test_window.info
        assert fr is not None and fr.shape[1] < full["w"] * 0.6
    finally:
        src.close()


def test_screen_region_inside_own_window(test_window):
    from radar import wincap
    w = test_window.info
    cx, cy = w["x"] + w["w"] // 2, w["y"] + w["h"] // 2
    mon = next(m for m in wincap.list_monitors() if m["x"] <= cx < m["x"] + m["w"] and m["y"] <= cy < m["y"] + m["h"])
    reg = [w["x"] - mon["x"] + 60, w["y"] - mon["y"] + 100, 240, 160]      # tikai testa loga iekšpuse
    assert reg[2] < w["w"] - 120 and reg[3] < w["h"] - 140
    src = S.open_source({"type": "screen", "monitor": mon["index"], "region": reg, "fps": 5})
    try:
        fr, _ = _first_frame(src)
        assert fr is not None and fr.shape[:2] == (160, 240), src.last_error
        assert src.backend == "gdi"          # mss ne-galvenajā pavedienā avarē procesu (Windows)
        b, g, r = fr.reshape(-1, 3).mean(0)
        assert g > 150 and b < 80 and r < 80, (b, g, r)
    finally:
        src.close()


def test_window_probe_and_thumb_privacy(test_window, api_client):
    c, _ = api_client
    r = c.post("/api/sources/probe", json={"source": {"type": "window", "title": test_window.title, "fps": 5},
                                           "timeout_s": 5})
    assert r.status_code == 200 and r.json()["ok"] and r.json()["speed_grade"] is False
    r = c.get(f"/api/sources/windows/{test_window.hwnd}/thumb.jpg?w=200")
    assert r.status_code == 200 and r.content[:2] == b"\xff\xd8", r.text
    if test_window.secret:
        r = c.get(f"/api/sources/windows/{test_window.secret['hwnd']}/thumb.jpg")
        assert r.status_code == 403


# ============================================================================ API (TestClient) un telefona WebSocket
ADMIN = {"username": "pytest", "role": "admin", "ip": "127.0.0.1"}


def _app(tmp: Path):
    from fastapi import FastAPI
    from radar import api_sources
    audits = []
    mgr = SimpleNamespace(cfg={"system": {"data_dir": str(tmp), "https_port": 18443}}, cams={}, workers={})

    def need(role):
        def dep():
            return ADMIN
        return dep
    deps = SimpleNamespace(manager=lambda: mgr, user=need("viewer"), need=need,
                           audit=lambda u, a, t="", d=None: audits.append((u["username"], a, t, d)))
    app = FastAPI()
    router = api_sources.make_router(deps)
    app.include_router(router)
    return app, mgr, audits


@pytest.fixture(scope="module")
def api_client(tmp_path_factory):
    from fastapi.testclient import TestClient
    app, mgr, audits = _app(tmp_path_factory.mktemp("api"))
    with TestClient(app) as c:
        yield c, SimpleNamespace(mgr=mgr, audits=audits)


def test_api_catalogue_templates(api_client):
    c, _ = api_client
    assert {t["type"] for t in c.get("/api/sources/types").json()["types"]} >= {"rtsp", "phone"}
    tpl = c.get("/api/sources/templates").json()
    assert any(t["id"] == "hikvision" for t in tpl)
    r = c.post("/api/sources/template", json={"id": "hikvision", "host": "10.0.0.5", "username": "admin",
                                              "password": SECRET}).json()
    assert r["url"] == "rtsp://10.0.0.5:554/Streaming/Channels/101" and SECRET not in json.dumps(r)


@pytest.mark.parametrize("src,code", [
    ({"type": "file", "path": "../../config/system.yaml"}, 400),
    ("C:/Windows/win.ini", 400),
    ({"type": "rtsp", "url": "file:///C:/Windows/win.ini"}, 400),
    ({"type": "onvif", "host": "a b;rm"}, 400),
    ({"type": "phone", "channel": "../x"}, 400),
    ({"type": "nope"}, 400),
])
def test_api_probe_validation(api_client, src, code):
    c, _ = api_client
    assert c.post("/api/sources/probe", json={"source": src}).status_code == code


def test_api_probe_masks_and_audits(api_client, blackhole):
    c, st = api_client
    r = c.post("/api/sources/probe", json={"source": {"type": "rtsp", "url": f"rtsp://127.0.0.1:{blackhole}/x",
                                                      "username": "admin", "password": SECRET}, "timeout_s": 2})
    assert r.status_code == 200 and not r.json()["ok"]
    assert SECRET not in r.text
    assert SECRET not in json.dumps(st.audits, default=str)
    assert any(a[1] == "source_probe" for a in st.audits)


def test_api_probe_restores_masked_secret_for_existing_camera(api_client, http_cam):
    c, st = api_client
    real = {"type": "mjpeg", "url": f"http://127.0.0.1:{http_cam}/video", "username": "admin", "password": SECRET}
    st.mgr.cams["cam_edit"] = {"id": "cam_edit", "source": real}
    try:
        r = c.post("/api/sources/probe", json={"source": S.mask_spec(real), "cam_id": "cam_edit", "timeout_s": 6})
        assert r.status_code == 200 and r.json()["ok"], r.json().get("error")
        assert SECRET not in r.text
        r = c.post("/api/sources/probe", json={"source": S.mask_spec(real), "timeout_s": 3})   # bez cam_id
        assert not r.json()["ok"]
    finally:
        st.mgr.cams.pop("cam_edit", None)


def test_api_ingest_page_headers(api_client):
    c, _ = api_client
    r = c.get("/ingest")
    assert r.status_code == 200 and "getUserMedia" in r.text
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert r.headers["cache-control"] == "no-store"


def test_api_phone_pair(api_client):
    c, st = api_client
    r = c.post("/api/sources/phone/cam_pair/pair").json()
    assert r["url"].startswith("https://") and ":18443/ingest?cam=cam_pair#k=" in r["url"]
    key = r["url"].split("#k=", 1)[1]
    assert r["source"] == {"type": "phone", "channel": "cam_pair", "key_sha256": hashlib.sha256(key.encode()).hexdigest()}
    assert r["qr_svg"].lstrip().startswith("<svg") and len(r["cert_sha256"]) >= 64
    assert key not in json.dumps(st.audits, default=str)
    assert c.post("/api/sources/phone/bad id/pair").status_code in (400, 404)


@pytest.fixture(scope="module")
def live_server(tmp_path_factory):
    """Īsts uvicorn serveris telefona WebSocket testam: ports 18101, ja brīvs, citādi jebkurš brīvs
    (nekad 8080 – tur darbojas produkcijas serveris)."""
    import uvicorn
    app, mgr, audits = _app(tmp_path_factory.mktemp("live"))
    port = _free_port(18101)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="off",
                                           ws="websockets-sansio" if _has_sansio() else "auto"))
    th = threading.Thread(target=server.run, daemon=True)
    th.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    assert server.started
    yield SimpleNamespace(port=port, mgr=mgr)
    server.should_exit = True
    th.join(5)


def _free_port(prefer: int | None = None) -> int:
    for p in ([prefer] if prefer else []) + [0]:
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", p))
            return s.getsockname()[1]
        except OSError:
            continue
        finally:
            s.close()
    raise RuntimeError("nav brīva porta")


def _has_sansio():
    try:
        import uvicorn.protocols.websockets.websockets_sansio_impl  # noqa: F401
        return True
    except Exception:
        return False


def _pair(port, cid):
    import httpx
    r = httpx.post(f"http://127.0.0.1:{port}/api/sources/phone/{cid}/pair", timeout=10).json()
    return r["url"].split("#k=", 1)[1], r


def test_phone_ws_roundtrip(live_server):
    from websockets.sync.client import connect
    cid = f"ph_{int(time.time() * 1000) % 10**6}"
    key, pair = _pair(live_server.port, cid)
    src = S.open_source({"type": "phone", "channel": cid})
    assert src.is_live and not src.opened
    got = []

    def reader():
        t0 = time.monotonic()
        while time.monotonic() - t0 < 12 and len(got) < 5:
            fr, t = src.read()
            if fr is not None:
                got.append((fr, t, time.monotonic() - t0))
    th = threading.Thread(target=reader, daemon=True)
    th.start()
    with connect(f"ws://127.0.0.1:{live_server.port}/ws/ingest/{cid}", open_timeout=5) as ws:
        ws.send(json.dumps({"key": key, "w": 64, "h": 48, "fps": 10, "ua": "pytest", "label": "test"}))
        welcome = json.loads(ws.recv(timeout=5))
        assert welcome["type"] == "welcome" and welcome["cam"] == cid
        t_cap0 = time.time() * 1000
        t_send0 = time.monotonic()
        for i in range(45):           # 4,5 s: pirmās ~3 s pulksteņa piesaiste iesildās (kadri netiek nodoti)
            ws.send(struct.pack("<d", t_cap0 + i * 100.0) + _jpeg((10, 200, 10)))
            time.sleep(max(0.0, t_send0 + (i + 1) * 0.1 - time.monotonic()))
        ws.send(json.dumps({"type": "ping", "t": 1}))
        msgs = []
        t0 = time.monotonic()
        while time.monotonic() - t0 < 3:
            m = json.loads(ws.recv(timeout=3))
            msgs.append(m)
            if m["type"] == "pong":
                break
        assert any(m["type"] == "pong" for m in msgs)
        assert any(m["type"] == "ack" for m in msgs)
        th.join(12)
        assert len(got) >= 5, len(got)
        assert got[0][0].shape == (48, 64, 3)
        assert got[0][2] >= 2.5            # iesildīšanās kadri (laika zīmes vēl lec) netika nodoti
        assert src.timing_settled and src.describe()["timing_settled"]
        ts = [t for _, t, _ in got]
        assert all(b > a for a, b in zip(ts, ts[1:]))
        # telefona laika zīmes (100 ms solis) saglabājas piesaistītajā laikā
        assert all(abs((b - a) - round((b - a) / 0.1) * 0.1) < 0.02 for a, b in zip(ts, ts[1:]))
        import httpx
        st = httpx.get(f"http://127.0.0.1:{live_server.port}/api/sources/phone/{cid}/status", timeout=5).json()
        assert st["connected"] and st["frames"] >= 45 and st["info"]["ua"] == "pytest" and st["clock_settled"]
        fr = httpx.get(f"http://127.0.0.1:{live_server.port}/api/sources/phone/{cid}/frame.jpg", timeout=5)
        assert fr.status_code == 200 and fr.content[:2] == b"\xff\xd8"
        assert src.opened and src.describe()["timing"] == "sender_clock"
    src.close()


def test_phone_ws_rejects_bad_key(live_server):
    from websockets.exceptions import ConnectionClosed
    from websockets.sync.client import connect
    cid = f"pb_{int(time.time() * 1000) % 10**6}"
    _pair(live_server.port, cid)
    with connect(f"ws://127.0.0.1:{live_server.port}/ws/ingest/{cid}", open_timeout=5) as ws:
        ws.send(json.dumps({"key": "nepareiza-atslega"}))
        with pytest.raises(ConnectionClosed) as e:
            for _ in range(3):
                ws.recv(timeout=5)
        assert e.value.rcvd is not None and e.value.rcvd.code == 4401
    assert not (PUSH.get(cid) and PUSH.get(cid).frames)


def test_phone_ws_saved_camera_key(live_server):
    """Saglabātas kameras key_sha256 (bez neapstiprinātas savienošanas) – kanāls ≠ kameras ID."""
    from websockets.sync.client import connect
    key = "saved-key-" + "x" * 20
    cid = f"pc_{int(time.time() * 1000) % 10**6}"
    live_server.mgr.cams["some_camera"] = {"id": "some_camera", "source": {
        "type": "phone", "channel": cid, "key_sha256": hashlib.sha256(key.encode()).hexdigest()}}
    try:
        with connect(f"ws://127.0.0.1:{live_server.port}/ws/ingest/{cid}", open_timeout=5) as ws:
            ws.send(json.dumps({"key": key}))
            assert json.loads(ws.recv(timeout=5))["type"] == "welcome"
    finally:
        live_server.mgr.cams.pop("some_camera", None)


def test_phone_ws_query_key_and_preview_without_settle(live_server):
    """Atslēga vaicājumā (?key=) un priekšskatījuma režīms settle=False (vednis/probe): kadri uzreiz,
    bet timing_settled=False – tie netiek izmantoti mērījumiem."""
    from websockets.sync.client import connect
    cid = f"pq_{int(time.time() * 1000) % 10**6}"
    key, _ = _pair(live_server.port, cid)
    src = S.open_source({"type": "phone", "channel": cid, "settle": False})
    try:
        with connect(f"ws://127.0.0.1:{live_server.port}/ws/ingest/{cid}?key={key}", open_timeout=5) as ws:
            assert json.loads(ws.recv(timeout=5))["type"] == "welcome"
            t_cap0 = time.time() * 1000
            for i in range(3):
                ws.send(struct.pack("<d", t_cap0 + i * 100.0) + _jpeg((200, 10, 10)))
                time.sleep(0.1)
            fr, t = _first_frame(src, timeout=3)
            assert fr is not None and fr.shape == (48, 64, 3)
            assert src.timing_settled is False and src.describe()["timing_settled"] is False
    finally:
        src.close()


def test_phone_ws_non_finite_metadata_does_not_break_status(live_server):
    """NaN/Infinity no telefona (rtt/info) nedrīkst nonākt JSON atbildēs (citādi 500 visām kameru API)."""
    import httpx
    from websockets.sync.client import connect
    cid = f"pn_{int(time.time() * 1000) % 10**6}"
    key, _ = _pair(live_server.port, cid)
    with connect(f"ws://127.0.0.1:{live_server.port}/ws/ingest/{cid}?key={key}", open_timeout=5) as ws:
        assert json.loads(ws.recv(timeout=5))["type"] == "welcome"
        ws.send('{"type": "rtt", "ms": Infinity}')
        ws.send('{"type": "info", "fps": NaN, "w": 1e999, "label": "ok"}')
        ws.send(json.dumps({"type": "ping", "t": 1}))
        t0 = time.monotonic()
        while time.monotonic() - t0 < 3 and json.loads(ws.recv(timeout=3))["type"] != "pong":
            pass
        st = httpx.get(f"http://127.0.0.1:{live_server.port}/api/sources/phone/{cid}/status", timeout=5)
        assert st.status_code == 200 and st.json()["rtt_ms"] is None
        assert st.json()["info"].get("label") == "ok" and "fps" not in st.json()["info"]


def test_push_metadata_clean_and_rtt_reset():
    from radar.pushhub import clean_info
    assert clean_info({"w": float("inf"), "fps": float("nan"), "h": 48, "ua": "x" * 999, "label": {"a": 1}}) == \
        {"h": 48, "ua": "x" * 160}
    ch = PUSH.channel(f"pr_{int(time.time() * 1000) % 10**6}")
    ch.rtt_ms = 12.0
    ch.begin_session("127.0.0.1", {"fps": float("inf"), "label": "a"})
    st = ch.stats()
    assert st["rtt_ms"] is None and st["info"] == {"label": "a"}
    json.dumps(st, allow_nan=False)


def test_push_source_rejects_oversized_jpeg_header():
    """Mazs JPEG ar milzu deklarētu izmēru netiek dekodēts (atmiņas DoS / kameras pavediena kritiens)."""
    jpg = _jpeg((10, 200, 10))
    assert S._jpeg_size(jpg) == (64, 48)
    i = jpg.index(b"\xff\xc0")
    bomb = jpg[:i + 5] + struct.pack(">HH", 60000, 60000) + jpg[i + 9:]
    assert S._jpeg_size(bomb) == (60000, 60000)
    assert S._jpeg_size(b"\xff\xd8\xff") is None
    cid = f"pz_{int(time.time() * 1000) % 10**6}"
    ch = PUSH.channel(cid)
    src = S.open_source({"type": "phone", "channel": cid, "settle": False})
    try:
        ch.push(bomb, time.time() * 1000)
        assert src.read() == (None, None) and "JPEG" in src.last_error
        ch.push(jpg, time.time() * 1000 + 100)
        fr, _ = src.read()
        assert fr is not None and fr.shape == (48, 64, 3)
    finally:
        src.close()


def test_onvif_stream_uri_foreign_host_gets_no_credentials(monkeypatch):
    """Kameras atbildē norādītais svešs hosts/shēma nesaņem konfigurēto paroli."""
    from radar import onvif

    class Fake:
        uri = ""

        def __init__(self, host, port=80, username="", password="", timeout=5.0):
            self.host = host

        def sync_time(self):
            pass

        def capabilities(self):
            pass

        def profiles(self):
            return [{"token": "p1"}]

        def stream_uri(self, tok):
            return Fake.uri
        _fix_uri = onvif.OnvifClient._fix_uri
    monkeypatch.setattr(onvif, "OnvifClient", Fake)
    spec = {"type": "onvif", "host": "10.0.0.5", "username": "admin", "password": SECRET}
    for bad in ("rtsp://evil.example.com:554/s", "rtsp://203.0.113.9/s", "http://10.0.0.5/s"):
        Fake.uri = bad
        with pytest.raises(RuntimeError):
            S._onvif_provider(dict(spec))()
    Fake.uri = "rtsp://192.168.1.10:554/s"         # iekšējais IP → konfigurētais hosts
    url = S._onvif_provider(dict(spec))()
    assert url.startswith("rtsp://admin:") and url.endswith("@10.0.0.5:554/s")


def test_onvif_rejects_non_utf8_xml(monkeypatch):
    """UTF-16 atbildē DTD/ENTITY nav redzams baitu meklēšanai – šādas atbildes noraida."""
    from radar import onvif
    body = '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE x [<!ENTITY a "b">]><x>&a;</x>'.encode("utf-16")
    monkeypatch.setattr(onvif.httpx, "post", lambda *a, **k: SimpleNamespace(content=body, status_code=200))
    c = onvif.OnvifClient("10.0.0.5", 80, "", "", timeout=1)
    with pytest.raises(onvif.OnvifError, match="UTF-8"):
        c._post("http://10.0.0.5/onvif/device_service", "<x/>", auth=False)


# ============================================================================ laika zīmes: iesildīšanās
def test_clock_mapper_settled_flag():
    cm = ClockMapper(warmup_s=2.0)
    assert not cm.settled
    for i in range(50):                         # 1,96 s
        cm.map(100 + i * 0.04, 5 + i * 0.04 + 0.01)
    assert not cm.settled
    cm.map(102.1, 7.11)
    assert cm.settled
    cm.map(10.0, 8.0)                           # sūtītāja pulkstenis pārlēca atpakaļ → atiestatīšana
    assert not cm.settled


def _bare_ffmpeg():
    """FfmpegSource bez fona pavediena – tikai _stamp() loģikai."""
    src = object.__new__(S.FfmpegSource)
    src._mapper = ClockMapper(warmup_s=2.0)
    src._pts_bad, src._last_pts, src._arrival_mode = 0, None, False
    src.timing, src.speed_grade = "pts", True
    return src


def test_ffmpeg_stamp_connect_burst_not_used_for_measurement():
    """Savienojuma sākumā FFmpeg atdod buferētus kadrus vienā paketē (vienāds saņemšanas laiks, PTS ik
    40 ms). Šo kadru piesaistītie laiki gandrīz sakrīt (ātrums → ∞), tāpēc tie NEDRĪKST nonākt mērījumos."""
    src = _bare_ffmpeg()
    out = []
    for i in range(8):                                   # pakete: PTS 0…280 ms, saņemti vienlaikus
        out.append(src._stamp(i * 40.0, 50.0))
    assert out[0] == (out[0][0], False)
    assert all(not ok for _, ok in out)
    assert max(t for t, _ in out) - min(t for t, _ in out) < 0.01   # paketes laiki saspiesti
    rng = np.random.default_rng(1)
    settled = []
    for i in range(8, 200):                              # tālāk reāllaikā ar tīkla svārstībām
        pts = i * 40.0
        t, ok = src._stamp(pts, 50.0 + (i - 7) * 0.04 + 0.005 + rng.exponential(0.01))
        if ok:
            settled.append((pts, t))
    assert settled and settled[0][0] >= 2000.0           # tikai pēc 2 s iesildīšanās
    d_pts = np.diff([p for p, _ in settled]) / 1000.0
    d_t = np.diff([t for _, t in settled])
    assert np.abs(d_t - d_pts).max() < 0.001             # intervāli = PTS intervāli (< 1 ms)
    assert src.timing == "pts" and src.speed_grade


def test_ffmpeg_stamp_duplicate_and_missing_pts():
    src = _bare_ffmpeg()
    for i in range(80):
        src._stamp(i * 40.0, 10.0 + i * 0.04)
    r0 = src._mapper.resets
    t, ok = src._stamp(79 * 40.0, 10.0 + 80 * 0.04)     # dublikāts – nav derīgs, bet bez atiestatīšanas
    assert not ok and src._mapper.resets == r0
    t, ok = src._stamp(80 * 40.0, 10.0 + 80 * 0.04)
    assert ok
    t, ok = src._stamp(5 * 40.0, 10.0 + 81 * 0.04)      # PTS pārtraukums – atiestata, atkal iesildās
    assert not ok and src._mapper.resets == r0 + 1
    for i in range(30):                                  # nav PTS → saņemšanas laiks, nav sodu klases
        t, ok = src._stamp(-1.0, 20.0 + i * 0.04)
    assert ok and src.timing == "arrival" and src.speed_grade is False and t == 20.0 + 29 * 0.04


# ============================================================================ USB pēc nosaukuma
def test_resolve_usb_by_name(monkeypatch):
    fake = [{"index": 0, "name": "Integrated Webcam", "backend": "dshow"},
            {"index": 1, "name": "Logitech BRIO", "backend": "dshow"},
            {"index": 2, "name": "OBS Virtual Camera", "backend": "dshow"}]
    monkeypatch.setattr(S, "list_usb_cameras", lambda: fake)
    assert S.resolve_usb({"name": "Logitech BRIO"}) == 1
    assert S.resolve_usb({"name": "brio"}) == 1              # apakšvirkne, reģistrnejutīgi
    assert S.resolve_usb({"name": "OBS Virtual Camera"}) == 2
    assert S.resolve_usb({"index": 2}) == 2
    with pytest.raises(RuntimeError, match="nav pievienota"):
        S.resolve_usb({"name": "Nav Tādas"})
    src = S.open_source({"type": "usb", "name": "Nav Tādas"})
    try:
        for _ in range(40):
            if src.last_error:
                break
            time.sleep(0.05)
        assert not src.opened and "nav pievienota" in src.last_error
        assert src.cap.isOpened() is False and src.is_live
    finally:
        src.close()


@pytest.mark.skipif(not WIN, reason="DirectShow tikai Windows")
def test_resolve_usb_real_names():
    cams = S.list_usb_cameras()
    if not cams:
        pytest.skip("Nav USB kameru")
    for c in cams:
        assert S.resolve_usb({"name": c["name"]}) == c["index"]
        assert S.resolve_usb({"name": c["name"].upper()[2:-1]}) in [x["index"] for x in cams]


# ============================================================================ TLS (telefona lapa, 8443)
def test_tls_ensure_cert(tmp_path):
    from cryptography import x509
    from radar import tls
    cert, key = tls.ensure_cert(tmp_path)
    c = x509.load_pem_x509_certificate(Path(cert).read_bytes())
    san = c.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert "localhost" in san.get_values_for_type(x509.DNSName)
    assert "127.0.0.1" in [str(a) for a in san.get_values_for_type(x509.IPAddress)]
    for ip in tls.lan_ips():
        assert ip in [str(a) for a in san.get_values_for_type(x509.IPAddress)]
    days = (c.not_valid_after_utc - c.not_valid_before_utc).days
    assert 390 <= days <= 398
    fp = tls.fingerprint(cert)
    assert len(fp.replace(":", "")) == 64
    assert tls.ensure_cert(tmp_path) == (cert, key) and tls.fingerprint(cert) == fp     # atkārtoti – tas pats
    tls.ensure_cert(tmp_path, extra_names=["radar.local"])                              # jauns nosaukums → jauns
    fp2 = tls.fingerprint(cert)
    assert fp2 != fp
    tls.ensure_cert(tmp_path, extra_names=["radar.local"], force=True)
    assert tls.fingerprint(cert) != fp2
    assert b"PRIVATE KEY" in Path(key).read_bytes()


def test_tls_lan_candidates_prefer_physical_over_vpn(monkeypatch):
    """Telefona QR adresei jābūt Wi-Fi/Ethernet IP, nevis VPN (piem. ProtonVPN 10.2.0.2)."""
    from radar import tls
    A = lambda ip: SimpleNamespace(family=socket.AF_INET, address=ip)
    fake = SimpleNamespace(
        net_if_stats=lambda: {"ProtonVPN": SimpleNamespace(isup=True), "Wi-Fi": SimpleNamespace(isup=True),
                              "Ethernet": SimpleNamespace(isup=False), "vEthernet (WSL)": SimpleNamespace(isup=True)},
        net_if_addrs=lambda: {"ProtonVPN": [A("10.2.0.2")], "vEthernet (WSL)": [A("172.20.0.1")],
                              "Wi-Fi": [A("192.168.1.23")], "Ethernet": [A("192.168.5.5")]})
    monkeypatch.setitem(sys.modules, "psutil", fake)
    monkeypatch.setattr(tls, "_cand_cache", (0.0, []))
    monkeypatch.setattr(tls, "lan_ips", lambda: ["10.2.0.2", "192.168.1.23"])
    c = tls.lan_candidates()
    assert c[0]["ip"] == "192.168.1.23" and c[0]["iface"] == "Wi-Fi" and not c[0]["virtual"]
    assert {x["ip"]: x["virtual"] for x in c} == {"192.168.1.23": False, "10.2.0.2": True, "172.20.0.1": True}
    monkeypatch.setattr(tls, "_cand_cache", (0.0, []))


def test_tls_https_ingest_page(tmp_path):
    """Īsts HTTPS uvicorn ar ģenerēto sertifikātu: telefona lapa /ingest pieejama, sertifikāts derīgs
    'localhost' un 127.0.0.1 (pārbaudīts pret pašu sertifikātu kā uzticamu)."""
    import ssl
    import httpx
    import uvicorn
    from radar import tls
    cert, key = tls.ensure_cert(tmp_path / "d")
    app, _, _ = _app(tmp_path)
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="off",
                                           ssl_certfile=cert, ssl_keyfile=key))
    th = threading.Thread(target=server.run, daemon=True)
    th.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        assert server.started
        ctx = ssl.create_default_context(cafile=cert)
        for host in ("localhost", "127.0.0.1"):
            r = httpx.get(f"https://{host}:{port}/ingest", verify=ctx, timeout=10)
            assert r.status_code == 200 and "getUserMedia" in r.text
        with pytest.raises(httpx.ConnectError):              # bez uzticēšanās – pašparakstīts
            httpx.get(f"https://localhost:{port}/ingest", timeout=10)
    finally:
        server.should_exit = True
        th.join(5)


# ============================================================================ Google Nest (bez tīkla)
class _Resp:
    def __init__(self, code, data=None):
        self.status_code = code
        self._d = data
        self.content = json.dumps(data).encode() if data is not None else b""

    def json(self):
        return self._d


PROJECT = "proj-1234-abcd"
DEV_RTSP = f"enterprises/{PROJECT}/devices/AVPHwEu1RtSp"
DEV_WEBRTC = f"enterprises/{PROJECT}/devices/AVPHwEu2WeBrTc"
CLIENT_ID = "1234567890-abcdefgh.apps.googleusercontent.com"
CLIENT_SECRET = "GOCSPX-test-secret-value"


class FakeGoogle:
    """Google OAuth + SDM aizstājējs (httpx.post / httpx.request)."""

    def __init__(self):
        self.calls = []
        self.n_ext = 0

    def post(self, url, data=None, timeout=None, **kw):
        self.calls.append(("POST", url, dict(data or {})))
        assert url == "https://www.googleapis.com/oauth2/v4/token"
        assert data["client_id"] == CLIENT_ID and data["client_secret"] == CLIENT_SECRET
        if data["grant_type"] == "authorization_code":
            if data["code"] != "4/good-code":
                return _Resp(400, {"error": "invalid_grant", "error_description": "Bad Request"})
            return _Resp(200, {"access_token": "ya29.AT1", "refresh_token": "1//RT-secret", "expires_in": 3599})
        assert data["grant_type"] == "refresh_token" and data["refresh_token"] == "1//RT-secret"
        return _Resp(200, {"access_token": "ya29.AT2", "expires_in": 3599})

    def request(self, method, url, json=None, timeout=None, headers=None, **kw):
        self.calls.append((method, url, json))
        assert headers["Authorization"].startswith("Bearer ya29.")
        sdm = "https://smartdevicemanagement.googleapis.com/v1/"
        if method == "GET" and url == f"{sdm}enterprises/{PROJECT}/devices":
            cam = lambda name, protos, room: {
                "name": name, "type": "sdm.devices.types.CAMERA",
                "traits": {"sdm.devices.traits.Info": {"customName": ""},
                           "sdm.devices.traits.CameraLiveStream": {"supportedProtocols": protos},
                           "sdm.devices.traits.CameraImage": {"maxImageResolution": {"width": 1920, "height": 1080}}},
                "parentRelations": [{"parent": "x", "displayName": room}]}
            return _Resp(200, {"devices": [cam(DEV_RTSP, ["RTSP"], "Iela"), cam(DEV_WEBRTC, ["WEB_RTC"], "Pagalms"),
                                           {"name": f"enterprises/{PROJECT}/devices/T", "type": "sdm.devices.types.THERMOSTAT",
                                            "traits": {}}]})
        if method == "POST" and url.endswith(":executeCommand"):
            cmd = json["command"].rsplit(".", 1)[1]
            if cmd == "GenerateRtspStream":
                return _Resp(200, {"results": {"streamUrls": {"rtspUrl": "rtsps://stream-eu1.dropcam.com:443/sdm_live_stream/XYZ?auth=TOKEN-ONE"},
                                               "streamExtensionToken": "EXT-1", "streamToken": "TOKEN-ONE",
                                               "expiresAt": "2099-01-01T00:05:00.000Z"}})
            if cmd == "ExtendRtspStream":
                self.n_ext += 1
                assert json["params"]["streamExtensionToken"].startswith("EXT-")
                return _Resp(200, {"results": {"streamExtensionToken": f"EXT-{self.n_ext + 1}",
                                               "streamToken": f"TOKEN-{self.n_ext + 1}", "expiresAt": "2099-01-01T00:10:00Z"}})
            if cmd == "StopRtspStream":
                return _Resp(200, {})
        return _Resp(404, {"error": {"status": "NOT_FOUND", "message": "nav"}})


@pytest.fixture
def fake_google(monkeypatch):
    import httpx
    from radar import nest
    g = FakeGoogle()
    monkeypatch.setattr(nest, "httpx", SimpleNamespace(post=g.post, request=g.request, HTTPError=httpx.HTTPError,
                                                       Response=httpx.Response))
    monkeypatch.setattr(nest, "_CLIENT", None)
    yield g
    nest._CLIENT = None


def test_nest_config_validation_and_secret_write_only(tmp_path, fake_google):
    from radar import nest
    cli = nest.NestClient(tmp_path)
    assert not cli.configured()
    with pytest.raises(nest.NestError):
        cli.update({"project_id": "bad id!"})
    with pytest.raises(nest.NestError):
        cli.update({"client_id": "abc.example.com"})
    with pytest.raises(nest.NestError):
        cli.auth_url("admin")                                       # vēl nav konfigurēts
    pub = cli.update({"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET, "project_id": PROJECT})
    assert pub["configured"] and pub["has_client_secret"] and CLIENT_SECRET not in json.dumps(pub)
    assert CLIENT_ID not in json.dumps(pub) and pub["client_id"].startswith(CLIENT_ID[:12])
    pub2 = cli.update({"client_id": pub["client_id"], "client_secret": "", "project_id": PROJECT})  # maskēts → nemainās
    assert pub2["has_client_secret"] and cli.load()["client_id"] == CLIENT_ID and cli.load()["client_secret"] == CLIENT_SECRET


def test_nest_oauth_flow_devices_and_rtsp_extension(tmp_path, fake_google):
    from urllib.parse import parse_qs, urlsplit
    from radar import nest
    cli = nest.NestClient(tmp_path)
    cli.update({"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET, "project_id": PROJECT})
    a = cli.auth_url("admin")
    u = urlsplit(a["url"])
    q = {k: v[0] for k, v in parse_qs(u.query).items()}
    assert u.scheme == "https" and u.hostname == "nestservices.google.com"
    assert u.path == f"/partnerconnections/{PROJECT}/auth"
    assert q["access_type"] == "offline" and q["prompt"] == "consent" and q["response_type"] == "code"
    assert q["scope"] == "https://www.googleapis.com/auth/sdm.service" and q["client_id"] == CLIENT_ID
    assert q["redirect_uri"] == "https://www.google.com" and q["state"] == a["state"]
    assert CLIENT_SECRET not in a["url"]
    # koda ielīmēšana: visa adrese vai tīrs kods
    assert nest.NestClient.parse_code(f"https://www.google.com/?state={a['state']}&code=4/good-code&scope=x") == \
        ("4/good-code", a["state"])
    assert nest.NestClient.parse_code("  4/good-code ") == ("4/good-code", None)
    with pytest.raises(nest.NestError, match="state"):
        cli.complete("4/good-code", "nepareizs-state")
    with pytest.raises(nest.NestError):
        cli.complete("4/bad-code", a["state"])
    a = cli.auth_url("admin")
    assert cli.complete("4/good-code", a["state"]) == "admin"
    assert cli.public()["authorized"] and "1//RT-secret" not in json.dumps(cli.status())
    assert cli.load()["refresh_token"] == "1//RT-secret"
    with pytest.raises(nest.NestError):                             # state vienreizējs
        cli.complete("4/good-code", a["state"])
    # ierīces
    devs = cli.devices()
    assert [d["name"] for d in devs if d["camera"]] == [DEV_RTSP, DEV_WEBRTC]
    assert devs[0]["protocols"] == ["RTSP"] and devs[1]["protocols"] == ["WEB_RTC"] and devs[0]["room"] == "Iela"
    assert cli.device(DEV_RTSP)["max_resolution"] == {"width": 1920, "height": 1080}
    with pytest.raises(nest.NestError):
        cli.device("enterprises/../devices/x")
    # RTSP straume + pagarināšana
    sess = nest.NestRtspSession(cli, DEV_RTSP)
    try:
        url = sess.url()
        assert "auth=TOKEN-ONE" in url and "TOKEN-ONE" not in S.mask_text(url)
        assert sess.extend_if_due() is False                         # vēl nav pagājušas 240 s
        assert sess.extend_if_due(0) is True and sess.extensions == 1
        assert "auth=TOKEN-2" in sess.url() and sess.cur["extension_token"] == "EXT-2"
    finally:
        sess.close()
    time.sleep(0.2)
    assert any(c[0] == "POST" and str((c[2] or {}).get("command", "")).endswith("StopRtspStream")
               for c in fake_google.calls)
    # WEB_RTC kamera → go2rtc 'nest:' avots (noslēpumi tikai go2rtc failā)
    src = cli.go2rtc_src(DEV_WEBRTC)
    assert src.startswith("nest:?") and "device_id=AVPHwEu2WeBrTc" in src and "refresh_token=" in src
    cli.forget()
    assert not cli.public()["authorized"]


def test_nest_source_provider_picks_protocol(tmp_path, fake_google, monkeypatch):
    from radar import nest
    cli = nest.NestClient(tmp_path)
    cli.update({"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET, "project_id": PROJECT})
    cli.complete("4/good-code", cli.auth_url("admin")["state"])
    nest._CLIENT = cli
    seen = {}
    monkeypatch.setattr(S, "_go2rtc_url", lambda name, src: seen.update(name=name, src=src) or "rtsp://127.0.0.1:1/x")
    prov, close = S._nest_provider({"type": "nest", "device": DEV_RTSP, "protocol": "auto"})
    try:
        assert prov().startswith("rtsps://stream-eu1.dropcam.com:443/") and not seen
    finally:
        close()
    prov, close = S._nest_provider({"type": "nest", "device": DEV_WEBRTC, "protocol": "auto"})
    assert prov() == "rtsp://127.0.0.1:1/x"
    assert seen["name"].startswith("nest_") and seen["src"].startswith("nest:?")
    close()


def test_nest_api_flows(tmp_path, fake_google):
    from fastapi.testclient import TestClient
    app, mgr, audits = _app(tmp_path)
    with TestClient(app, base_url="http://localhost:18101") as c:
        assert c.get("/api/nest/config").json()["configured"] is False
        assert c.put("/api/nest/config", json={"project_id": "x"}).status_code == 400
        r = c.put("/api/nest/config", json={"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET, "project_id": PROJECT})
        assert r.status_code == 200 and CLIENT_SECRET not in r.text and r.json()["configured"]
        assert CLIENT_SECRET not in c.get("/api/nest/config").text
        # atzvanīšanas režīms (tikai localhost)
        r = c.get("/api/nest/auth_url", params={"mode": "callback"}).json()
        assert r["redirect_uri"] == "http://localhost:18101/api/nest/callback"
        from urllib.parse import parse_qs, urlsplit
        state = parse_qs(urlsplit(r["url"]).query)["state"][0]
        bad = c.get("/api/nest/callback", params={"code": "4/good-code", "state": "viltots"})
        assert bad.status_code == 400 and "state" in bad.text
        assert c.get("/api/nest/callback", params={"code": "4/good-code"}).status_code == 400   # bez state
        ok = c.get("/api/nest/callback", params={"code": "4/good-code", "state": state})
        assert ok.status_code == 200 and ok.headers["cache-control"] == "no-store"
        assert c.get("/api/nest/status").json()["authorized"]
        assert ("pytest", "nest_authorized", "", {"via": "callback"}) in audits
        # ielīmēšanas režīms
        c.post("/api/nest/forget")
        r = c.get("/api/nest/auth_url").json()
        assert r["redirect_uri"] == "https://www.google.com"
        state = parse_qs(urlsplit(r["url"]).query)["state"][0]
        assert c.post("/api/nest/code", json={"code": "4/bad-code"}).status_code == 400
        r = c.post("/api/nest/code", json={"code": f"https://www.google.com/?state={state}&code=4/good-code"})
        assert r.status_code == 200 and r.json()["authorized"] and "RT-secret" not in r.text
        devs = c.get("/api/nest/devices").json()
        assert {d["name"] for d in devs if d["camera"]} == {DEV_RTSP, DEV_WEBRTC}
        assert "RT-secret" not in json.dumps(audits) and CLIENT_SECRET not in json.dumps(audits)
    with TestClient(app, base_url="http://192.168.1.10:8080") as c:   # no LAN – atzvanīšana nav atļauta
        assert c.get("/api/nest/auth_url", params={"mode": "callback"}).status_code == 400


# ============================================================================ go2rtc
def _go2rtc_exe():
    import os
    cands = [os.environ.get("AIRADAR_GO2RTC_EXE", ""),
             str(Path.home() / "AIRadarData" / "tools" / "go2rtc.exe"),
             str(Path(__file__).resolve().parents[1] / "data" / "tools" / "go2rtc.exe")]
    tmp = Path(os.environ.get("TEMP", "")) / "claude"
    if tmp.is_dir():
        cands += [str(p) for p in tmp.glob("*/*/scratchpad/wf/sources/data/tools/go2rtc.exe")]
    return next((Path(c) for c in cands if c and Path(c).is_file()), None)


def test_go2rtc_check_host_and_names(tmp_path):
    from radar import go2rtc
    go2rtc._check_host("https://github.com/AlexxIT/go2rtc/releases/download/v1.9.14/go2rtc_win64.zip")
    go2rtc._check_host("https://objects.githubusercontent.com/x")
    for bad in ("https://evil.example.com/go2rtc.zip", "https://github.com.evil.io/x", "http://127.0.0.1/x"):
        with pytest.raises(RuntimeError):
            go2rtc._check_host(bad)
    g = go2rtc.Go2rtc(tmp_path, 1, 2, 3)
    with pytest.raises(ValueError):
        g.add_stream("a b/../c", "rtsp://x")
    assert not g.installed and g.start() is False and "nav uzstādīts" in g.last_error


def test_api_go2rtc_rejects_command_sources(api_client):
    c, _ = api_client
    for src in ("exec:ffmpeg -i x -f rtsp {output}", "EXEC:calc.exe", " echo:x", "expr:1",
                "rtsp://a\nexec: calc", ""):
        assert c.post("/api/go2rtc/streams", json={"name": "s1", "src": src}).status_code == 400, src
    assert c.post("/api/sources/probe", json={"source": {"type": "go2rtc", "stream": "s1", "src": "exec:calc"}}).status_code == 400
    assert c.post("/api/sources/probe", json={"source": {"type": "go2rtc", "stream": "../x"}}).status_code == 400
    assert c.post("/api/sources/probe", json={"source": {"type": "nest", "device": "../../x"}}).status_code == 400
    assert c.post("/api/sources/probe", json={"source": {"type": "nest", "device": DEV_RTSP,
                                                          "protocol": "exec"}}).status_code == 400


def test_go2rtc_end_to_end(tmp_path, http_cam):
    """Īsts go2rtc: HTTP MJPEG kamera (ar paroli) → go2rtc → RTSP 127.0.0.1 → open_source(go2rtc)."""
    import shutil
    import httpx
    from radar import go2rtc
    exe = _go2rtc_exe()
    if exe is None:
        pytest.skip("go2rtc.exe nav pieejams (uzstādiet caur /api/go2rtc/install vai AIRADAR_GO2RTC_EXE)")
    (tmp_path / "tools").mkdir()
    shutil.copy(exe, tmp_path / "tools" / "go2rtc.exe")
    g = go2rtc.Go2rtc(tmp_path, _free_port(), _free_port(), _free_port())
    old_g = go2rtc._G
    go2rtc._G = g
    S.configure(tmp_path, {"system": {"data_dir": str(tmp_path)}})
    src = None
    try:
        assert g.start(), g.last_error
        assert g.health()["ok"]
        assert httpx.get(g.api_url("/api/streams"), timeout=3).status_code == 401    # API bez paroles – nē
        cfg = (tmp_path / "tools" / "go2rtc.yaml").read_text(encoding="utf-8")
        assert "0.0.0.0" not in cfg and f"127.0.0.1:{g.api_port}" in cfg and f"127.0.0.1:{g.rtsp_port}" in cfg
        g.add_stream("cam1", f"http://admin:{SECRET}@127.0.0.1:{http_cam}/video")
        assert g.streams()["cam1"].endswith("/video")
        src = S.open_source({"type": "go2rtc", "stream": "cam1"})
        ts = []
        t0 = time.monotonic()
        while time.monotonic() - t0 < 20 and len(ts) < 5:
            fr, t = src.read()
            if fr is not None:
                assert fr.shape == (48, 64, 3) and fr[24, 32, 2] > 150
                ts.append(t)
        assert len(ts) == 5, src.describe()
        assert all(b > a for a, b in zip(ts, ts[1:]))
        d = src.describe()
        assert d["type"] == "go2rtc" and d["timing"] == "pts" and d["timing_settled"]
        assert SECRET not in json.dumps(d, default=str)
        st = g.status()
        assert st["running"] and st["healthy"] and st["streams"][0]["name"] == "cam1"
        assert SECRET not in json.dumps(st)
        g.remove_stream("cam1")
        assert "cam1" not in g.streams()
    finally:
        if src is not None:
            src.close()
        g.stop()
        go2rtc._G = old_g
    assert not g.running()


# ============================================================================ ONVIF (viltota kamera)
ONVIF_PW = "0nvif&<pw>"


@pytest.fixture(scope="module")
def onvif_cam():
    """ONVIF kamera: pārbauda WS-UsernameToken digest pret SAVU pulksteni (+1 h), atgriež iekšējās
    IP adreses (192.168.1.64) – klientam jāsinhronizē laiks un jāpārbāzē adreses."""
    import base64 as b64
    import xml.etree.ElementTree as ET
    from datetime import datetime, timedelta, timezone
    from radar.onvif import NS, WSSE, WSU, envelope, password_digest
    skew = timedelta(hours=1)
    state = {"auth_fail": 0, "requests": 0}

    def resp(h, body, code=200):
        data = envelope(body).encode()
        h.send_response(code)
        h.send_header("Content-Type", "application/soap+xml; charset=utf-8")
        h.send_header("Content-Length", str(len(data)))
        h.end_headers()
        h.wfile.write(data)

    def authed(root) -> bool:
        tok = root.find(f".//{{{WSSE}}}UsernameToken")
        if tok is None:
            return False
        user = tok.findtext(f"{{{WSSE}}}Username")
        pw = tok.findtext(f"{{{WSSE}}}Password")
        nonce = b64.b64decode(tok.findtext(f"{{{WSSE}}}Nonce"))
        created = tok.findtext(f"{{{WSU}}}Created")
        cam_now = datetime.now(timezone.utc) + skew
        ct = datetime.strptime(created, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        return user == "admin" and pw == password_digest(nonce, created, ONVIF_PW) and abs((ct - cam_now).total_seconds()) < 10

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            state["requests"] += 1
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            root = ET.fromstring(raw)
            body = root.find(f"{{{NS['s']}}}Body")
            op = list(body)[0].tag.split("}")[1]
            if op == "GetSystemDateAndTime":
                n = datetime.now(timezone.utc) + skew
                return resp(self, f"<tds:GetSystemDateAndTimeResponse><tds:SystemDateAndTime><tt:UTCDateTime>"
                                  f"<tt:Time><tt:Hour>{n.hour}</tt:Hour><tt:Minute>{n.minute}</tt:Minute><tt:Second>{n.second}</tt:Second></tt:Time>"
                                  f"<tt:Date><tt:Year>{n.year}</tt:Year><tt:Month>{n.month}</tt:Month><tt:Day>{n.day}</tt:Day></tt:Date>"
                                  f"</tt:UTCDateTime></tds:SystemDateAndTime></tds:GetSystemDateAndTimeResponse>")
            if not authed(root):
                state["auth_fail"] += 1
                return resp(self, '<s:Fault><s:Code><s:Value>s:Sender</s:Value><s:Subcode><s:Value>ter:NotAuthorized'
                                  '</s:Value></s:Subcode></s:Code><s:Reason><s:Text xml:lang="en">Sender not Authorized'
                                  '</s:Text></s:Reason></s:Fault>', 400)
            if op == "GetCapabilities":
                return resp(self, "<tds:GetCapabilitiesResponse><tds:Capabilities><tt:Media><tt:XAddr>"
                                  "http://192.168.1.64:80/onvif/Media</tt:XAddr></tt:Media></tds:Capabilities>"
                                  "</tds:GetCapabilitiesResponse>")
            if op == "GetServices":
                return resp(self, "<tds:GetServicesResponse/>")
            if op == "GetDeviceInformation":
                return resp(self, "<tds:GetDeviceInformationResponse><tds:Manufacturer>Viltota</tds:Manufacturer>"
                                  "<tds:Model>VC-1</tds:Model><tds:FirmwareVersion>1.0</tds:FirmwareVersion>"
                                  "<tds:SerialNumber>SN42</tds:SerialNumber></tds:GetDeviceInformationResponse>")
            if op == "GetProfiles":
                assert self.path == "/onvif/Media"          # pārbāzēts uz 127.0.0.1:<ports>
                prof = lambda tok, w, h: (f'<trt:Profiles token="{tok}"><tt:Name>{tok}</tt:Name><tt:VideoEncoderConfiguration>'
                                          f"<tt:Encoding>H264</tt:Encoding><tt:Resolution><tt:Width>{w}</tt:Width>"
                                          f"<tt:Height>{h}</tt:Height></tt:Resolution><tt:RateControl>"
                                          f"<tt:FrameRateLimit>25</tt:FrameRateLimit></tt:RateControl>"
                                          f"</tt:VideoEncoderConfiguration></trt:Profiles>")
                return resp(self, f"<trt:GetProfilesResponse>{prof('main', 1920, 1080)}{prof('sub', 640, 360)}</trt:GetProfilesResponse>")
            if op == "GetStreamUri":
                tok = body.findtext(f".//{{{NS['trt']}}}ProfileToken")
                ch = "101" if tok == "main" else "102"
                return resp(self, f"<trt:GetStreamUriResponse><trt:MediaUri><tt:Uri>rtsp://192.168.1.64:554/Streaming/"
                                  f"Channels/{ch}</tt:Uri></trt:MediaUri></trt:GetStreamUriResponse>")
            if op == "GetSnapshotUri":
                return resp(self, "<trt:GetSnapshotUriResponse><trt:MediaUri><tt:Uri>http://192.168.1.64/onvif/snap.jpg"
                                  "</tt:Uri></trt:MediaUri></trt:GetSnapshotUriResponse>")
            return resp(self, "<s:Fault><s:Reason><s:Text>nav</s:Text></s:Reason></s:Fault>", 500)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield SimpleNamespace(port=srv.server_address[1], state=state)
    srv.shutdown()
    srv.server_close()


def test_onvif_query_digest_timesync_rebase(onvif_cam):
    from radar.onvif import OnvifClient
    cli = OnvifClient("127.0.0.1", onvif_cam.port, "admin", ONVIF_PW, timeout=5)
    res = cli.query()
    assert 3590 < res["clock_offset_s"] < 3610                         # kameras pulkstenis +1 h
    assert res["device"]["Manufacturer"] == "Viltota"
    assert [p["token"] for p in res["profiles"]] == ["main", "sub"]
    main = res["profiles"][0]
    assert (main["width"], main["height"], main["fps"], main["encoding"]) == (1920, 1080, 25.0, "H264")
    assert main["stream_uri"] == "rtsp://127.0.0.1:554/Streaming/Channels/101"   # iekšējā IP → lietotāja
    assert main["snapshot_uri"] == "http://127.0.0.1/onvif/snap.jpg"
    assert res["profiles"][1]["stream_uri"].endswith("/Channels/102")


def test_onvif_wrong_password_and_no_timesync(onvif_cam):
    from radar.onvif import OnvifClient, OnvifError
    with pytest.raises(OnvifError, match="Autentifik"):
        OnvifClient("127.0.0.1", onvif_cam.port, "admin", "nepareiza", timeout=5).query()
    cli = OnvifClient("127.0.0.1", onvif_cam.port, "admin", ONVIF_PW, timeout=5)
    with pytest.raises(OnvifError, match="Autentifik"):                 # bez laika sinhronizācijas (±1 h)
        cli.capabilities()


def test_onvif_provider_injects_credentials_and_caches(onvif_cam):
    spec = {"type": "onvif", "host": "127.0.0.1", "port": onvif_cam.port, "username": "admin",
            "password": ONVIF_PW, "profile": "sub"}
    prov = S._onvif_provider(spec)
    url = prov()
    assert url == "rtsp://admin:0nvif%26%3Cpw%3E@127.0.0.1:554/Streaming/Channels/102"
    assert spec["url"] == "rtsp://127.0.0.1:554/Streaming/Channels/102"
    assert ONVIF_PW not in S.mask_text(url) and "%26%3Cpw" not in S.mask_text(url)
    spec2 = dict(spec, port=_free_port(), url=spec["url"])               # ONVIF neatbild → saglabātais URI
    assert S._onvif_provider(spec2)() == url


def test_api_onvif_masks(api_client, onvif_cam):
    c, st = api_client
    r = c.post("/api/sources/onvif", json={"host": "127.0.0.1", "port": onvif_cam.port, "username": "admin",
                                           "password": ONVIF_PW})
    assert r.status_code == 200, r.text
    assert r.json()["profiles"][0]["stream_uri"] == "rtsp://127.0.0.1:554/Streaming/Channels/101"
    assert ONVIF_PW not in r.text and ONVIF_PW not in json.dumps(st.audits, default=str)
    r = c.post("/api/sources/onvif", json={"host": "127.0.0.1", "port": onvif_cam.port, "username": "admin",
                                           "password": "nepareiza"})
    assert r.status_code == 502 and "nepareiza" not in r.text
    assert c.post("/api/sources/onvif", json={"host": "http://evil/x", "port": 80}).status_code == 400

# ============================================================================ CameraWorker ar open_source (integration/sources.md)
def _worker_with_open_source(monkeypatch, cam):
    """Integrācijas piezīmes camera.py izmaiņa, piemērota ar monkeypatch (camera.py netiek rediģēts):
    camera.Source → sources.open_source; detektors un apstrāde aizstāti ar vieglām atdarinātājfunkcijām."""
    from radar import camera as CAM
    seen = []
    monkeypatch.setattr(CAM, "Source", lambda src, loop=True, realtime=True:
                        S.open_source(src, loop, realtime, cam_id=cam["id"]))
    monkeypatch.setattr(CAM.models, "VehicleTracker", lambda *a, **k: (lambda fr: []))
    monkeypatch.setattr(CAM.CameraWorker, "_process", lambda self, fr, t: seen.append((fr.shape, t)))
    return CAM.CameraWorker(cam, SimpleNamespace(cfg={"system": {}})), seen


def test_camera_worker_file_with_open_source(clip, monkeypatch):
    w, seen = _worker_with_open_source(monkeypatch, {"id": "wf", "source": clip, "loop": False, "realtime": False})
    w._run()
    assert w.status == "ended" and len(seen) == 40 and seen[0][0] == (120, 160, 3)
    ts = [t for _, t in seen]
    assert all(b > a for a, b in zip(ts, ts[1:])) and ts[0] < 0.1     # faila mediju laiks, kā vecajam Source
    assert w.source._closed and w.frame_size == (160, 120)


def test_camera_worker_missing_file_errors(tmp_path, monkeypatch):
    w, seen = _worker_with_open_source(monkeypatch, {"id": "wm", "source": str(tmp_path / "nav.mp4")})
    w._run()
    assert w.status == "error" and "Nevar atvērt avotu" in w.error and not seen


def test_camera_worker_live_with_open_source(http_cam, monkeypatch):
    spec = {"type": "mjpeg", "url": f"http://127.0.0.1:{http_cam}/video", "username": "admin", "password": SECRET}
    w, seen = _worker_with_open_source(monkeypatch, {"id": "wl", "source": spec})
    w.start()
    t0 = time.monotonic()
    while len(seen) < 6 and time.monotonic() - t0 < 10:
        time.sleep(0.05)
    w.stop()
    w.thread.join(5)
    assert not w.thread.is_alive() and w.source._closed
    assert len(seen) >= 6 and seen[0][0] == (48, 64, 3)
    ts = [t for _, t in seen]
    assert all(b > a for a, b in zip(ts, ts[1:]))
    assert abs(ts[-1] - time.monotonic()) < 5                            # time.monotonic() domēns, kā vecajam Source
    d = w.source.describe()
    assert d["type"] == "mjpeg" and d["speed_grade"] is False and SECRET not in json.dumps(d, default=str)

def test_open_source_go2rtc_rejects_command_src(api_client):
    """PUT /api/cameras/{cid}/config neiet caur saskarnes validāciju – open_source/probe pārbauda paši."""
    bad = ("exec:calc.exe", " Echo:x", "expr:1", "rtsp://a\nexec: calc", "ffmpeg:rtsp://a#raw=-y C:/x.mp4",
           "x" * 2001)
    for src in bad:
        with pytest.raises(ValueError):
            S.open_source({"type": "go2rtc", "stream": "s1", "src": src})
    r = S.probe({"type": "go2rtc", "stream": "s1", "src": "exec:calc.exe"}, timeout_s=2)
    assert not r["ok"]
    S.check_go2rtc_src(None)
    S.check_go2rtc_src("rtsp://user:pw@10.0.0.5/stream1")
    S.check_go2rtc_src("ffmpeg:rtsp://10.0.0.5/s#video=h264")
    with pytest.raises(ValueError):
        S.check_go2rtc_src("", required=True)
    c, _ = api_client
    assert c.post("/api/go2rtc/streams", json={"name": "s1", "src": "ffmpeg:rtsp://a#raw=-y o.mp4"}).status_code == 400

def test_phone_pair_reports_served_cert_and_listener(tmp_path):
    """Vednis rāda TĀ sertifikāta nospiedumu, ko pasniedz HTTPS serveris (pāra veidošana to nepārģenerē),
    un https_ready=True tikai, ja HTTPS ports tiešām klausās."""
    from fastapi.testclient import TestClient
    from radar import tls
    app, mgr, _ = _app(tmp_path)
    port = _free_port()
    mgr.cfg["system"]["https_port"] = port
    cert, _ = tls.ensure_cert(tmp_path)
    fp0 = tls.fingerprint(cert)
    meta = tmp_path / "tls" / "meta.json"
    meta.write_text(json.dumps(dict(json.loads(meta.read_text(encoding="utf-8")), ips=["203.0.113.9"])),
                    encoding="utf-8")                                    # IP mainījušās → ensure_cert pārģenerētu
    with TestClient(app) as c:
        r = c.post("/api/sources/phone/cam_fp/pair").json()
        assert r["cert_sha256"] == fp0 and r["https_ready"] is False and r["https_port"] == port
        srv = socket.socket()
        srv.bind(("127.0.0.1", port))
        srv.listen(1)
        try:
            assert c.post("/api/sources/phone/cam_fp/pair").json()["https_ready"] is True
        finally:
            srv.close()
    assert tls.fingerprint(tls.current_cert(tmp_path)) == fp0

def test_shrink_falls_back_when_opencv_parallel_fails(monkeypatch):
    """Priekšskatījums/sīktēls strādā arī tad, ja OpenCV paralēlā izpilde met "Unknown C++ exception"
    (torch ielādēts pirms ultralytics – skat. tests/conftest.py)."""
    img = np.zeros((1080, 1920, 3), np.uint8)
    assert S.shrink(img, 480).shape == (270, 480, 3)
    assert S.shrink(img, 4000) is img

    def boom(*a, **k):
        raise cv2.error("Unknown C++ exception from OpenCV code")
    monkeypatch.setattr(S.cv2, "resize", boom)
    out = S.shrink(img, 480)
    assert out.shape == (270, 480, 3) and out.flags["C_CONTIGUOUS"]
