from __future__ import annotations

import json
import time
from copy import deepcopy

import psutil
import pytest

from launcher.config_store import DEFAULT_CONFIG, ConfigStore, validate_config
from launcher.paths import resource_dir
from launcher.script_registry import ScriptRegistry


def wait_for(predicate, timeout=12):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError("Condition not reached before timeout")


def signed_in(controller):
    result = controller.invoke(
        "add_profile", {"username": "Operator One", "server": "Local test"}
    )
    assert result["ok"], result
    data = result["data"]
    config = deepcopy(data["config"])
    config["autofish"].update(
        target_processes=["hub-verification-no-game.exe"], beep_on_stop=False
    )
    assert controller.invoke("save_config", {"config": config})["ok"]
    return controller.invoke("bootstrap")["data"]


def state_of(controller, script_id):
    return controller.manager.snapshot()["states"].get(script_id, {})


def add_worker(controller, tmp_path, name, source):
    path = tmp_path / f"{name.lower().replace(' ', '_')}.py"
    path.write_text(source, encoding="utf-8")
    return controller.registry.add({"name": name}, path)


@pytest.mark.parametrize(
    "key,value",
    [
        ("chat_t_delay_ms", True),
        ("retry_limit", 11),
        ("retry_limit", 1.5),
        ("auto_restart", "false"),
        ("inventory_command", "i\n/quit"),
        ("target_process", "../../gta.exe"),
        ("favorite_scripts", "all"),
        ("unknown", 1),
    ],
)
def test_config_rejects_invalid_values(key, value):
    with pytest.raises(ValueError):
        validate_config({**deepcopy(DEFAULT_CONFIG), key: value})


def test_corrupt_config_not_overwritten(tmp_path):
    path = tmp_path / "config.json"
    path.write_text("{broken", encoding="utf-8")
    with pytest.raises(ValueError):
        ConfigStore(path).load()
    assert path.read_text() == "{broken"


def test_profile_isolation_and_sign_out(controller):
    first = signed_in(controller)
    first_id = first["current_profile_id"]
    config = {
        **first["config"],
        "chat_t_delay_ms": 777,
        "favorite_scripts": ["auto-fishing"],
    }
    assert controller.invoke("save_config", {"config": config})["ok"]
    second = controller.invoke(
        "add_profile", {"username": "Operator Two", "server": "Other server"}
    )
    assert second["data"]["config"]["chat_t_delay_ms"] == 300
    switched = controller.invoke("switch_profile", {"profile_id": first_id})
    assert switched["data"]["config"] == config
    assert controller.invoke("sign_out")["data"]["current_profile_id"] is None
    assert not controller.invoke("start", {"script_id": "auto-fishing"})["ok"]
    assert not controller.invoke("save_config", {"config": config})["ok"]


def test_registry_import_and_path_boundary(tmp_path):
    registry = ScriptRegistry(resource_dir(), tmp_path / "data")
    source = tmp_path / "my_script.py"
    source.write_text(
        "print('[OK] trusted custom script', flush=True)", encoding="utf-8"
    )
    entry = registry.add({"name": "My custom"}, source)
    source.unlink()
    assert registry.resolve(entry).read_text().startswith("print")
    assert entry in registry.load()
    for path in (
        "../app.py",
        str(resource_dir() / "app.py"),
        "missing.py",
        "script.bat",
    ):
        with pytest.raises(ValueError):
            registry.resolve({"path": path, "custom": True})


def test_multiple_processes_stop_cleanly_and_block_switch(controller, tmp_path):
    profile = signed_in(controller)
    second = add_worker(
        controller,
        tmp_path,
        "Second Worker",
        """import argparse
import time
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--config")
parser.add_argument("--stop-file")
parser.add_argument("--mode")
args = parser.parse_args()
stop = Path(args.stop_file)
print("[OK] Second worker aktif", flush=True)
while not stop.exists():
    time.sleep(0.05)
print("[OK] Cleanup selesai.", flush=True)
""",
    )
    script_ids = ("auto-fishing", second["id"])
    for script_id in script_ids:
        assert controller.invoke("start", {"script_id": script_id})["ok"]
    wait_for(
        lambda: all(
            state_of(controller, sid).get("status") == "running" for sid in script_ids
        )
    )
    assert (
        state_of(controller, "auto-fishing")["pid"]
        != state_of(controller, second["id"])["pid"]
    )
    assert not controller.invoke(
        "switch_profile", {"profile_id": profile["current_profile_id"]}
    )["ok"]
    assert not controller.invoke("start", {"script_id": "auto-fishing"})["ok"]
    assert controller.invoke("stop_all")["ok"]
    wait_for(lambda: not controller.manager.active())
    assert all(
        run["status"] == "stopped"
        for run in controller.manager.snapshot()["states"].values()
    )
    logs = controller.manager.snapshot()["logs"]
    assert any("Second worker aktif" in row["message"] for row in logs)


