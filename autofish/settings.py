from __future__ import annotations

import math
import re
from copy import deepcopy

from .calibration import validate_profiles
from .config import _BOOL_KEYS, _INT_LIMITS, _HOTKEY_RE, LEGACY_FISHING_KEYS
from .paths import asset_dir, bundle_dir
from launcher.storage import read_json


SHARED_KEYS = (
    "inventory_command",
    "chat_t_delay_ms",
    "chat_char_delay_ms",
    "chat_enter_delay_ms",
)
MIGRATED_CONFIG = read_json(bundle_dir() / "data" / "autofish-config.json")
FISHING_DEFAULTS = {
    key: deepcopy(value)
    for key, value in MIGRATED_CONFIG.items()
    if key not in SHARED_KEYS
}


def validate_settings(raw: object) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("autofish harus objek dengan key yang dikenal.")
    unknown = set(raw) - set(FISHING_DEFAULTS) - LEGACY_FISHING_KEYS
    if unknown:
        raise ValueError("autofish harus objek dengan key yang dikenal.")
    active = {
        key: deepcopy(value)
        for key, value in raw.items()
        if key not in LEGACY_FISHING_KEYS
    }
    result = {**deepcopy(FISHING_DEFAULTS), **active}
    for key, (minimum, maximum) in _INT_LIMITS.items():
        if key in SHARED_KEYS:
            continue
        if type(result[key]) is not int or not minimum <= result[key] <= maximum:
            raise ValueError(
                f"autofish.{key}: isi bilangan bulat {minimum} sampai {maximum}."
            )
    for key in _BOOL_KEYS:
        if type(result[key]) is not bool:
            raise ValueError(f"autofish.{key} harus boolean.")
    widescreen = result.get("widescreen")
    if not isinstance(widescreen, str) or widescreen.strip().lower() not in (
        "auto",
        "on",
        "off",
    ):
        raise ValueError("autofish.widescreen harus 'auto', 'on', atau 'off'.")
    result["widescreen"] = widescreen.strip().lower()
    mode = result.get("input_mode")
    if not isinstance(mode, str) or mode.strip().lower() not in ("scan", "vk"):
        raise ValueError("autofish.input_mode harus 'scan' atau 'vk'.")
    # 'scan' adalah default lama yang diabaikan game; selalu pakai VK + scancode.
    result["input_mode"] = "vk"
    try:
        result["calibration_profiles"] = validate_profiles(
            result.get("calibration_profiles", {})
        )
    except (ValueError, TypeError) as exc:
        raise ValueError("autofish.calibration_profiles tidak valid.") from exc
    for key in ("hotkey_toggle", "hotkey_quit"):
        if not isinstance(result[key], str) or not _HOTKEY_RE.fullmatch(result[key]):
            raise ValueError(f"autofish.{key} bukan hotkey yang didukung.")
        result[key] = result[key].upper()
    if result["hotkey_toggle"] == result["hotkey_quit"]:
        raise ValueError("Hotkey jeda dan keluar harus berbeda.")
    threshold = result["match_threshold"]
    if (
        type(threshold) not in (int, float)
        or not math.isfinite(threshold)
        or not 0.4 <= threshold <= 0.99
    ):
        raise ValueError("autofish.match_threshold harus angka 0.4 sampai 0.99.")
    targets = result["target_processes"]
    if (
        not isinstance(targets, list)
        or not 1 <= len(targets) <= 8
        or any(
            not isinstance(t, str) or not re.fullmatch(r"[a-zA-Z0-9_ .-]{1,60}\.exe", t)
            for t in targets
        )
    ):
        raise ValueError(
            "autofish.target_processes harus daftar nama file .exe, tanpa path."
        )
    result["target_processes"] = [target.lower() for target in targets]
    label = result["bait_label"]
    if (
        not isinstance(label, str)
        or not re.fullmatch(r"[a-zA-Z0-9_]{1,32}", label)
        or not (asset_dir() / f"bait_{label.lower()}.png").is_file()
    ):
        raise ValueError(
            "autofish.bait_label harus memiliki template umpan yang tersedia."
        )
    pool = result["key_pool"]
    if (
        not isinstance(pool, list)
        or not 1 <= len(pool) <= 8
        or any(
            not isinstance(k, str)
            or not re.fullmatch(r"[a-zA-Z0-9_]{1,32}", k)
            or not (asset_dir() / f"key_{k.lower()}.png").is_file()
            for k in pool
        )
    ):
        raise ValueError(
            "autofish.key_pool harus memiliki template tombol yang tersedia."
        )
    result["key_pool"] = list(dict.fromkeys(k.upper() for k in pool))
    for key in ("bait_cell", "use_button"):
        point = result[key]
        if point is not None and (
            not isinstance(point, list)
            or len(point) != 2
            or any(
                type(n) not in (int, float) or not math.isfinite(n) or not 0 <= n <= 1
                for n in point
            )
        ):
            raise ValueError(
                f"autofish.{key} harus null atau koordinat [x,y] pada rentang 0..1."
            )
    return result


def fishing_config(config: dict) -> dict:
    settings = validate_settings(config.get("autofish", {}))
    for key in SHARED_KEYS:
        settings[key] = config[key]
    # The legacy state machine inserts the slash itself.
    settings["inventory_command"] = settings["inventory_command"].strip().lstrip("/")
    return settings
