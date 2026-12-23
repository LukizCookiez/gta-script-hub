from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from test_behavior import local_module


@pytest.mark.parametrize("mode", ["full", "bait", "minigame"])
def test_engine_runs_existing_cycle_with_virtual_game(monkeypatch, mode):
    from autofish import engine
    from autofish.config import DEFAULT_CONFIG

    model = local_module("scenarios")
    game = model.FakeGame()
    if mode == "minigame":
        game.bar = "mem"
        game.bar_t0 = 0
    bots = []
    closed = []
    events = []
    logs = []
    stop = threading.Event()

    def factory(cfg, log):
        bot = model.make_bot(game, [0.0])
        bot.clock = lambda: game.t
        bot.cfg = cfg
        bots.append(bot)
        return bot

    class Capture:
        def grab_frame(self, rect):
            return model.FRAME

        def close(self):
            closed.append(True)

    async def advance(delay):
        game.advance(round(game.t + max(0.01, delay), 4))
        if game.t > 40 or bots and bots[0].catches >= 1:
            stop.set()

    monkeypatch.setattr(engine, "Bot", factory)
    monkeypatch.setattr(engine, "ScreenSource", Capture)
    monkeypatch.setattr(
        engine,
        "time",
        SimpleNamespace(monotonic=lambda: game.t, strftime=time.strftime),
    )
    monkeypatch.setattr(engine.asyncio, "sleep", advance)
    monkeypatch.setattr(engine.winput, "key_down", lambda key: False)
    monkeypatch.setattr(
        engine.winput, "foreground_game_rect", lambda targets: (10, 20, 1918, 1078)
    )
    monkeypatch.setattr(engine.winput, "beep", lambda *args: None)
    result = {
        "full": engine.run_fishing,
        "bait": engine.run_inventory,
        "minigame": engine.run_minigame,
    }[mode](DEFAULT_CONFIG, stop_event=stop, on_event=events.append, log=logs.append)
    assert closed == [True]
    assert game.pressed_wrong == 0
    assert events and events[-1]["type"] == "status"
    if mode == "bait":
        assert result.ok and not result.cancelled
        assert any(event[1] == "use_ok" for event in game.events)
    else:
        assert result.cancelled and result.catches == 1


def test_inventory_exits_on_hotkey_and_timeout(monkeypatch):
    from autofish import engine
    from autofish.config import DEFAULT_CONFIG

    class Capture:
        def close(self):
            pass

    monkeypatch.setattr(engine, "ScreenSource", Capture)
    monkeypatch.setattr(engine.winput, "key_down", lambda key: True)
    assert engine.run_inventory(DEFAULT_CONFIG, log=lambda message: None).cancelled
    monkeypatch.setattr(engine.winput, "key_down", lambda key: False)
    ticks = iter([0.0, 0.0, 100.0])
    monkeypatch.setattr(
        engine,
        "time",
        SimpleNamespace(monotonic=lambda: next(ticks, 100.0), strftime=time.strftime),
    )
    result = engine.run_inventory(DEFAULT_CONFIG, log=lambda message: None)
    assert not result.ok and "melebihi" in result.reason


def write_frame(path, image):
    ok, encoded = cv2.imencode(path.suffix, image)
    assert ok
    path.write_bytes(encoded.tobytes())


def test_replay_preserves_rgb_size_order_and_cache(tmp_path):
    from autofish.vision import ReplaySource

    folder = tmp_path / "rekaman 釣り"
    folder.mkdir()
    write_frame(folder / "02.jpg", np.full((8, 12), 123, dtype=np.uint8))
    write_frame(folder / "01.png", np.full((8, 12, 4), (17, 63, 225, 80), np.uint8))
    replay = ReplaySource(str(folder))
    assert (replay.W, replay.H) == (12, 8)
    first = replay.grab_frame()
    assert replay.grab_frame() is first
    assert first.dtype == np.uint8 and first.shape == (8, 12, 3)
    assert first[0, 0].tolist() == [225, 63, 17]
    replay.index = 1
    second = replay.grab_frame()
    assert second.shape == first.shape and np.all(second == 123)


@pytest.mark.parametrize("data", [b"", b"broken PNG"])
def test_replay_reports_unreadable_frame_without_reusing_cache(tmp_path, data):
    from autofish.vision import ReplaySource

    write_frame(tmp_path / "01.png", np.zeros((8, 12, 3), dtype=np.uint8))
    (tmp_path / "02.png").write_bytes(data)
    replay = ReplaySource(str(tmp_path))
    first = replay.grab_frame()
    replay.index = 1
    with pytest.raises(OSError, match="02.png"):
        replay.grab_frame()
    replay.index = 0
    assert replay.grab_frame() is first


def test_offline_replay_loads_real_frames_without_input(tmp_path, monkeypatch):
    import asyncio
    from autofish import engine
    from autofish.config import DEFAULT_CONFIG

    def unexpected(*args, **kwargs):
        raise AssertionError("Replay must not send input")

    monkeypatch.setattr(engine.winput, "send_key", unexpected)
    monkeypatch.setattr(engine.winput, "send_click", unexpected)
    write_frame(tmp_path / "frame.png", np.zeros((540, 960, 3), dtype=np.uint8))
    bot = asyncio.run(
        engine.run_replay(
            str(tmp_path), {**DEFAULT_CONFIG, "cast_enabled": False}, verbose=False
        )
    )
    assert not bot.actions


def test_diagnostic_uses_templates_and_capture_without_input(monkeypatch):
    from autofish.diagnostics import selftest
    from autofish.config import DEFAULT_CONFIG
    from autofish import winput

    def unexpected(*args, **kwargs):
        raise AssertionError("Diagnostic must not send input")

    monkeypatch.setattr(winput, "send_key", unexpected)
    monkeypatch.setattr(winput, "send_click", unexpected)
    logs = []
    selftest(DEFAULT_CONFIG, logs.append)
    assert sum("Template " in line for line in logs) == 8
    assert "selftest selesai" in logs[-1]
