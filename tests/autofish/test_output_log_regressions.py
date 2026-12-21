"""Regression tests derived from the v1.3.2 Output.log field capture.

The log shows recurring problems:
1. Mini-game key retries pressing the same key every ~600 ms forever
   ("Tekan ulang [Y] (belum berganti)" repeated up to 15 times).
2. Inventory selection verification failing once at 1280x1024 before the
   Gunakan click.
3. The launcher window (gta-script-hub.exe) taking foreground and the bot
   waiting for the game (line 185 of the log).
4. Unreadable/stuck prompts during the fishing mini-game.
5. Inventory anchor/selection behaviour at 1280x1024 and 1024x768.

These tests drive the real Bot state machine and engine loop with virtual
clocks so no screen or real input is required.
"""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

import autofish.bot as bot_module
from autofish import engine, winput
from autofish.bot import (
    BAIT_DX,
    BAIT_DY,
    FALLBACK_BAIT,
    FALLBACK_USE,
    REF_H,
    REF_W,
    Bot,
)
from autofish.config import DEFAULT_CONFIG
from autofish.vision import read_template


class Recorder:
    def __init__(self):
        self.clicks = []
        self.keys = []

    def click(self, x, y, hold=0.045):
        self.clicks.append((x, y, hold))

    def press_key(self, name, hold=0.055):
        self.keys.append((name, hold))


def make_bot(monkeypatch, quiet=True, **overrides):
    monkeypatch.setattr(
        bot_module, "to_gray", lambda rgb: np.zeros(rgb.shape[:2], dtype=np.uint8)
    )
    cfg = dict(DEFAULT_CONFIG)
    cfg.update(overrides)
    rec = Recorder()
    bot = Bot(cfg, actuator=rec, quiet=quiet)
    return bot, rec


def tick(bot, now, frame):
    asyncio.run(bot.tick(now, frame))


def run_ticks(bot, frame, times):
    async def runner():
        for now in times:
            await bot.tick(now, frame)

    asyncio.run(runner())


FRAME = np.zeros((REF_H, REF_W, 3), dtype=np.uint8)


# ---------------------------------------------------------------------------
# 1. Mini-game retry spam
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("key", ["Y", "N", "ALT"])
def test_repeated_same_key_does_not_spam_presses(monkeypatch, key):
    """A key that never changes must not be re-pressed unboundedly.

    The log showed up to 15 "Tekan ulang" retries for the same key. Whether
    the fix caps retries or backs off, presses over 8 s and 20 s must stay
    bounded and never happen faster than the configured retry interval.
    """
    bot, rec = make_bot(monkeypatch, retry_same_key_ms=550)
    bot.set_phase(bot.BITE, 0.0)
    bot.last_bite = 0.0
    bot.clock = lambda: 0.0
    monkeypatch.setattr(bot, "_match_bar", lambda gray: "bite")
    monkeypatch.setattr(bot, "_match_key", lambda gray: (key, 0.98))

    run_ticks(bot, FRAME, [round(i * 0.02, 3) for i in range(400)])  # 0 .. 7.98 s
    presses_8s = list(bot.press_log)
    assert 1 <= len(presses_8s) <= 7, (
        "same-key retry spam: %d presses in 8 s: %r" % (len(presses_8s), presses_8s)
    )
    gaps = [b[0] - a[0] for a, b in zip(presses_8s, presses_8s[1:])]
    assert all(gap >= 0.50 for gap in gaps), gaps
    # Either retries stop (cap) or the interval grows (backoff).
    assert max(gaps, default=1.0) > 0.65 or (7.98 - presses_8s[-1][0]) > 0.55

    # Keep the same key for 12 more seconds: still bounded.
    run_ticks(
        bot, FRAME, [round(8.0 + i * 0.02, 3) for i in range(600)]
    )  # 8 .. 19.98 s
    presses_20s = list(bot.press_log)
    assert len(presses_20s) <= 10, (
        "same-key retry spam still growing: %d presses in 20 s: %r"
        % (len(presses_20s), presses_20s)
    )

    # Once the prompt changes, the new key is pressed immediately.
    monkeypatch.setattr(bot, "_match_key", lambda gray: ("N" if key != "N" else "Y", 0.98))
    tick(bot, 20.0, FRAME)
    assert rec.keys[-1][0] == ("N" if key != "N" else "Y")


