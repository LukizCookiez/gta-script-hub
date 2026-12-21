from __future__ import annotations

import argparse
import ctypes
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

import psutil
from playwright.sync_api import expect, sync_playwright


def close_windows(pid: int) -> None:
    processes = {pid}
    try:
        processes.update(
            child.pid for child in psutil.Process(pid).children(recursive=True)
        )
    except psutil.NoSuchProcess:
        return
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetWindowThreadProcessId.argtypes = [
        wintypes.HWND,
        ctypes.POINTER(wintypes.DWORD),
    ]
    user32.PostMessageW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    @callback_type
    def callback(handle, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(handle, ctypes.byref(owner))
        if owner.value in processes:
            user32.PostMessageW(handle, 0x0010, 0, 0)
        return True

    user32.EnumWindows(callback, 0)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", action="store_true")
    parser.add_argument("--executable", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parent.parent
    artifacts = root / "artifacts" / "desktop"
    artifacts.mkdir(parents=True, exist_ok=True)
    with socket.socket() as port_socket:
        port_socket.bind(("127.0.0.1", 0))
        port = port_socket.getsockname()[1]
    with tempfile.TemporaryDirectory(prefix="hub-desktop-") as directory:
        data_root = Path(directory) / "data"
        custom_root = data_root / "scripts"
        custom_root.mkdir(parents=True)
        worker = custom_root / "desktop-worker.py"
        worker.write_text(
            """import argparse
import time
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--config")
parser.add_argument("--stop-file")
parser.add_argument("--mode")
args = parser.parse_args()
stop = Path(args.stop_file)
print("[OK] Desktop worker aktif", flush=True)
while not stop.exists():
    time.sleep(0.05)
print("[OK] Desktop worker selesai", flush=True)
""",
            encoding="utf-8",
        )
        registry = json.loads((root / "data" / "scripts.json").read_text())
        registry.append(
            {
                "id": "desktop-worker",
                "name": "Desktop Worker",
                "description": "Worker tambahan untuk verifikasi WebView2.",
                "category": "Custom",
                "icon": "code",
                "path": worker.name,
                "custom": True,
                "demo": False,
                "modes": [{"id": "default", "label": "Default"}],
            }
        )
        (data_root / "scripts.json").write_text(json.dumps(registry), encoding="utf-8")
        env = {
            **os.environ,
            "GTA_SCRIPT_HUB_DATA_DIR": str(data_root),
            "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS": f"--remote-debugging-port={port}",
        }
        command = (
            [
                str(
                    args.executable.resolve()
                    if args.executable
                    else root / "gta-script-hub.exe"
                )
            ]
            if args.exe
            else [sys.executable, str(root / "app.py")]
        )
        process = subprocess.Popen(command, cwd=directory, env=env)
        errors = []
        try:
            deadline = time.monotonic() + 40
            endpoint = f"http://127.0.0.1:{port}"
            while True:
                try:
                    with urlopen(endpoint + "/json", timeout=1) as response:
                        targets = json.load(response)
                    if any("index.html" in target.get("url", "") for target in targets):
                        break
                except (URLError, OSError):
                    pass
                if process.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError("Desktop WebView2 tidak siap sebelum timeout.")
                time.sleep(0.2)
            with sync_playwright() as playwright:
                browser = playwright.chromium.connect_over_cdp(endpoint)
                page = next(
                    page
                    for context in browser.contexts
                    for page in context.pages
                    if "index.html" in page.url
                )
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.on(
                    "console",
                    lambda message: (
                        errors.append(message.text) if message.type == "error" else None
                    ),
                )
                expect(page.locator("h1")).to_have_text("Dashboard", timeout=20000)
                exposed = page.evaluate("Object.keys(window.pywebview.api)")
                assert exposed == ["invoke"], exposed
                page.locator("#switch-account").click()
                page.locator("#username").fill("Desktop Operator")
                page.locator("#account-server").fill("Local test")
                page.get_by_role("button", name="Buat & masuk").click()
                expect(page.locator("#modal")).not_to_be_visible()
                verified = page.evaluate("""async () => {
                    const {data} = await pywebview.api.invoke('bootstrap', {});
                    data.config.autofish.target_processes = ['hub-verification-no-game.exe'];
                    data.config.autofish.beep_on_stop = false;
                    return await pywebview.api.invoke('save_config', {config:data.config});
                }""")
                assert verified["ok"], verified
                for script_id in ("auto-fishing", "desktop-worker"):
                    page.locator(
                        f'[data-script="{script_id}"][data-action="start"]'
                    ).click()
                expect(page.locator("#active-total")).to_have_text("2")
                expect(page.locator("#log-output")).to_contain_text(
                    "Config dimuat", timeout=20000
                )
                expect(page.locator("#log-output")).to_contain_text(
                    "Menunggu jendela game aktif", timeout=20000
                )
                pid_before = page.evaluate(
                    "async () => (await pywebview.api.invoke('poll',{})).data.states['auto-fishing'].pid"
                )
                page.get_by_role(
                    "button", name="Restart Auto Fishing", exact=True
                ).click()
                expect(page.locator("#toasts")).to_contain_text(
                    "Auto Fishing: Restart diminta.", timeout=20000
                )
                pid_after = page.evaluate(
                    "async () => (await pywebview.api.invoke('poll',{})).data.states['auto-fishing'].pid"
                )
                assert pid_after and pid_after != pid_before
                page.screenshot(
                    path=str(
                        artifacts
                        / ("exe-running.png" if args.exe else "development-running.png")
                    )
                )
                page.locator("[data-stop-all]").click()
                expect(page.locator("#active-total")).to_have_text("0", timeout=15000)
                page.locator('[data-details="auto-fishing"]').click()
                page.locator("#script-mode").select_option("selftest")
                page.locator("#details-run").click()
                expect(page.locator("#log-output")).to_contain_text(
                    "Auto Fishing selftest selesai", timeout=30000
                )
                expect(page.locator('[data-card="auto-fishing"]')).to_have_attribute(
                    "data-state", "stopped", timeout=20000
                )
                assert errors == [], errors
                report = {
                    "ok": True,
                    "frozen": args.exe,
                    "engine": "Windows WebView2",
                    "bridge_methods": exposed,
                    "concurrent_workers": 2,
                    "log_streaming": True,
                    "stop_all": True,
                    "fishing_restart_pid_changed": True,
                    "fishing_selftest_from_ui": True,
                    "test_target_process": "hub-verification-no-game.exe",
                    "browser_errors": errors,
                    "url": page.url,
                }
                (
                    artifacts
                    / ("exe-report.json" if args.exe else "development-report.json")
                ).write_text(json.dumps(report, indent=2), encoding="utf-8")
                print(json.dumps(report, indent=2))
                browser.close()
        finally:
            close_windows(process.pid)
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                for child in reversed(
                    psutil.Process(process.pid).children(recursive=True)
                ):
                    child.kill()
                process.kill()
                process.wait(timeout=5)


if __name__ == "__main__":
    main()
