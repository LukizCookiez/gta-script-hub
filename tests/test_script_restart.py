from copy import deepcopy

import pytest

from launcher.config_store import DEFAULT_CONFIG, validate_config
from test_core import add_worker, signed_in, state_of, wait_for


@pytest.mark.parametrize(
    "value", [None, [], True, {"auto-fishing": "true"}, {"../bad": True}, {"a": False}]
)
def test_restart_overrides_require_script_ids_and_booleans(value):
    with pytest.raises(ValueError):
        validate_config({**deepcopy(DEFAULT_CONFIG), "script_auto_restart": value})


def test_legacy_config_keeps_restart_default():
    config = validate_config({"auto_restart": True})
    assert config["auto_restart"] is True
    assert config["script_auto_restart"] == {}


def test_script_restart_setting_is_persisted_and_profile_scoped(controller):
    first = signed_in(controller)
    result = controller.invoke(
        "set_script_auto_restart", {"script_id": "auto-fishing", "enabled": True}
    )
    assert result["ok"], result
    assert result["data"]["script_auto_restart"] == {"auto-fishing": True}
    assert result["data"]["autofish"] == first["config"]["autofish"]
    assert controller.invoke("bootstrap")["data"]["config"] == result["data"]
    second = controller.invoke(
        "add_profile", {"username": "Second Operator", "server": "Local test"}
    )
    assert second["ok"], second
    assert second["data"]["config"]["script_auto_restart"] == {}
    switched = controller.invoke(
        "switch_profile", {"profile_id": first["current_profile_id"]}
    )
    assert switched["data"]["config"]["script_auto_restart"] == {"auto-fishing": True}


def test_script_restart_rejects_invalid_changes_without_writing(controller):
    assert not controller.invoke(
        "set_script_auto_restart", {"script_id": "auto-fishing", "enabled": True}
    )["ok"]
    first = signed_in(controller)
    for payload in (
        {"script_id": "missing-script", "enabled": True},
        {"script_id": "auto-fishing", "enabled": 1},
        {"script_id": "auto-fishing"},
    ):
        assert not controller.invoke("set_script_auto_restart", payload)["ok"]
    assert controller.invoke("bootstrap")["data"]["config"] == first["config"]


def test_only_enabled_script_retries_and_running_config_is_a_snapshot(controller, tmp_path):
    first = signed_in(controller)
    enabled = add_worker(controller, tmp_path, "Retry Enabled", "raise SystemExit(7)")
    disabled = add_worker(controller, tmp_path, "Retry Disabled", "raise SystemExit(7)")
    config = {
        **first["config"],
        "auto_restart": True,
        "retry_limit": 1,
        "restart_delay_ms": 100,
    }
    assert controller.invoke("save_config", {"config": config})["ok"]
    for entry, flag in ((enabled, True), (disabled, False)):
        result = controller.invoke(
            "set_script_auto_restart", {"script_id": entry["id"], "enabled": flag}
        )
        assert result["ok"], result
        assert controller.invoke("start", {"script_id": entry["id"]})["ok"]
    changed = controller.invoke(
        "set_script_auto_restart", {"script_id": enabled["id"], "enabled": False}
    )
    assert changed["ok"], changed
    for entry in (enabled, disabled):
        wait_for(lambda: state_of(controller, entry["id"]).get("status") == "error")
    assert state_of(controller, enabled["id"])["retries"] == 1
    assert state_of(controller, disabled["id"])["retries"] == 0
    assert controller.invoke("restart", {"script_id": enabled["id"]})["ok"]
    wait_for(lambda: state_of(controller, enabled["id"]).get("status") == "error")
    assert state_of(controller, enabled["id"])["retries"] == 0
