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
    config_path: Path,
    stop_path: Path,
    mode: str,
    *,
    runners=None,
    log=None,
    calibrate: bool = False,
    widescreen=None,
    input_mode=None,
    debug_overlay: bool = False,
) -> int:
    from . import winput

    winput.enable_dpi_awareness()
    from launcher.config_store import ConfigStore

    log = log or (lambda message: print(message, flush=True))
    if not config_path.is_file():
        raise FileNotFoundError("Snapshot config worker tidak ditemukan.")
    config = fishing_config(ConfigStore(config_path).load())
    if input_mode:
        config["input_mode"] = input_mode
    if debug_overlay:
        config["debug_overlay"] = True
    stop = StopFileEvent(stop_path)
    log(f"[INFO] Config dimuat dari snapshot: {config_path}")
    log(
        f"[INFO] Fishing asli: mode={mode}, command=/{config['inventory_command']}, T={config['chat_t_delay_ms']} ms, char={config['chat_char_delay_ms']} ms, enter={config['chat_enter_delay_ms']} ms."
    )
    if stop.is_set():
        log("[OK] Dihentikan sebelum engine mulai.")
        return 0
    if calibrate:
        from .engine import run_calibration

        result = run_calibration(
            config,
            config_file=config_path,
            stop_event=stop,
            log=log,
            widescreen=widescreen,
        )
        if result.cancelled:
            log(f"[OK] Kalibrasi dihentikan: {result.reason}")
            return 0
        log(f"[{'OK' if result.ok else 'ERROR'}] Kalibrasi selesai: {result.reason}")
        return 0 if result.ok else 1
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
    parser.add_argument("--stop-file", type=Path)
    parser.add_argument(
        "--mode", default="full", choices=("full", "bait", "minigame", "selftest")
    )
    parser.add_argument(
        "--calibrate",
        action="store_true",
        help="Ambil satu frame dari jendela game, simpan profil kalibrasi dan overlay debug.",
    )
    parser.add_argument(
        "--widescreen",
        choices=("auto", "on", "off"),
        default=None,
        help="Paksa status widescreen saat kalibrasi (default: ikuti config).",
    )
    parser.add_argument(
        "--input-mode",
        choices=("scan", "vk"),
        default=None,
        help="Metode keystroke: vk (VK + scancode, default) atau scan.",
    )
    parser.add_argument(
        "--debug-overlay",
        action="store_true",
        help="Simpan overlay ROI/anchor dan log transisi state ke JSON.",
    )
    args = parser.parse_args()
    if not args.calibrate and args.stop_file is None:
        parser.error("--stop-file wajib diisi kecuali dengan --calibrate")
    stop_path = args.stop_file
    if stop_path is None:
        import os
        import tempfile

        stop_path = Path(tempfile.gettempdir()) / ("_autofish_%d.stop" % os.getpid())
    return run(
        args.config,
        stop_path,
        args.mode,
        calibrate=args.calibrate,
        widescreen=args.widescreen,
        input_mode=args.input_mode,
        debug_overlay=args.debug_overlay,
    )