@pytest.mark.parametrize("width,height", [(1918, 1078), (1280, 1024), (1024, 768)])
def test_real_templates_press_each_new_key_prompt(width, height):
    """Sequential N -> Y -> ALT prompts with real templates press each key."""
    from autofish import geometry

    def frame_with(key, bar="menggigit"):
        frame = np.full((height, width, 3), 30, dtype=np.uint8)
        scale = geometry.hud_scales(width, height, "auto")[0][0]
        for asset, x_ref in (
            ("bar_" + bar, 831),
            ("key_" + key.lower(), 900 if key == "ALT" else 903),
        ):
            tpl = read_template(asset)
            tw = max(4, int(round(tpl.shape[1] * scale)))
            th = max(4, int(round(tpl.shape[0] * scale)))
            if scale != 1.0:
                tpl = cv2.resize(
                    tpl,
                    (tw, th),
                    interpolation=cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR,
                )
            x = int(round(x_ref * width / float(REF_W)))
            y = int(round((883 if asset.startswith("bar_") else 975) * height / float(REF_H)))
            frame[y : y + th, x : x + tw] = tpl[..., None]
        return frame

    cfg = dict(DEFAULT_CONFIG)
    rec = Recorder()
    bot = Bot(cfg, actuator=rec, quiet=True)
    bot.set_phase(bot.BITE, 0.0)
    bot.last_bite = 0.0
    bot.last_bar = 0.0
    for now, key in ((0.0, "N"), (0.2, "Y"), (0.4, "ALT")):
        tick(bot, now, frame_with(key))
    assert [name for name, _hold in rec.keys] == ["N", "Y", "ALT"]
    assert bot.phase == bot.BITE
    assert rec.clicks == []


def test_same_key_retries_after_key_loss_and_recovers_on_change(monkeypatch):
    """A genuinely lost key press (key_lost glitch) still retries, but capped."""
    bot, rec = make_bot(monkeypatch, retry_same_key_ms=550)
    bot.set_phase(bot.BITE, 0.0)
    bot.last_bite = 0.0
    monkeypatch.setattr(bot, "_match_bar", lambda gray: "bite")
    monkeypatch.setattr(bot, "_match_key", lambda gray: ("Y", 0.98))
    run_ticks(bot, FRAME, [round(i * 0.02, 3) for i in range(200)])  # 0 .. 3.98 s
    assert 2 <= len(rec.keys) <= 5, rec.keys
    assert all(name == "Y" for name, _hold in rec.keys)

    monkeypatch.setattr(bot, "_match_key", lambda gray: ("ALT", 0.97))
    tick(bot, 4.0, FRAME)
    assert rec.keys[-1][0] == "ALT"
    assert bot.phase == bot.BITE


def test_key_stuck_debug_crop_triggered_only_after_three_unchanged_retries(
    monkeypatch, tmp_path
):
    """The stuck-prompt debug crop fires on the 3rd unchanged retry, once."""
    monkeypatch.setenv("GTA_HUB_DEBUG_DIR", str(tmp_path))
    bot, rec = make_bot(monkeypatch, retry_same_key_ms=550)
    bot.set_phase(bot.BITE, 0.0)
    bot.last_bite = 0.0
    monkeypatch.setattr(bot, "_match_bar", lambda gray: "bite")
    monkeypatch.setattr(bot, "_match_key", lambda gray: ("Y", 0.98))
    hook_calls = []

    def hook(frame, gray, roi, folder, name):
        hook_calls.append(
            {
                "frame": frame,
                "gray_shape": tuple(gray.shape),
                "roi": roi,
                "folder": folder,
                "name": name,
            }
        )
        return str(tmp_path / (name + ".png"))

    bot.prompt_crop_hook = hook
    # 0 .. 1.98 s: initial press + two unchanged retries (0.62, 1.58).
    run_ticks(bot, FRAME, [round(i * 0.02, 3) for i in range(100)])
    assert len(bot.press_log) == 3, bot.press_log
    assert bot.key_unchanged_count == 2
    assert hook_calls == [], "debug crop tersimpan sebelum 3x tekan ulang"

    # Third unchanged retry around 2.90 s triggers exactly one debug crop.
    run_ticks(bot, FRAME, [round(2.0 + i * 0.02, 3) for i in range(50)])
    assert len(hook_calls) == 1, hook_calls
    call = hook_calls[0]
    assert call["frame"] is FRAME
    assert len(call["gray_shape"]) == 2
    assert call["roi"] == bot.roi["key"]
    assert call["folder"] == str(tmp_path)
    assert call["name"].startswith("key_stuck_")
    assert bot.key_debug_saved is True

    # Further stuck ticks (including the delayed single retry) do not duplicate.
    run_ticks(bot, FRAME, [round(3.0 + i * 0.02, 3) for i in range(150)])
    assert len(hook_calls) == 1, hook_calls


