from __future__ import annotations

import json
import sys
from copy import deepcopy
from types import SimpleNamespace

import pytest

from launcher.config_store import ConfigStore, DEFAULT_CONFIG, validate_config
from launcher.paths import resource_dir
from launcher.script_registry import ScriptRegistry


def test_migrated_config_roundtrips_all_active_settings():
    from autofish.hub import fishing_config

    seed = json.loads((resource_dir() / "data/autofish-config.json").read_text())
    migrated = deepcopy(DEFAULT_CONFIG)
    result = fishing_config(migrated)
    assert seed["input_mode"] == "vk"
    assert result["input_mode"] == "vk"
    assert result == seed
    assert not set(result) & {
        "worm_select_retries",
        "worm_verify_timeout_ms",
        "key_retry_max",
        "key_retry_backoff_ms",
        "key_retry_max_interval_ms",
        "key_stuck_reset_ms",
    }


def test_legacy_profile_fishing_keys_are_ignored_and_stripped():
    from autofish.settings import validate_settings

    raw = {
        **deepcopy(DEFAULT_CONFIG["autofish"]),
        "worm_select_retries": 4,
        "worm_verify_timeout_ms": 999,
        "key_retry_max": 9,
        "key_retry_backoff_ms": 900,
        "key_retry_max_interval_ms": 4000,
        "key_stuck_reset_ms": 5000,
        "input_mode": "scan",
    }
    result = validate_settings(raw)
    assert result["input_mode"] == "vk"
    assert not set(result) & {
        "worm_select_retries",
        "worm_verify_timeout_ms",
        "key_retry_max",
        "key_retry_backoff_ms",
        "key_retry_max_interval_ms",
        "key_stuck_reset_ms",
    }


def test_old_profile_adds_fishing_settings_without_losing_existing_preset(tmp_path):
    from autofish.hub import fishing_config

    path = tmp_path / "config.json"
    old = {
        key: deepcopy(value)
        for key, value in DEFAULT_CONFIG.items()
        if key != "autofish"
    }
    old.update(chat_t_delay_ms=777, favorite_scripts=["custom-123"])
    path.write_text(json.dumps(old))
    config = ConfigStore(path).load()
    assert config["chat_t_delay_ms"] == 777
    assert fishing_config(config)["chat_t_delay_ms"] == 777
    assert config["favorite_scripts"] == ["custom-123"]
    assert config["autofish"]["open_attempts"] == 3
    ConfigStore(path).save(config)
    assert json.loads(path.read_text()) == config


@pytest.mark.parametrize(
    "patch",
    [
        {"bait_label": "../../secret"},
        {"key_pool": ["../../secret"]},
        {"match_threshold": float("nan")},
        {"open_attempts": True},
        {"bait_cell": [True, 0.3]},
        {"use_button": [2, 0.2]},
        {"target_processes": ["../gta.exe"]},
        {"hotkey_quit": "<script>"},
        {"hotkey_quit": "F8"},
        {"unknown": 1},
        {"cast_enabled": "true"},
    ],
)
def test_fishing_settings_reject_invalid_values(patch):
    config = deepcopy(DEFAULT_CONFIG)
    config["autofish"].update(patch)
    with pytest.raises(ValueError):
        validate_config(config)


def test_adapter_passes_config_modes_stop_and_exit_code(tmp_path):
    from autofish.hub import run

    config = tmp_path / "config.json"
    config.write_text(json.dumps(DEFAULT_CONFIG))
    stop = tmp_path / "stop"
    calls = []

    def runner(cfg, **kwargs):
        calls.append((cfg, kwargs))
        assert not kwargs["stop_event"].is_set()
        stop.touch()
        assert kwargs["stop_event"].is_set()
        return SimpleNamespace(ok=False, cancelled=True, reason="manual", error=None)

    messages = []
    assert run(config, stop, "bait", runners={"bait": runner}, log=messages.append) == 0
    assert calls[0][0]["chat_char_delay_ms"] == DEFAULT_CONFIG["chat_char_delay_ms"]
    assert any("dihentikan" in message.lower() for message in messages)
    stop.unlink()

    def failure(*args, **kwargs):
        return SimpleNamespace(
            ok=False, cancelled=False, reason="failed cycle", error=None
        )

    assert (
        run(config, stop, "full", runners={"full": failure}, log=messages.append) == 1
    )


