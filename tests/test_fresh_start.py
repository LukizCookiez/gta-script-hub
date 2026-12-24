from __future__ import annotations

import ast
import hashlib
import json
import os
import re
from pathlib import Path

import pytest

from autofish.paths import config_path
from launcher.paths import data_dir, resource_dir
from tools.verify_build import (
    ALLOWED_AUTOFISH_ASSETS,
    ALLOWED_AUTOMINE_ASSETS,
    ALLOWED_DATA,
    ALLOWED_SCRIPTS,
    ALLOWED_WEB,
    bundled_path_violations,
)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def close_controller(controller) -> None:
    controller.shutdown()
    for handler in controller.logger.handlers[:]:
        handler.close()
        controller.logger.removeHandler(handler)


def test_fresh_launch_starts_without_profiles_and_keeps_bundle_clean(
    tmp_path, monkeypatch
):
    from app import AppController

    data_root = tmp_path / "fresh-data"
    monkeypatch.setenv("GTA_SCRIPT_HUB_DATA_DIR", str(data_root))
    monkeypatch.delenv("GTA_HUB_CONFIG", raising=False)
    bundled_data = resource_dir() / "data"
    before = {
        path.name: digest(path)
        for path in bundled_data.iterdir()
        if path.is_file()
    }
    controller = AppController()
    try:
        assert controller.root == data_root
        response = controller.invoke("bootstrap")
        assert response["ok"]
        data = response["data"]
        assert data["profiles"] == []
        assert data["current_profile_id"] is None
        assert data["data_dir"] == str(data_root)
        assert data["config"]["favorite_scripts"] == []
        assert data["config"]["script_auto_restart"] == {}
        assert data["config"]["autofish"]["calibration_profiles"] == {}
        stored = json.loads((data_root / "profiles.json").read_text(encoding="utf-8"))
        assert stored == {"current_profile_id": None, "profiles": []}
        assert not (data_root / "profiles").exists()
        after = {
            path.name: digest(path)
            for path in bundled_data.iterdir()
            if path.is_file()
        }
        assert after == before
    finally:
        close_controller(controller)


def test_standalone_autofish_config_uses_user_data_not_bundle(tmp_path, monkeypatch):
    from autofish.config import load_config, save_config

    data_root = tmp_path / "user-data"
    monkeypatch.setenv("GTA_SCRIPT_HUB_DATA_DIR", str(data_root))
    monkeypatch.delenv("GTA_HUB_CONFIG", raising=False)
    bundled = resource_dir() / "data" / "autofish-config.json"
    bundled_hash = digest(bundled)

    target = config_path()
    assert target == data_root / "autofish-config.json"
    assert target.is_file()
    assert target.read_bytes() == bundled.read_bytes()
    assert target.resolve() != bundled.resolve()

    cfg = load_config()
    cfg["open_attempts"] = 5
    saved = save_config(cfg)
    assert saved == target
    assert json.loads(target.read_text(encoding="utf-8"))["open_attempts"] == 5
    assert digest(bundled) == bundled_hash

    seeded = target.read_text(encoding="utf-8")
    assert config_path() == target
    assert target.read_text(encoding="utf-8") == seeded


def test_worker_snapshot_config_wins_over_user_data(tmp_path, monkeypatch):
    snapshot = tmp_path / "run" / "config.json"
    data_root = tmp_path / "user-data"
    monkeypatch.setenv("GTA_HUB_CONFIG", str(snapshot))
    monkeypatch.setenv("GTA_SCRIPT_HUB_DATA_DIR", str(data_root))
    assert config_path() == snapshot.resolve()
    assert not (data_root / "autofish-config.json").exists()


def test_data_dir_override_and_appdata_fallback(tmp_path, monkeypatch):
    if os.name != "nt":
        pytest.skip("APPDATA fallback is Windows-specific")
    roaming = tmp_path / "roaming"
    monkeypatch.setenv("APPDATA", str(roaming))
    monkeypatch.setenv("GTA_SCRIPT_HUB_DATA_DIR", "")
    assert data_dir() == roaming / "gta-script-hub"
    custom = tmp_path / "custom-data"
    monkeypatch.setenv("GTA_SCRIPT_HUB_DATA_DIR", f"  {custom}  ")
    assert data_dir() == custom


