"""Exercise the packaged updater after a fresh installer build is ready.

Uses a frozen custom worker because a local installer is not UpdateService's
downloaded release. Reported gaps distinguish this from the UI install action.
Test files and logs stay in the unique approved-temp directory for inspection.
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
import traceback
from pathlib import Path
from typing import Callable

import psutil


ROOT = Path(__file__).resolve().parent.parent
UNINSTALL_KEY = (
    r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
    r"\{B61FE2A7-5E41-4662-A260-A29B1AF565BA}_is1"
)

WORKER = '''import json
import os
import sys
import time
from pathlib import Path

import psutil
from launcher import update_install
from launcher.version import APP_VERSION

root = Path(os.environ["GTA_SCRIPT_HUB_DATA_DIR"])
spec = json.loads((root / "handoff-spec.json").read_text(encoding="utf-8"))
assert getattr(sys, "frozen", False), "Worker must be frozen"
assert Path(update_install.__file__).resolve().is_relative_to(Path(sys._MEIPASS).resolve())
parent = psutil.Process().parent()
assert parent and Path(parent.exe()).resolve() == Path(sys.executable).resolve()
helper = update_install.schedule_install(Path(spec["installer"]), Path(sys.executable))
proof = {
    "frozen": True, "version": APP_VERSION, "executable": sys.executable,
    "module": update_install.__file__, "pid": os.getpid(),
    "parent_pid": parent.pid, "parent_executable": parent.exe(),
    "helper_pid": helper.pid, "helper_started": psutil.Process(helper.pid).create_time(),
    "ready_files": [str(p) for p in Path(spec["installer"]).parent.glob("handoff-*.ready")],
}
(root / "handoff-proof.json").write_text(json.dumps(proof), encoding="utf-8")
print("Real frozen updater helper ready; waiting for verification release", flush=True)
deadline = time.monotonic() + 45
while not (root / "release-worker").exists():
    if time.monotonic() >= deadline:
        helper.terminate()
        raise RuntimeError("Verifier did not release frozen worker")
    time.sleep(0.05)
print("Exiting frozen worker and onefile parent for installer", flush=True)
'''


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def registrations() -> list[dict]:
    import winreg

    found = []
    for hive_name in ("HKEY_CURRENT_USER", "HKEY_LOCAL_MACHINE"):
        for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
            try:
                key = winreg.OpenKey(
                    getattr(winreg, hive_name), UNINSTALL_KEY, 0, winreg.KEY_READ | view
                )
            except FileNotFoundError:
                continue
            with key:
                location = winreg.QueryValueEx(key, "InstallLocation")[0]
                found.append({"hive": hive_name, "view": view, "location": location})
    return found


class Processes:
    def __init__(self, directory: Path):
        self.directory = directory
        self.known: dict[int, psutil.Process] = {}

    def add(self, pid: int) -> None:
        try:
            self.known[pid] = psutil.Process(pid)
        except psutil.NoSuchProcess:
            pass

    def capture(self) -> None:
        for process in list(self.known.values()):
            try:
                if process.is_running():
                    for child in process.children(recursive=True):
                        self.known[child.pid] = child
            except psutil.NoSuchProcess:
                pass
        for process in psutil.process_iter(["exe"]):
            try:
                if process.info["exe"] and Path(process.info["exe"]).is_relative_to(
                    self.directory
                ):
                    self.known[process.pid] = process
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

    def wait(self, label: str, predicate: Callable, timeout: float):
        deadline = time.monotonic() + timeout
        while True:
            self.capture()
            result = predicate()
            if result:
                return result
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Timed out waiting for {label} ({timeout}s)")
            time.sleep(0.1)

    def run(self, command: list[str], env: dict, timeout: float) -> None:
        process = subprocess.Popen(command, cwd=self.directory, env=env)
        self.add(process.pid)
        self.wait("process completion", lambda: process.poll() is not None, timeout)
        if process.returncode not in (0, 3010):
            raise RuntimeError(f"Process exited {process.returncode}: {command[0]}")

    def stop(self) -> None:
        self.capture()
        alive = [p for p in self.known.values() if p.is_running()]
        failures = []
        for process in reversed(alive):
            try:
                process.kill()
            except psutil.NoSuchProcess:
                pass
            except psutil.AccessDenied:
                failures.append(process.pid)
        _, remaining = psutil.wait_procs(alive, timeout=10)
        if remaining or failures:
            raise RuntimeError(
                f"Test processes survived cleanup: {[p.pid for p in remaining]}; "
                f"access denied: {failures}"
            )


def close_desktop(processes: Processes, executable: Path) -> None:
    from ctypes import wintypes

    processes.capture()
    owners = set()
    for process in processes.known.values():
        try:
            if process.is_running() and Path(process.exe()).resolve() == executable:
                owners.add(process.pid)
        except psutil.NoSuchProcess:
            pass
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]

    @callback_type
    def close(handle, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(handle, ctypes.byref(owner))
        if owner.value in owners:
            user32.PostMessageW(handle, 0x0010, 0, 0)
        return True

    user32.EnumWindows(close, 0)
    processes.wait(
        "desktop WM_CLOSE exit",
        lambda: all(not processes.known[pid].is_running() for pid in owners),
        25,
    )


def desktop_snapshot(playwright, processes: Processes, endpoint: str, data: Path,
                     executable: Path, version: str, image: Path, seed: bool) -> dict:
    from urllib.error import URLError
    from urllib.request import urlopen

    def ready():
        try:
            with urlopen(endpoint + "/json", timeout=1) as response:
                return any("index.html" in t.get("url", "") for t in json.load(response))
        except (OSError, URLError):
            return False

    processes.wait("installed WebView2 CDP", ready, 65)
    browser = playwright.chromium.connect_over_cdp(endpoint, timeout=15000)
    try:
        page = next(p for context in browser.contexts for p in context.pages
                    if "index.html" in p.url)
        page.wait_for_function("Boolean(window.pywebview?.api?.invoke)", timeout=25000)
        page.locator("h1").filter(has_text="Dashboard").wait_for(timeout=25000)
        if seed:
            page.locator("#switch-account").click()
            page.locator("#username").fill("Update Handoff Operator")
            page.locator("#account-server").fill("Local test")
            page.get_by_role("button", name="Buat & masuk").click()
            page.locator("#modal").wait_for(state="hidden", timeout=10000)
            result = page.evaluate("""async () => {
                const state = await pywebview.api.invoke('bootstrap', {});
                state.data.config.autofish.target_processes = ['hub-verification-no-game.exe'];
                state.data.config.autofish.beep_on_stop = false;
                return pywebview.api.invoke('save_config', {config: state.data.config});
            }""")
            if not result.get("ok"):
                raise RuntimeError(f"Could not seed config: {result}")
        response = page.evaluate("async () => pywebview.api.invoke('bootstrap', {})")
        if not response.get("ok"):
            raise RuntimeError(f"Bootstrap failed: {response}")
        snapshot = response["data"]
        build = snapshot["build"]
        if (not build["frozen"] or build["version"] != version
                or Path(build["executable"]).resolve() != executable
                or Path(snapshot["data_dir"]).resolve() != data):
            raise RuntimeError(f"Installed desktop identity mismatch: {build}")
        page.screenshot(path=str(image), full_page=True)
        return snapshot
    finally:
        browser.close()


def preserved_files(data: Path) -> dict[str, str]:
    return {
        str(path.relative_to(data)): digest(path)
        for path in data.rglob("*")
        if path.is_file() and (
            path.name in {"config.json", "profiles.json", "scripts.json", "preserve.txt"}
            or path.is_relative_to(data / "profiles")
            or path.is_relative_to(data / "scripts")
        )
    }


def verify(args, report: dict) -> None:
    if os.name != "nt":
        raise RuntimeError("This verifier requires Windows with WebView2 installed")
    from playwright.sync_api import sync_playwright

    installer = args.installer.resolve(strict=True)
    info = json.loads(installer.with_name("build-info.json").read_text(encoding="utf-8-sig"))
    version = info["app_version"]
    if (digest(installer) != info["installer_sha256"]
            or not info["app_smoke_verified"] or info["app_smoke_version"] != version):
        raise RuntimeError("Installer does not match successful frozen-build evidence")
    if registrations():
        raise RuntimeError("Existing GTA Script Hub uninstall key: use a clean Windows account")
    if any(p.info["name"].lower() == "gta-script-hub.exe"
           for p in psutil.process_iter(["name"]) if p.info["name"]):
        raise RuntimeError("Close existing GTA Script Hub processes before verification")
    base = Path(os.environ["LOCALAPPDATA"]) / "Temp" / "opencode"
    base.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix="hub-update-handoff-", dir=base)).resolve()
    app = directory / "app"
    executable = app / "gta-script-hub.exe"
    data = directory / "data"
    data.mkdir()
    runtime_temp = directory / "temp"
    runtime_temp.mkdir()
    sentinel = data / "preserve.txt"
    expected: dict[str, str] = {}
    report.update(test_directory=str(directory), version=version,
                  installer=str(installer), installer_sha256=digest(installer))
    with socket.socket() as connection:
        connection.bind(("127.0.0.1", 0))
        port = connection.getsockname()[1]
    env = {**os.environ, "GTA_SCRIPT_HUB_DATA_DIR": str(data),
           "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS": f"--remote-debugging-port={port}",
           "TEMP": str(runtime_temp), "TMP": str(runtime_temp)}
    processes = Processes(directory)
    cleanup_errors = []
    try:
        processes.run([str(installer), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
                       "/SP-", f"/DIR={app}", f"/LOG={directory / 'install.log'}"], env, 120)
        if digest(executable) != info["app_executable_sha256"]:
            raise RuntimeError("Installed executable hash differs from packaged build")
        registered = registrations()
        if not registered or any(Path(item["location"]).resolve() != app for item in registered):
            raise RuntimeError("Installer did not register the isolated test directory")
        report["registration"] = registered
        report["initial_install"] = True
        sentinel.write_text(f"preserve-user-data-{directory.name}", encoding="utf-8")
        (data / "scripts").mkdir(exist_ok=True)
        (data / "scripts" / "preserve.py").write_text(
            'print("custom script preserved")\n', encoding="utf-8")
        with sync_playwright() as playwright:
            desktop = subprocess.Popen([str(executable)], cwd=directory, env=env)
            processes.add(desktop.pid)
            before = desktop_snapshot(playwright, processes, f"http://127.0.0.1:{port}",
                                      data, executable, version, args.report.parent / "before.png", True)
            report["snapshots"] = {"before": before}
            close_desktop(processes, executable)
            report["initial_desktop_closed"] = True
            expected = preserved_files(data)
            report["preserved_files_sha256"] = expected
            if not any(name.startswith("profiles/") or name.startswith("profiles\\")
                       for name in expected):
                raise RuntimeError("No persisted profile config was seeded")
            update_dir = data / "updates" / directory.name
            update_dir.mkdir(parents=True)
            update_installer = update_dir / installer.name
            shutil.copy2(installer, update_installer)
            if digest(update_installer) != info["installer_sha256"]:
                raise RuntimeError("Staged update installer SHA-256 differs from release")
            report["staged_installer"] = str(update_installer)
            script_dir = data / "scripts"
            script_dir.mkdir(exist_ok=True)
            worker = script_dir / "verify-handoff.py"
            worker.write_text(WORKER, encoding="utf-8")
            (data / "handoff-spec.json").write_text(
                json.dumps({"installer": str(update_installer)}), encoding="utf-8")
            process = subprocess.Popen(
                [str(executable), "--worker", str(worker), "--config", str(data / "config.json"),
                 "--stop-file", str(data / "stop"), "--output", str(directory / "worker.log")],
                cwd=directory, env=env)
            processes.add(process.pid)
            proof_path = data / "handoff-proof.json"

            def worker_ready():
                if process.poll() is not None:
                    raise RuntimeError(f"Frozen worker exited early; see {directory / 'worker.log'}")
                if proof_path.exists():
                    try:
                        return json.loads(proof_path.read_text(encoding="utf-8"))
                    except json.JSONDecodeError:
                        return None
                return None

            proof = processes.wait("frozen updater ready handshake", worker_ready, 35)
            report["worker"] = proof
            helper = psutil.Process(proof["helper_pid"])
            if abs(helper.create_time() - proof["helper_started"]) > 0.01:
                raise RuntimeError("Updater helper PID was reused")
            processes.add(helper.pid)
            if (proof["parent_pid"] != process.pid or proof["version"] != version
                    or Path(proof["executable"]).resolve() != executable
                    or not proof["ready_files"] or not helper.is_running()):
                raise RuntimeError("Frozen worker/bootloader/helper identity check failed")
            receipt = update_dir / "install-result.json"
            for _ in range(10):
                processes.capture()
                if receipt.exists() or process.poll() is not None or not helper.is_running():
                    raise RuntimeError("Updater did not wait for frozen worker exit")
                time.sleep(0.1)
            report["helper_waited_for_frozen_worker"] = True
            (data / "release-worker").touch()
            processes.wait("onefile bootloader exit", lambda: process.poll() is not None, 30)
            if process.returncode != 0:
                raise RuntimeError(f"Frozen worker failed; see {directory / 'worker.log'}")
            report["frozen_worker_and_bootloader_exited"] = True
            processes.wait("updater installation receipt", receipt.is_file, 150)
            result = json.loads(receipt.read_text(encoding="utf-8-sig"))
            report["install_receipt"] = result
            if result.get("ok") is not True:
                raise RuntimeError(f"Real updater helper reported failure: {result}")
            after = desktop_snapshot(playwright, processes, f"http://127.0.0.1:{port}",
                                     data, executable, version, args.report.parent / "after.png", False)
            report["snapshots"]["after"] = after
            report["desktop_reopened_by_helper"] = True
            if digest(executable) != info["app_executable_sha256"]:
                raise RuntimeError("Updated executable differs from packaged build")
            actual = preserved_files(data)
            changed = [name for name, sha in expected.items() if actual.get(name) != sha]
            if changed or before["profiles"] != after["profiles"] or before["config"] != after["config"]:
                raise RuntimeError(f"User data changed across update: {changed}")
            report["user_data_preserved"] = True
            close_desktop(processes, executable)
            processes.wait("updater helper exit", lambda: not helper.is_running(), 20)
    finally:
        try:
            processes.stop()
        except Exception as error:
            cleanup_errors.append(f"Process cleanup: {error}")
        try:
            registered = registrations()
            if registered and any(Path(item["location"]).resolve() != app for item in registered):
                raise RuntimeError("Registration no longer belongs to test directory; refusing uninstall")
            uninstaller = app / "unins000.exe"
            if uninstaller.is_file():
                processes.run([str(uninstaller), "/VERYSILENT", "/SUPPRESSMSGBOXES",
                               "/NORESTART", f"/LOG={directory / 'uninstall.log'}"], env, 90)
                processes.wait("uninstaller completion and registration removal",
                               lambda: not executable.exists() and not registrations(), 30)
            if registrations() or executable.exists():
                raise RuntimeError("Test installation or uninstall registration remains")
            report["uninstalled"] = True
            if expected:
                remaining = preserved_files(data)
                if any(remaining.get(name) != sha for name, sha in expected.items()):
                    raise RuntimeError("Uninstall changed preserved user data")
                report["user_data_preserved_after_uninstall"] = True
        except Exception as error:
            cleanup_errors.append(f"Uninstall cleanup: {error}")
        try:
            processes.stop()
        except Exception as error:
            cleanup_errors.append(f"Final process cleanup: {error}")
        report["cleanup_errors"] = cleanup_errors
        if cleanup_errors:
            raise RuntimeError("; ".join(cleanup_errors))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__ or "Verify the real installed frozen updater handoff")
    parser.add_argument("--installer", required=True, type=Path)
    parser.add_argument("--report", type=Path,
                        default=ROOT / "artifacts" / "update-handoff" / "report.json")
    args = parser.parse_args()
    args.report = args.report.resolve()
    args.report.parent.mkdir(parents=True, exist_ok=True)
    report = {
        "ok": False,
        "coverage": "Installed frozen custom worker calls bundled schedule_install; real installer and GUI restart",
        "gaps": [
            "Does not invoke install_update through the UI or exercise UpdateService ready/download state.",
            "Reinstalls the same release; does not prove a previous-version migration or GitHub download.",
            "Worker mode exits without a desktop mutex; GUI closes via WM_CLOSE before worker handoff.",
        ],
    }
    try:
        verify(args, report)
        report["ok"] = True
    except (Exception, KeyboardInterrupt) as error:
        report["error"] = str(error)
        report["traceback"] = traceback.format_exc()
    args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"ok": report["ok"], "report": str(args.report),
                      "error": report.get("error")}, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