def test_key_stuck_debug_crop_fallback_writes_png(monkeypatch, tmp_path):
    """Without a hook, the stuck-prompt crop falls back to a PNG on disk."""
    monkeypatch.setenv("GTA_HUB_DEBUG_DIR", str(tmp_path))
    bot, rec = make_bot(monkeypatch, retry_same_key_ms=550)
    bot.set_phase(bot.BITE, 0.0)
    bot.last_bite = 0.0
    monkeypatch.setattr(bot, "_match_bar", lambda gray: "bite")
    monkeypatch.setattr(bot, "_match_key", lambda gray: ("Y", 0.98))
    bot.prompt_crop_hook = None
    bot.save_prompt_crop = None

    run_ticks(bot, FRAME, [round(i * 0.02, 3) for i in range(160)])
    assert bot.key_unchanged_count >= 3
    files = sorted(tmp_path.glob("key_stuck_*.png"))
    assert len(files) == 1, files
    assert files[0].stat().st_size > 100
    assert bot.key_debug_saved is True


# ---------------------------------------------------------------------------
# 2. State transitions and prompt fallback
# ---------------------------------------------------------------------------


def test_state_machine_memancing_to_bite_to_cooldown_without_inventory_actions(
    monkeypatch,
):
    bot, rec = make_bot(
        monkeypatch,
        retry_same_key_ms=5000,
        bite_end_gap_ms=450,
        after_catch_delay_ms=1500,
        idle_delay_ms=300,
        cast_enabled=True,
    )
    state = {"key": (None, 0.0), "bar": "mem", "title": None}
    monkeypatch.setattr(bot, "_match_key", lambda gray: state["key"])
    monkeypatch.setattr(bot, "_match_bar", lambda gray: state["bar"])
    monkeypatch.setattr(bot, "_match_title", lambda gray: state["title"])
    bot.set_phase(bot.PENDING, 0.0)
    bot.phase_time = 0.0
    bot.last_bar = -10.0
    bot.last_bite = -10.0
    bot.last_press = -10.0
    phases = []

    def step(now):
        tick(bot, now, FRAME)
        phases.append(bot.phase)

    step(0.10)  # PENDING + bar MEMANCING -> CASTING
    assert bot.phase == bot.CASTING
    step(0.50)  # still MEMANCING
    assert bot.phase == bot.CASTING

    state.update(key=("N", 0.98), bar="bite")
    step(1.00)  # key prompt wins -> BITE + press N
    assert bot.phase == bot.BITE
    assert [name for name, _ in rec.keys] == ["N"]
    assert rec.clicks == []

    state.update(key=(None, 0.0), bar="bite")
    step(1.10)
    assert bot.phase == bot.BITE
    state.update(key=("Y", 0.97), bar="bite")
    step(1.20)
    assert [name for name, _ in rec.keys] == ["N", "Y"]
    assert rec.clicks == []
    state.update(key=(None, 0.0), bar="bite")
    step(1.40)

    # Bar disappears; cooldown only after bite_end_gap_ms.
    state.update(bar=None)
    step(1.60)
    assert bot.phase == bot.BITE
    assert bot.catches == 0
    step(1.90)
    assert bot.phase == bot.COOLDOWN
    assert bot.catches == 1
    assert bot.cycle_failures == 0
    assert bot.cur_key is None

    # COOLDOWN -> IDLE after after_catch_delay_ms, no premature new cycle.
    step(2.00)
    assert bot.phase == bot.COOLDOWN
    step(3.50)
    assert bot.phase == bot.IDLE

    # No inventory/chat actions occurred during the entire casting/mini-game.
    forbidden_keys = {"t", "/", "i", "ENTER"}
    assert all(name not in forbidden_keys for name, _ in rec.keys)
    assert rec.clicks == []
    assert bot.cycle_count == 0
    assert phases.index(bot.CASTING) < phases.index(bot.BITE) < phases.index(
        bot.COOLDOWN
    )


