from __future__ import annotations

import argparse
import hmac
import json
import logging
import os
import runpy
import secrets
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import psutil

if not getattr(sys, "frozen", False):
    _root = str(Path(__file__).resolve().parent)
    if _root not in sys.path:
        sys.path.insert(0, _root)

from launcher import mining
from launcher.config_store import ConfigStore, DEFAULT_CONFIG
from launcher.paths import data_dir, resource_dir
from launcher.process_manager import ACTIVE, ProcessManager
from launcher.profile_store import ProfileStore
from launcher.script_registry import ScriptRegistry
from launcher.storage import write_json
from launcher.updater import UpdateService
from launcher.version import APP_VERSION


def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


class AppController:
    def __init__(
        self,
        root: Path | None = None,
        *,
        mock_update: bool = False,
        mock_required: bool = False,
    ) -> None:
        self.root = root or data_dir()
        self.root.mkdir(parents=True, exist_ok=True)
        self.resources = resource_dir()
        from autofish.resources import prepare_assets

        prepare_assets(self.root)
        self.profiles = ProfileStore(self.root)
        self.registry = ScriptRegistry(self.resources, self.root, local_scripts=(mining.ENTRY,))
        self.global_config = ConfigStore(self.root / "config.json")
        self.global_config.load()
        self.manager = ProcessManager(self.root, self.resources)
        self.window: Any = None
        self._mutation_lock = threading.RLock()
        self._selected_file: Path | None = None
        self._metrics: dict[str, Any] = {"cpu": 0, "ram_mb": 0, "game_detected": False}
        self._metrics_at = 0.0
        self._metrics_lock = threading.Lock()
        self._startup_at = time.time()
        self._last_js_error: dict[str, float] = {}
        self.logger = logging.getLogger(f"hub-{id(self)}")
        self.logger.setLevel(logging.INFO)
        from logging.handlers import RotatingFileHandler

        handler = RotatingFileHandler(
            self.root / "launcher.log",
            maxBytes=1_000_000,
            backupCount=2,
            encoding="utf-8",
        )
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        self.logger.addHandler(handler)
        self._cpu_times = psutil.cpu_times()
        self.updater = UpdateService(
            self.root,
            current_version=APP_VERSION,
            install_enabled=bool(getattr(sys, "frozen", False))
            and (Path(sys.executable).parent / "unins000.exe").is_file(),
            mock=bool(mock_update) or _env_flag("GTA_SCRIPT_HUB_MOCK_UPDATE"),
            mock_required=bool(mock_required) or _env_flag("GTA_SCRIPT_HUB_MOCK_UPDATE_REQUIRED"),
        )
        self._installing = False
        self._install_error = ""
        self._closed = threading.Event()

    def invoke(self, operation: str, payload: Any = None) -> dict[str, Any]:
        """The web bridge exposes one allowlisted, validated entry point."""
        try:
            payload = {} if payload is None else payload
            if not isinstance(payload, dict):
                raise ValueError("Payload harus berupa objek.")
            if operation == "poll":
                since = payload.get("since", 0)
                if type(since) is not int or since < 0:
                    raise ValueError("Cursor log tidak valid.")
                return {
                    "ok": True,
                    "data": {
                        **self.manager.snapshot(since),
                         "metrics": self._read_metrics(),
                         "update": self._update_snapshot(),
                    },
                }
            with self._mutation_lock:
                operations = {
                    "bootstrap": self._bootstrap,
                    "ui_diagnostic": self._ui_diagnostic,
                    "start": self._start,
                    "stop": self._stop,
                    "pause": self._pause,
                    "resume": self._resume,
                    "restart": self._restart,
                    "stop_all": self._stop_all,
                    "save_config": self._save_config,
                    "save_automine": self._save_automine,
                    "set_script_auto_restart": self._set_script_auto_restart,
                    "reset_config": self._reset_config,
                    "add_profile": self._add_profile,
                    "switch_profile": self._switch_profile,
                    "sign_out": self._sign_out,
                    "select_file": self._select_file,
                    "add_script": self._add_script,
                    "create_template": self._create_template,
                    "export_logs": self._export_logs,
                    "check_update": self._check_update,
                    "download_update": self._download_update,
                    "dismiss_update": lambda _: self.updater.dismiss(),
                    "skip_update": lambda _: self.updater.skip(),
                    "set_update_auto_check": self._set_update_auto_check,
                    "connect_updates": self._connect_updates,
                    "disconnect_updates": self._disconnect_updates,
                    "install_update": self._install_update,
                }
                if operation not in operations:
                    raise ValueError("Operasi tidak dikenal.")
                return {"ok": True, "data": operations[operation](payload)}
        except (ValueError, OSError) as exc:
            self.logger.warning("%s: %s", operation, exc)
            return {"ok": False, "error": str(exc)}
        except Exception:
            self.logger.exception("Operasi gagal: %s", operation)
            return {
                "ok": False,
                "error": "Operasi gagal. Detail tersimpan di launcher.log pada folder data.",
            }

    def _ui_diagnostic(self, payload: dict) -> None:
        kind = payload.get("kind")
        line, column = payload.get("line", 0), payload.get("column", 0)
        if (
            self.window is None or kind not in ("error", "unhandledrejection")
            or any(type(n) is not int or not 0 <= n <= 10_000_000 for n in (line, column))
        ):
            raise ValueError("Diagnostik UI tidak valid.")
        name = payload.get("name")
        if name not in ("Error", "TypeError", "ReferenceError", "RangeError", "SyntaxError", "DOMException"):
            name = "Unknown"
        now = time.monotonic()
        if now - self._last_js_error.get(kind, -1) >= 1:
            self._last_js_error[kind] = now
            self.logger.error("JS %s %s %d:%d", kind, name, line, column)

    def _profile(self) -> dict[str, Any]:
        payload = self.profiles.load()
        for profile in payload["profiles"]:
            if profile["id"] == payload["current_profile_id"]:
                return profile
        raise ValueError("Masuk ke profil lokal terlebih dahulu.")

    def _bootstrap(self, _: dict) -> dict[str, Any]:
        from autofish.config import _INT_LIMITS
        from autofish.settings import SHARED_KEYS

        payload = self.profiles.load()
        current = next(
            (
                p
                for p in payload["profiles"]
                if p["id"] == payload["current_profile_id"]
            ),
            None,
        )
        store = self.profiles.config_store(current["id"]) if current else self.global_config
        config = store.load()
        mining_error = ""
        try:
            preset = mining.load(store.path.with_name("automine.json") if current else None)
        except (OSError, ValueError) as exc:
            mining_error = str(exc)
            preset = mining.load(None)
        return {
            **payload,
            "config": config,
            "defaults": DEFAULT_CONFIG,
            "automine": preset,
            "automine_error": mining_error,
            "automine_ranges": mining.RANGES,
            "autofish_ranges": {
                key: bounds
                for key, bounds in _INT_LIMITS.items()
                if key not in SHARED_KEYS
            },
            "scripts": self.registry.load(),
            "data_dir": str(self.root),
            "autofish_assets": str(self.root / "assets" / "autofish"),
            "build": {
                "frozen": bool(getattr(sys, "frozen", False)),
                "python": sys.version.split()[0],
                "version": APP_VERSION,
                "executable": str(Path(sys.executable)),
            },
            **self.manager.snapshot(),
            "metrics": self._read_metrics(),
            "update": self._update_snapshot(),
        }

    def _update_snapshot(self) -> dict:
        snapshot = self.updater.snapshot()
        if self._install_error:
            snapshot.update(error=self._install_error)
        if self._installing:
            snapshot.update(status="installing")
        return snapshot

    def _require_update_desktop(self) -> None:
        if not self.window or not getattr(sys, "frozen", False):
            raise ValueError("Connect and install updates from the installed desktop app.")

    def _connect_updates(self, payload: dict) -> dict:
        self._require_update_desktop()
        self._install_error = ""
        result = self.updater.set_token(payload.get("token"))
        self.updater.check()
        return result

    def _check_update(self, _: dict) -> dict:
        self._install_error = ""
        return self.updater.check()

    def _download_update(self, _: dict) -> dict:
        self._install_error = ""
        return self.updater.download()

    def _disconnect_updates(self, _: dict) -> dict:
        self._require_update_desktop()
        self._install_error = ""
        return self.updater.forget_token()

    def _set_update_auto_check(self, payload: dict) -> dict:
        value = payload.get("auto_check")
        if type(value) is not bool:
            raise ValueError("auto_check must be a boolean.")
        result = self.updater.set_auto_check(value)
        if value and result["status"] in {"idle", "current", "error"}:
            return self.updater.check()
        return result

    def _install_update(self, _: dict) -> bool:
        if self._installing:
            return True
        if self.updater.mock:
            self._installing = True
            self._install_error = ""
            threading.Thread(target=self._finish_mock_update, daemon=True).start()
            return True
        self._require_update_desktop()
        installer = self.updater.prepare_install()
        self._installing = True
        self._install_error = ""
        threading.Thread(
            target=self._finish_update, args=(installer,), daemon=True,
        ).start()
        return True

    def _finish_mock_update(self) -> None:
        try:
            if not self._closed.wait(2.5):
                self.updater.complete_mock_install()
        finally:
            self._installing = False

    def _finish_update(self, installer: Path) -> None:
        from launcher.update_install import schedule_install

        try:
            self.manager.stop_all()
            deadline = time.monotonic() + 15
            while self.manager.active():
                if self._closed.wait(0.1):
                    return
                if time.monotonic() >= deadline:
                    raise ValueError("Worker belum berhenti. Hentikan skrip lalu coba pasang update lagi.")
            with self._mutation_lock:
                if self._closed.is_set():
                    return
                self.updater.prepare_install()
                schedule_install(installer, Path(sys.executable))
                self.window.destroy()
        except Exception:
            self.logger.error("Serah-terima installer gagal; aplikasi tetap terbuka.")
            self._install_error = "Pemasangan update belum dimulai. Hentikan skrip dan coba lagi."
            self._installing = False

    def _attach_webview(self) -> None:
        """before_show runs on the WinForms UI thread, as do Resize and Timer.Tick."""
        from System.Windows.Forms import FormWindowState, Timer

        form = self.window.native
        view = form.webview
        os.environ["GTA_HUB_LAUNCHER_WINDOW"] = f"{os.getpid()}:{form.Handle.ToInt64()}"
        previous = form.WindowState
        timer = Timer()
        timer.Interval = 120

        def resize(sender, _):
            nonlocal previous
            timer.Stop()
            state = sender.WindowState
            if state != previous:
                if state == FormWindowState.Minimized:
                    self.logger.info("WebView2 minimized")
                elif previous == FormWindowState.Minimized or state == FormWindowState.Normal:
                    self.logger.info("WebView2 restored to %s", state)
                previous = state
            if state != FormWindowState.Minimized:
                timer.Start()

        def repaint(sender, _):
            sender.Stop()
            if (self._closed.is_set() or form.WindowState == FormWindowState.Minimized
                    or view.IsDisposed or view.Disposing or not view.IsHandleCreated or not view.Visible):
                return
            try:
                form.PerformLayout()
                size = view.ClientSize
                if size.Width > 0 and size.Height > 0:
                    view.Invalidate(True)
                    view.Update()
                    self.logger.info("WebView2 resized %dx%d repaint", size.Width, size.Height)
            except Exception as exc:
                self.logger.warning("WebView2 repaint failed: %s", type(exc).__name__)

        def failed(_, args):
            self.logger.error("WebView2 ProcessFailed kind=%s reason=%s exit=%s",
                              args.ProcessFailedKind, args.Reason, args.ExitCode)

        def exited(_, args):
            self.logger.info("WebView2 BrowserProcessExited kind=%s pid=%s",
                             args.BrowserProcessExitKind, args.BrowserProcessId)

        def ready(sender, args):
            if args is not None and not args.IsSuccess:
                self.logger.error("WebView2 initialization failed: %s", type(args.InitializationException).__name__)
                return
            try:
                core = sender.CoreWebView2
                core.ProcessFailed += failed
                environment = core.Environment
                environment.BrowserProcessExited += exited
                self.logger.info("WebView2 ready pid=%s", core.BrowserProcessId)
            except Exception as exc:
                self.logger.warning("WebView2 diagnostics unavailable: %s", type(exc).__name__)

        def closing():
            form.Resize -= resize
            timer.Dispose()
            os.environ.pop("GTA_HUB_LAUNCHER_WINDOW", None)

        timer.Tick += repaint
        form.Resize += resize
        self.window.events.closing += closing
        if view.CoreWebView2 is None:
            view.CoreWebView2InitializationCompleted += ready
        else:
            ready(view, None)

    def start_updates(self) -> None:
        def check_periodically() -> None:
            while not self._closed.is_set():
                if self.updater.snapshot()["auto_check"]:
                    self.updater.check()
                if self._closed.wait(6 * 60 * 60):
                    break

        threading.Thread(target=check_periodically, daemon=True).start()

    def shutdown(self) -> None:
        self._closed.set()
        self.updater.shutdown()
        self.manager.shutdown()

    def _launch_args(self, payload: dict) -> tuple:
        profile = self._profile()
        entry = self.registry.get(payload.get("script_id"))
        default_mode = "full" if entry["id"] == mining.ENTRY["id"] else entry["modes"][0]["id"]
        mode = payload.get("mode", default_mode)
        if mode not in {m["id"] for m in entry["modes"]}:
            raise ValueError("Mode skrip tidak terdaftar.")
        store = self.profiles.config_store(profile["id"])
        config = store.load()
        if entry["id"] == mining.ENTRY["id"]:
            self._check_game_worker("auto-fishing")
            config["automine"] = mining.snapshot(store.path.with_name("automine.json"), mode)
        elif entry["id"] == "auto-fishing" and mode != "selftest":
            self._check_game_worker(mining.ENTRY["id"])
        config["auto_restart"] = config["script_auto_restart"].get(
            entry["id"], config["auto_restart"]
        )
        return entry["id"], self.registry.resolve(entry), mode, config, profile["id"]

    def _check_game_worker(self, other: str) -> None:
        with self.manager.lock:
            run = self.manager.runs.get(other)
            if run and run.status in ACTIVE and run.mode != "selftest":
                raise ValueError("Hentikan sesi game lain dahulu agar hotkey dan input tidak bentrok.")

    def _start(self, payload: dict) -> bool:
        if self._installing:
            raise ValueError("Tunggu pemasangan update selesai.")
        self.manager.start(*self._launch_args(payload))
        return True

    def _stop(self, payload: dict) -> bool:
        self.manager.stop(payload.get("script_id"))
        return True

    def _pause(self, payload: dict) -> bool:
        if payload.get("script_id") == mining.ENTRY["id"]:
            # Suspending this process can freeze it with W held down.
            raise ValueError("Jeda Auto Mining dengan hotkey di dalam game agar W dilepas.")
        self.manager.pause(payload.get("script_id"))
        return True

    def _resume(self, payload: dict) -> bool:
        self.manager.resume(payload.get("script_id"))
        return True

    def _restart(self, payload: dict) -> bool:
        if self._installing:
            raise ValueError("Tunggu pemasangan update selesai.")
        self.manager.restart(*self._launch_args(payload))
        return True

    def _stop_all(self, _: dict) -> bool:
        self.manager.stop_all()
        return True

    def _save_config(self, payload: dict) -> dict:
        profile = self._profile()
        return self.profiles.config_store(profile["id"]).save(payload.get("config"))

    def _save_automine(self, payload: dict) -> dict:
        profile = self._profile()
        with self.manager.lock:
            run = self.manager.runs.get(mining.ENTRY["id"])
            if run and run.status in ACTIVE:
                raise ValueError("Hentikan Auto Mining sebelum mengubah kalibrasi atau hotkey.")
        store = self.profiles.config_store(profile["id"])
        return mining.save(store.path.with_name("automine.json"), payload.get("settings"))

    def _set_script_auto_restart(self, payload: dict) -> dict:
        profile = self._profile()
        entry = self.registry.get(payload.get("script_id"))
        enabled = payload.get("enabled")
        if type(enabled) is not bool:
            raise ValueError("Status auto-restart harus boolean.")
        store = self.profiles.config_store(profile["id"])
        config = store.load()
        config["script_auto_restart"][entry["id"]] = enabled
        return store.save(config)

    def _reset_config(self, _: dict) -> dict:
        profile = self._profile()
        return self.profiles.config_store(profile["id"]).save(self.global_config.load())

    def _ensure_idle(self) -> None:
        if self.manager.active():
            raise ValueError("Hentikan semua skrip sebelum mengganti akun.")

    def _add_profile(self, payload: dict) -> dict:
        self._ensure_idle()
        self.profiles.add(payload.get("username"), payload.get("server"))
        return self._bootstrap({})

    def _switch_profile(self, payload: dict) -> dict:
        self._ensure_idle()
        self.profiles.switch(payload.get("profile_id"))
        return self._bootstrap({})

    def _sign_out(self, _: dict) -> dict:
        self._ensure_idle()
        self.profiles.switch(None)
        return self._bootstrap({})

    def _select_file(self, _: dict) -> dict:
        if not self.window:
            raise ValueError(
                "Dialog file tersedia di aplikasi desktop. Gunakan path lengkap pada preview."
            )
        import webview

        selected = self.window.create_file_dialog(
            webview.FileDialog.OPEN,
            allow_multiple=False,
            file_types=("Python scripts (*.py)",),
        )
        self._selected_file = Path(selected[0]) if selected else None
        return {"path": str(self._selected_file) if self._selected_file else ""}

    def _add_script(self, payload: dict) -> dict:
        source = payload.get("source")
        if not isinstance(source, str) or not source.strip():
            raise ValueError("Pilih file Python terlebih dahulu.")
        return self.registry.add(payload, Path(source).expanduser().resolve())

    def _create_template(self, payload: dict) -> dict:
        source = self.resources / "scripts" / "standalone_template.py"
        entry = self.registry.add(
            {
                "name": payload.get("name") or "Script Baru",
                "description": "Template Python mandiri. Edit file di folder data scripts.",
                "category": "Custom",
            },
            source,
        )
        return entry

    def _export_logs(self, payload: dict) -> dict:
        logs = self.manager.snapshot().get("logs", [])
        script_id = payload.get("script_id")
        if script_id:
            self.registry.get(script_id)
            logs = [row for row in logs if row["script_id"] == script_id]
        target = self.root / "exports" / f"hub-{time.time_ns()}.log"
        target.parent.mkdir(exist_ok=True)
        target.write_text(
            "\n".join(
                f"{time.strftime('%H:%M:%S', time.localtime(row['time']))} [{row['level']}] [{row['script_id']}] {row['message']}"
                for row in logs
            ),
            encoding="utf-8",
        )
        return {"path": str(target), "count": len(logs)}

    def _read_metrics(self) -> dict:
        with self._metrics_lock:
            if time.monotonic() - self._metrics_at < 2:
                return self._metrics
            ram = psutil.Process().memory_info().rss
            pids = {
                state["pid"]
                for state in self.manager.snapshot()["states"].values()
                if state["pid"]
            }
            target = self._current_target()
            detected = False
            for process in psutil.process_iter(["pid", "name", "memory_info"]):
                try:
                    if (process.info["name"] or "").lower() == target.lower():
                        detected = True
                    if process.pid in pids and process.info["memory_info"]:
                        ram += process.info["memory_info"].rss
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue
            current_cpu = psutil.cpu_times()
            deltas = {
                name: max(
                    0, getattr(current_cpu, name) - getattr(self._cpu_times, name)
                )
                for name in current_cpu._fields
                if name not in {"guest", "guest_nice", "interrupt", "dpc"}
            }
            self._cpu_times = current_cpu
            total = sum(deltas.values())
            idle = deltas.get("idle", 0) + deltas.get("iowait", 0)
            cpu = (
                round((total - idle) / total * 100, 1)
                if total
                else self._metrics["cpu"]
            )
            self._metrics = {
                "cpu": cpu,
                "ram_mb": round(ram / 1024**2),
                "game_detected": detected,
            }
            self._metrics_at = time.monotonic()
            return self._metrics

    def _current_target(self) -> str:
        payload = self.profiles.load()
        current = payload["current_profile_id"]
        config = (
            self.profiles.config_store(current).load()
            if current
            else self.global_config.load()
        )
        return config["target_process"]


