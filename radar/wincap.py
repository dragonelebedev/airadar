"""Windows ekrāna un logu uztveršana (ctypes, bez papildu atkarībām).

Logs tiek uztverts ar PrintWindow(PW_RENDERFULLCONTENT) – darbojas arī tad, ja logu aizsedz
citi logi (Chrome/Edge ar GPU renderēšanu). Tas ir "bez API" ceļš, lai skatītos, piemēram,
Google Nest kameru pārlūkā (home.google.com). Minimizētu logu Windows nerenderē.
"""
from __future__ import annotations

import ctypes
import logging
import os
import sys
import threading
from ctypes import wintypes

import numpy as np

log = logging.getLogger("radar.wincap")
IS_WIN = sys.platform == "win32"
PW_RENDERFULLCONTENT = 0x2
DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_CLOAKED = 14
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x80
GW_OWNER = 4
SRCCOPY = 0x00CC0020
CAPTUREBLT = 0x40000000
_dpi_done = threading.Lock()
_dpi_set = False


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD), ("szDevice", wintypes.WCHAR * 32)]


if IS_WIN:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    try:
        dwmapi = ctypes.WinDLL("dwmapi")
    except OSError:  # pragma: no cover
        dwmapi = None
    H = wintypes.HANDLE
    user32.GetDC.argtypes, user32.GetDC.restype = [wintypes.HWND], wintypes.HDC
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    user32.PrintWindow.argtypes, user32.PrintWindow.restype = [wintypes.HWND, wintypes.HDC, wintypes.UINT], wintypes.BOOL
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindow.argtypes, user32.GetWindow.restype = [wintypes.HWND, wintypes.UINT], wintypes.HWND
    user32.GetWindowLongW.argtypes, user32.GetWindowLongW.restype = [wintypes.HWND, ctypes.c_int], wintypes.LONG
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
    MONITORENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                                         ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
    user32.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.POINTER(wintypes.RECT), MONITORENUMPROC, wintypes.LPARAM]
    user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFOEXW)]
    gdi32.CreateCompatibleDC.argtypes, gdi32.CreateCompatibleDC.restype = [wintypes.HDC], wintypes.HDC
    gdi32.CreateCompatibleBitmap.argtypes, gdi32.CreateCompatibleBitmap.restype = [wintypes.HDC, ctypes.c_int, ctypes.c_int], wintypes.HBITMAP
    gdi32.SelectObject.argtypes, gdi32.SelectObject.restype = [wintypes.HDC, wintypes.HGDIOBJ], wintypes.HGDIOBJ
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    gdi32.BitBlt.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                             wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD]
    gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p,
                                ctypes.POINTER(BITMAPINFO), wintypes.UINT]
    kernel32.OpenProcess.argtypes, kernel32.OpenProcess.restype = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                     ctypes.POINTER(wintypes.DWORD)]


def ensure_dpi_aware():
    """Fiziskie pikseļi (nevis mērogotie) – citādi 150 % mērogā uztvertais logs ir apgriezts."""
    global _dpi_set
    if not IS_WIN or _dpi_set:
        return
    with _dpi_done:
        if _dpi_set:
            return
        _dpi_set = True
        try:
            if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):  # PER_MONITOR_AWARE_V2
                return
        except Exception:
            pass
        try:
            ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
            return
        except Exception:
            pass
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


def _text(hwnd) -> str:
    n = user32.GetWindowTextLengthW(hwnd)
    if n <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def _process_name(hwnd) -> tuple[str, int]:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    name = ""
    h = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if h:
        try:
            buf = ctypes.create_unicode_buffer(1024)
            sz = wintypes.DWORD(1024)
            if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(sz)):
                name = os.path.basename(buf.value)
        finally:
            kernel32.CloseHandle(h)
    return name, pid.value


def _cloaked(hwnd) -> bool:
    if dwmapi is None:
        return False
    v = wintypes.DWORD()
    try:
        dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), DWMWA_CLOAKED, ctypes.byref(v), ctypes.sizeof(v))
    except Exception:
        return False
    return bool(v.value)


def _rect(hwnd) -> tuple[int, int, int, int]:
    r = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def _frame_rect(hwnd) -> tuple[int, int, int, int]:
    """Redzamās loga robežas (bez Win10/11 neredzamajām 7 px malām)."""
    if dwmapi is not None:
        r = wintypes.RECT()
        try:
            if dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), DWMWA_EXTENDED_FRAME_BOUNDS,
                                            ctypes.byref(r), ctypes.sizeof(r)) == 0:
                return r.left, r.top, r.right, r.bottom
        except Exception:
            pass
    return _rect(hwnd)


def list_windows(min_w: int = 120, min_h: int = 80) -> list[dict]:
    """Redzamie augšējā līmeņa logi ar virsrakstu (uzdevumjoslas logi)."""
    if not IS_WIN:
        return []
    ensure_dpi_aware()
    out = []
    own_pid = os.getpid()

    def cb(hwnd, _):
        try:
            if not user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, GW_OWNER):
                return True
            if user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW or _cloaked(hwnd):
                return True
            title = _text(hwnd)
            if not title.strip():
                return True
            x1, y1, x2, y2 = _frame_rect(hwnd)
            mini = bool(user32.IsIconic(hwnd))
            if not mini and (x2 - x1 < min_w or y2 - y1 < min_h):
                return True
            proc, pid = _process_name(hwnd)
            if pid == own_pid:
                return True
            out.append({"hwnd": int(hwnd), "title": title, "process": proc, "pid": pid,
                        "x": x1, "y": y1, "w": x2 - x1, "h": y2 - y1, "minimized": mini})
        except Exception:  # pragma: no cover
            pass
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return out