def test_full_worker_reports_inventory_failure_to_hub(tmp_path, monkeypatch, capsys):
    from autofish import engine, hub

    snapshot = tmp_path / "config.json"
    snapshot.write_text(json.dumps(DEFAULT_CONFIG))
    stop = tmp_path / "stop"
    monkeypatch.setattr(sys, "argv", [
        "auto_fish.py", "--config", str(snapshot), "--stop-file", str(stop), "--mode", "full",
    ])

    def failed_fishing(cfg, *, stop_event, log):
        assert cfg["bait_label"] == "Cacing"
        assert stop_event.path == stop
        reason = "label Cacing tidak ditemukan di inventaris"
        log(f"Gagal (1x): {reason}")
        return SimpleNamespace(ok=False, cancelled=False, reason=reason)

    monkeypatch.setattr(engine, "run_fishing", failed_fishing)
    assert hub.main() == 1
    output = capsys.readouterr().out
    assert "[WARN] Gagal (1x): label Cacing" in output
    assert "[ERROR] Auto Fishing selesai: label Cacing" in output
    assert "Cleanup selesai" in output


def test_adapter_uses_strict_config_and_does_not_mutate_snapshot(tmp_path):
    from autofish.hub import run

    path = tmp_path / "config.json"
    path.write_text("{broken")
    called = []
    with pytest.raises(ValueError):
        run(
            path,
            tmp_path / "stop",
            "full",
            runners={"full": lambda *args, **kwargs: called.append(True)},
        )
    assert not called
    assert path.read_text() == "{broken"


def test_paths_ignore_working_directory_and_use_worker_snapshot(tmp_path, monkeypatch):
    from autofish.paths import asset_dir, config_path

    snapshot = tmp_path / "run-config.json"
    monkeypatch.setenv("GTA_HUB_CONFIG", str(snapshot))
    monkeypatch.chdir(tmp_path)
    assert config_path() == snapshot
    assert asset_dir() == resource_dir() / "assets" / "autofish"
    assert len(list(asset_dir().glob("*.png"))) == 8


def test_registry_migration_upgrades_fishing_and_removes_bundled_demos(tmp_path):
    registry = ScriptRegistry(resource_dir(), tmp_path)
    entries = registry.load()
    fishing = next(e for e in entries if e["id"] == "auto-fishing")
    fishing["demo"] = True
    fishing.pop("integration_version", None)
    fishing["description"] = "Old demo"
    source = tmp_path / "mine.py"
    source.write_text('print("custom")')
    imported = registry.add({"name": "User work"}, source)
    demos = [
        {
            "id": "auto-mining",
            "name": "Auto Mining",
            "description": "Old demo",
            "category": "Otomatisasi",
            "icon": "mining",
            "path": "auto_mining.py",
            "custom": False,
            "demo": True,
            "modes": [{"id": "full", "label": "Demo"}],
        },
        {
            "id": "auto-inv",
            "name": "Inventory / Anti-AFK",
            "description": "Old demo",
            "category": "Utilitas",
            "icon": "inventory",
            "path": "anti_afk.py",
            "custom": False,
            "demo": True,
            "modes": [{"id": "inventory", "label": "Demo"}],
        },
        {
            "id": "custom-macro",
            "name": "Custom Macro",
            "description": "Old demo",
            "category": "Custom",
            "icon": "code",
            "path": "custom_macro.py",
            "custom": False,
            "demo": True,
            "modes": [{"id": "default", "label": "Demo"}],
        },
    ]
    registry.path.write_text(json.dumps([*entries, imported, *demos]))
    upgraded = ScriptRegistry(resource_dir(), tmp_path).load()
    assert {entry["id"] for entry in upgraded} == {"auto-fishing", imported["id"]}
    fishing = next(entry for entry in upgraded if entry["id"] == "auto-fishing")
    assert fishing["demo"] is False
    assert any(mode["id"] == "selftest" for mode in fishing["modes"])
    assert (
        next(entry for entry in upgraded if entry["id"] == imported["id"]) == imported
    )
    assert (tmp_path / "scripts.before-autofish-v1.bak").is_file()
    assert (tmp_path / "scripts.before-demo-removal.bak").is_file()
