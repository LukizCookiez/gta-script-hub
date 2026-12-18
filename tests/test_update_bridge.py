from __future__ import annotations

import base64
import sys
import re
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from launcher import update_install


def test_update_state_is_in_bootstrap_and_poll(controller):
    expected = controller.updater.snapshot()
    assert controller.invoke("bootstrap")["data"]["update"] == expected
    assert controller.invoke("poll")["data"]["update"] == expected
    assert "token" not in expected


@pytest.mark.parametrize("operation", ["connect_updates", "disconnect_updates", "install_update"])
def test_preview_cannot_change_credentials_or_install(controller, operation):
    result = controller.invoke(operation, {"token": "sensitive-test-only-value"})
    assert not result["ok"]
    assert "desktop" in result["error"]
    assert "sensitive-test-only-value" not in (controller.root / "launcher.log").read_text()


@pytest.mark.parametrize("operation", ["start", "restart"])
def test_new_workers_blocked_during_install(controller, operation):
    controller._installing = True
    result = controller.invoke(operation, {"script_id": "auto-fish"})
    assert not result["ok"]
    assert "update" in result["error"]
    assert not controller.manager.active()


def test_handoff_failure_keeps_window_open_and_allows_retry(controller, monkeypatch, tmp_path):
    closed = []
    controller.window = SimpleNamespace(destroy=lambda: closed.append(True))
    controller._installing = True
    monkeypatch.setattr(controller.updater, "prepare_install", lambda: tmp_path / "installer.exe")

    def fail(*args):
        raise OSError("Launch failed")

    monkeypatch.setattr(update_install, "schedule_install", fail)
    controller._finish_update(tmp_path / "installer.exe")
    assert not closed
    assert not controller._installing
    assert controller._update_snapshot()["status"] == controller.updater.snapshot()["status"]
    assert controller._update_snapshot()["error"]
    assert not controller.manager.closed
    controller.invoke("check_update")
    assert not controller._install_error


def test_handoff_waits_for_worker_shutdown_then_closes(controller, monkeypatch, tmp_path):
    calls = []
    controller.window = SimpleNamespace(destroy=lambda: calls.append("close"))
    monkeypatch.setattr(controller.manager, "stop_all", lambda: calls.append("stop"))
    monkeypatch.setattr(controller.updater, "prepare_install", lambda: calls.append("verify"))
    monkeypatch.setattr(update_install, "schedule_install", lambda *args: calls.append("launch"))
    controller._finish_update(tmp_path / "installer.exe")
    assert calls == ["stop", "verify", "launch", "close"]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows installer handoff")
def test_handoff_quotes_paths_and_waits_for_same_process_identity(tmp_path, monkeypatch):
    installer = tmp_path / "setup & $(Get-Item)'’; Write-Output INJECTED; #測試.exe"
    installer.write_bytes(b"test installer")
    executable = tmp_path / "app's folder" / "gta-script-hub.exe"
    executable.parent.mkdir()
    executable.write_bytes(b"test app")
    calls = []
    def fake_launch(*args, **kwargs):
        calls.append((args, kwargs))
        script = base64.b64decode(args[0][-1]).decode("utf-16-le")
        encoded = re.search(r"\$ready = .*FromBase64String\('([^']+)'\)", script).group(1)
        Path(base64.b64decode(encoded).decode("utf-8")).touch()
        return SimpleNamespace(poll=lambda: None)

    monkeypatch.setattr(update_install.subprocess, "Popen", fake_launch)
    update_install.schedule_install(installer, executable)
    command = calls[0][0][0]
    script = base64.b64decode(command[-1]).decode("utf-16-le")
    assert command[1:4] == ["-NoProfile", "-NonInteractive", "-EncodedCommand"]
    assert base64.b64encode(str(installer).encode()).decode() in script
    assert "INJECTED" not in script
    assert "Get-FileHash -LiteralPath $installer" in script
    assert "Started=" in script
    assert "Start-Sleep -Milliseconds 200" in script
    assert "-Wait -PassThru" in script
    assert calls[0][1].get("shell", False) is False
    assert calls[0][1]["env"]["PYINSTALLER_RESET_ENVIRONMENT"] == "1"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell path parsing")
def test_powershell_smart_quotes_are_data(tmp_path):
    path = tmp_path / "folder’; Write-Output INJECTED; #‘“”'測試" / "setup.exe"
    script = "$value = " + update_install._encoded_path(path) + "; [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($value))"
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", base64.b64encode(script.encode("utf-16-le")).decode()],
        capture_output=True, text=True, timeout=10, check=True,
    )
    assert base64.b64decode(result.stdout.strip()).decode("utf-8") == str(path)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows named mutex")
@pytest.mark.parametrize("name", ["Local\\GtaScriptHub.Update", "Local\\GtaScriptHub.Setup"])
def test_desktop_blocks_while_update_gate_exists(name):
    import ctypes
    from ctypes import wintypes
    from launcher.desktop_instance import DesktopInstance

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    gate = kernel.CreateMutexW(None, False, name)
    instance = DesktopInstance()
    try:
        assert not instance.acquire()
    finally:
        instance.close()
        kernel.CloseHandle(gate)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows named mutex interleaving")
def test_desktop_rechecks_setup_gate_after_creating_mutex(monkeypatch):
    from launcher import desktop_instance

    probes = []
    closed = []

    def open_mutex(*args):
        probes.append(args[-1])
        return 99 if len(probes) == 4 else None

    def create_mutex(*args):
        return 42

    def close_handle(handle):
        closed.append(handle)

    kernel = SimpleNamespace(OpenMutexW=open_mutex, CreateMutexW=create_mutex, CloseHandle=close_handle)
    monkeypatch.setattr(desktop_instance.ctypes, "WinDLL", lambda *args, **kwargs: kernel)
    monkeypatch.setattr(desktop_instance.ctypes, "get_last_error", lambda: 0)
    instance = desktop_instance.DesktopInstance()
    assert not instance.acquire()
    assert closed == [99, 42]
    assert instance.handle is None


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell helper startup")
def test_real_helper_reaches_ready_before_parent_exit(tmp_path):
    installer = tmp_path / "installer.exe"
    installer.write_bytes(b"not executed: parent stays alive until helper is terminated")
    helper = update_install.schedule_install(installer, Path(sys.executable))
    try:
        assert helper.poll() is None
        assert list(tmp_path.glob("handoff-*.ready"))
        assert not (tmp_path / "install-result.json").exists()
    finally:
        helper.terminate()
        helper.wait(timeout=10)
