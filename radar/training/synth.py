"""Sintētisku Latvijas numura zīmju ģenerators OCR un numura detektora apmācībai.

Formāti atbilst radar/legal/plates.py gramatikai: standarta AB-1234 (1–4 cipari), taksometri TX/TQ,
diplomātiskie CD, piekabes A-123/A-1234, individuālās (2–8 simboli), vecā parauga (bez ES joslas) un
divrindu (motocikli). Fonts: Bahnschrift (DIN 1451 saime – vistuvākā LV zīmēm) ar mainīgu platumu/biezumu.
Pēc tīras renderēšanas – smaga augmentācija: perspektīva, 14–48 px augstums, kustības izplūdums,
defokuss, JPEG artefakti, sensora troksnis, atspīdums, netīrumi, ēnas, nakts IR, lietus. Pēc izvēles
zīme tiek ievietota reālā transportlīdzekļa izgriezumā (`composite`).
"""
from __future__ import annotations

import math
from pathlib import Path

import cv2
import numpy as np

from ..legal import plates as lvplates

GENERATOR_VERSION = "lvsynth-1.0"
FONT_CANDIDATES = ["C:/Windows/Fonts/bahnschrift.ttf", "C:/Windows/Fonts/ARIALN.TTF",
                   "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf"]
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
DIGITS = "0123456789"
KIND_WEIGHTS = {"standard": 0.52, "old": 0.08, "taxi": 0.06, "diplomatic": 0.04, "trailer": 0.12,
                "personalized": 0.18}
EU_BLUE = (153, 51, 0)      # BGR
STAR_YELLOW = (0, 204, 255)
H0 = 96                     # atsauces burtu augstums glifu kešatmiņai


def _font_path() -> str:
    for p in FONT_CANDIDATES:
        if Path(p).exists():
            return p
    raise FileNotFoundError("Nav atrasts neviens fonts numuru renderēšanai (bahnschrift.ttf)")


class _Glyphs:
    """Glifu maskas (alfa kanāls) vienam fonta variantam, apgrieztas pa lielo burtu augstumu."""

    def __init__(self, path: str, weight: int, width: int):
        from PIL import Image, ImageDraw, ImageFont
        f = ImageFont.truetype(path, int(H0 * 1.45))
        try:
            f.set_variation_by_axes([weight, width])
        except Exception:
            pass
        top, bot = f.getbbox("H")[1], f.getbbox("H")[3]
        self.masks: dict[str, np.ndarray] = {}
        for ch in LETTERS + DIGITS:
            bb = f.getbbox(ch)
            w = bb[2] - bb[0] + 4
            im = Image.new("L", (w, int(H0 * 1.8)), 0)
            ImageDraw.Draw(im).text((2 - bb[0], 0), ch, font=f, fill=255)
            a = np.asarray(im)[top:bot]
            cols = np.where(a.max(0) > 20)[0]
            if len(cols):
                a = a[:, cols[0]:cols[-1] + 1]
            self.masks[ch] = cv2.resize(a, (max(2, int(a.shape[1] * H0 / max(1, a.shape[0]))), H0),
                                        interpolation=cv2.INTER_AREA)


