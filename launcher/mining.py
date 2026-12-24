from __future__ import annotations

from pathlib import Path

from automine.config import LIMITS, parse_config

from .storage import read_json, write_json


ENTRY = {
    "id": "automine",
    "name": "Auto Mining",
    "description": "Mulai di tembok peleburan saat petunjuk ALT terlihat. Pilih kalibrasi atau mode otomatis di Runner.",
    "category": "Otomatisasi",
    "icon": "mining",
    "path": "auto_mine.py",
    "custom": False,
    "demo": False,
    "modes": [
        {"id": "dry-run", "label": "Dry-run · tanpa input"},
        {"id": "calibrate", "label": "Kalibrasi · geser kamera"},
        {"id": "full", "label": "Otomatis · input game"},
    ],
}

RANGES = {
    key: LIMITS[key]
    for key in (
        "walk_mine_sec",
        "walk_smelter_sec",
        "mine_turn_deg",
        "turn_step_deg",
        "zone_extra_sec",
        "target_timeout_sec",
        "match_threshold",
        "smelt_timeout_sec",
        "smelt_alt_spam_start_delay_sec",
        "smelt_alt_spam_interval_sec",
        "green_target_persist_sec",
    )
}
RANGES.update(
    {
        "max_walk_sec": (1, 16),
        "mine_stall_recovery_sec": LIMITS["mine_stall_recovery_sec"],
        "mine_stall_max_retries": (0, 100),
    }
)
_FIELDS = (
    *RANGES,
    "scanner_reopen_max_retries",
    "scanner_reopen_delay_sec",
    "park_cursor",
    "alt_spam_start_delay_sec",
    "alt_spam_interval_sec",
    "alt_spam_hold_sec",
    "mine_stall_recovery_sec",
    "mine_stall_max_retries",
    "smelt_wait_max_retries",
    "smelt_retry_delay_sec",
    "smelt_timeout_grace_sec",
    "dx_per_degree",
    "calibration_dx",
    "hotkey_toggle",
    "hotkey_quit",
    "stop_on_prompt",
    "save_debug_frames",
)


def _preset(value: object, directory: Path) -> dict:
    # Input permission belongs to the selected run, never to a saved preset.
    if not isinstance(value, dict) or set(value).difference((*_FIELDS, "dry_run")):
        raise ValueError("Pengaturan Auto Mining tidak dikenal.")
    if "dry_run" in value and type(value["dry_run"]) is not bool:
        raise ValueError("dry_run harus boolean.")
    cfg = parse_config({"automine": value}, directory)
    return {key: getattr(cfg, key) for key in _FIELDS}


def load(path: Path | None) -> dict:
    if path is None or not path.exists():
        return _preset({}, Path())
    return _preset(read_json(path), path.parent)


def save(path: Path, value: object) -> dict:
    preset = _preset(value, path.parent)
    write_json(path, preset)
    return preset


def snapshot(path: Path, mode: str) -> dict:
    preset = load(path)
    if mode == "full" and preset["dx_per_degree"] is None:
        raise ValueError(
            "Kalibrasi kamera dan simpan nilai DX per derajat terlebih dahulu."
        )
    return {**preset, "dry_run": mode == "dry-run"}