def test_inventory_never_starts_or_clicks_while_minigame_is_active(monkeypatch):
    """Even with inventory title visible, a key prompt stays top priority."""
    bot, rec = make_bot(
        monkeypatch, retry_same_key_ms=5000, bite_end_gap_ms=450, cast_enabled=True
    )
    state = {"key": ("N", 0.98), "bar": "bite", "title": {"score": 0.99}}
    monkeypatch.setattr(bot, "_match_key", lambda gray: state["key"])
    monkeypatch.setattr(bot, "_match_bar", lambda gray: state["bar"])
    monkeypatch.setattr(bot, "_match_title", lambda gray: state["title"])
    monkeypatch.setattr(bot, "_locate_bait", lambda gray: (500.0, 390.0, 0.9))
    monkeypatch.setattr(bot, "_locate_use", lambda gray: (1120.0, 534.0, 0.9))
    monkeypatch.setattr(bot, "_bait_selected", lambda frame, point: True)
    bot.set_phase(bot.IDLE, 0.0)
    bot.phase_time = 0.0

    tick(bot, 0.0, FRAME)
    assert bot.phase == bot.BITE
    assert bot.cycle_count == 0
    state["key"] = ("Y", 0.97)
    tick(bot, 0.2, FRAME)
    assert bot.phase == bot.BITE
    assert bot.cycle_count == 0
    state["key"] = (None, 0.0)
    state["bar"] = "menggigit"
    tick(bot, 0.4, FRAME)
    assert bot.phase == bot.BITE
    assert bot.cycle_count == 0

    # Mini-game ends; only now may the next cycle start.
    state["bar"] = None
    tick(bot, 1.0, FRAME)
    assert bot.phase == bot.COOLDOWN
    assert bot.catches == 1

    assert [name for name, _ in rec.keys] == ["N", "Y"]
    assert all(
        name not in {"t", "/", "i", "ENTER"} for name, _ in rec.keys
    )
    assert rec.clicks == []
    assert bot.cycle_count == 0


def test_unreadable_prompt_does_not_spam_and_recovers_when_key_is_readable(
    monkeypatch,
):
    bot, rec = make_bot(
        monkeypatch,
        retry_same_key_ms=550,
        bite_end_gap_ms=450,
        cast_enabled=False,
    )
    state = {"key": (None, 0.0), "bar": "bite"}
    monkeypatch.setattr(bot, "_match_key", lambda gray: state["key"])
    monkeypatch.setattr(bot, "_match_bar", lambda gray: state["bar"])
    monkeypatch.setattr(bot, "_match_title", lambda gray: None)
    bot.set_phase(bot.PENDING, 0.0)
    bot.phase_time = 0.0
    bot.last_bar = -10.0
    bot.last_bite = -10.0
    bot.last_press = -10.0

    tick(bot, 0.05, FRAME)  # bar IKAN MENGGIGIT without readable key -> BITE
    assert bot.phase == bot.BITE

    run_ticks(
        bot, FRAME, [round(0.1 + i * 0.1, 3) for i in range(35)]
    )  # 3.5 s of unreadable prompt
    assert rec.keys == [], "blind key presses on unreadable prompt: %r" % (rec.keys,)
    assert rec.clicks == []
    assert bot.phase in (bot.BITE, bot.IDLE, bot.COOLDOWN)
    if bot.phase == bot.BITE:
        assert bot.cycle_failures == 0
    else:
        assert bot.cycle_failures <= 1

    # Once readable again, the bot resumes rather than staying stuck.
    state["key"] = ("ALT", 0.97)
    tick(bot, 3.6, FRAME)
    assert rec.keys[-1][0] == "ALT"
    assert bot.phase == bot.BITE


# ---------------------------------------------------------------------------
# 3. Focus guard
# ---------------------------------------------------------------------------


def test_winput_foreground_game_rect_rejects_launcher_process(monkeypatch):
    state = {"proc": "gta-script-hub.exe", "rect": (10, 20, 1280, 1024)}
    monkeypatch.setattr(winput, "user32", SimpleNamespace(GetForegroundWindow=lambda: 77))
    monkeypatch.setattr(winput, "_root_window", lambda hwnd: hwnd)
    monkeypatch.setattr(winput, "window_process_name", lambda hwnd: state["proc"])
    monkeypatch.setattr(winput, "client_rect", lambda hwnd: state["rect"])
    targets = ["gta_sa.exe", "vmware.exe"]

    assert winput.foreground_game_rect(targets) is None
    state["proc"] = "gta_sa.exe"
    assert winput.foreground_game_rect(targets) == (10, 20, 1280, 1024)
    assert winput.foreground_game_rect(["vmware.exe"]) is None