class PlateGenerator:
    def __init__(self, seed: int | None = None, font_path: str | None = None):
        self.rng = np.random.default_rng(seed)
        self.font_path = font_path or _font_path()
        self._variants = [(w, d) for w in (520, 600, 680) for d in (75, 88, 100)]
        self._cache: dict = {}

    def _glyphs(self, var) -> _Glyphs:
        g = self._cache.get(var)
        if g is None:
            g = self._cache[var] = _Glyphs(self.font_path, *var)
        return g

    # ---------------- teksts
    def random_text(self, kind: str | None = None) -> tuple[str, str]:
        r = self.rng
        if kind is None:
            ks = list(KIND_WEIGHTS)
            kind = ks[int(r.choice(len(ks), p=np.array(list(KIND_WEIGHTS.values())) / sum(KIND_WEIGHTS.values())))]
        for _ in range(50):
            L = lambda n: "".join(r.choice(list(LETTERS), n))  # noqa: E731
            D = lambda n: str(r.integers(1, 10)) + "".join(r.choice(list(DIGITS), n - 1))  # noqa: E731
            if kind in ("standard", "old"):
                pre = L(2)
                if pre in ("TX", "TQ", "CD"):
                    continue
                t = pre + D(int(r.choice([1, 2, 3, 4], p=[0.04, 0.08, 0.22, 0.66])))
            elif kind == "taxi":
                t = str(r.choice(["TX", "TQ"])) + D(int(r.choice([3, 4], p=[0.2, 0.8])))
            elif kind == "diplomatic":
                t = "CD" + D(int(r.choice([2, 3, 4], p=[0.2, 0.5, 0.3])))
            elif kind == "trailer":
                t = L(1) + D(int(r.choice([3, 4])))
            else:  # personalized
                n = int(r.integers(2, 9))
                t = "".join(r.choice(list(LETTERS + DIGITS), n, p=None))
                if not any(c.isalpha() for c in t) or any(t[i] == t[i + 1] == t[i + 2] == t[i + 3]
                                                          for i in range(len(t) - 3)):
                    continue
            p = lvplates.parse(t)
            if p.valid and p.text == t:
                return t, kind
        return "AB1234", "standard"

    # ---------------- renderēšana
    def _line(self, text: str, g: _Glyphs, h: int, max_w: int, hyphen_at: int | None) -> np.ndarray:
        r = self.rng
        cx = float(r.uniform(0.86, 1.08))
        gap = int(round(h * r.uniform(0.10, 0.18)))
        parts = []
        for i, ch in enumerate(text):
            if hyphen_at is not None and i == hyphen_at:
                hw, ht = max(2, int(h * 0.30)), max(1, int(h * 0.11))
                m = np.zeros((h, hw), np.uint8)
                y0 = int(h * 0.47 - ht / 2)
                m[y0:y0 + ht] = 255
                parts.append(m)
            m = g.masks[ch]
            parts.append(cv2.resize(m, (max(1, int(m.shape[1] * h / H0 * cx)), h), interpolation=cv2.INTER_AREA))
        w = sum(p.shape[1] for p in parts) + gap * (len(parts) - 1)
        out = np.zeros((h, w), np.uint8)
        x = 0
        for p in parts:
            out[:, x:x + p.shape[1]] = np.maximum(out[:, x:x + p.shape[1]], p)
            x += p.shape[1] + gap
        if w > max_w:
            out = cv2.resize(out, (max_w, h), interpolation=cv2.INTER_AREA)
        return out

    def _eu_band(self, img: np.ndarray, x0: int, y0: int, w: int, h: int, old: bool = False):
        if old:  # vecā parauga zīme: maza LV karoga zīme + "LV"
            fw, fh = int(w * 0.7), int(h * 0.28)
            fx, fy = x0 + (w - fw) // 2, y0 + int(h * 0.18)
            img[fy:fy + fh, fx:fx + fw] = (57, 48, 158)
            img[fy + int(fh * 0.4):fy + int(fh * 0.6), fx:fx + fw] = (245, 245, 245)
            col, ty = (25, 25, 25), y0 + int(h * 0.58)
        else:
            img[y0:y0 + h, x0:x0 + w] = EU_BLUE
            cxs, cys, rad = x0 + w / 2, y0 + h * 0.33, w * 0.28
            for k in range(12):
                a = 2 * math.pi * k / 12
                cv2.circle(img, (int(cxs + rad * math.cos(a)), int(cys + rad * math.sin(a))),
                           max(1, int(w * 0.045)), STAR_YELLOW, -1, cv2.LINE_AA)
            col, ty = (250, 250, 250), y0 + int(h * 0.62)
        g = self._glyphs((680, 88))
        lh = max(4, int(h * 0.26))
        lv = self._line("LV", g, lh, int(w * 0.85), None)
        lx = x0 + (w - lv.shape[1]) // 2
        roi = img[ty:ty + lh, lx:lx + lv.shape[1]]
        a = (lv[:roi.shape[0], :roi.shape[1]].astype(np.float32) / 255)[..., None]
        img[ty:ty + lh, lx:lx + lv.shape[1]] = (roi * (1 - a) + np.array(col) * a).astype(np.uint8)

    def render(self, text: str, kind: str = "standard", two_row: bool | None = None) -> np.ndarray:
        """Tīra zīme BGR (≈1 px/mm). Divrindu izkārtojums – motocikli (augšā burti, apakšā cipari)."""
        r = self.rng
        if two_row is None:
            two_row = kind in ("standard", "trailer", "personalized") and r.random() < 0.12
        p = lvplates.parse(text)
        letters = len(text) - len(text.lstrip(LETTERS)) if p.kind in ("standard", "taxi", "diplomatic", "trailer") else 0
        hyphen = letters if p.kind in ("standard", "taxi", "diplomatic", "trailer") and 0 < letters < len(text) else None
        old = kind == "old"
        w0 = int(r.integers(228, 256))
        bg = np.clip(np.array([w0 + r.integers(-6, 7), w0 + r.integers(-6, 7), w0 + r.integers(-6, 7)]), 0, 255
                     ).astype(np.uint8)
        fg = np.array([r.integers(0, 40)] * 3, np.uint8)
        if kind == "taxi" and r.random() < 0.6:
            bg = np.array([0, r.integers(190, 225), r.integers(235, 256)], np.uint8)
        elif kind == "diplomatic" and r.random() < 0.5:
            bg = np.array([r.integers(60, 110), r.integers(90, 130), 0], np.uint8)
            fg = np.array([245, 245, 245], np.uint8)
        g = self._glyphs(self._variants[int(r.integers(len(self._variants)))])
        if two_row:
            W, H = int(r.uniform(250, 290)), 200
        else:
            W, H = 520, 110
        img = np.empty((H, W, 3), np.uint8)
        img[:] = bg
        band = 0 if (kind == "personalized" and r.random() < 0.15) else int(W * (0.077 if not two_row else 0.14))
        if band:
            self._eu_band(img, 3, 3, band, H - 6, old)
        x0 = band + 6
        aw = W - x0 - 8
        if two_row:
            split = letters if hyphen else (len(text) + 1) // 2
            rows = [text[:split], text[split:]] if 0 < split < len(text) else [text[:len(text) // 2], text[len(text) // 2:]]
            ch = int(H * 0.38)
            for k, row in enumerate(rows):
                m = self._line(row, g, ch, aw, None)
                y = int(H * (0.07 + 0.49 * k))
                x = x0 + (aw - m.shape[1]) // 2
                self._ink(img, m, x, y, fg)
        else:
            ch = int(H * r.uniform(0.62, 0.70))
            m = self._line(text, g, ch, int(aw * r.uniform(0.86, 0.98)), hyphen)
            x = x0 + (aw - m.shape[1]) // 2
            y = (H - ch) // 2 + int(r.integers(-2, 3))
            self._ink(img, m, x, y, fg)
        cv2.rectangle(img, (1, 1), (W - 2, H - 2), tuple(int(v) for v in fg), int(r.integers(1, 4)), cv2.LINE_AA)
        return img

    @staticmethod
    def _ink(img, mask, x, y, color):
        h, w = mask.shape
        roi = img[y:y + h, x:x + w]
        a = (mask[:roi.shape[0], :roi.shape[1]].astype(np.float32) / 255)[..., None]
        img[y:y + h, x:x + w] = (roi * (1 - a) + color.astype(np.float32) * a).astype(np.uint8)

    # ---------------- augmentācija
    def augment(self, plate: np.ndarray, bg_pool: list | None = None, strength: float = 1.0,
                target_h: tuple[int, int] = (16, 48)) -> np.ndarray:
        """Tīra zīme → reālistisks detektora izgriezums (BGR, zīmes augstums ≈ target_h px)."""
        r = self.rng
        # mērķa zīmes augstums; visas darbības veicam ~2,5× gala izšķirtspējā (ātrums ~10×)
        th = r.uniform(*target_h) if r.random() < 0.25 else r.uniform(20, 40)
        if plate.shape[1] / plate.shape[0] < 2.0:  # divrindu zīme: katrai rindai jābūt salasāmai
            th *= 1.7
        pre = min(1.0, th * 2.5 / plate.shape[0])
        if pre < 1.0:
            plate = cv2.resize(plate, (max(8, int(plate.shape[1] * pre)), max(4, int(plate.shape[0] * pre))),
                               interpolation=cv2.INTER_AREA)
        ph, pw = plate.shape[:2]
        # 1) fons ar rezervi perspektīvai
        mx, my = int(pw * 0.14) + 4, int(ph * 0.42) + 4
        Hc, Wc = ph + 2 * my, pw + 2 * mx
        if bg_pool and r.random() < 0.6:
            src = bg_pool[int(r.integers(len(bg_pool)))]
            canvas = cv2.resize(src, (Wc, Hc), interpolation=cv2.INTER_LINEAR)
        else:
            col = r.integers(0, 256, 3)
            canvas = np.empty((Hc, Wc, 3), np.float32)
            canvas[:] = col
            gy = np.linspace(r.uniform(-60, 0), r.uniform(0, 60), Hc)[:, None, None]
            canvas = np.clip(canvas + gy + r.normal(0, 8, (Hc, Wc, 1)), 0, 255).astype(np.uint8)
        # 2) perspektīva: rotācija, pagrieziens (yaw), slīpums
        s = strength
        src_q = np.float32([[0, 0], [pw, 0], [pw, ph], [0, ph]])
        ang = math.radians(r.normal(0, 3.0 * s))
        yaw = r.uniform(-0.28, 0.28) * s
        pitch = r.uniform(-0.12, 0.12) * s
        q = src_q - [pw / 2, ph / 2]
        q[:, 0] *= 1 - abs(yaw) * 0.6
        q[:, 1] *= 1 + np.where(q[:, 0] > 0, yaw, -yaw) * 0.9
        q[:, 0] *= 1 + np.where(q[:, 1] > 0, pitch, -pitch) * 0.5
        q[:, 0] += q[:, 1] * r.normal(0, 0.06 * s)
        R = np.array([[math.cos(ang), -math.sin(ang)], [math.sin(ang), math.cos(ang)]])
        q = q @ R.T + [Wc / 2, Hc / 2]
        q += r.normal(0, 0.012 * pw * s, q.shape)
        M = cv2.getPerspectiveTransform(src_q, q.astype(np.float32))
        warped = cv2.warpPerspective(plate, M, (Wc, Hc), flags=cv2.INTER_LINEAR)
        mask = cv2.warpPerspective(np.full((ph, pw), 255, np.uint8), M, (Wc, Hc))
        a = (mask.astype(np.float32) / 255)[..., None]
        img = (canvas * (1 - a) + warped * a).astype(np.uint8)
        # 3) izgriezums kā no detektora (nedaudz neprecīzs rāmis)
        x1, y1 = q[:, 0].min(), q[:, 1].min()
        x2, y2 = q[:, 0].max(), q[:, 1].max()
        bw, bh = x2 - x1, y2 - y1
        x1 -= bw * r.uniform(-0.02, 0.08)
        x2 += bw * r.uniform(-0.02, 0.08)
        y1 -= bh * r.uniform(-0.05, 0.22)
        y2 += bh * r.uniform(-0.05, 0.22)
        img = img[max(0, int(y1)):min(Hc, int(y2)), max(0, int(x1)):min(Wc, int(x2))]
        # 4) apgaismojums
        img = img.astype(np.float32)
        if r.random() < 0.3 * s:  # ēna (daudzstūris)
            hh, ww = img.shape[:2]
            pts = np.stack([r.uniform(-0.2, 1.2, 4) * ww, r.uniform(-0.2, 1.2, 4) * hh], 1).astype(np.int32)
            m = np.zeros((hh, ww), np.uint8)
            cv2.fillConvexPoly(m, cv2.convexHull(pts), 255)
            m = cv2.GaussianBlur(m, (0, 0), max(1, ww * 0.02)).astype(np.float32)[..., None] / 255
            img *= 1 - m * r.uniform(0.3, 0.65)
        if r.random() < 0.2 * s:  # atspīdums
            hh, ww = img.shape[:2]
            yy, xx = np.mgrid[0:hh, 0:ww]
            cx_, cy_ = r.uniform(0, ww), r.uniform(0, hh)
            sx, sy = r.uniform(0.1, 0.5) * ww, r.uniform(0.2, 0.8) * hh
            img += (np.exp(-((xx - cx_) ** 2 / (2 * sx ** 2) + (yy - cy_) ** 2 / (2 * sy ** 2)))
                    * r.uniform(50, 140))[..., None]
        if r.random() < 0.25 * s:  # netīrumi
            hh, ww = img.shape[:2]
            for _ in range(int(r.integers(2, 12))):
                c = (int(r.uniform(0, ww)), int(r.uniform(0, hh)))
                ax = (max(1, int(r.uniform(0.01, 0.08) * ww)), max(1, int(r.uniform(0.03, 0.2) * hh)))
                m = np.zeros((hh, ww), np.uint8)
                cv2.ellipse(m, c, ax, r.uniform(0, 180), 0, 360, 255, -1)
                m = m.astype(np.float32)[..., None] / 255 * r.uniform(0.15, 0.55)
                img = img * (1 - m) + np.array([40, 60, 75], np.float32) * m
        img = np.clip(img, 0, 255).astype(np.uint8)
        # gamma + kontrasts + spilgtums vienā uzmeklēšanas tabulā (LUT)
        gamma = r.uniform(0.55, 1.7) if r.random() < 0.7 else 1.0
        lut = 255.0 * (np.arange(256) / 255.0) ** gamma
        lut = (lut - 128) * r.uniform(0.55, 1.25) + 128 + r.uniform(-35, 35)
        img = cv2.LUT(img, np.clip(lut, 0, 255).astype(np.uint8))
        night = r.random() < 0.15 * s
        if night:  # IR nakts kamera: pelēktoņu, gaišs atstarojošs numurs, tumša apkārtne
            g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
            g = np.clip((g - g.mean()) * r.uniform(1.2, 2.0) + r.uniform(90, 170), 0, 255).astype(np.uint8)
            img = cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)
        # 5) izšķirtspēja: zīmes augstums target_h px
        hh, ww = img.shape[:2]
        k = min(1.0, th / max(1.0, bh))
        if k < 1:
            img = cv2.resize(img, (max(4, int(ww * k)), max(4, int(hh * k))), interpolation=cv2.INTER_AREA)
        # 6) optika un sensors
        if r.random() < 0.3 * s:  # kustības izplūdums
            ks = 3 if img.shape[0] < 34 else int(r.choice([3, 5], p=[0.6, 0.4])) if img.shape[0] < 50 else 5
            kern = np.zeros((ks, ks), np.float32)
            kern[ks // 2] = 1
            kern = cv2.warpAffine(kern, cv2.getRotationMatrix2D((ks / 2 - 0.5, ks / 2 - 0.5), r.uniform(-30, 30), 1),
                                  (ks, ks))
            img = cv2.filter2D(img, -1, kern / max(kern.sum(), 1e-6))
        if r.random() < 0.3 * s:  # defokuss
            img = cv2.GaussianBlur(img, (0, 0), r.uniform(0.4, 0.6 + 0.02 * img.shape[0]))
        if r.random() < 0.1 * s:  # lietus
            hh, ww = img.shape[:2]
            ov = img.copy()
            for _ in range(int(r.integers(5, 25))):
                x0 = int(r.uniform(0, ww))
                y0 = int(r.uniform(-hh, hh))
                L = int(r.uniform(0.3, 1.0) * hh)
                cv2.line(ov, (x0, y0), (x0 + int(L * 0.15), y0 + L), (210, 210, 210), 1)
            img = cv2.addWeighted(ov, 0.35, img, 0.65, 0)
        if r.random() < 0.8:
            sig = r.uniform(1, 8 * s)
            img = np.clip(img.astype(np.float32) + r.normal(0, sig, img.shape), 0, 255).astype(np.uint8)
        if r.random() < 0.6:
            ok, enc = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, int(r.integers(28, 92))])
            if ok:
                img = cv2.imdecode(enc, cv2.IMREAD_COLOR)
        if r.random() < 0.12 and not night:
            img = cv2.cvtColor(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
        return img

    def sample(self, bg_pool=None, strength: float = 1.0) -> tuple[np.ndarray, str, str]:
        text, kind = self.random_text()
        return self.augment(self.render(text, kind), bg_pool, strength), text, kind


# ---------------------------------------------------------------- ievietošana reālos izgriezumos
def composite(img: np.ndarray, plate_box, plate: np.ndarray, rng=None) -> tuple[np.ndarray | None, list]:
    """Ievieto sintētisku LV zīmi reālā transportlīdzekļa izgriezumā esošās zīmes vietā.
    Atgriež (attēls, precīzs zīmes rāmis [x1,y1,x2,y2]) vai (None, []) ja vieta nav piemērota."""
    rng = rng or np.random.default_rng()
    H, W = img.shape[:2]
    x1, y1, x2, y2 = [float(v) for v in plate_box]
    bw, bh = x2 - x1, y2 - y1
    if bw < 12 or bh < 4:
        return None, []
    ph, pw = plate.shape[:2]
    asp = pw / ph
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    tw = max(bw * 1.06, bh * 1.06 * asp * 0.85) if asp > 2.5 else bw * 1.06
    th = tw / asp
    if th > bh * 1.8 or tw > W * 0.95:
        tw, th = bh * 1.06 * asp, bh * 1.06
    sk = rng.normal(0, 0.03) * th
    dst = np.float32([[cx - tw / 2, cy - th / 2 + sk], [cx + tw / 2, cy - th / 2 - sk],
                      [cx + tw / 2, cy + th / 2 - sk], [cx - tw / 2, cy + th / 2 + sk]])
    if dst[:, 0].min() < 0 or dst[:, 1].min() < 0 or dst[:, 0].max() > W or dst[:, 1].max() > H:
        return None, []
    # izskata saskaņošana: spilgtums un asums kā oriģinālajai zīmei
    reg = img[int(y1):int(y2), int(x1):int(x2)]
    p = plate.astype(np.float32)
    if reg.size:
        m_o = float(reg.mean())
        p = np.clip(p * (0.55 + 0.45 * m_o / max(1.0, p.mean())), 0, 255)
    M = cv2.getPerspectiveTransform(np.float32([[0, 0], [pw, 0], [pw, ph], [0, ph]]), dst)
    warped = cv2.warpPerspective(p.astype(np.uint8), M, (W, H), flags=cv2.INTER_AREA)
    mask = cv2.warpPerspective(np.full((ph, pw), 255, np.uint8), M, (W, H), flags=cv2.INTER_LINEAR)
    if reg.size and reg.shape[0] > 3:
        sharp_o = cv2.Laplacian(cv2.cvtColor(reg, cv2.COLOR_BGR2GRAY), cv2.CV_32F).var()
        y0, y1_, x0, x1_ = int(dst[:, 1].min()), int(dst[:, 1].max()), int(dst[:, 0].min()), int(dst[:, 0].max())
        sub = warped[y0:y1_, x0:x1_]
        if sub.size:
            sharp_s = cv2.Laplacian(cv2.cvtColor(sub, cv2.COLOR_BGR2GRAY), cv2.CV_32F).var()
            if sharp_s > sharp_o * 1.5:
                warped = cv2.GaussianBlur(warped, (0, 0), min(2.0, 0.4 * math.log(sharp_s / max(sharp_o, 1.0)) + 0.3))
    a = (cv2.GaussianBlur(mask, (3, 3), 0).astype(np.float32) / 255)[..., None]
    out = np.clip(img * (1 - a) + warped * a + rng.normal(0, 2.5, img.shape) * a, 0, 255).astype(np.uint8)
    box = [int(dst[:, 0].min()), int(dst[:, 1].min()), int(math.ceil(dst[:, 0].max())), int(math.ceil(dst[:, 1].max()))]
    return out, box


def png_bytes(img: np.ndarray) -> bytes:
    ok, enc = cv2.imencode(".png", img)
    return enc.tobytes() if ok else b""


def preview(n: int = 6, seed: int | None = None) -> list[dict]:
    """Daži ģenerēti piemēri saskarnei: tīrā zīme un augmentētais izgriezums (PNG)."""
    g = PlateGenerator(seed)
    out = []
    for _ in range(max(1, min(int(n), 24))):
        text, kind = g.random_text()
        clean = g.render(text, kind)
        aug = g.augment(clean)
        out.append({"text": text, "display": lvplates.parse(text).display, "kind": kind,
                    "clean": png_bytes(cv2.resize(clean, (clean.shape[1] // 2, clean.shape[0] // 2),
                                                  interpolation=cv2.INTER_AREA)),
                    "augmented": png_bytes(aug)})
    return out


def contact_sheet(n: int = 24, seed: int = 0) -> np.ndarray:
    """Vizuālai pārbaudei: n tīras + augmentētas zīmes vienā attēlā."""
    g = PlateGenerator(seed)
    rows = []
    for _ in range(n):
        text, kind = g.random_text()
        c = g.render(text, kind)
        a = g.augment(c)
        c = cv2.resize(c, (int(c.shape[1] * 60 / c.shape[0]), 60))
        a = cv2.resize(a, (int(a.shape[1] * 60 / a.shape[0]), 60), interpolation=cv2.INTER_NEAREST)
        row = np.full((64, 640, 3), 255, np.uint8)
        row[2:62, :min(300, c.shape[1])] = c[:, :300]
        row[2:62, 320:320 + min(300, a.shape[1])] = a[:, :300]
        cv2.putText(row, text, (2, 60), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 0, 255), 1)
        rows.append(row)
    return np.vstack(rows)