class DesktopBridge:
    def __init__(self, controller: AppController) -> None:
        self._controller = controller

    def invoke(self, operation: str, payload: Any = None) -> dict[str, Any]:
        return self._controller.invoke(operation, payload)


def run_worker(args: argparse.Namespace) -> int:
    # Windowed PyInstaller workers have no Python stdout object even with redirected handles.
    with Path(args.output).open("a", encoding="utf-8", buffering=1) as stream:
        sys.stdout = stream
        sys.stderr = stream
        if args.ready_file:
            deadline = time.monotonic() + 15
            while not Path(args.ready_file).exists():
                if time.monotonic() > deadline:
                    print(
                        "[ERROR] Launcher tidak mengonfirmasi isolasi worker.",
                        flush=True,
                    )
                    return 1
                time.sleep(0.02)
        path = Path(args.worker).resolve()
        sys.path.insert(0, str(path.parent))
        sys.argv = [
            str(path),
            "--config",
            args.config,
            "--stop-file",
            args.stop_file,
            "--mode",
            args.mode,
        ]
        try:
            runpy.run_path(str(path), run_name="__main__")
            return 0
        except SystemExit as exc:
            return (
                exc.code
                if isinstance(exc.code, int)
                else (0 if exc.code is None else 1)
            )
        except BaseException:
            traceback.print_exc()
            return 1