def test_bot_tick_while_focus_lost_sends_no_input_and_does_not_advance(monkeypatch):
    """Defense in depth: even a direct tick during focus loss is a no-op."""
    bot, rec = make_bot(monkeypatch, retry_same_key_ms=5000, bite_end_gap_ms=450)
    saw = {"key": ("Y", 0.98), "bar": "bite"}
    monkeypatch.setattr(bot, "_match_key", lambda gray: saw["key"])
    monkeypatch.setattr(bot, "_match_bar", lambda gray: saw["bar"])
    bot.set_phase(bot.BITE, 1.0)
    bot.last_bite = 1.95
    bot.last_bar = 1.95
    bot.phase_time = 1.0

    bot.handle_focus_loss(2.0)
    tick(bot, 6.0, FRAME)
    assert rec.keys == [] and rec.clicks == []
    assert bot.phase == bot.BITE and bot.catches == 0
    assert bot.key_presses == 0

    bot.handle_focus_regained(6.0)
    saw["key"] = (None, 0.0)
    tick(bot, 6.1, FRAME)  # bar still present -> BITE continues, no premature catch
    assert bot.phase == bot.BITE
    assert bot.catches == 0
    assert rec.clicks == []


def test_engine_focus_guard_blocks_input_and_pauses_minigame_timers(monkeypatch):
    """Engine level replay of log line 185 + focus loss during BITE.

    Virtual timeline:
      0.0 .. 1.0 s  foreground = gta-script-hub.exe (no input allowed)
      1.0 .. 3.0 s  foreground = gta_sa.exe, mini-game prompt N visible
      3.0 .. 8.0 s  foreground = gta-script-hub.exe (focus lost mid-BITE)
      8.0 s ..      foreground = gta_sa.exe again, prompt/bar disappear
    """
    clock = {"t": 0.0}
    state = {"key": "N", "bar": "bite"}
    bots = []
    sent_keys = []
    sent_clicks = []
    tick_times = []
    phase_trace = []
    logs = []
    stop = __import__("threading").Event()

    def now():
        return clock["t"]

    def foreground_rect(targets):
        t = clock["t"]
        if t < 1.0 or 3.0 <= t < 8.0:
            return None
        return (0, 0, 1280, 1024)

    def foreground_name():
        t = clock["t"]
        if t < 1.0 or 3.0 <= t < 8.0:
            return "gta-script-hub.exe"
        return "gta_sa.exe"

    def send_key(name, hold=0.055):
        sent_keys.append((now(), name))

    def send_click(x, y, hold=0.045, settle=0.05):
        sent_clicks.append((now(), x, y))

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
            tick_times.append(t)
            await original_tick(t, frame)
            phase_trace.append((t, bot.phase, bot.catches))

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

    monkeypatch.setattr(bot_module, "to_gray", lambda rgb: np.zeros(rgb.shape[:2], dtype=np.uint8))
    monkeypatch.setattr(engine, "Bot", factory)
    monkeypatch.setattr(engine, "ScreenSource", Capture)
    monkeypatch.setattr(
        engine,
        "time",
        SimpleNamespace(monotonic=now, strftime=time.strftime),
    )
    monkeypatch.setattr(engine.asyncio, "sleep", advance)
    monkeypatch.setattr(engine.winput, "enable_dpi_awareness", lambda: "test")
    monkeypatch.setattr(engine.winput, "set_input_mode", lambda mode: "scan")
    monkeypatch.setattr(engine.winput, "key_down", lambda key: False)
    monkeypatch.setattr(engine.winput, "foreground_game_rect", foreground_rect)
    monkeypatch.setattr(engine.winput, "foreground_process_name", foreground_name)
    monkeypatch.setattr(engine.winput, "send_key", send_key)
    monkeypatch.setattr(engine.winput, "send_click", send_click)
    monkeypatch.setattr(engine.winput, "beep", lambda *args: None)

    cfg = dict(DEFAULT_CONFIG)
    cfg["retry_same_key_ms"] = 5000
    cfg["bite_end_gap_ms"] = 450
    result = engine.run_fishing(cfg, stop_event=stop, log=logs.append)

    assert result.cancelled and result.catches == 1
    assert result.presses == 1
    assert len(bots) == 1
    bot = bots[0]

    # 1) While gta-script-hub.exe is foreground, engine must not tick or input.
    assert tick_times, "engine never ticked after focus returned"
    assert min(tick_times) >= 1.0
    assert all(not (3.0 <= t < 8.0) for t in tick_times)
    assert sent_keys == [(sent_keys[0][0], "N")], sent_keys
    assert sent_keys[0][0] >= 1.0
    assert not any(3.0 <= t < 8.0 for t, _name in sent_keys)
    assert sent_clicks == []
    assert [a[2] for a in bot.actions if a[1] == "key"] == ["N"]
    assert any(
        "Menunggu jendela game aktif (sekarang: gta-script-hub.exe)" in line
        for line in logs
    )

    # 2) During focus loss the mini-game must not advance or finish.
    during_loss = [entry for entry in phase_trace if 3.0 <= entry[0] < 8.0]
    assert during_loss == []

    # 3) On regain, timers were shifted: BITE does not finish immediately.
    after_regain = [entry for entry in phase_trace if entry[0] >= 8.0]
    assert after_regain
    first_t, first_phase, first_catches = after_regain[0]
    assert first_t < 8.2
    assert first_phase == bot.BITE and first_catches == 0, (
        "mini-game finished immediately after focus regain; timers did not pause: %r"
        % (after_regain[:3],)
    )
    caught = [entry for entry in after_regain if entry[2] >= 1]
    assert caught, "mini-game never completed after focus returned"
    catch_time = caught[0][0]
    assert catch_time >= first_t + 0.35, (
        "bite_end_gap elapsed while unfocused (catch at %.3f, first regain tick %.3f)"
        % (catch_time, first_t)
    )
    assert caught[0][1] == bot.COOLDOWN


