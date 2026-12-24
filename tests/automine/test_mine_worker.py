import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from automine import hub
from automine.config import Settings
from automine.engine import Action, Halt
from automine.windows import Desktop


@pytest.fixture
def args(tmp_path):
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"automine": {"save_debug_frames": True}}))
    return [
        "--config",
        str(cfg),
        "--stop-file",
        str(tmp_path / "stop"),
        "--output",
        str(tmp_path / "output.log"),
        "--mode",
        "default",
    ]


def test_stop_before_ready_never_initializes_capture(tmp_path, args, monkeypatch):
    monkeypatch.setattr(hub, "Desktop", None)
    (tmp_path / "stop").touch()
    assert hub.main(args + ["--ready-file", str(tmp_path / "ready")]) == 0
    assert "stop" in (tmp_path / "output.log").read_text().lower()


def test_launcher_redirect_uses_requested_output(tmp_path, args):
    root = Path(__file__).resolve().parents[2]
    output = tmp_path / "custom.log"
    (tmp_path / "stop").touch()
    (tmp_path / "ready").touch()
    subprocess.run(
        [
            sys.executable,
            "-B",
            str(root / "app.py"),
            "--worker",
            str(root / "scripts" / "auto_mine.py"),
            *args[:4],
            "--mode",
            "dry-run",
            "--ready-file",
            str(tmp_path / "ready"),
            "--output",
            str(output),
        ],
        cwd=root / "scripts",
        check=True,
        timeout=20,
    )
    assert "Stop diterima" in output.read_text(encoding="utf-8")
    assert not (tmp_path / "output.log").exists()


def test_ready_toggle_pause_and_quit(tmp_path, args, monkeypatch):
    src = Mock()
    src.hotkeys.side_effect = [(True, False), (True, False), (False, True)]
    src.grab.return_value = np.zeros((1078, 1918, 3), dtype=np.uint8)
    monkeypatch.setattr(hub, "Desktop", lambda cfg: src)
    (tmp_path / "ready").touch()
    assert hub.main(args + ["--ready-file", str(tmp_path / "ready")]) == 0
    assert src.grab.call_count == 1
    src.release.assert_called_once()
    src.close.assert_called_once()
    log = (tmp_path / "output.log").read_text()
    assert "[START]" in log and "[PAUSE]" in log
    src.apply.assert_not_called()


def test_focus_settles_before_first_input(tmp_path, monkeypatch):
    src = Mock()
    src.hotkeys.side_effect = [
        (True, False),
        (False, False),
        (False, False),
        (False, True),
    ]
    session = Mock(cfg=Settings())
    session.tick.return_value = Action()
    monkeypatch.setattr(hub, "Desktop", lambda cfg: src)
    monkeypatch.setattr(
        hub,
        "time",
        SimpleNamespace(monotonic=Mock(side_effect=[1, 1.2, 1.7]), sleep=Mock()),
    )
    hub._live(session, tmp_path / "stop")
    assert src.grab.call_count == 3
    session.tick.assert_called_once_with(pytest.approx(0.7), src.grab.return_value)
    src.apply.assert_called_once_with(session.tick.return_value)


