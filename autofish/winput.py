"""Input keyboard/mouse dan pendeteksi jendela game (Win32)."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import re
import sys
import time

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

# Proses hub sendiri tidak boleh pernah dianggap sebagai jendela game, meskipun
# pengguna keliru memasukkannya ke target_processes.
OWN_PROCESS_NAMES = frozenset({"gta-script-hub.exe", "gta-script-hub"})


def _own_process_names() -> set[str]:
    names = set(OWN_PROCESS_NAMES)
    try:
        exe = os.path.basename(sys.executable or "").lower()
        if exe:
            names.add(exe)
    except Exception:
        pass
    return names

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
KEYEVENTF_SCANCODE = 0x0008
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
GA_ROOTOWNER = 3
SW_SHOW = 5
SW_MINIMIZE = 6
SW_RESTORE = 9

# "vk" mengirim VK + scancode sekaligus (perilaku yang terbukti diterima game);
# "scan" hanya scancode dan dipertahankan sebagai mode low-level/legacy.
INPUT_MODE = "vk"
_DPI_MODE = None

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
user32.GetWindowTextW.argtypes = (wt.HWND, wt.LPWSTR, ctypes.c_int)
user32.GetWindowTextW.restype = ctypes.c_int
user32.IsWindow.argtypes = (wt.HWND,)
user32.IsWindow.restype = wt.BOOL
user32.IsWindowVisible.argtypes = (wt.HWND,)
user32.IsWindowVisible.restype = wt.BOOL
user32.IsIconic.argtypes = (wt.HWND,)
user32.IsIconic.restype = wt.BOOL
user32.ShowWindow.argtypes = (wt.HWND, ctypes.c_int)
user32.ShowWindow.restype = wt.BOOL
user32.ShowWindowAsync.argtypes = (wt.HWND, ctypes.c_int)
user32.ShowWindowAsync.restype = wt.BOOL
user32.SetForegroundWindow.argtypes = (wt.HWND,)
user32.SetForegroundWindow.restype = wt.BOOL
user32.BringWindowToTop.argtypes = (wt.HWND,)
user32.BringWindowToTop.restype = wt.BOOL
user32.SetFocus.argtypes = (wt.HWND,)
user32.SetFocus.restype = wt.HWND
user32.AttachThreadInput.argtypes = (wt.DWORD, wt.DWORD, wt.BOOL)
user32.AttachThreadInput.restype = wt.BOOL
kernel32.GetCurrentThreadId.restype = wt.DWORD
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
    try:
        return int(user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))) > 0
    except Exception:
        return False


def set_input_mode(mode: str) -> str:
    """Pilih metode keystroke: 'vk' (VK + scancode, default) atau 'scan'."""
    global INPUT_MODE
    text = str(mode or "").strip().lower()
    INPUT_MODE = "scan" if text == "scan" else "vk"
    return INPUT_MODE


def input_mode() -> str:
    return INPUT_MODE


def _keyboard_input(vk: int, scan: int, flags: int) -> INPUT:
    inp = INPUT(type=INPUT_KEYBOARD)
    inp.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)
    return inp


def send_key(name: str, hold: float = 0.055):
    """Tekan tombol dengan VK + scancode (default) agar terbaca game.

    Mode 'vk' mengirim virtual key beserta scancode tanpa flag KEYEVENTF_SCANCODE,
    sama seperti perilaku macro yang terbukti bekerja di game. Mode 'scan' hanya
    mengirim scancode untuk kompatibilitas low-level/legacy.
    """
    vk, scan, ext = key_spec(name)
    base = KEYEVENTF_EXTENDEDKEY if ext else 0
    if INPUT_MODE == "scan" and scan:
        down = _keyboard_input(0, scan, base | KEYEVENTF_SCANCODE)
        up = _keyboard_input(0, scan, base | KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP)
    else:
        down = _keyboard_input(vk, scan, base)
        up = _keyboard_input(vk, scan, base | KEYEVENTF_KEYUP)
    hold = max(0.001, float(hold))
    down_ok = _send_input(down)
    try:
        time.sleep(hold)
    finally:
        up_ok = _send_input(up)
    return down_ok is not False and up_ok is not False


def press_sequence(keys, hold: float = 0.08, gap: float = 0.12):
    """Kirim rangkaian tombol (mis. ALT -> N -> Y) dengan jeda eksplisit."""
    names = [str(k) for k in keys]
    for index, name in enumerate(names):
        send_key(name, hold)
        if index < len(names) - 1 and gap > 0:
            time.sleep(gap)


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


def send_click(x: float, y: float, hold: float = 0.045, settle: float = 0.05):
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
    time.sleep(max(0.0, float(settle)))
    dn = INPUT(type=INPUT_MOUSE)
    dn.mi = MOUSEINPUT(
        dx=0, dy=0, mouseData=0, dwFlags=MOUSEEVENTF_LEFTDOWN, time=0, dwExtraInfo=0
    )
    up = INPUT(type=INPUT_MOUSE)
    up.mi = MOUSEINPUT(
        dx=0, dy=0, mouseData=0, dwFlags=MOUSEEVENTF_LEFTUP, time=0, dwExtraInfo=0
    )
    down_ok = _send_input(dn)
    try:
        time.sleep(max(0.001, float(hold)))
    finally:
        up_ok = _send_input(up)
    return down_ok is not False and up_ok is not False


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


def _window_title(hwnd) -> str:
    try:
        buf = ctypes.create_unicode_buffer(512)
        user32.GetWindowTextW(hwnd, buf, 512)
        return buf.value
    except Exception:
        return ""


def foreground_process_name() -> str | None:
    hwnd = user32.GetForegroundWindow()
    return window_process_name(hwnd) if hwnd else None


def client_rect(hwnd):
    """Area client (x, y, w, h) dalam koordinat layar, atau None."""
    if not hwnd:
        return None
    rect = wt.RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
        return None
    w, h = rect.right - rect.left, rect.bottom - rect.top
    if w < 320 or h < 240:
        return None
    pt = wt.POINT(0, 0)
    if not user32.ClientToScreen(hwnd, ctypes.byref(pt)):
        return None
    return (pt.x, pt.y, w, h)


def _root_window(hwnd):
    if not hwnd:
        return hwnd
    return user32.GetAncestor(hwnd, GA_ROOTOWNER) or user32.GetAncestor(
        hwnd, GA_ROOT
    ) or hwnd


def _top_level_windows():
    handles = []
    proc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)(
        lambda hwnd, _lparam: handles.append(hwnd) or True
    )
    try:
        user32.EnumWindows(proc, 0)
    except Exception:
        pass
    return handles


def find_game_window(targets):
    """Cari hwnd game: foreground dulu, lalu jendela terlihat terbesar."""
    own = _own_process_names()
    wanted = {str(t).lower() for t in targets or ()} - own
    if not wanted:
        return None
    foreground = _root_window(user32.GetForegroundWindow())
    candidates = []
    if foreground:
        candidates.append(foreground)
    candidates.extend(_top_level_windows())
    seen = set()
    best = None
    best_area = 0
    for hwnd in candidates:
        if not hwnd or hwnd in seen:
            continue
        seen.add(hwnd)
        try:
            if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
                continue
            name = window_process_name(hwnd)
            if name in own or name not in wanted:
                continue
        except Exception:
            continue
        rect = client_rect(hwnd)
        if rect is None:
            continue
        if hwnd == foreground:
            return hwnd
        area = rect[2] * rect[3]
        if area > best_area:
            best, best_area = hwnd, area
    return best


def window_alive(hwnd) -> bool:
    try:
        return bool(hwnd) and bool(user32.IsWindow(hwnd))
    except Exception:
        return False


def is_foreground(hwnd) -> bool:
    try:
        return _root_window(user32.GetForegroundWindow()) == hwnd
    except Exception:
        return False


def foreground_game_rect(targets):
    """Bila jendela terdepan milik proses game: (x, y, w, h) area client di layar."""
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    root = _root_window(hwnd)
    name = window_process_name(root)
    if name is None or name in _own_process_names():
        return None
    wanted = {str(t).lower() for t in targets or ()}
    if name not in wanted:
        return None
    return client_rect(root)


def _window_pid(hwnd):
    pid = wt.DWORD(0)
    try:
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    except Exception:
        return None
    return int(pid.value) if pid.value else None


_PYTHON_PROCESS_NAMES = frozenset({"python.exe", "pythonw.exe"})


def _is_hub_window(hwnd, own_pid: int, hub_names) -> bool:
    """True hanya untuk jendela hub/aplikasi sendiri, bukan proses asing."""
    if _window_pid(hwnd) == own_pid:
        return True
    name = window_process_name(hwnd)
    if name in hub_names:
        return True
    # Mode source/dev: hub (webview) dan worker berjalan di proses Python
    # terpisah, sehingga pid berbeda; judul jendela hub memuat "gta-script-hub".
    if name in _PYTHON_PROCESS_NAMES:
        return "gta-script-hub" in _window_title(hwnd).lower()
    return False


def minimize_hub_windows() -> int:
    """Minimize hanya jendela hub/proses sendiri yang terlihat.

    Jendela proses lain (Discord, Explorer, dsb.) tidak pernah disentuh.
    """
    own_pid = os.getpid()
    hub_names = set(OWN_PROCESS_NAMES)
    minimized = 0
    seen = set()
    for hwnd in _top_level_windows():
        root = _root_window(hwnd)
        if not root or root in seen:
            continue
        seen.add(root)
        try:
            if not user32.IsWindowVisible(root) or user32.IsIconic(root):
                continue
            if not _is_hub_window(root, own_pid, hub_names):
                continue
            if user32.ShowWindow(root, SW_MINIMIZE):
                minimized += 1
        except Exception:
            continue
    return minimized


def _is_foreground_root(hwnd) -> bool:
    try:
        fg = user32.GetForegroundWindow()
        return bool(fg) and _root_window(fg) == hwnd
    except Exception:
        return False


def force_foreground(hwnd) -> bool:
    """Bawa hwnd game yang sudah lolos allowlist menjadi foreground."""
    if not hwnd or not window_alive(hwnd):
        return False
    if _is_foreground_root(hwnd):
        return True
    try:
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        user32.ShowWindowAsync(hwnd, SW_SHOW)
    except Exception:
        pass
    try:
        user32.BringWindowToTop(hwnd)
        if user32.SetForegroundWindow(hwnd) and _is_foreground_root(hwnd):
            return True
    except Exception:
        pass
    # Bypass foreground lock Windows dengan menempelkan thread input.
    cur_tid = 0
    attached = []
    try:
        cur_tid = int(kernel32.GetCurrentThreadId())
        fg = user32.GetForegroundWindow()
        fg_root = _root_window(fg) if fg else None
        target_tid = int(user32.GetWindowThreadProcessId(hwnd, None) or 0)
        fg_tid = (
            int(user32.GetWindowThreadProcessId(fg_root, None) or 0)
            if fg_root and fg_root != hwnd
            else 0
        )
        for tid in (fg_tid, target_tid):
            if tid and tid != cur_tid and tid not in attached:
                if user32.AttachThreadInput(cur_tid, tid, True):
                    attached.append(tid)
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        user32.SetFocus(hwnd)
    except Exception:
        pass
    finally:
        for tid in attached:
            try:
                user32.AttachThreadInput(cur_tid, tid, False)
            except Exception:
                pass
    return _is_foreground_root(hwnd)


def activate_game_window(targets) -> bool:
    """Fokuskan jendela game dari daftar target, tanpa menyentuh proses asing.

    Bila jendela game ditemukan, jendela hub sendiri diminimalkan lebih dulu
    agar tidak menutupi/mencuri fokus. Bila game tidak ditemukan, tidak ada
    jendela yang diubah.
    """
    hwnd = find_game_window(targets)
    if not hwnd:
        return False
    if _is_foreground_root(hwnd):
        return True
    minimize_hub_windows()
    force_foreground(hwnd)
    return _is_foreground_root(hwnd)


def key_down(vk: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def enable_dpi_awareness():
    """Aktifkan Per-Monitor DPI Awareness V2 agar koordinat klik 1:1 piksel.

    Idempoten: hasil percobaan pertama di-cache, dan fungsi ini juga dipanggil
    saat modul diimpor supaya proses Python (bukan hanya engine) sadar DPI.
    """
    global _DPI_MODE
    if _DPI_MODE is not None:
        return _DPI_MODE
    mode = "unavailable"
    try:
        set_context = user32.SetProcessDpiAwarenessContext
        set_context.argtypes = (ctypes.c_void_p,)
        set_context.restype = wt.BOOL
        if set_context(ctypes.c_void_p(-4)):
            mode = "per-monitor-v2"
    except Exception:
        pass
    if mode == "unavailable":
        try:
            result = ctypes.windll.shcore.SetProcessDpiAwareness(2)
            if result == 0:
                mode = "per-monitor"
        except Exception:
            pass
    if mode == "unavailable":
        try:
            if user32.SetProcessDPIAware():
                mode = "system"
        except Exception:
            pass
    _DPI_MODE = mode
    return mode


def beep(freq=880, ms=180):
    try:
        import winsound

        winsound.Beep(freq, ms)
    except Exception:
        pass


# Per-Monitor DPI Awareness harus aktif sebelum koordinat window dipakai.
try:
    enable_dpi_awareness()
except Exception:
    pass
