from __future__ import annotations

import argparse
import threading
from pathlib import Path

from .settings import fishing_config


class StopFileEvent(threading.Event):
    def __init__(self, path: Path):
        super().__init__()
        self.path = path

    def is_set(self) -> bool:
        return super().is_set() or self.path.exists()


def log_line(message: str, log=print) -> None:
    level = (
        "ERROR"
        if "error tick:" in message
        else "WARN"
        if "Gagal" in message
        else "INFO"
    )
    log(f"[{level}] {message}")


def run(
    config_path: Path, stop_path: Path, mode: str, *, runners=None, log=None
) -> int:
    from launcher.config_store import ConfigStore

    log = log or (lambda message: print(message, flush=True))
    if not config_path.is_file():
        raise FileNotFoundError("Snapshot config worker tidak ditemukan.")
    config = fishing_config(ConfigStore(config_path).load())
    stop = StopFileEvent(stop_path)
    log(f"[INFO] Config dimuat dari snapshot: {config_path}")
    log(
        f"[INFO] Fishing asli: mode={mode}, command=/{config['inventory_command']}, T={config['chat_t_delay_ms']} ms, char={config['chat_char_delay_ms']} ms, enter={config['chat_enter_delay_ms']} ms."
    )
    if stop.is_set():
        log("[OK] Dihentikan sebelum engine mulai.")
        return 0
    if mode == "selftest":
        from .diagnostics import selftest

        selftest(config, log)
        return 0
    if runners is None:
        from .engine import run_fishing, run_inventory, run_minigame

        runners = {"full": run_fishing, "bait": run_inventory, "minigame": run_minigame}
    if mode not in runners:
        raise ValueError("Mode Auto Fishing tidak dikenal.")
    result = runners[mode](config, stop_event=stop, log=lambda msg: log_line(msg, log))
    cancelled = result.cancelled or stop.is_set()
    if cancelled:
        log(f"[OK] Auto Fishing dihentikan: {result.reason}")
    else:
        log(f"[{'OK' if result.ok else 'ERROR'}] Auto Fishing selesai: {result.reason}")
    log("[OK] Cleanup selesai: worker Auto Fishing keluar.")
    return 0 if cancelled or result.ok else 1


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Auto Fishing worker for gta-script-hub"
    )
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--stop-file", required=True, type=Path)
    parser.add_argument(
        "--mode", default="full", choices=("full", "bait", "minigame", "selftest")
    )
    args = parser.parse_args()
    return run(args.config, args.stop_file, args.mode)
