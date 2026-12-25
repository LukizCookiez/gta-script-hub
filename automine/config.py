from __future__ import annotations

import json
import re
from dataclasses import dataclass, fields
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    target_process: str = "gta_sa.exe"
    dry_run: bool = True
    save_debug_frames: bool = False
    hotkey_toggle: str = "F8"
    hotkey_quit: str = "F10"
    focus_settle_sec: float = 0.65
    probe_wait_sec: float = 0.95
    template_dir: Path = Path(__file__).resolve().parents[1] / "assets" / "automine"
    match_threshold: float = 0.84
    target_roi: tuple[float, ...] = (0.28, 0.37, 0.70, 0.66)
    dx_per_degree: float | None = None
    calibration_dx: int = 20
    turn_step_deg: float = 15
    mine_turn_deg: float = 180
    turn_timeout_sec: float = 6
    steering_gain: float = 0.55
    pitch_dy: int = -16
    stall_sec: float = 1.1
    beacon_tolerance: float = 0.06
    walk_mine_sec: float = 5.5
    walk_smelter_sec: float = 5.5
    max_walk_sec: float = 16
    stop_on_prompt: bool = True
    allow_alt_probe: bool = True
    smelt_nudge_sec: float = 0.35
    smelt_back_sec: float = 0.65
    alt_hold_sec: float = 0.11
    zone_extra_sec: float = 1.1
    target_timeout_sec: float = 7
    scanner_reopen_max_retries: int = 12
    scanner_reopen_delay_sec: float = 1.0
    park_cursor: bool = False
    click_cooldown_sec: float = 0.35
    panel_timeout_sec: float = 1.5
    smelt_timeout_sec: float = 18
    smelt_alt_spam_start_delay_sec: float = 1.8
    smelt_alt_spam_interval_sec: float = 0.24
    green_target_persist_sec: float = 0.5
    alt_spam_start_delay_sec: float = 1.0
    alt_spam_interval_sec: float = 0.24
    alt_spam_hold_sec: float = 0.08
    mine_stall_recovery_sec: float = 0.35
    mine_stall_max_retries: int = 12
    beacon_render_pause_sec: float = 0.12
    beacon_sweep_step_deg: float = 5
    smelt_wait_max_retries: int = 4
    smelt_retry_delay_sec: float = 0.5
    smelt_timeout_grace_sec: float = 8
    movement_threshold: float = 3
    retries: int = 2


LIMITS = {
    "focus_settle_sec": (0.5, 2),
    "probe_wait_sec": (0.6, 2),
    "match_threshold": (0.8, 1),
    "turn_step_deg": (1, 45),
    "mine_turn_deg": (90, 270),
    "turn_timeout_sec": (1, 30),
    "steering_gain": (0.2, 1),
    "stall_sec": (0.8, 3),
    "beacon_tolerance": (0.01, 0.15),
    "walk_mine_sec": (0.5, 12),
    "walk_smelter_sec": (0.5, 12),
    "max_walk_sec": (1, 16),
    "smelt_nudge_sec": (0.2, 0.5),
    "smelt_back_sec": (0.2, 1.2),
    "alt_hold_sec": (0.08, 0.15),
    "zone_extra_sec": (0, 2),
    "target_timeout_sec": (1, 30),
    "scanner_reopen_delay_sec": (0.8, 1.2),
    "click_cooldown_sec": (0.15, 2),
    "panel_timeout_sec": (0.5, 5),
    "smelt_timeout_sec": (12, 60),
    "smelt_alt_spam_start_delay_sec": (0.5, 5),
    "smelt_alt_spam_interval_sec": (0.18, 1),
    "green_target_persist_sec": (0.45, 1.5),
    "alt_spam_start_delay_sec": (0, 5),
    "alt_spam_interval_sec": (0.18, 1),
    "alt_spam_hold_sec": (0.06, 0.15),
    "mine_stall_recovery_sec": (0.1, 1),
    "beacon_render_pause_sec": (0.04, 0.5),
    "beacon_sweep_step_deg": (1, 15),
    "smelt_retry_delay_sec": (0.1, 3),
    "smelt_timeout_grace_sec": (1, 30),
    "movement_threshold": (0.1, 100),
}


