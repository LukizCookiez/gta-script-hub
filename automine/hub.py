from __future__ import annotations

import argparse
import math
import sys
import time
from collections.abc import Callable
from contextlib import nullcontext
from pathlib import Path

import cv2
import numpy as np
from mss.exception import ScreenShotError

from .config import Settings, load_config
from .engine import Action, Engine, Halt
from .vision import Vision
from .windows import Desktop


class Session:
    def __init__(self, cfg: Settings, output: Path, log: Callable[[str], None]):
        self.cfg = cfg
        self.debug = output.parent / "debug"
        self.log = log
        self.vision = Vision(cfg)
        self.reset()

    def reset(self) -> None:
        self.engine = Engine(self.cfg, self.log)
        self.last_report = -1.0
        self.walking = False

    def _snapshot(self, state: str, frame: np.ndarray) -> None:
        if self.cfg.save_debug_frames:
            self.debug.mkdir(parents=True, exist_ok=True)
            path = self.debug / f"{time.time_ns()}-{state}.png"
            ok, png = cv2.imencode(".png", frame)
            if not ok:
                raise OSError("Gagal menyimpan PNG debug.")
            path.write_bytes(png.tobytes())
            self.log(f"[INFO] Frame debug: {path}")

    def tick(self, now: float, frame: np.ndarray) -> Action:
        state = self.engine.state
        before = self.engine.failures
        obs = self.vision.read(frame, state)
        try:
            action = self.engine.step(now, obs)
        except Halt:
            self._snapshot(state, frame)
            raise
        if before != self.engine.failures:
            self._snapshot(state, frame)
        if now - self.last_report >= 0.5 or state != self.engine.state or action.click:
            scores = " ".join(
                f"{name}={value:.3f}" for name, value in obs.scores.items()
            )
            self.log(
                f"[INFO] t={now:.2f} {state} {scores} chat={obs.chat_lines} "
                f"beacon={obs.beacon} beacon_score={obs.beacon_score:.3f} "
                f"merah={obs.red_fraction:.3f} target={obs.target} "
                f"green_target={obs.green_target} density_fill_px={obs.density_fill_px} radar={obs.radar}"
                + (f" ({obs.radar_reason})" if obs.radar_reason else "")
            )
            self.last_report = now
        if (
            action.walk != self.walking
            or action.dx
            or action.dy
            or action.alt
            or action.click
        ):
            self.log(f"[ACTION] {'dry-run' if self.cfg.dry_run else 'input'} {action}")
            self.walking = action.walk
        return action


def _live(session: Session, stop: Path) -> None:
    def verify_click(frame: np.ndarray) -> bool:
        fresh = session.vision.read(frame, "MINIGAME_LOOP")
        return not stop.exists() and session.engine.verify_click(
            fresh, time.monotonic() - started
        )

    cfg = session.cfg
    session.log(
        f"[INFO] {cfg.hotkey_toggle}: mulai/jeda di tembok peleburan. {cfg.hotkey_quit}: keluar."
    )
    active = False
    src = Desktop(cfg)
    src.log = session.log
    try:
        while not stop.exists():
            toggle, quit_now = src.hotkeys()
            if quit_now:
                break
            if toggle:
                active = not active
                if not active:
                    src.release()
                    session.log(
                        f"[PAUSE] {cfg.hotkey_toggle}: jeda. Kembali ke posisi awal sebelum mulai lagi."
                    )
                    src.feedback(440)
            if active:
                try:
                    frame = src.grab()
                    now = time.monotonic()
                    if toggle:
                        session.reset()
                        started = now
                        session.log(
                            f"[START] {cfg.hotkey_toggle}: {cfg.target_process} aktif; stabilisasi {cfg.focus_settle_sec:.2f}s."
                        )
                        src.feedback(880)
                    if now - started >= cfg.focus_settle_sec:
                        action = session.tick(now - started, frame)
                        if stop.exists():
                            break
                        if action.click:
                            src.apply(action, verify_click=verify_click)
                        else:
                            src.apply(action)
                except Halt as exc:
                    src.release()
                    active = False
                    session.log(
                        f"[WARN] Dijeda: {exc} Kembali ke posisi awal lalu tekan {cfg.hotkey_toggle}."
                    )
                    src.feedback(220)
            time.sleep(0.04 if active else 0.012)
    finally:
        src.close()


def _calibrate_turn(
    cfg: Settings, stop: Path, dx: int, log: Callable[[str], None]
) -> None:
    if cfg.dry_run:
        raise ValueError(
            "Kalibrasi menggeser mouse. Perlu dry_run=false tanpa --dry-run."
        )
    log(
        f"[INFO] Kalibrasi: {cfg.hotkey_toggle} untuk satu langkah dx={dx}, {cfg.hotkey_quit} untuk keluar."
    )
    total = 0
    src = Desktop(cfg)
    try:
        while not stop.exists():
            toggle, quit_now = src.hotkeys()
            if quit_now:
                break
            if toggle:
                src.apply(Action(dx=dx))
                total += dx
                log(
                    f"[INFO] total_dx={total}; jika sudah 180°, dx_per_degree={total / 180:.4f}"
                )
            time.sleep(0.04)
    finally:
        src.close()