def preview_server(controller: AppController, port: int) -> ThreadingHTTPServer:
    token = secrets.token_urlsafe(32)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_: object) -> None:
            return

        def _reply(self, status: int, content: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            try:
                self.wfile.write(content)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                controller.logger.debug(
                    "Preview client disconnected before response completed."
                )

        def _valid_host(self) -> bool:
            return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

        def do_GET(self) -> None:
            if not self._valid_host():
                self._reply(403, b"Forbidden host", "text/plain")
                return
            name = urlsplit(self.path).path
            if name not in {
                "/",
                "/index.html",
                "/styles.css",
                "/app.js",
                "/lucide.min.js",
                "/command-hub.svg",
            }:
                self._reply(404, b"Not found", "text/plain")
                return
            name = "index.html" if name == "/" else name.lstrip("/")
            content = (controller.resources / "web" / name).read_bytes()
            if name == "index.html":
                content = content.replace(
                    b'content="desktop"', f'content="{token}"'.encode()
                )
            mime = {".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".svg": "image/svg+xml"}[
                Path(name).suffix
            ]
            self._reply(200, content, mime + "; charset=utf-8")

        def do_POST(self) -> None:
            expected_origin = f"http://127.0.0.1:{self.server.server_port}"
            if (
                not self._valid_host()
                or self.path != "/api"
                or self.headers.get("Origin") != expected_origin
                or not hmac.compare_digest(self.headers.get("X-Hub-Token", ""), token)
            ):
                self._reply(403, b"Forbidden", "text/plain")
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 65536:
                    raise ValueError("Body terlalu besar.")
                request = json.loads(self.rfile.read(length))
                result = controller.invoke(
                    request.get("operation"), request.get("payload")
                )
                self._reply(
                    200,
                    json.dumps(result, ensure_ascii=False).encode(),
                    "application/json; charset=utf-8",
                )
            except (ValueError, AttributeError):
                self._reply(400, b"Invalid request", "text/plain")

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main() -> int:
    parser = argparse.ArgumentParser(description="gta-script-hub desktop launcher")
    parser.add_argument("--worker")
    parser.add_argument("--config")
    parser.add_argument("--stop-file")
    parser.add_argument("--output")
    parser.add_argument("--ready-file")
    parser.add_argument("--mode", default="default")
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--smoke-test", action="store_true")
    parser.add_argument("--report")
    parser.add_argument("--mock-update", action="store_true")
    parser.add_argument("--mock-update-required", action="store_true")
    args = parser.parse_args()
    if args.worker:
        return run_worker(args)
    from launcher.desktop_instance import DesktopInstance

    instance = DesktopInstance()
    if not args.preview and not args.smoke_test and not instance.acquire():
        instance.close()
        return 0
    controller = AppController(
        mock_update=args.mock_update,
        mock_required=args.mock_update_required,
    )
    try:
        if args.smoke_test:
            from launcher.smoke import smoke_test

            report = smoke_test(controller)
            if args.report:
                write_json(Path(args.report), report)
            return 0 if report["ok"] else 1
        if args.preview:
            if controller.updater.mock:
                controller.updater.check()
            server = preview_server(controller, args.port)
            print(f"Preview http://127.0.0.1:{server.server_port}", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                server.server_close()
            return 0
        import webview

        controller.window = webview.create_window(
            "gta-script-hub",
            (resource_dir() / "web" / "index.html").as_uri(),
            js_api=DesktopBridge(controller),
            width=1380,
            height=920,
            min_size=(760, 580),
            background_color="#0B0D12",
            text_select=True,
        )
        if sys.platform == "win32":
            controller.window.events.before_show += controller._attach_webview
        controller.window.events.closing += controller.shutdown
        controller.window.events.loaded += controller.start_updates
        webview.start(gui="edgechromium", private_mode=True)
        return 0
    finally:
        controller.shutdown()
        instance.close()


if __name__ == "__main__":
    raise SystemExit(main())
