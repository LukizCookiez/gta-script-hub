import json
import os
from unittest.mock import Mock

import pytest

from automine import hub
from automine.config import load_config
from automine.engine import Action
from launcher.process_manager import Run
from launcher.script_registry import ScriptRegistry


def profile(controller, name="Miner"):
    result = controller.invoke("add_profile", {"username": name, "server": "Local"})
    assert result["ok"], result
    return result["data"]


def save(controller, settings):
    return controller.invoke("save_automine", {"settings": settings})


def test_local_entry_preserves_release_registry_and_profile(controller, tmp_path):
    data = profile(controller)
    entry = controller.registry.get("automine")
    assert entry in data["scripts"]
    assert entry["name"] == "Auto Mining" and not entry["demo"]
    assert [m["id"] for m in entry["modes"]] == ["dry-run", "calibrate", "full"]
    assert controller.registry.resolve(entry).name == "auto_mine.py"
    path = controller.profiles.config_store(data["current_profile_id"]).path
    original = path.read_bytes()
    assert save(controller, {**data["automine"], "dx_per_degree": -3.4})["ok"]
    assert path.read_bytes() == original
    source = tmp_path / "local.py"
    source.write_text("pass")
    custom = controller.registry.add({"name": "Local"}, source)
    legacy = ScriptRegistry(controller.resources, controller.root).load()
    assert custom in legacy and entry not in legacy
    assert controller.registry.load().count(entry) == 1


def test_scanner_settings_reach_worker_snapshot(controller):
    settings = profile(controller)["automine"]
    assert settings["park_cursor"] is False
    assert settings["scanner_reopen_max_retries"] == 12
    options = dict(park_cursor=True, scanner_reopen_max_retries=15, scanner_reopen_delay_sec=1.2)
    assert save(controller, {**settings, **options})["ok"]
    _, _, _, snapshot, _ = controller._launch_args(
        {"script_id": "automine", "mode": "calibrate"}
    )
    assert options.items() <= snapshot["automine"].items()


def test_mining_isolation_and_implicit_dry_run(controller):
    assert not save(controller, {})["ok"]
    first = profile(controller)
    settings = {**first["automine"], "dx_per_degree": 2.5, "hotkey_toggle": "f7"}
    result = save(controller, settings)
    assert result["ok"] and result["data"]["hotkey_toggle"] == "F7"
    assert profile(controller, "Second")["automine"]["dx_per_degree"] is None
    controller.invoke("switch_profile", {"profile_id": first["current_profile_id"]})
    _, _, mode, snapshot, _ = controller._launch_args({"script_id": "automine"})
    assert mode == "full" and snapshot["automine"]["dry_run"] is False
    assert snapshot["automine"]["dx_per_degree"] == 2.5
    assert "automine" not in controller._launch_args({"script_id": "auto-fishing"})[3]


def test_legacy_dry_run_preset_is_ignored_in_favor_of_selected_mode(controller):
    data = profile(controller)
    path = controller.profiles.config_store(data["current_profile_id"]).path
    preset_path = path.with_name("automine.json")
    preset_path.write_text(
        json.dumps({**data["automine"], "dry_run": True, "dx_per_degree": 2.5})
    )

    _, _, mode, snapshot, _ = controller._launch_args({"script_id": "automine"})

    assert mode == "full"
    assert snapshot["automine"]["dry_run"] is False


@pytest.mark.parametrize(
    "invalid",
    [
        {"calibration_dx": 0},
        {"calibration_dx": True},
        {"calibration_dx": -201},
        {"walk_mine_sec": 100},
        {"hotkey_quit": "f8"},
        {"dx_per_degree": 0},
        {"dry_run": False},
        {"template_dir": "custom"},
        {"target_process": "other.exe"},
        {"save_debug_frames": 1},
    ],
)
def test_invalid_calibration_never_replaces_preset(controller, invalid):
    settings = profile(controller)["automine"]
    assert save(controller, settings)["ok"]
    assert not save(controller, {**settings, **invalid})["ok"]
    assert controller.invoke("bootstrap")["data"]["automine"] == settings