# ---------------------------------------------------------------------------
# 4. Inventory flow at 1280x1024 and 1024x768
# ---------------------------------------------------------------------------

INVENTORY_RESOLUTIONS = [(1280, 1024), (1024, 768)]
SELECTED_RGB = (76, 155, 140)


def _reference_inventory_frame():
    """Compose the inventory panel at reference 1918x1078 using real templates."""
    frame = np.full((REF_H, REF_W, 3), 55, dtype=np.uint8)
    # Bright inventory grid (helps structural layout detectors as well).
    bait = read_template("bait_cacing")
    use = read_template("inv_gunakan")
    title = read_template("inv_title")
    grid = np.full((REF_H, REF_W), 55, dtype=np.uint8)
    sx, sy = REF_W / 1024.0, REF_H / 768.0
    for row in range(4):
        for col in range(5):
            x0 = int(round((120 + col * 84) * sx))
            y0 = int(round((120 + row * 78) * sy))
            x1 = int(round((120 + col * 84 + 70) * sx))
            y1 = int(round((120 + row * 78 + 64) * sy))
            grid[y0:y1, x0:x1] = 230
    for row in range(4):
        x0 = int(round(780 * sx))
        x1 = int(round((780 + 150) * sx))
        y0 = int(round((180 + row * 60) * sy))
        y1 = int(round((180 + row * 60 + 28) * sy))
        grid[y0:y1, x0:x1] = 0
    frame[:] = grid[..., None]

    # Bait label whose anchor resolves to the reference click point (547, 392).
    bx, by = int(round(547 - BAIT_DX)), int(round(392 - BAIT_DY))
    frame[by : by + bait.shape[0], bx : bx + bait.shape[1]] = bait[..., None]
    # Use label centered on the reference Gunakan click point (1120, 534).
    ux = int(round(1120 - use.shape[1] / 2.0))
    uy = int(round(534 - use.shape[0] / 2.0))
    frame[uy : uy + use.shape[0], ux : ux + use.shape[1]] = use[..., None]
    # Inventory title template inside the title ROI at every resolution.
    tx, ty = 377, 292
    frame[ty : ty + title.shape[0], tx : tx + title.shape[1]] = title[..., None]
    return frame


def inventory_frame(width, height):
    return cv2.resize(
        _reference_inventory_frame(), (width, height), interpolation=cv2.INTER_AREA
    )


def frame_with_selection(frame, width, height, selected=True):
    if not selected:
        return frame.copy()
    out = frame.copy()
    cx = int(round(FALLBACK_BAIT[0] * width))
    cy = int(round(FALLBACK_BAIT[1] * height))
    hw = max(6, int(round(0.045 * width)))
    hh = max(8, int(round(0.075 * height)))
    out[max(0, cy - hh) : cy + hh, max(0, cx - hw) : cx + hw] = SELECTED_RGB
    return out