@pytest.mark.parametrize("interrupt", ["F8", "F10", "stop"])
def test_scanner_retry_is_interruptible(tmp_path, monkeypatch, interrupt):
    from automine.vision import Observation

    stop = tmp_path / "stop"
    session = hub.Session(Settings(), tmp_path / "out.log", lambda _: None)
    scene = np.zeros((8, 8), np.uint8)
    session.vision.read = Mock(side_effect=[
        Observation(scene, scanner=True),
        Observation(scene, scanner=True, close=(1230, 315)),
        Observation(scene),
        Observation(scene),
    ])
    reset = session.reset

    def start_at_mine():
        reset()
        session.engine._enter("START_MINING")

    session.reset = start_at_mine
    src = Mock()
    src.hotkeys.side_effect = [(True, False)] + [(False, False)] * 4 + [
        (interrupt == "F8", interrupt == "F10"), (False, True)
    ]

    def apply(action, **kwargs):
        if action.alt and interrupt == "stop":
            stop.touch()

    src.apply.side_effect = apply
    monkeypatch.setattr(hub, "Desktop", lambda cfg: src)
    clock = Mock(side_effect=[0, 0.7, 7.8, 7.9, 9.0])
    monkeypatch.setattr(hub, "time", SimpleNamespace(monotonic=clock, sleep=Mock()))
    hub._live(session, stop)
    assert session.engine.state == "START_MINING"
    assert session.engine.scanner_reopens == 1
    assert [call.args[0].alt for call in src.apply.call_args_list] == [
        False, False, False, True
    ]
    if interrupt == "F8":
        src.release.assert_called_once()
    if interrupt == "stop":
        assert src.hotkeys.call_count == 5
    src.close.assert_called_once()


def test_calibration_only_uses_one_turn_per_toggle(tmp_path, args, monkeypatch):
    (tmp_path / "config.json").write_text('{"automine":{"dry_run":false}}')
    src = Mock()
    src.hotkeys.side_effect = [
        (True, False),
        (False, False),
        (True, False),
        (False, True),
    ]
    monkeypatch.setattr(hub, "Desktop", lambda cfg: src)
    assert hub.main(args + ["--calibrate-turn", "-45"]) == 0
    assert [c.args[0] for c in src.apply.call_args_list] == [
        Action(dx=-45),
        Action(dx=-45),
    ]
    src.close.assert_called_once()
    assert "total_dx=-90" in (tmp_path / "output.log").read_text()
    assert hub.main(args) == 1


def test_calibration_cannot_bypass_dry_run(args, monkeypatch):
    monkeypatch.setattr(hub, "Desktop", None)
    assert hub.main(args + ["--calibrate-turn", "45"]) == 1


def test_calibration_rejects_extreme_steps(args):
    with pytest.raises(SystemExit):
        hub.main(args + ["--calibrate-turn", "10000"])


def test_stop_during_frame_suppresses_input(tmp_path, args, monkeypatch):
    src = Mock()
    src.hotkeys.return_value = (True, False)

    def capture():
        (tmp_path / "stop").touch()
        return np.zeros((1078, 1918, 3), dtype=np.uint8)

    src.grab.side_effect = capture
    monkeypatch.setattr(hub, "Desktop", lambda cfg: src)
    assert hub.main(args) == 0
    src.apply.assert_not_called()
    src.close.assert_called_once()


def test_capture_error_closes_source(args, monkeypatch):
    src = Mock()
    src.hotkeys.return_value = (True, False)
    src.grab.side_effect = OSError("capture failed")
    monkeypatch.setattr(hub, "Desktop", lambda cfg: src)
    assert hub.main(args) == 1
    src.close.assert_called_once()


def test_video_forces_dry_run_and_saves_failed_frame(tmp_path, args, monkeypatch):
    fake = Mock()
    fake.isOpened.return_value = True
    fake.get.return_value = 10.0
    fake.grab.return_value = True
    fake.retrieve.return_value = (True, np.zeros((1078, 1918, 3), np.uint8))
    monkeypatch.setattr(hub.cv2, "VideoCapture", lambda _: fake)
    monkeypatch.setattr(hub, "Desktop", None)
    assert hub.main(args + ["--video", "test.mp4"]) == 1
    assert list((tmp_path / "debug").glob("*.png"))
    assert "dry-run" in (tmp_path / "output.log").read_text()
    fake.release.assert_called_once()


def test_video_eof(args, monkeypatch):
    fake = Mock()
    fake.isOpened.return_value = True
    fake.get.return_value = 30.0
    fake.grab.side_effect = [True, False]
    fake.retrieve.return_value = (True, np.zeros((1078, 1918, 3), np.uint8))
    monkeypatch.setattr(hub.cv2, "VideoCapture", lambda _: fake)
    assert hub.main(args + ["--video", "test.mp4"]) == 0
    fake.release.assert_called_once()


