from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import psutil

from .storage import write_json
from .process_job import ProcessJob


ACTIVE = {"starting", "running", "stopping", "restarting", "paused"}


@dataclass
class Run:
    script_id: str
    mode: str
    profile_id: str
    directory: Path
    status: str = "starting"
    pid: int | None = None
    started_at: float | None = None
    exit_code: int | None = None
    retries: int = 0
    stop: threading.Event = field(default_factory=threading.Event)
    process: subprocess.Popen | None = None
    thread: threading.Thread | None = None


class ProcessManager:
    def __init__(self, root: Path, resources: Path) -> None:
        self.root = root
        self.resources = resources
        self.lock = threading.RLock()
        self.runs: dict[str, Run] = {}
        self.events: deque[dict[str, Any]] = deque(maxlen=2000)
        self.sequence = 0
        self.closed = False

    def log(self, script_id: str, message: str, level: str = "INFO") -> None:
        with self.lock:
            self.sequence += 1
            self.events.append(
                {
                    "seq": self.sequence,
                    "time": time.time(),
                    "script_id": script_id,
                    "level": level,
                    "message": message[:4000],
                }
            )

    def snapshot(self, since: int = 0) -> dict[str, Any]:
        with self.lock:
            states = {
                key: {
                    "status": run.status,
                    "pid": run.pid,
                    "mode": run.mode,
                    "started_at": run.started_at,
                    "exit_code": run.exit_code,
                    "retries": run.retries,
                    "profile_id": run.profile_id,
                }
                for key, run in self.runs.items()
            }
            return {
                "states": states,
                "logs": [event for event in self.events if event["seq"] > since],
                "sequence": self.sequence,
            }

    def active(self) -> bool:
        with self.lock:
            return any(run.status in ACTIVE for run in self.runs.values())

    def start(
        self,
        script_id: str,
        path: Path,
        mode: str,
        config: dict[str, Any],
        profile_id: str,
    ) -> None:
        with self.lock:
            if self.closed:
                raise ValueError("Launcher sedang ditutup.")
            old = self.runs.get(script_id)
            if old and (old.status in ACTIVE or old.thread and old.thread.is_alive()):
                raise ValueError("Skrip ini masih aktif. Tunggu proses berhenti.")
            if sum(run.status in ACTIVE for run in self.runs.values()) >= 16:
                raise ValueError("Maksimal 16 proses aktif bersamaan.")
            directory = self.root / "runs" / uuid.uuid4().hex
            directory.mkdir(parents=True)
            write_json(directory / "config.json", config)
            run = Run(script_id, mode, profile_id, directory)
            self.runs[script_id] = run
            run.thread = threading.Thread(
                target=self._supervise,
                args=(run, path, config),
                daemon=True,
                name=f"hub-{script_id}",
            )
            run.thread.start()

    def stop(self, script_id: str) -> None:
        with self.lock:
            run = self.runs.get(script_id)
            if not run or run.status not in ACTIVE:
                raise ValueError("Skrip tidak sedang berjalan.")
            if run.status == "paused" and run.process:
                try:
                    psutil.Process(run.process.pid).resume()
                except psutil.Error:
                    pass
            run.status = "stopping"
            run.stop.set()
            (run.directory / "stop").touch()
            self.log(script_id, "Stop diminta. Menunggu cleanup skrip.", "ACTION")

    def pause(self, script_id: str) -> None:
        """Tangguhkan proses worker tanpa mematikan sesinya."""
        with self.lock:
            run = self.runs.get(script_id)
            if not run or run.status != "running" or not run.process:
                raise ValueError("Skrip tidak sedang berjalan.")
            try:
                psutil.Process(run.process.pid).suspend()
            except psutil.Error as exc:
                raise ValueError(f"Proses worker tidak dapat dijeda: {exc}") from exc
            run.status = "paused"
            self.log(
                script_id,
                "Worker dijeda. Proses ditangguhkan sampai dilanjutkan.",
                "ACTION",
            )

    def resume(self, script_id: str) -> None:
        with self.lock:
            run = self.runs.get(script_id)
            if not run or run.status != "paused" or not run.process:
                raise ValueError("Skrip tidak sedang dijeda.")
            try:
                psutil.Process(run.process.pid).resume()
            except psutil.Error as exc:
                raise ValueError(f"Proses worker tidak dapat dilanjutkan: {exc}") from exc
            run.status = "running"
            self.log(script_id, "Worker dilanjutkan.", "ACTION")

    def restart(
        self,
        script_id: str,
        path: Path,
        mode: str,
        config: dict[str, Any],
        profile_id: str,
    ) -> None:
        with self.lock:
            old = self.runs.get(script_id)
            if old and old.status in ACTIVE:
                self.stop(script_id)
        if old and old.thread:
            old.thread.join(timeout=6)
            if old.thread.is_alive():
                raise ValueError(
                    "Proses belum selesai. Coba restart lagi setelah berhenti."
                )
        self.start(script_id, path, mode, config, profile_id)

    def stop_all(self) -> None:
        with self.lock:
            for script_id, run in self.runs.items():
                if run.status in ACTIVE:
                    self.stop(script_id)

    def shutdown(self) -> None:
        with self.lock:
            self.closed = True
            self.stop_all()
            threads = [run.thread for run in self.runs.values() if run.thread]
        for thread in threads:
            thread.join(timeout=6)

    def _command(self, run: Run, path: Path, output: Path) -> list[str]:
        if getattr(sys, "frozen", False):
            prefix = [sys.executable]
        else:
            # Source runs can start from any working directory or embeddable Python.
            bootstrap = (
                "import runpy, sys; "
                "sys.path.insert(0, sys.argv[1]); "
                "sys.argv = sys.argv[2:]; "
                "runpy.run_path(sys.argv[0], run_name='__main__')"
            )
            prefix = [
                sys.executable,
                "-u",
                "-c",
                bootstrap,
                str(self.resources),
                str(self.resources / "app.py"),
            ]
        return [
            *prefix,
            "--worker",
            str(path),
            "--config",
            str(run.directory / "config.json"),
            "--stop-file",
            str(run.directory / "stop"),
            "--output",
            str(output),
            "--ready-file",
            str(run.directory / "ready"),
            "--mode",
            run.mode,
        ]

    def _supervise(self, run: Run, path: Path, config: dict[str, Any]) -> None:
        job = None
        try:
            while not run.stop.is_set():
                output = run.directory / "output.log"
                ready = run.directory / "ready"
                ready.unlink(missing_ok=True)
                output.write_text("", encoding="utf-8")
                self.log(run.script_id, f"Memulai worker, mode {run.mode}.", "ACTION")
                env = os.environ.copy()
                env.update(
                    {
                        "PYTHONUNBUFFERED": "1",
                        "PYTHONIOENCODING": "utf-8",
                        "GTA_HUB_CONFIG": str(run.directory / "config.json"),
                        "GTA_HUB_STOP_FILE": str(run.directory / "stop"),
                        "GTA_HUB_ASSET_DIR": str(self.root / "assets" / "autofish"),
                    }
                )
                with output.open("a", encoding="utf-8") as stream:
                    process = subprocess.Popen(
                        self._command(run, path, output),
                        cwd=path.parent,
                        env=env,
                        stdin=subprocess.DEVNULL,
                        stdout=stream,
                        stderr=subprocess.STDOUT,
                        creationflags=subprocess.CREATE_NO_WINDOW
                        if os.name == "nt"
                        else 0,
                    )
                with self.lock:
                    run.process = process
                    job = ProcessJob(process)
                    ready.touch()
                    run.pid = process.pid
                    run.started_at = time.time()
                    if not run.stop.is_set():
                        run.status = "running"
                self._monitor(run, process, output)
                code = process.wait()
                job.close()
                job = None
                with self.lock:
                    run.exit_code = code
                    run.pid = None
                    run.process = None
                if run.stop.is_set() or code == 0:
                    break
                if not config["auto_restart"] or run.retries >= config["retry_limit"]:
                    run.status = "error"
                    self.log(
                        run.script_id,
                        f"Worker keluar dengan kode {code}. Batas retry tercapai atau auto-restart nonaktif.",
                        "ERROR",
                    )
                    return
                run.retries += 1
                run.status = "restarting"
                self.log(
                    run.script_id,
                    f"Crash (exit {code}). Retry {run.retries}/{config['retry_limit']} setelah {config['restart_delay_ms']} ms.",
                    "WARN",
                )
                if run.stop.wait(config["restart_delay_ms"] / 1000):
                    break
            run.status = "stopped"
            self.log(run.script_id, "Worker berhenti.", "OK")
        except Exception as exc:
            if run.process:
                self._terminate_tree(run.process.pid)
            run.pid = None
            run.status = "error"
            self.log(run.script_id, f"Gagal menjalankan worker: {exc}", "ERROR")
        finally:
            if job:
                job.close()

    def _monitor(self, run: Run, process: subprocess.Popen, output: Path) -> None:
        stop_at: float | None = None
        pending = ""
        with output.open("r", encoding="utf-8", errors="replace") as reader:
            while True:
                chunk = reader.read(16384)
                if chunk:
                    pending += chunk
                    lines = pending.split("\n")
                    pending = lines.pop()
                    for line in lines:
                        self._output_line(run.script_id, line)
                    if len(pending) > 4000:
                        self._output_line(run.script_id, pending[:4000])
                        pending = ""
                elif process.poll() is not None:
                    if pending:
                        self._output_line(run.script_id, pending)
                    return
                if run.stop.is_set():
                    if stop_at is None:
                        stop_at = time.monotonic()
                    if time.monotonic() - stop_at > 2.5 and process.poll() is None:
                        self.log(
                            run.script_id,
                            "Timeout cleanup. Menghentikan pohon proses.",
                            "WARN",
                        )
                        self._terminate_tree(process.pid)
                if output.stat().st_size > 10_000_000 and not run.stop.is_set():
                    self.log(
                        run.script_id,
                        "Batas log sesi 10 MB tercapai. Worker dihentikan.",
                        "WARN",
                    )
                    run.stop.set()
                    (run.directory / "stop").touch()
                time.sleep(0.04)

    def _output_line(self, script_id: str, line: str) -> None:
        line = line.strip()
        if not line:
            return
        match = re.match(r"\[(INFO|OK|WARN|ERROR|ACTION)\]\s*(.*)", line)
        self.log(script_id, match[2] if match else line, match[1] if match else "INFO")

    @staticmethod
    def _terminate_tree(pid: int) -> None:
        try:
            process = psutil.Process(pid)
            children = process.children(recursive=True)
            for child in reversed(children):
                try:
                    child.kill()
                except psutil.NoSuchProcess:
                    pass
            if process.is_running():
                process.kill()
            psutil.wait_procs([*children, process], timeout=1)
        except psutil.NoSuchProcess:
            pass