def make_inventory_bot(monkeypatch, width, height, **overrides):
    cfg_overrides = dict(
        bait_click_delay_ms=280,
        worm_verify_timeout_ms=700,
        worm_select_retries=2,
        use_retry_ms=900,
        cast_enabled=True,
    )
    cfg_overrides.update(overrides)
    rec = Recorder()
    cfg = dict(DEFAULT_CONFIG)
    cfg.update(cfg_overrides)
    bot = Bot(cfg, actuator=rec, quiet=True)
    bot.prepare(width, height)
    monkeypatch.setattr(bot, "_match_key", lambda gray: (None, 0.0))
    monkeypatch.setattr(bot, "_match_bar", lambda gray: None)
    return bot, rec


def start_inventory(bot):
    bot.set_phase(bot.INVENTORY, 0.0)
    bot.inv_title_seen = 0.0
    bot.inv_step = "BAIT"
    bot.inv_step_time = 0.0
    bot.inv_bait_point = None
    bot.inv_use_point = None
    bot.inv_use_clicked = False
    bot.inv_select_retries = 0


def is_bait_click(click, width, height):
    x, y, _hold = click
    return abs(x / width - FALLBACK_BAIT[0]) <= 0.02 and abs(
        y / height - FALLBACK_BAIT[1]
    ) <= 0.02


def is_use_click(click, width, height):
    x, y, _hold = click
    return abs(x / width - FALLBACK_USE[0]) <= 0.02 and abs(
        y / height - FALLBACK_USE[1]
    ) <= 0.02


@pytest.mark.parametrize("width,height", INVENTORY_RESOLUTIONS)
def test_inventory_flow_verifies_selection_before_use_and_anchors_are_consistent(
    monkeypatch, width, height
):
    frame_inv = inventory_frame(width, height)
    frame_selected = frame_with_selection(frame_inv, width, height, True)
    blank = np.zeros((height, width, 3), dtype=np.uint8)
    bot, rec = make_inventory_bot(monkeypatch, width, height)
    start_inventory(bot)

    tick(bot, 0.50, frame_inv)
    assert len(rec.clicks) == 1, rec.clicks
    assert rec.keys == []
    bait_click = rec.clicks[0]
    assert bot.inv_step == "SELECT"
    assert bot.inv_use_clicked is False

    # Selection not visible yet: no Gunakan click, no re-click before timeout.
    tick(bot, 0.55, frame_inv)
    assert len(rec.clicks) == 1
    assert bot.inv_step == "SELECT"
    assert bot.inv_use_clicked is False

    # Selection confirmed in the synthetic frame -> move to USE.
    tick(bot, 0.60, frame_selected)
    assert bot.inv_step == "USE"
    assert len(rec.clicks) == 1

    # Before bait_click_delay_ms, Gunakan must not be clicked yet.
    tick(bot, 0.70, frame_selected)
    assert len(rec.clicks) == 1
    assert bot.inv_use_clicked is False

    tick(bot, 0.90, frame_selected)
    assert len(rec.clicks) == 2, rec.clicks
    use_click = rec.clicks[1]
    assert bot.inv_use_clicked is True
    assert bot.inv_step == "WAIT_CLOSE"

    # Normalized anchors must agree across 1280x1024 and 1024x768 (4:3).
    assert bait_click[0] / width == pytest.approx(0.285, abs=0.015)
    assert bait_click[1] / height == pytest.approx(0.364, abs=0.015)
    assert use_click[0] / width == pytest.approx(0.584, abs=0.015)
    assert use_click[1] / height == pytest.approx(0.496, abs=0.015)
    assert is_use_click(use_click, width, height)
    # The Gunakan click happened strictly after the selection frame was shown.
    assert rec.clicks.index(use_click) == 1

    # Inventory closes after Gunakan -> PENDING waiting for MEMANCING bar.
    tick(bot, 1.10, blank)
    assert bot.phase == bot.PENDING
    assert bot.cycle_failures == 0
    assert all(
        not is_use_click(c, width, height) or idx == 1
        for idx, c in enumerate(rec.clicks)
    )


