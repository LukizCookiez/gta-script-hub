from __future__ import annotations

import re
from copy import deepcopy
from pathlib import Path
from typing import Any

from .storage import read_json, write_json
from autofish.settings import (
    FISHING_DEFAULTS,
    MIGRATED_CONFIG,
    SHARED_KEYS,
    validate_settings,
)


DEFAULT_CONFIG: dict[str, Any] = {
    "inventory_command": "i",
    "chat_t_delay_ms": 300,
    "chat_char_delay_ms": 130,
    "chat_enter_delay_ms": 480,
    "target_process": "gta_sa.exe",
    "auto_restart": False,
    "script_auto_restart": {},
    "retry_limit": 3,
    "restart_delay_ms": 1200,
    "favorite_scripts": [],
    "autofish": deepcopy(FISHING_DEFAULTS),
}
DEFAULT_CONFIG.update({key: deepcopy(MIGRATED_CONFIG[key]) for key in SHARED_KEYS})
RANGES = {
    "chat_t_delay_ms": (50, 5000),
    "chat_char_delay_ms": (20, 2000),
    "chat_enter_delay_ms": (50, 5000),
    "retry_limit": (0, 10),
    "restart_delay_ms": (100, 30000),
}


def validate_config(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) - set(DEFAULT_CONFIG):
        raise ValueError("Config harus berupa objek dengan key yang dikenal.")
    result = {**deepcopy(DEFAULT_CONFIG), **value}
    result["autofish"] = validate_settings(result["autofish"])
    for key, (minimum, maximum) in RANGES.items():
        number = result[key]
        if type(number) is not int or not minimum <= number <= maximum:
            raise ValueError(f"{key} harus bilangan bulat {minimum} sampai {maximum}.")
    if type(result["auto_restart"]) is not bool:
        raise ValueError("auto_restart harus boolean.")
    overrides = result["script_auto_restart"]
    if (
        not isinstance(overrides, dict)
        or len(overrides) > 100
        or any(
            not isinstance(script_id, str)
            or not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,59}", script_id)
            or type(enabled) is not bool
            for script_id, enabled in overrides.items()
        )
    ):
        raise ValueError("script_auto_restart harus berupa objek ID skrip dan boolean, maksimal 100 skrip.")
    if not isinstance(result["inventory_command"], str) or not re.fullmatch(
        r"/?[a-zA-Z0-9_ ]{1,32}", result["inventory_command"]
    ):
        raise ValueError(
            "Perintah inventory hanya boleh huruf, angka, spasi, garis bawah, dan slash di awal."
        )
    if not isinstance(result["target_process"], str) or not re.fullmatch(
        r"[\w .-]{1,75}\.exe", result["target_process"], re.ASCII
    ):
        raise ValueError("Nama proses harus berupa nama file .exe.")
    favorites = result["favorite_scripts"]
    if (
        not isinstance(favorites, list)
        or len(favorites) > 100
        or any(not isinstance(item, str) or len(item) > 60 for item in favorites)
    ):
        raise ValueError("Daftar favorit tidak valid.")
    return result


class ConfigStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> dict[str, Any]:
        if not self.path.exists():
            self.save(deepcopy(DEFAULT_CONFIG))
        return validate_config(read_json(self.path))

    def save(self, value: Any) -> dict[str, Any]:
        config = validate_config(value)
        write_json(self.path, config)
        return config