@pytest.fixture
def desktop(monkeypatch):
    if os.name != "nt":
        pytest.skip("Struktur Win32")
    from autofish import winput

    api = SimpleNamespace(**vars(winput))
    api.user32 = Mock()
    api.user32.GetForegroundWindow.return_value = 101
    api.foreground_game_rect = Mock(return_value=(45, 26, 1918, 1078))
    api.virtual_desktop_rect = lambda: (0, 0, 2560, 1440)
    api._send_input = Mock(return_value=True)
    api.send_key = Mock(return_value=True)
    api.key_down = Mock(return_value=False)
    api.enable_dpi_awareness = Mock()
    api.key_spec = lambda k: (
        (ord(k), 17, False)
        if k in ("W", "S", "A")
        else (0x70 + int(k[1:]) - 1, 0, False)
    )
    capture = Mock()
    capture.grab.return_value = np.zeros((1078, 1918, 4), np.uint8)
    monkeypatch.setattr("automine.windows.time.sleep", lambda _: None)
    return api, capture


def test_dry_run_has_no_physical_input(desktop):
    api, capture = desktop
    src = Desktop(Settings(), api=api, capture=capture)
    assert src.grab().shape == (1078, 1918, 3)
    src.apply(Action(walk=True, dx=60, click=(800, 500), alt=True))
    src.close()
    api._send_input.assert_not_called()
    api.send_key.assert_not_called()
    capture.close.assert_called_once()


def test_walk_released_on_focus_loss_and_close(desktop):
    api, capture = desktop
    src = Desktop(Settings(dry_run=False, dx_per_degree=2), api=api, capture=capture)
    src.grab()
    src.apply(Action(walk=True))
    src.apply(Action(walk=True))
    assert api._send_input.call_count == 1
    api.foreground_game_rect.return_value = None
    with pytest.raises(Halt):
        src.apply(Action(alt=True))
    src.close()
    assert api._send_input.call_count == 2
    assert api._send_input.call_args.args[0].ki.dwFlags == api.KEYEVENTF_KEYUP
    api.send_key.assert_not_called()
    capture.close.assert_called_once()


def test_back_left_recovery_keys_are_released_on_next_action(desktop):
    api, capture = desktop
    src = Desktop(Settings(dry_run=False, dx_per_degree=2), api=api, capture=capture)

    src.apply(Action(back=True, left=True))
    assert [call.args[0].ki.wVk for call in api._send_input.call_args_list] == [ord("S"), ord("A")]

    src.apply(Action())
    assert [call.args[0].ki.dwFlags for call in api._send_input.call_args_list] == [
        0,
        0,
        api.KEYEVENTF_KEYUP,
        api.KEYEVENTF_KEYUP,
    ]
    src.close()
    capture.close.assert_called_once()


def test_click_coordinates_movement_and_hotkeys(desktop):
    api, capture = desktop
    src = Desktop(Settings(dry_run=False, dx_per_degree=2), api=api, capture=capture)
    api.key_down.side_effect = [True, False, True, False, False, True]
    assert src.hotkeys() == (True, False)
    assert src.hotkeys() == (False, False)
    assert src.hotkeys() == (False, True)
    api.key_down.side_effect = None
    src.grab()
    src.apply(Action(dx=-25))
    assert api._send_input.call_args.args[0].mi.dx == -25
    src.apply(Action(alt=True))
    api.send_key.assert_called_once_with("ALT")
    src.apply(Action(alt=True, alt_hold_sec=0.11))
    api.send_key.assert_called_with("ALT", 0.11)

    def cursor(p):
        p._obj.x, p._obj.y = 845, 526
        return True

    api.user32.GetCursorPos.side_effect = cursor
    src.apply(Action(click=(800, 500)), verify_click=lambda frame: True)
    assert [
        call.args[0].mi.dwFlags for call in api._send_input.call_args_list[-2:]
    ] == [
        api.MOUSEEVENTF_LEFTDOWN,
        api.MOUSEEVENTF_LEFTUP,
    ]
    with pytest.raises(Halt):
        src.apply(Action(click=(1050, 550)), verify_click=lambda frame: True)
    src.close()