@pytest.mark.parametrize("width,height", INVENTORY_RESOLUTIONS)
def test_inventory_selection_loss_reselects_bait_without_clicking_use(
    monkeypatch, width, height
):
    frame_inv = inventory_frame(width, height)
    frame_selected = frame_with_selection(frame_inv, width, height, True)
    frame_lost = frame_with_selection(frame_inv, width, height, False)
    bot, rec = make_inventory_bot(monkeypatch, width, height)
    start_inventory(bot)

    tick(bot, 0.50, frame_inv)
    assert len(rec.clicks) == 1 and bot.inv_step == "SELECT"
    tick(bot, 0.60, frame_selected)
    assert bot.inv_step == "USE" and len(rec.clicks) == 1

    # Selection disappears while in USE: bot must re-click Cacing, never Gunakan.
    tick(bot, 0.65, frame_lost)
    assert len(rec.clicks) == 2, rec.clicks
    assert is_bait_click(rec.clicks[-1], width, height)
    assert bot.inv_step == "SELECT"
    assert bot.inv_use_clicked is False
    assert bot.inv_select_retries == 1

    # Still unselected before verification timeout: no use click, no extra click.
    tick(bot, 0.90, frame_lost)
    assert len(rec.clicks) == 2
    assert bot.inv_step == "SELECT"

    # Selection restored -> USE, then Gunakan only after bait_click_delay.
    tick(bot, 0.95, frame_selected)
    assert bot.inv_step == "USE"
    tick(bot, 1.10, frame_selected)
    assert len(rec.clicks) == 2
    assert bot.inv_use_clicked is False
    tick(bot, 1.25, frame_selected)
    assert len(rec.clicks) == 3, rec.clicks
    use_click = rec.clicks[-1]
    assert is_use_click(use_click, width, height)
    assert bot.inv_use_clicked is True
    assert bot.inv_step == "WAIT_CLOSE"
    # Every click while selection was lost was a Cacing click.
    assert is_bait_click(rec.clicks[1], width, height)


@pytest.mark.parametrize("width,height", INVENTORY_RESOLUTIONS)
def test_inventory_never_clicks_use_when_selection_is_never_confirmed(
    monkeypatch, width, height
):
    frame_inv = inventory_frame(width, height)
    bot, rec = make_inventory_bot(
        monkeypatch,
        width,
        height,
        worm_verify_timeout_ms=300,
        worm_select_retries=2,
    )
    start_inventory(bot)

    tick(bot, 0.50, frame_inv)
    assert len(rec.clicks) == 1 and bot.inv_step == "SELECT"
    tick(bot, 0.85, frame_inv)  # timeout -> re-click 1
    assert bot.inv_select_retries == 1
    assert len(rec.clicks) == 2
    tick(bot, 1.20, frame_inv)  # timeout -> re-click 2
    assert bot.inv_select_retries == 2
    assert len(rec.clicks) == 3
    tick(bot, 1.55, frame_inv)  # retries exhausted -> safe cycle failure
    assert bot.phase == bot.IDLE
    assert bot.cycle_failures == 1
    assert "Cacing tidak terpilih" in bot.last_failure
    assert len(rec.clicks) == 3
    assert all(is_bait_click(c, width, height) for c in rec.clicks)
    assert not any(is_use_click(c, width, height) for c in rec.clicks)
    assert bot.inv_use_clicked is False


@pytest.mark.parametrize("width,height", INVENTORY_RESOLUTIONS)
def test_inventory_fallback_anchors_scale_consistently(monkeypatch, width, height):
    rec = Recorder()
    bot = Bot(dict(DEFAULT_CONFIG), actuator=rec, quiet=True)
    bot.prepare(width, height)
    monkeypatch.setattr(bot, "_match", lambda *args, **kwargs: None)
    bot.last_layout = None
    bot.profile_entry = None
    gray = np.zeros((height, width), dtype=np.uint8)

    bx, by, bscore = bot._locate_bait(gray)
    ux, uy, uscore = bot._locate_use(gray)
    assert bscore == 0.0 and uscore == 0.0
    assert bx / width == pytest.approx(FALLBACK_BAIT[0], abs=0.002)
    assert by / height == pytest.approx(FALLBACK_BAIT[1], abs=0.002)
    assert ux / width == pytest.approx(FALLBACK_USE[0], abs=0.002)
    assert uy / height == pytest.approx(FALLBACK_USE[1], abs=0.002)
    # Normalized fallback anchors are identical across both 4:3 resolutions.
    assert (bx / width, by / height) == pytest.approx(FALLBACK_BAIT, abs=1e-4)
    assert (ux / width, uy / height) == pytest.approx(FALLBACK_USE, abs=1e-4)
