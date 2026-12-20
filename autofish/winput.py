"""Input keyboard/mouse dan pendeteksi jendela game (Win32)."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import re
import time

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

ULONG_PTR = ctypes.c_size_t


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wt.WORD),
        ("wScan", wt.WORD),
        ("dwFlags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wt.LONG),
        ("dy", wt.LONG),
        ("mouseData", wt.DWORD),
        ("dwFlags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wt.DWORD), ("u", INPUTUNION)]


INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_EXTENDEDKEY = 0x0001
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
GA_ROOT = 2

user32.SendInput.argtypes = (wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
user32.SendInput.restype = wt.UINT
user32.MapVirtualKeyW.argtypes = (wt.UINT, wt.UINT)
user32.MapVirtualKeyW.restype = wt.UINT
user32.GetAsyncKeyState.argtypes = (ctypes.c_int,)
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.GetForegroundWindow.restype = wt.HWND
user32.GetAncestor.argtypes = (wt.HWND, wt.UINT)
user32.GetAncestor.restype = wt.HWND
user32.GetClientRect.argtypes = (wt.HWND, ctypes.POINTER(wt.RECT))
user32.ClientToScreen.argtypes = (wt.HWND, ctypes.POINTER(wt.POINT))
user32.GetWindowThreadProcessId.argtypes = (wt.HWND, ctypes.POINTER(wt.DWORD))
kernel32.OpenProcess.argtypes = (wt.DWORD, wt.BOOL, wt.DWORD)
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = (
    wt.HANDLE,
    wt.DWORD,
    wt.LPWSTR,
    ctypes.POINTER(wt.DWORD),
)
kernel32.CloseHandle.argtypes = (wt.HANDLE,)

SPECIAL_KEYS = {
    "ALT": (0x12, 0x38, False),
    "CTRL": (0x11, 0x1D, False),
    "SHIFT": (0x10, 0x2A, False),
    "SPACE": (0x20, 0x39, False),
    "ENTER": (0x0D, 0x1C, False),
    "ESC": (0x1B, 0x01, False),
    "TAB": (0x09, 0x0F, False),
    "BACKSPACE": (0x08, 0x0E, False),
    "DELETE": (0x2E, 0x53, True),
    "INSERT": (0x2D, 0x52, True),
    "HOME": (0x24, 0x47, True),
    "END": (0x23, 0x4F, True),
    "UP": (0x26, 0x48, True),
    "DOWN": (0x28, 0x50, True),
    "LEFT": (0x25, 0x4B, True),
    "RIGHT": (0x27, 0x4D, True),
    "PGUP": (0x21, 0x49, True),
    "PGDN": (0x22, 0x51, True),
}
PUNCT_KEYS = {
    "/": 0xBF,
    ".": 0xBE,
    ",": 0xBC,
    ";": 0xBA,
    "'": 0xDE,
    "\\": 0xDC,
    "[": 0xDB,
    "]": 0xDD,
    "-": 0xBD,
    "=": 0xBB,
}


def key_spec(name: str):
    """Nama tombol (mis. 'n', '/', 'ALT', 'F8') -> (vk, scancode, extended)."""
    if not isinstance(name, str) or not name:
        raise ValueError("tombol tidak dikenal: %r" % (name,))
    up = name.upper()
    if up in SPECIAL_KEYS:
        return SPECIAL_KEYS[up]
    if re.fullmatch(r"F([1-9]|1[0-9]|2[0-4])", up):
        vk = 0x70 + int(up[1:]) - 1
        return vk, user32.MapVirtualKeyW(vk, 0), False
    if len(name) == 1:
        if name in PUNCT_KEYS:
            vk = PUNCT_KEYS[name]
        elif name.isalnum():
            vk = ord(up)
        else:
            raise ValueError("tombol tidak dikenal: %r" % name)
        return vk, user32.MapVirtualKeyW(vk, 0), False
    raise ValueError("tombol tidak dikenal: %r" % name)


def _send_input(inp: INPUT):
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def send_key(name: str, hold: float = 0.055):
    """Tekan tombol dengan VK + scancode (lebih aman untuk game/DirectInput)."""
    vk, scan, ext = key_spec(name)
    flags = KEYEVENTF_EXTENDEDKEY if ext else 0
    down = INPUT(type=INPUT_KEYBOARD)
    down.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)
    up = INPUT(type=INPUT_KEYBOARD)
    up.ki = KEYBDINPUT(
        wVk=vk, wScan=scan, dwFlags=flags | KEYEVENTF_KEYUP, time=0, dwExtraInfo=0
    )
    _send_input(down)
    try:
        time.sleep(hold)
    finally:
        _send_input(up)


def virtual_desktop_rect():
    vx = int(user32.GetSystemMetrics(SM_XVIRTUALSCREEN))
    vy = int(user32.GetSystemMetrics(SM_YVIRTUALSCREEN))
    vw = int(user32.GetSystemMetrics(SM_CXVIRTUALSCREEN))
    vh = int(user32.GetSystemMetrics(SM_CYVIRTUALSCREEN))
    if vw <= 1 or vh <= 1:
        vx, vy = 0, 0
        vw = int(user32.GetSystemMetrics(0))
        vh = int(user32.GetSystemMetrics(1))
    return (vx, vy, vw, vh)


def normalize_click(x: float, y: float, desktop_rect):
    vx, vy, vw, vh = (float(v) for v in desktop_rect)
    if vw <= 1 or vh <= 1:
        return (0, 0)
    nx = int(round((float(x) - vx) * 65535.0 / (vw - 1.0)))
    ny = int(round((float(y) - vy) * 65535.0 / (vh - 1.0)))
    return (max(0, min(65535, nx)), max(0, min(65535, ny)))


def send_click(x: float, y: float, hold: float = 0.045):
    nx, ny = normalize_click(x, y, virtual_desktop_rect())
    mv = INPUT(type=INPUT_MOUSE)
    mv.mi = MOUSEINPUT(
        dx=nx,
        dy=ny,
        mouseData=0,
        dwFlags=MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK,
        time=0,
        dwExtraInfo=0,
    )
    _send_input(mv)
    time.sleep(0.05)
    dn = INPUT(type=INPUT_MOUSE)
    dn.mi = MOUSEINPUT(
        dx=0, dy=0, mouseData=0, dwFlags=MOUSEEVENTF_LEFTDOWN, time=0, dwExtraInfo=0
    )
    up = INPUT(type=INPUT_MOUSE)
    up.mi = MOUSEINPUT(
        dx=0, dy=0, mouseData=0, dwFlags=MOUSEEVENTF_LEFTUP, time=0, dwExtraInfo=0
    )
    _send_input(dn)
    try:
        time.sleep(hold)
    finally:
        _send_input(up)


def window_process_name(hwnd) -> str | None:
    pid = wt.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return None
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wt.DWORD(1024)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value).lower()
    finally:
        kernel32.CloseHandle(handle)
    return None


def foreground_process_name() -> str | None:
    hwnd = user32.GetForegroundWindow()
    return window_process_name(hwnd) if hwnd else None


def foreground_game_rect(targets):
    """Bila jendela terdepan milik proses game: (x, y, w, h) area client di layar."""
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    root = user32.GetAncestor(hwnd, GA_ROOT) or hwnd
    name = window_process_name(root)
    if name not in targets:
        return None
    rect = wt.RECT()
    if not user32.GetClientRect(root, ctypes.byref(rect)):
        return None
    w, h = rect.right - rect.left, rect.bottom - rect.top
    if w < 320 or h < 240:
        return None
    pt = wt.POINT(0, 0)
    if not user32.ClientToScreen(root, ctypes.byref(pt)):
        return None
    return (pt.x, pt.y, w, h)


def key_down(vk: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def enable_dpi_awareness():
    """Aktifkan Per-Monitor DPI Awareness V2 agar koordinat klik 1:1 piksel."""
    try:
        set_context = user32.SetProcessDpiAwarenessContext
        set_context.argtypes = (ctypes.c_void_p,)
        set_context.restype = wt.BOOL
        if set_context(ctypes.c_void_p(-4)):
            return "per-monitor-v2"
    except Exception:
        pass
    try:
        result = ctypes.windll.shcore.SetProcessDpiAwareness(2)
        if result == 0:
            return "per-monitor"
    except Exception:
        pass
    try:
        if user32.SetProcessDPIAware():
            return "system"
    except Exception:
        pass
    return "unavailable"


def beep(freq=880, ms=180):
    try:
        import winsound

        winsound.Beep(freq, ms)
    except Exception:
        pass