def test_bundled_defaults_contain_only_generic_data():
    bundled = resource_dir() / "data"
    names = {path.name for path in bundled.iterdir() if path.is_file()}
    assert names == ALLOWED_DATA
    assert not (bundled / "profiles.json").exists()

    scripts = json.loads((bundled / "scripts.json").read_text(encoding="utf-8"))
    assert scripts
    for entry in scripts:
        assert entry["custom"] is False
        assert entry["demo"] is False
        assert entry["path"] in ALLOWED_SCRIPTS

    autofish = json.loads(
        (bundled / "autofish-config.json").read_text(encoding="utf-8")
    )
    assert autofish["calibration_profiles"] == {}
    assert not set(autofish) & {"profiles", "username", "server", "role"}

    config = json.loads((bundled / "config.json").read_text(encoding="utf-8"))
    assert config["favorite_scripts"] == []
    assert config["autofish"]["calibration_profiles"] == {}
    assert not set(config) & {"profiles", "username", "server", "role"}


def test_first_launch_web_ui_has_no_prefilled_server():
    index = (resource_dir() / "web" / "index.html").read_text(encoding="utf-8")
    app_js = (resource_dir() / "web" / "app.js").read_text(encoding="utf-8")
    assert "page-kicker\">SAMP / COMMAND HUB" in app_js
    assert 'id="server-name">Belum ada profil<' in index
    app_tag = re.search(r"<input[^>]*id=\"account-server\"[^>]*>", app_js)
    assert app_tag is not None
    assert "value=" not in app_tag.group(0)
    assert "placeholder=" in app_tag.group(0)


def test_build_spec_bundles_only_allowlisted_files():
    spec_path = resource_dir() / "tools" / "gta-script-hub.spec"
    spec_text = spec_path.read_text(encoding="utf-8")
    constants: dict[str, object] = {}
    for node in ast.parse(spec_text).body:
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
        ):
            try:
                constants[node.targets[0].id] = ast.literal_eval(node.value)
            except (ValueError, SyntaxError):
                continue
    assert set(constants["DATA_FILES"]) == ALLOWED_DATA
    assert set(constants["WEB_FILES"]) == ALLOWED_WEB
    assert set(constants["SCRIPT_FILES"]) == ALLOWED_SCRIPTS
    assert set(constants["AUTOFISH_ASSETS"]) == ALLOWED_AUTOFISH_ASSETS
    assert set(constants["AUTOMINE_ASSETS"]) == ALLOWED_AUTOMINE_ASSETS
    assert "auto_mine.py" in ALLOWED_SCRIPTS and '"automine.hub"' in spec_text
    assert len(ALLOWED_AUTOMINE_ASSETS) == 8 and "radar.png" in ALLOWED_AUTOMINE_ASSETS
    for name in ALLOWED_AUTOMINE_ASSETS:
        assert (resource_dir() / "assets" / "automine" / name).is_file()
    assert not re.search(
        r"str\(root\s*/\s*[\"'](?:data|web|scripts|assets)[\"']\)\s*,", spec_text
    )


def test_bundle_policy_accepts_allowlist_and_rejects_runtime_files():
    allowed = [
        *(f"data/{name}" for name in ALLOWED_DATA),
        *(f"web/{name}" for name in ALLOWED_WEB),
        *(f"scripts/{name}" for name in ALLOWED_SCRIPTS),
        *(f"assets/autofish/{name}" for name in ALLOWED_AUTOFISH_ASSETS),
        *(f"assets/automine/{name}" for name in ALLOWED_AUTOMINE_ASSETS),
    ]
    assert bundled_path_violations(allowed) == []
    rejected = (
        "data/profiles.json",
        "data/profiles/0123456789abcdef0123456789abcdef/config.json",
        "data/launcher.log",
        "data/launcher.log.1",
        "data/update-preferences.json",
        r"data\local-preset.json",
        "web/secret.html",
        "scripts/personal.py",
        "assets/autofish/custom.png",
        "assets/automine/custom.png",
        "profiles/0123456789abcdef0123456789abcdef/config.json",
        "debug/autofish/crop.png",
        "artifacts/ui/report.json",
        "runs/session/config.json",
        "exports/hub.log",
        ".env.local",
    )
    for name in rejected:
        assert bundled_path_violations([*allowed, name]), name