def _replay(session: Session, stop: Path, video: Path, start: float) -> None:
    src = cv2.VideoCapture(str(video.resolve()))
    try:
        fps = src.get(cv2.CAP_PROP_FPS)
        if not src.isOpened() or not math.isfinite(fps) or fps <= 0:
            raise ValueError(f"Video tidak bisa dibaca: {video}")
        first = round(start * fps)
        if first and not src.set(cv2.CAP_PROP_POS_FRAMES, first):
            raise ValueError("Posisi awal video tidak tersedia.")
        stride = max(1, round(fps / 10))
        index = first
        while not stop.exists() and src.grab():
            if (index - first) % stride == 0:
                ok, frame = src.retrieve()
                if not ok:
                    raise ValueError(f"Gagal membaca frame {index}.")
                session.tick(index / fps, frame)
            index += 1
        if index == first and not stop.exists():
            raise ValueError("Tidak ada frame video pada waktu mulai tersebut.")
        session.log(
            f"[OK] Replay selesai: siklus={session.engine.cycles}, state={session.engine.state}."
        )
    finally:
        src.release()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Worker Auto Mining GTA:SA:MP")
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--stop-file", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--ready-file", type=Path)
    parser.add_argument(
        "--mode", choices=("default", "full", "dry-run", "calibrate"), default="default"
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Baca layar tanpa mengirim input"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--video", type=Path, help="Dry-run offline dari rekaman lokal")
    mode.add_argument(
        "--calibrate-turn",
        type=int,
        metavar="DX",
        help="Satu langkah mouse relatif per toggle, tanpa jalan atau klik",
    )
    parser.add_argument(
        "--start-sec", type=float, default=0, help="Waktu awal replay dalam detik"
    )
    args = parser.parse_args(argv)
    if args.mode == "calibrate" and args.video:
        parser.error("Mode kalibrasi tidak dapat dipakai bersama --video.")
    if args.calibrate_turn is not None and not 1 <= abs(args.calibrate_turn) <= 200:
        parser.error("--calibrate-turn memerlukan DX dengan besar 1..200")
    if (
        not math.isfinite(args.start_sec)
        or args.start_sec < 0
        or (args.start_sec and not args.video)
    ):
        parser.error("--start-sec harus >= 0 dan dipakai bersama --video")
    # app.run_worker opens --output itself and passes only config, stop and mode.
    if (
        args.output is None
        and sys.stdout is sys.stderr
        and getattr(sys.stdout, "mode", None) == "a"
    ):
        output = Path(sys.stdout.name)
        destination = nullcontext(sys.stdout)
    else:
        output = args.output or args.stop_file.parent / "output.log"
        output.parent.mkdir(parents=True, exist_ok=True)
        destination = output.open("a", encoding="utf-8", buffering=1)
    with destination as stream:

        def log(line: str) -> None:
            print(line, file=stream)
            if sys.stdout and sys.stdout.isatty():
                print(line, flush=True)

        try:
            deadline = time.monotonic() + 15
            while (
                args.ready_file
                and not args.ready_file.exists()
                and not args.stop_file.exists()
            ):
                if time.monotonic() >= deadline:
                    raise Halt("Timeout menunggu ready-file dari launcher.")
                time.sleep(0.02)
            if args.stop_file.exists():
                log("[OK] Stop diterima sebelum worker mulai.")
                return 0
            force_dry = args.dry_run or args.mode == "dry-run" or args.video is not None
            calibrate = args.mode == "calibrate" or args.calibrate_turn is not None
            cfg = load_config(
                args.config,
                dry_run=force_dry,
                calibrate_turn=calibrate,
            )
            log(
                f"[INFO] Auto Mining: {'dry-run' if cfg.dry_run else 'input aktif setelah toggle'}."
            )
            if calibrate:
                _calibrate_turn(
                    cfg, args.stop_file, args.calibrate_turn or cfg.calibration_dx, log
                )
            elif args.video:
                _replay(
                    Session(cfg, output, log),
                    args.stop_file,
                    args.video,
                    args.start_sec,
                )
            else:
                _live(Session(cfg, output, log), args.stop_file)
            log("[OK] Auto Mining berhenti. Cleanup selesai.")
            return 0
        except KeyboardInterrupt:
            log("[OK] Auto Mining dihentikan lewat keyboard.")
            return 0
        except (Halt, OSError, ValueError, ScreenShotError, cv2.error) as exc:
            log(f"[ERROR] {exc}")
            return 1
