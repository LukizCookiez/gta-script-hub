from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path

import pytest


def local_module(name):
    path = Path(__file__).parent / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"legacy_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_original_config_regressions():
    local_module("legacy_config").main()


@pytest.mark.parametrize(
    "glitch", [None, "slash_lost", "enter_lost", "key_lost", "cmd_lost"]
)
def test_original_fishing_scenarios_preserved(glitch):
    module = local_module("scenarios")
    game, bot = asyncio.run(
        module.run_scenario(
            glitch or "normal",
            glitches=(glitch,) if glitch else (),
            stop_after_catches=2 if glitch is None else 1,
            duration=60,
        )
    )
    assert bot.catches == (2 if glitch is None else 1)
    assert game.pressed_wrong == 0
    assert [action[2] for action in bot.actions if action[1] == "key"][:4] == [
        "t",
        "/",
        "i",
        "ENTER",
    ]
    if glitch is None:
        assert bot.actions[:6] == [
            (0.31, "key", "t"),
            (0.61, "key", "/"),
            (0.74, "key", "i"),
            (1.22, "key", "ENTER"),
            (1.38, "click", 547, 392),
            (1.67, "click", 1120, 534),
        ]


def test_engine_closes_capture_when_stop_is_already_set(monkeypatch):
    import threading
    from autofish import engine
    from autofish.config import DEFAULT_CONFIG

    closed = []

    class Capture:
        def close(self):
            closed.append(True)

    monkeypatch.setattr(engine, "ScreenSource", Capture)
    monkeypatch.setattr(engine.winput, "beep", lambda *args: None)
    stop = threading.Event()
    stop.set()
    result = engine.run_fishing(
        DEFAULT_CONFIG, stop_event=stop, log=lambda message: None
    )
    assert result.cancelled
    assert closed == [True]


def test_hotkey_exit_is_manual_cancellation(monkeypatch):
    from autofish import engine
    from autofish.config import DEFAULT_CONFIG

    monkeypatch.setattr(
        engine.winput, "key_down", lambda key: key == engine.winput.key_spec("F10")[0]
    )
    monkeypatch.setattr(engine.winput, "beep", lambda *args: None)
    assert engine.run_fishing(DEFAULT_CONFIG, log=lambda message: None).cancelled


def test_key_up_sent_when_hold_interrupted(monkeypatch):
    from autofish import winput

    sent = []
    monkeypatch.setattr(winput, "_send_input", lambda inp: sent.append(inp))

    def interrupt(_):
        raise RuntimeError("interrupt hold")

    monkeypatch.setattr(winput.time, "sleep", interrupt)
    with pytest.raises(RuntimeError):
        winput.send_key("N")
    assert len(sent) == 2
    assert sent[-1].ki.dwFlags & winput.KEYEVENTF_KEYUP