def load_config(
    path: Path, *, dry_run: bool = False, calibrate_turn: bool = False
) -> Settings:
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    return parse_config(
        raw, path.parent, dry_run=dry_run, calibrate_turn=calibrate_turn
    )


def parse_config(
    raw: object, base_dir: Path, *, dry_run: bool = False, calibrate_turn: bool = False
) -> Settings:
    if not isinstance(raw, dict):
        raise ValueError("Snapshot harus berupa objek JSON.")
    data = raw.get("automine", {})
    if (
        not isinstance(data, dict)
        or "target_process" in data
        or set(data) - {f.name for f in fields(Settings)}
    ):
        raise ValueError("Periksa nama pengaturan di objek automine.")
    data = data.copy()
    proc = raw.get("target_process", Settings.target_process)
    if not isinstance(proc, str) or not re.fullmatch(
        r"[\w .-]{1,75}\.exe", proc, re.ASCII | re.I
    ):
        raise ValueError("target_process harus nama file .exe.")
    data["target_process"] = proc
    for key in (
        "dry_run", "save_debug_frames", "stop_on_prompt", "allow_alt_probe", "park_cursor"
    ):
        if key in data and type(data[key]) is not bool:
            raise ValueError(f"{key} harus boolean.")
    if dry_run:
        data["dry_run"] = True
    for key in ("hotkey_toggle", "hotkey_quit"):
        value = data.get(key, getattr(Settings, key))
        if not isinstance(value, str) or not re.fullmatch(
            "F([1-9]|1[0-9]|2[0-4])", value.upper()
        ):
            raise ValueError(f"{key} harus F1 sampai F24.")
        data[key] = value.upper()
    if data["hotkey_toggle"] == data["hotkey_quit"]:
        raise ValueError("Hotkey toggle dan quit harus berbeda.")
    if "template_dir" in data:
        folder = data["template_dir"]
        if not isinstance(folder, str) or not folder.strip():
            raise ValueError("Folder template_dir tidak valid.")
        data["template_dir"] = (base_dir / folder).resolve()
    if "target_roi" in data:
        roi = data["target_roi"]
        if not (
            isinstance(roi, list)
            and len(roi) == 4
            and all(type(n) in (int, float) for n in roi)
            and 0 <= roi[0] < roi[2] <= 1
            and 0.35 <= roi[1] < roi[3] <= 0.7
            and roi[2] - roi[0] >= 0.04
            and roi[3] - roi[1] >= 0.05
        ):
            raise ValueError(
                "target_roi harus [kiri, atas, kanan, bawah], y dalam 0.35..0.70, ukuran minimal 0.04 × 0.05."
            )
        data["target_roi"] = tuple(roi)
    cfg = Settings(**data)
    for key, (lo, hi) in LIMITS.items():
        value = getattr(cfg, key)
        if type(value) not in (int, float) or not lo <= value <= hi:
            raise ValueError(f"{key} harus di antara {lo} dan {hi}.")
    if type(cfg.retries) is not int or not 0 <= cfg.retries <= 5:
        raise ValueError("retries harus bilangan bulat 0..5.")
    if (
        type(cfg.scanner_reopen_max_retries) is not int
        or not 1 <= cfg.scanner_reopen_max_retries <= 30
    ):
        raise ValueError("scanner_reopen_max_retries harus bilangan bulat 1..30.")
    for key, maximum in (
        ("mine_stall_max_retries", 100),
        ("smelt_wait_max_retries", 10),
    ):
        value = getattr(cfg, key)
        if type(value) is not int or not 0 <= value <= maximum:
            raise ValueError(f"{key} harus bilangan bulat 0..{maximum}.")
    if type(cfg.pitch_dy) is not int or not -60 <= cfg.pitch_dy <= 60:
        raise ValueError("pitch_dy harus bilangan bulat -60..60.")
    if type(cfg.calibration_dx) is not int or not 1 <= abs(cfg.calibration_dx) <= 200:
        raise ValueError(
            "Langkah kalibrasi harus bilangan bulat dari -200 sampai 200, selain 0."
        )
    dx = cfg.dx_per_degree
    if dx is not None or (not cfg.dry_run and not calibrate_turn):
        if type(dx) not in (int, float) or not 0.1 <= abs(dx) <= 200:
            raise ValueError("Kalibrasi dx_per_degree sebelum mengaktifkan input.")
    return cfg
