"""Regresi live 1278x1022, matriks multi-resolusi, input VK, dan fokus hub.

Frame sintetis ``frame_0..frame_4`` (1278x1022) mereproduksi kondisi
pemancingan yang gagal: prompt ``Tekan [ Y ] sekarang!`` terdeteksi namun
tekanan tombol diabaikan game karena mode input lama (scancode-only) dan
jendela hub tetap foreground.  Frame sengaja hanya memuat latar gelap dan
aset HUD, tanpa data akun, chat, atau layar desktop pengguna. Tes di sini
mengunci:

* hanya ``frame_2`` yang membaca prompt Y (frame lain tidak boleh menebak);
* prompt N/Y/ALT tetap terbaca pada resolusi 4:3, 16:9, 16:10, ultrawide,
  dan 1280x1024/1278x1022 dengan widescreen on/off/auto;
* keystroke default memakai VK + scancode, tanpa ``KEYEVENTF_SCANCODE``,
  dengan hold default 0.055 dtk dan melaporkan kegagalan ``SendInput``;
* helper fokus hanya menyentuh jendela game allowlist dan jendela hub sendiri.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

import autofish.bot as bot_module
from autofish import engine, vision, winput
from autofish.bot import Bot, REF_H
from autofish.config import DEFAULT_CONFIG
from autofish.vision import read_template

FIXTURES = Path(__file__).resolve().parent / "fixtures"
LIVE_FRAMES = FIXTURES / "live_1278x1022"
LIVE_KEYS = {
    "frame_0": None,
    "frame_1": None,
    "frame_2": "Y",
    "frame_3": None,
    "frame_4": None,
}

MATRIX_RESOLUTIONS = [
    (1024, 768),
    (1278, 1022),
    (1280, 1024),
    (1280, 720),
    (1920, 1080),
    (2560, 1080),
]


def _bot(width: int, height: int, **overrides) -> Bot:
    cfg = dict(DEFAULT_CONFIG)
    cfg.update(overrides)
    bot = Bot(cfg, quiet=True)
    bot.prepare(width, height)
    return bot


def _read_frame(name: str) -> np.ndarray:
    path = LIVE_FRAMES / (name + ".png")
    if not path.is_file():
        pytest.skip("frame live tidak tersedia: %s" % path)
    frame = cv2.imread(str(path))
    assert frame is not None, "frame live tidak terbaca: %s" % path
    return frame


# ---------------------------------------------------------------------------
# Live 1278x1022 frames
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("frame_name,expected", sorted(LIVE_KEYS.items()))
def test_live_1278x1022_prompt_key_detection(frame_name, expected):
    frame = _read_frame(frame_name)
    assert frame.shape[:2] == (1022, 1278)
    bot = _bot(1278, 1022)
    gray = vision.to_gray(frame)
    key, score = bot._match_key(gray)
    assert key == expected, "%s: dapat %r skor %.3f" % (frame_name, key, score)
    if expected is not None:
        assert score >= bot.thr


@pytest.mark.parametrize("frame_name", sorted(LIVE_KEYS))
def test_live_1278x1022_bar_and_title_detection(frame_name):
    """frame_2 menampilkan bar IKAN MENGGIGIT; frame lain tanpa bar/title.

    Anchor inventaris jatuh ke koordinat cadangan fraksi layar yang aman dan
    tidak bergantung pada koordinat absolut 1918x1078.
    """
    frame = _read_frame(frame_name)
    bot = _bot(1278, 1022)
    gray = vision.to_gray(frame)
    assert bot._match_bar(gray) == ("bite" if frame_name == "frame_2" else None)
    assert bot._match_title(gray) is None
    bait = bot._locate_bait(gray)
    use = bot._locate_use(gray)
    assert bait[0] == pytest.approx(1278 * 0.2853, abs=1.0)
    assert bait[1] == pytest.approx(1022 * 0.3636, abs=1.0)
    assert use[0] == pytest.approx(1278 * 0.5881, abs=1.0)
    assert use[1] == pytest.approx(1022 * 0.4981, abs=1.0)


# ---------------------------------------------------------------------------
# Multi-resolution / widescreen prompt matrix
# ---------------------------------------------------------------------------


def _prompt_frame(width: int, height: int, key: str) -> np.ndarray:
    """Frame sintetis dengan glyph prompt di tengah, skala HUD seragam."""
    frame = np.full((height, width), 30, dtype=np.uint8)
    template = read_template("key_" + key.lower())
    scale = height / float(REF_H)
    tw = max(1, int(round(template.shape[1] * scale)))
    th = max(1, int(round(template.shape[0] * scale)))
    interpolation = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR
    resized = cv2.resize(template, (tw, th), interpolation=interpolation)
    x = int(round(width / 2.0 - tw / 2.0))
    y = min(int(round(975 * scale)), height - th - 1)
    x = max(0, min(x, width - tw - 1))
    frame[y:y + th, x:x + tw] = resized
    return frame


@pytest.mark.parametrize("width,height", MATRIX_RESOLUTIONS)
@pytest.mark.parametrize("widescreen", ["off", "on", "auto"])
@pytest.mark.parametrize("key", ["N", "Y", "ALT"])
def test_prompt_key_detected_across_resolutions_and_widescreen(
    width, height, widescreen, key
):
    bot = _bot(width, height, widescreen=widescreen)
    gray = _prompt_frame(width, height, key)
    found, score = bot._match_key(gray)
    assert found == key, (
        "%dx%d ws=%s: %s terbaca %r (skor %.3f)"
        % (width, height, widescreen, key, found, score)
    )
    assert score >= bot.thr


@pytest.mark.parametrize("width,height", MATRIX_RESOLUTIONS)
@pytest.mark.parametrize("widescreen", ["off", "on"])
def test_blank_prompt_not_guessed_across_resolutions(width, height, widescreen):
    bot = _bot(width, height, widescreen=widescreen)
    gray = np.full((height, width), 30, dtype=np.uint8)
    assert bot._match_key(gray) == (None, 0.0)


# ---------------------------------------------------------------------------
# VK + scancode input behavior
# ---------------------------------------------------------------------------


def test_send_key_default_hold_uses_vk_and_scancode(monkeypatch):
    sent = []
    slept = []
    monkeypatch.setattr(winput, "_send_input", lambda inp: sent.append(inp) or True)
    monkeypatch.setattr(winput.time, "sleep", lambda delay: slept.append(delay))
    winput.set_input_mode("vk")
    try:
        assert winput.send_key("Y") is True
    finally:
        winput.set_input_mode("vk")
    assert len(sent) == 2
    down, up = sent
    vk, scan, _ext = winput.key_spec("Y")
    assert down.ki.wVk == vk and down.ki.wScan == scan
    assert up.ki.wVk == vk and up.ki.wScan == scan
    assert not down.ki.dwFlags & winput.KEYEVENTF_SCANCODE
    assert up.ki.dwFlags & winput.KEYEVENTF_KEYUP
    assert slept == [0.055]


def test_send_key_reports_sendinput_failure(monkeypatch):
    monkeypatch.setattr(winput, "_send_input", lambda inp: False)
    monkeypatch.setattr(winput.time, "sleep", lambda delay: None)
    winput.set_input_mode("vk")
    try:
        assert winput.send_key("N") is False
    finally:
        winput.set_input_mode("vk")


def test_live_actuator_drops_failed_send_from_action_log(monkeypatch):
    bot = Bot(dict(DEFAULT_CONFIG), quiet=True, clock=lambda: 1.0)
    bot.focus_probe = lambda: True
    actuator = bot_module.LiveActuator(bot)
    monkeypatch.setattr(winput, "send_key", lambda name, hold=0.055: False)
    monkeypatch.setattr(winput, "send_click", lambda x, y, hold=0.045, settle=0.05: False)
    assert actuator.press_key("Y") is False
    assert actuator.click(10, 20) is False
    assert bot.actions == []


# ---------------------------------------------------------------------------
# Focus / hub window helpers
# ---------------------------------------------------------------------------


def test_minimize_hub_windows_only_touches_own_or_hub_titled_windows(monkeypatch):
    state = {
        "windows": [101, 102, 103, 104, 105],
        "proc": {
            101: "gta-script-hub.exe",      # hub frozen
            102: "python.exe",              # hub mode source/dev (judul hub)
            103: "chrome.exe",              # proses asing: jangan disentuh
            104: "gta_sa.exe",              # game: jangan diminimalkan
            105: "pythonw.exe",             # proses sendiri (pid sama)
        },
        "title": {
            101: "gta-script-hub",
            102: "Auto Fishing | gta-script-hub",
            103: "gta-script-hub - Chrome",  # proses asing, judul mirip
            104: "GTA: San Andreas",
            105: "",
        },
        "pid": {101: 501, 102: 502, 103: 503, 104: 504, 105: 999},
        "minimized": [],
    }
    monkeypatch.setattr(winput, "_top_level_windows", lambda: state["windows"])
    monkeypatch.setattr(winput, "_root_window", lambda hwnd: hwnd)
    monkeypatch.setattr(winput, "window_process_name", lambda hwnd: state["proc"][hwnd])
    monkeypatch.setattr(winput, "_window_pid", lambda hwnd: state["pid"][hwnd])
    monkeypatch.setattr(winput, "_window_title", lambda hwnd: state["title"].get(hwnd, ""))
    monkeypatch.setattr(winput, "os", SimpleNamespace(getpid=lambda: 999))
    monkeypatch.setattr(
        winput,
        "user32",
        SimpleNamespace(
            IsWindowVisible=lambda hwnd: True,
            IsIconic=lambda hwnd: False,
            ShowWindow=lambda hwnd, cmd: state["minimized"].append((hwnd, cmd)) or 1,
        ),
    )
    assert winput.minimize_hub_windows() == 3
    assert {hwnd for hwnd, _cmd in state["minimized"]} == {101, 102, 105}
    assert all(cmd == winput.SW_MINIMIZE for _hwnd, cmd in state["minimized"])


def test_find_game_window_rejects_own_process_even_when_foreground(monkeypatch):
    state = {
        "fg": 1,
        "windows": [1, 2],
        "proc": {1: "gta-script-hub.exe", 2: "gta_sa.exe"},
        "rect": {1: (0, 0, 1920, 1080), 2: (0, 0, 1280, 1024)},
    }
    monkeypatch.setattr(winput, "_own_process_names", lambda: set(winput.OWN_PROCESS_NAMES))
    monkeypatch.setattr(winput, "_root_window", lambda hwnd: hwnd)
    monkeypatch.setattr(winput, "_top_level_windows", lambda: state["windows"])
    monkeypatch.setattr(winput, "window_process_name", lambda hwnd: state["proc"][hwnd])
    monkeypatch.setattr(winput, "client_rect", lambda hwnd: state["rect"][hwnd])
    monkeypatch.setattr(
        winput,
        "user32",
        SimpleNamespace(
            GetForegroundWindow=lambda: state["fg"],
            IsWindowVisible=lambda hwnd: True,
            IsIconic=lambda hwnd: False,
        ),
    )
    targets = ["gta_sa.exe", "gta-script-hub.exe"]
    assert winput.find_game_window(targets) == 2
    state["fg"] = 2
    assert winput.find_game_window(targets) == 2


def test_activate_game_window_minimizes_hub_only_after_game_found(monkeypatch):
    calls = []
    state = {"hwnd": 42, "foreground": False}

    monkeypatch.setattr(winput, "find_game_window", lambda targets: state["hwnd"])
    monkeypatch.setattr(winput, "_is_foreground_root", lambda hwnd: state["foreground"])
    monkeypatch.setattr(
        winput,
        "minimize_hub_windows",
        lambda: calls.append("minimize") or 1,
    )

    def force_foreground(hwnd):
        calls.append(("force", hwnd))
        state["foreground"] = True
        return True

    monkeypatch.setattr(winput, "force_foreground", force_foreground)
    targets = ["gta_sa.exe"]

    assert winput.activate_game_window(targets) is True
    assert calls == ["minimize", ("force", 42)]

    # Bila game sudah foreground, tidak ada jendela yang diubah.
    calls.clear()
    assert winput.activate_game_window(targets) is True
    assert calls == []

    # Bila game tidak ditemukan, hub/asing tidak boleh disentuh.
    state["hwnd"] = None
    state["foreground"] = False
    calls.clear()
    assert winput.activate_game_window(targets) is False
    assert calls == []


# ---------------------------------------------------------------------------
# Engine auto-focus integration
# ---------------------------------------------------------------------------


def test_engine_auto_activates_game_when_hub_is_foreground(monkeypatch):
    """Klik Start dengan hub foreground: game difokuskan otomatis lalu memancing."""
    clock = {"t": 0.0}
    state = {"foreground": False, "key": "N", "bar": "bite"}
    bots = []
    sent_keys = []
    logs = []
    activated = []
    stop = threading.Event()

    def now():
        return clock["t"]

    def activate(targets):
        activated.append(list(targets))
        if state["foreground"]:
            return False
        state["foreground"] = True
        return True

    def foreground_rect(targets):
        return (0, 0, 1280, 1024) if state["foreground"] else None

    def send_key(name, hold=0.055):
        sent_keys.append((now(), name))
        return True

    def send_click(x, y, hold=0.045, settle=0.05):
        return True

    def factory(cfg, log=None, **_kwargs):
        bot = Bot(cfg, log=log or logs.append, quiet=True, clock=now)
        bot._match_key = lambda gray: (
            state["key"],
            0.98 if state["key"] else 0.0,
        )
        bot._match_bar = lambda gray: state["bar"]
        bot._match_title = lambda gray: None
        original_tick = bot.tick

        async def traced_tick(t, frame):
            await original_tick(t, frame)

        bot.tick = traced_tick
        bots.append(bot)
        return bot

    class Capture:
        def grab_frame(self, rect):
            return np.zeros((rect[3], rect[2], 3), dtype=np.uint8)

        def close(self):
            pass

    async def advance(delay):
        clock["t"] = round(clock["t"] + max(0.01, delay), 4)
        t = clock["t"]
        if t >= 8.0:
            state["key"] = None
            state["bar"] = None
        if t > 10.5 or (bots and bots[0].catches >= 1 and t >= 9.2):
            stop.set()

    monkeypatch.setattr(
        bot_module, "to_gray", lambda rgb: np.zeros(rgb.shape[:2], dtype=np.uint8)
    )
    monkeypatch.setattr(engine, "Bot", factory)
    monkeypatch.setattr(engine, "ScreenSource", Capture)
    monkeypatch.setattr(
        engine,
        "time",
        SimpleNamespace(monotonic=now, strftime=time.strftime),
    )
    monkeypatch.setattr(engine.asyncio, "sleep", advance)
    monkeypatch.setattr(engine.winput, "enable_dpi_awareness", lambda: "test")
    monkeypatch.setattr(engine.winput, "set_input_mode", lambda mode: "vk")
    monkeypatch.setattr(engine.winput, "key_down", lambda key: False)
    monkeypatch.setattr(engine.winput, "foreground_game_rect", foreground_rect)
    monkeypatch.setattr(
        engine.winput, "foreground_process_name", lambda: "gta-script-hub.exe"
    )
    monkeypatch.setattr(engine.winput, "send_key", send_key)
    monkeypatch.setattr(engine.winput, "send_click", send_click)
    monkeypatch.setattr(engine.winput, "beep", lambda *args: None)
    monkeypatch.setattr(engine.winput, "activate_game_window", activate)

    cfg = dict(DEFAULT_CONFIG)
    cfg["retry_same_key_ms"] = 5000
    cfg["bite_end_gap_ms"] = 450
    result = engine.run_fishing(cfg, stop_event=stop, log=logs.append)

    assert result.cancelled and result.catches == 1
    assert activated, "engine tidak pernah mencoba memfokuskan game"
    assert sent_keys and sent_keys[0][1] == "N"
    assert sent_keys[0][0] >= 0.0
    assert sum("Jendela game difokuskan otomatis" in line for line in logs) == 1
    assert not any("Menunggu jendela game aktif" in line for line in logs)