def test_damaged_preset_blocks_only_mining(controller):
    first = profile(controller)
    path = controller.profiles.config_store(first["current_profile_id"]).path
    path.with_name("automine.json").write_text("{broken")
    result = controller.invoke("bootstrap")
    assert result["ok"] and result["data"]["automine_error"]
    assert not controller.invoke("start", {"script_id": "automine"})["ok"]
    assert not controller.manager.runs
    assert path.with_name("automine.json").read_text() == "{broken"


def test_live_requires_calibration_before_restart(controller, monkeypatch):
    data = profile(controller)
    restart = Mock()
    monkeypatch.setattr(controller.manager, "restart", restart)
    payload = {"script_id": "automine", "mode": "full", "dx_per_degree": 1}
    result = controller.invoke("restart", payload)
    assert not result["ok"] and "Kalibrasi" in result["error"]
    restart.assert_not_called()
    assert save(controller, {**data["automine"], "dx_per_degree": 2})["ok"]
    assert controller.invoke("restart", payload)["ok"]
    snapshot = restart.call_args.args[3]["automine"]
    assert snapshot["dx_per_degree"] == 2 and snapshot["dry_run"] is False


def test_calibration_mode_through_launcher_snapshot(controller, monkeypatch, tmp_path):
    data = profile(controller)
    assert save(controller, {**data["automine"], "calibration_dx": -36})["ok"]
    _, _, mode, config, _ = controller._launch_args(
        {"script_id": "automine", "mode": "calibrate"}
    )
    path = tmp_path / "snapshot.json"
    path.write_text(json.dumps(config))
    desktop = Mock()
    desktop.hotkeys.side_effect = [(True, False), (False, True)]
    monkeypatch.setattr(hub, "Desktop", lambda cfg: desktop)
    args = [
        "--mode",
        mode,
        "--config",
        str(path),
        "--stop-file",
        str(tmp_path / "stop"),
    ]
    assert hub.main(args + ["--dry-run"]) == 1
    desktop.apply.assert_not_called()
    assert hub.main(args) == 0
    desktop.apply.assert_called_once_with(Action(dx=-36))
    desktop.grab.assert_not_called()
    desktop.close.assert_called_once()


@pytest.mark.parametrize(
    "active,other", [("automine", "auto-fishing"), ("auto-fishing", "automine")]
)
def test_prevent_shared_game_controls(controller, tmp_path, active, other):
    data = profile(controller)
    run = Run(active, "full", data["current_profile_id"], tmp_path)
    controller.manager.runs[active] = run
    try:
        with pytest.raises(ValueError, match="Hentikan"):
            controller._launch_args({"script_id": other})
        if other == "auto-fishing":
            controller._launch_args({"script_id": other, "mode": "selftest"})
    finally:
        controller.manager.runs.clear()


@pytest.mark.skipif(os.name != "nt", reason="Capture Windows")
def test_real_dry_worker_stops_cleanly(controller):
    from test_core import wait_for

    data = profile(controller)
    config = {**data["config"], "target_process": "hub-verification-no-game.exe"}
    assert controller.invoke("save_config", {"config": config})["ok"]
    payload = {"script_id": "automine", "mode": "dry-run"}
    assert controller.invoke("start", payload)["ok"]
    run = controller.manager.runs["automine"]
    snapshot = load_config(run.directory / "config.json")
    assert snapshot.dry_run and snapshot.target_process == config["target_process"]
    assert "Hentikan" in save(controller, {"hotkey_toggle": "F5"})["error"]
    wait_for(
        lambda: any(
            "F8:" in log["message"] for log in controller.manager.snapshot()["logs"]
        )
    )
    assert "hotkey" in controller.invoke("pause", payload)["error"]
    assert controller.invoke("stop", payload)["ok"]
    wait_for(lambda: run.status == "stopped")
    log = (run.directory / "output.log").read_text(encoding="utf-8")
    assert run.exit_code == 0 and "dry-run" in log and "Cleanup selesai" in log
    assert save(controller, {"hotkey_toggle": "F5"})["ok"]