def test_click_is_blocked_without_active_scanner(desktop):
    api, capture = desktop
    src = Desktop(Settings(dry_run=False, dx_per_degree=2), api=api, capture=capture)
    src.grab()
    with pytest.raises(Halt, match="pemindai tidak terdeteksi aktif"):
        src.apply(Action(click=(800, 500)))
    assert not any(
        call.args[0].mi.dwFlags == api.MOUSEEVENTF_LEFTDOWN
        for call in api._send_input.call_args_list
    )
    src.close()


@pytest.mark.parametrize("active", [False, True])
def test_click_rechecks_after_hover_before_leftdown(desktop, monkeypatch, active):
    api, capture = desktop
    src = Desktop(Settings(dry_run=False), api=api, capture=capture)
    events = []

    def cursor(p):
        events.append('cursor')
        p._obj.x, p._obj.y = 845, 526
        return True

    def check(frame):
        events.append('frame')
        assert frame.shape == (1078, 1918, 3)
        return active

    api.user32.GetCursorPos.side_effect = cursor
    monkeypatch.setattr('automine.windows.time.sleep', events.append)
    api._send_input.side_effect = lambda event: events.append(event.mi.dwFlags) is None
    src.apply(Action(click=(800, 500)), verify_click=check)
    move = api.MOUSEEVENTF_MOVE | api.MOUSEEVENTF_ABSOLUTE | api.MOUSEEVENTF_VIRTUALDESK
    expected = [move, 0.015, 'cursor', 0.085, 'frame']
    if active:
        expected.extend(['cursor', api.MOUSEEVENTF_LEFTDOWN, 0.075, api.MOUSEEVENTF_LEFTUP, 0.12])
    assert events == expected
    src.close()


def test_held_start_key_and_tab_are_not_valid_starts(desktop):
    api, capture = desktop
    pressed = {0x77}
    api.key_down.side_effect = pressed.__contains__
    src = Desktop(Settings(), api=api, capture=capture)
    assert src.hotkeys() == (False, False)
    pressed.clear()
    assert src.hotkeys() == (False, False)
    pressed.update({0x09, 0x77})
    assert src.hotkeys() == (True, False)
    with pytest.raises(Halt, match="TAB"):
        src.grab()
    capture.grab.assert_not_called()
    pressed.clear()
    src.hotkeys()
    pressed.update({0x77, 0x79})
    assert src.hotkeys() == (False, True)
    src.close()


def test_lingering_scoreboard_blocks_capture(desktop):
    api, capture = desktop
    capture.grab.return_value[300:303, 565:1350, :3] = 162
    capture.grab.return_value[306:324, 565:1350, :3] = (20, 10, 185)
    src = Desktop(Settings(), api=api, capture=capture)
    with pytest.raises(Halt, match="TAB"):
        src.grab()
    src.close()


def test_full_red_checkpoint_is_not_a_scoreboard(desktop):
    api, capture = desktop
    capture.grab.return_value[:, :, :3] = (0, 0, 196)
    src = Desktop(Settings(), api=api, capture=capture)
    assert src.grab()[500, 900, 2] == 196
    src.close()


def test_focus_change_during_settling_cancels_start(tmp_path, monkeypatch):
    src = Mock()
    src.hotkeys.side_effect = [(True, False), (False, False), (False, True)]
    src.grab.side_effect = [object(), Halt("Fokus berubah")]
    session = Mock(cfg=Settings())
    monkeypatch.setattr(hub, "Desktop", lambda cfg: src)
    hub._live(session, tmp_path / "stop")
    src.release.assert_called_once()
    session.tick.assert_not_called()
    src.apply.assert_not_called()
    assert [c.args[0] for c in src.feedback.call_args_list] == [880, 220]