def test_retry_limit_streams_stderr_and_stops(controller, tmp_path):
    profile = signed_in(controller)
    crash = add_worker(
        controller,
        tmp_path,
        "Crash Worker",
        """import sys

print(
    "[ERROR] Crash yang disengaja untuk menguji retry limit.",
    file=sys.stderr,
    flush=True,
)
raise SystemExit(7)
""",
    )
    config = {
        **profile["config"],
        "auto_restart": True,
        "retry_limit": 2,
        "restart_delay_ms": 100,
    }
    assert controller.invoke("save_config", {"config": config})["ok"]
    assert controller.invoke("start", {"script_id": crash["id"]})["ok"]
    wait_for(lambda: state_of(controller, crash["id"]).get("status") == "error")
    run = state_of(controller, crash["id"])
    assert run["retries"] == 2
    assert run["exit_code"] == 7
    messages = controller.manager.snapshot()["logs"]
    assert sum("Crash yang disengaja" in row["message"] for row in messages) == 3
    assert not controller.manager.active()


def test_stop_cancels_pending_retry(controller, tmp_path):
    profile = signed_in(controller)
    crash = add_worker(
        controller,
        tmp_path,
        "Crash Worker",
        """import sys

print(
    "[ERROR] Crash yang disengaja untuk menguji retry limit.",
    file=sys.stderr,
    flush=True,
)
raise SystemExit(7)
""",
    )
    assert controller.invoke(
        "save_config",
        {
            "config": {
                **profile["config"],
                "auto_restart": True,
                "restart_delay_ms": 3000,
            }
        },
    )["ok"]
    assert controller.invoke("start", {"script_id": crash["id"]})["ok"]
    wait_for(lambda: state_of(controller, crash["id"]).get("status") == "restarting")
    assert controller.invoke("stop", {"script_id": crash["id"]})["ok"]
    wait_for(lambda: state_of(controller, crash["id"]).get("status") == "stopped")
    assert state_of(controller, crash["id"])["retries"] == 1


def test_restart_changes_pid_without_deadlock(controller):
    signed_in(controller)
    assert controller.invoke("start", {"script_id": "auto-fishing"})["ok"]
    old_pid = wait_for(lambda: state_of(controller, "auto-fishing").get("pid"))
    assert controller.invoke("restart", {"script_id": "auto-fishing"})["ok"]
    new_pid = wait_for(lambda: state_of(controller, "auto-fishing").get("pid"))
    assert old_pid != new_pid
    assert not psutil.pid_exists(old_pid)


def test_run_uses_config_snapshot(controller):
    profile = signed_in(controller)
    assert controller.invoke("start", {"script_id": "auto-fishing"})["ok"]
    assert controller.invoke(
        "save_config", {"config": {**profile["config"], "chat_t_delay_ms": 999}}
    )["ok"]
    run = controller.manager.runs["auto-fishing"]
    assert (
        json.loads((run.directory / "config.json").read_text())["chat_t_delay_ms"]
        == 300
    )


def test_stop_forces_noncooperative_worker(controller, tmp_path):
    signed_in(controller)
    source = tmp_path / "ignores_stop.py"
    source.write_text(
        "import time\nprint('[INFO] waiting', flush=True)\ntime.sleep(60)",
        encoding="utf-8",
    )
    entry = controller.registry.add({"name": "Noncooperative"}, source)
    assert controller.invoke("start", {"script_id": entry["id"]})["ok"]
    pid = wait_for(lambda: state_of(controller, entry["id"]).get("pid"))
    assert controller.invoke("stop", {"script_id": entry["id"]})["ok"]
    wait_for(lambda: state_of(controller, entry["id"]).get("status") == "stopped")
    assert not psutil.pid_exists(pid)


def test_worker_exit_cleans_spawned_descendants(controller, tmp_path):
    signed_in(controller)
    source = tmp_path / "spawns.py"
    source.write_text(
        "import subprocess, sys, time\np = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\nprint(f'[INFO] CHILD_PID={p.pid}', flush=True)\ntime.sleep(0.5)\n",
        encoding="utf-8",
    )
    entry = controller.registry.add({"name": "Spawns child"}, source)
    assert controller.invoke("start", {"script_id": entry["id"]})["ok"]
    line = wait_for(
        lambda: next(
            (
                row
                for row in controller.manager.snapshot()["logs"]
                if "CHILD_PID=" in row["message"]
            ),
            None,
        )
    )
    pid = int(line["message"].split("CHILD_PID=")[1])
    try:
        wait_for(lambda: state_of(controller, entry["id"]).get("status") == "stopped")
        assert not psutil.pid_exists(pid), (
            "A worker descendant was left alive after parent exit"
        )
    finally:
        if psutil.pid_exists(pid):
            psutil.Process(pid).kill()


def test_logs_bounded_and_cursor(controller):
    for index in range(2200):
        controller.manager.log("hub", str(index))
    snapshot = controller.manager.snapshot(2197)
    assert [row["seq"] for row in snapshot["logs"]] == [2198, 2199, 2200]
    assert len(controller.manager.snapshot()["logs"]) == 2000
    assert not controller.invoke("poll", {"since": -1})["ok"]
    assert not controller.invoke("__dict__")["ok"]
    assert not controller.invoke("save_config", [1])["ok"]