def find_window(title: str, process: str | None = None) -> int | None:
    """Logs, kura virsraksts satur `title` (reģistrnejutīgi): priekšroka precīzai sakritībai, tad
    lielākajam neminimizētajam."""
    t = (title or "").casefold()
    p = (process or "").casefold()
    cands = [w for w in list_windows(1, 1) if t in w["title"].casefold()
             and (not p or w["process"].casefold() == p)]
    if not cands:
        return None
    cands.sort(key=lambda w: (w["title"].casefold() == t, not w["minimized"], w["w"] * w["h"]), reverse=True)
    return cands[0]["hwnd"]


def window_alive(hwnd: int) -> bool:
    return IS_WIN and bool(user32.IsWindow(hwnd))


def _bitmap_to_array(memdc, hbmp, w: int, h: int) -> np.ndarray:
    bmi = BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth, bmi.bmiHeader.biHeight = w, -h   # augšup-lejup
    bmi.bmiHeader.biPlanes, bmi.bmiHeader.biBitCount, bmi.bmiHeader.biCompression = 1, 32, 0
    buf = np.empty((h, w, 4), np.uint8)
    if not gdi32.GetDIBits(memdc, hbmp, 0, h, buf.ctypes.data, ctypes.byref(bmi), 0):
        raise OSError("GetDIBits neizdevās")
    return buf


def capture_window(hwnd: int, client_only: bool = False) -> np.ndarray:
    """BGR kadrs no loga (arī aizsegta). Izmet RuntimeError, ja logs minimizēts/nav."""
    if not IS_WIN:
        raise RuntimeError("Logu uztveršana pieejama tikai Windows")
    ensure_dpi_aware()
    if not user32.IsWindow(hwnd):
        raise RuntimeError("Logs vairs neeksistē")
    if user32.IsIconic(hwnd):
        raise RuntimeError("Logs ir minimizēts – atjaunojiet to (drīkst aizsegt ar citiem logiem)")
    wx1, wy1, wx2, wy2 = _rect(hwnd)
    w, h = wx2 - wx1, wy2 - wy1
    if w <= 0 or h <= 0:
        raise RuntimeError("Loga izmērs ir 0")
    sdc = user32.GetDC(None)
    memdc = gdi32.CreateCompatibleDC(sdc)
    hbmp = gdi32.CreateCompatibleBitmap(sdc, w, h)
    old = gdi32.SelectObject(memdc, hbmp)
    try:
        ok = user32.PrintWindow(hwnd, memdc, PW_RENDERFULLCONTENT)
        gdi32.SelectObject(memdc, old)
        if not ok:
            raise RuntimeError("PrintWindow neizdevās")
        img = _bitmap_to_array(memdc, hbmp, w, h)
    finally:
        gdi32.DeleteObject(hbmp)
        gdi32.DeleteDC(memdc)
        user32.ReleaseDC(None, sdc)
    if client_only:
        r = wintypes.RECT()
        user32.GetClientRect(hwnd, ctypes.byref(r))
        pt = wintypes.POINT(0, 0)
        user32.ClientToScreen(hwnd, ctypes.byref(pt))
        x1, y1 = pt.x - wx1, pt.y - wy1
        x2, y2 = x1 + r.right, y1 + r.bottom
    else:
        fx1, fy1, fx2, fy2 = _frame_rect(hwnd)
        x1, y1, x2, y2 = fx1 - wx1, fy1 - wy1, fx2 - wx1, fy2 - wy1
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(w, x2), min(h, y2)
    if x2 - x1 < 2 or y2 - y1 < 2:
        x1, y1, x2, y2 = 0, 0, w, h
    return np.ascontiguousarray(img[y1:y2, x1:x2, :3])


def list_monitors() -> list[dict]:
    """Monitori tādā pašā secībā kā mss (1 = pirmais); 0 = visa virtuālā darbvirsma."""
    if not IS_WIN:
        try:
            import mss
            with mss.mss() as s:
                return [{"index": i, "x": m["left"], "y": m["top"], "w": m["width"], "h": m["height"],
                         "primary": i == 1, "name": f"Monitor {i}"} for i, m in enumerate(s.monitors) if i]
        except Exception:
            return []
    ensure_dpi_aware()
    mons = []

    def cb(hmon, hdc, lprc, _):
        mi = MONITORINFOEXW()
        mi.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            r = mi.rcMonitor
            mons.append({"index": len(mons) + 1, "x": r.left, "y": r.top, "w": r.right - r.left,
                         "h": r.bottom - r.top, "primary": bool(mi.dwFlags & 1), "name": mi.szDevice})
        return True

    user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(cb), 0)
    return mons


def capture_screen_gdi(x: int, y: int, w: int, h: int) -> np.ndarray:
    """Ekrāna apgabals ar BitBlt (rezerves variants, ja nav mss)."""
    if not IS_WIN:
        raise RuntimeError("GDI uztveršana pieejama tikai Windows")
    ensure_dpi_aware()
    sdc = user32.GetDC(None)
    memdc = gdi32.CreateCompatibleDC(sdc)
    hbmp = gdi32.CreateCompatibleBitmap(sdc, w, h)
    old = gdi32.SelectObject(memdc, hbmp)
    try:
        if not gdi32.BitBlt(memdc, 0, 0, w, h, sdc, x, y, SRCCOPY | CAPTUREBLT):
            raise RuntimeError("BitBlt neizdevās")
        gdi32.SelectObject(memdc, old)
        img = _bitmap_to_array(memdc, hbmp, w, h)
    finally:
        gdi32.DeleteObject(hbmp)
        gdi32.DeleteDC(memdc)
        user32.ReleaseDC(None, sdc)
    return np.ascontiguousarray(img[:, :, :3])
