from __future__ import annotations

import argparse
import hmac
import json
import logging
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

from launcher.config_store import ConfigStore, DEFAULT_CONFIG
from launcher.paths import data_dir, resource_dir
from launcher.process_manager import ProcessManager
from launcher.profile_store import ProfileStore
from launcher.script_registry import ScriptRegistry
from launcher.storage import write_json


class AppController:
    def __init__(self, root: Path | None = None) -> None:
        self.root = root or data_dir()
        self.root.mkdir(parents=True, exist_ok=True)
        self.resources = resource_dir()
        from autofish.resources import prepare_assets

        prepare_assets(self.root)
        self.profiles = ProfileStore(self.root)
        self.registry = ScriptRegistry(self.resources, self.root)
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
        self.logger = logging.getLogger(f"hub-{id(self)}")
        self.logger.setLevel(logging.INFO)
        from logging.handlers import RotatingFileHandler

        handler = RotatingFileHandler(
            self.root / "launcher.log",
            maxBytes=1_000_000,
            backupCount=2,
            encoding="utf-8",
        )
        self.logger.addHandler(handler)
        self._cpu_times = psutil.cpu_times()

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
                    },
                }
            with self._mutation_lock:
                operations = {
                    "bootstrap": self._bootstrap,
                    "start": self._start,
                    "stop": self._stop,
                    "restart": self._restart,
                    "stop_all": self._stop_all,
                    "save_config": self._save_config,
                    "reset_config": self._reset_config,
                    "add_profile": self._add_profile,
                    "switch_profile": self._switch_profile,
                    "sign_out": self._sign_out,
                    "select_file": self._select_file,
                    "add_script": self._add_script,
                    "create_template": self._create_template,
                    "export_logs": self._export_logs,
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
        config = (
            self.profiles.config_store(current["id"]).load()
            if current
            else self.global_config.load()
        )
        return {
            **payload,
            "config": config,
            "defaults": DEFAULT_CONFIG,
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
                "version": "1.0.0",
                "executable": str(Path(sys.executable)),
            },
            **self.manager.snapshot(),
            "metrics": self._read_metrics(),
        }

    def _launch_args(self, payload: dict) -> tuple:
        profile = self._profile()
        entry = self.registry.get(payload.get("script_id"))
        mode = payload.get("mode", entry["modes"][0]["id"])
        if mode not in {m["id"] for m in entry["modes"]}:
            raise ValueError("Mode skrip tidak terdaftar.")
        config = self.profiles.config_store(profile["id"]).load()
        return entry["id"], self.registry.resolve(entry), mode, config, profile["id"]

    def _start(self, payload: dict) -> bool:
        self.manager.start(*self._launch_args(payload))
        return True

    def _stop(self, payload: dict) -> bool:
        self.manager.stop(payload.get("script_id"))
        return True

    def _restart(self, payload: dict) -> bool:
        self.manager.restart(*self._launch_args(payload))
        return True

    def _stop_all(self, _: dict) -> bool:
        self.manager.stop_all()
        return True

    def _save_config(self, payload: dict) -> dict:
        profile = self._profile()
        return self.profiles.config_store(profile["id"]).save(payload.get("config"))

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
            }:
                self._reply(404, b"Not found", "text/plain")
                return
            name = "index.html" if name == "/" else name.lstrip("/")
            content = (controller.resources / "web" / name).read_bytes()
            if name == "index.html":
                content = content.replace(
                    b'content="desktop"', f'content="{token}"'.encode()
                )
            mime = {".html": "text/html", ".css": "text/css", ".js": "text/javascript"}[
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
    args = parser.parse_args()
    if args.worker:
        return run_worker(args)
    controller = AppController()
    try:
        if args.smoke_test:
            from launcher.smoke import smoke_test

            report = smoke_test(controller)
            if args.report:
                write_json(Path(args.report), report)
            return 0 if report["ok"] else 1
        if args.preview:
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
        controller.window.events.closing += controller.manager.shutdown
        webview.start(gui="edgechromium", private_mode=True)
        return 0
    finally:
        controller.manager.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
