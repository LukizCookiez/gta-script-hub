from __future__ import annotations

import json

import pytest

from launcher.paths import data_dir, resource_dir
from launcher.profile_store import ProfileStore
from launcher.script_registry import ScriptRegistry


def test_bad_profile_file_is_preserved(tmp_path):
    store = ProfileStore(tmp_path)
    store.path.write_text('{"profiles":[{"id":"../../escape"}]}', encoding="utf-8")
    with pytest.raises(ValueError, match="ID profil"):
        store.load()
    assert "../../escape" in store.path.read_text()


def test_profile_validation_and_unknown_switch(tmp_path):
    store = ProfileStore(tmp_path)
    for username, server in ((None, "Local"), ("x", "Local"), ("Operator", "")):
        with pytest.raises(ValueError):
            store.add(username, server)
    store.add("Operator", "Local")
    with pytest.raises(ValueError, match="sudah digunakan"):
        store.add("OPERATOR", "Local")
    with pytest.raises(ValueError, match="tidak ditemukan"):
        store.switch("unknown")
    with pytest.raises(ValueError):
        store.config_store("../escape")


def test_broken_registry_fails_visibly(tmp_path):
    registry = ScriptRegistry(resource_dir(), tmp_path)
    entries = registry.load()
    registry.path.write_text(json.dumps([entries[0], entries[0]]), encoding="utf-8")
    with pytest.raises(ValueError, match="duplikat"):
        registry.load()
    registry.path.write_text('{"scripts":[]}', encoding="utf-8")
    with pytest.raises(ValueError, match="array"):
        registry.load()


def test_failed_import_leaves_registry_unchanged(tmp_path):
    registry = ScriptRegistry(resource_dir(), tmp_path / "data")
    before = registry.load()
    source = tmp_path / "custom.py"
    source.write_text('print("ok")')
    with pytest.raises(ValueError, match="name"):
        registry.add({"name": ""}, source)
    assert registry.load() == before
    assert list(registry.custom_root.iterdir()) == []


def test_no_auto_restart_on_success(controller, tmp_path):
    from test_core import add_worker, signed_in, wait_for, state_of

    data = signed_in(controller)
    controller.invoke(
        "save_config", {"config": {**data["config"], "auto_restart": True}}
    )
    worker = add_worker(
        controller,
        tmp_path,
        "Success Worker",
        "print('[OK] Success worker selesai.', flush=True)\n",
    )
    assert controller.invoke("start", {"script_id": worker["id"]})["ok"]
    wait_for(lambda: state_of(controller, worker["id"]).get("status") == "stopped")
    assert state_of(controller, worker["id"])["retries"] == 0


def test_worker_exception_reaches_console(controller, tmp_path):
    from test_core import signed_in, wait_for, state_of

    signed_in(controller)
    source = tmp_path / "fails.py"
    source.write_text('raise RuntimeError("REGRESSION_FAILURE")')
    entry = controller.registry.add({"name": "Fails visibly"}, source)
    assert controller.invoke("start", {"script_id": entry["id"]})["ok"]
    wait_for(lambda: state_of(controller, entry["id"]).get("status") == "error")
    assert any(
        "REGRESSION_FAILURE" in row["message"]
        for row in controller.manager.snapshot()["logs"]
    )
    assert not controller.invoke(
        "start", {"script_id": entry["id"], "mode": "injected-mode"}
    )["ok"]


def test_data_override_is_independent_of_cwd(tmp_path, monkeypatch):
    monkeypatch.setenv("GTA_SCRIPT_HUB_DATA_DIR", str(tmp_path / "hub-data"))
    monkeypatch.chdir(tmp_path)
    assert data_dir() == tmp_path / "hub-data"
    assert (resource_dir() / "web" / "index.html").is_file()


def test_missing_or_invalid_import_returns_validation(controller):
    assert not controller.invoke("add_script", {"source": ""})["ok"]
    assert not controller.invoke(
        "add_script", {"source": "Z:\\missing.py", "name": "Missing"}
    )["ok"]
    assert not controller.invoke("select_file")["ok"]
    assert not controller.invoke("poll", {"since": True})["ok"]
