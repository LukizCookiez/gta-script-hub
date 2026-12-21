"""Memuat, memvalidasi, dan menyimpan config.json."""

from __future__ import annotations

import json
import os
import re
from copy import deepcopy
from pathlib import Path

from .calibration import clean_profiles
from .paths import asset_dir, config_path

DEFAULT_CONFIG = {
    "target_processes": ["gta_sa.exe", "vmware.exe"],
    "hotkey_toggle": "F8",
    "hotkey_quit": "F10",
    "cast_enabled": True,
    "bait_label": "Cacing",
    "key_pool": ["N", "Y", "ALT"],
    "match_threshold": 0.70,
    "key_hold_ms": 55,
    "key_gap_ms": 110,
    "mouse_move_settle_ms": 60,
    # buka inventaris lewat chat: T -> "/" + perintah -> Enter
    "inventory_command": "i",
    "chat_t_delay_ms": 300,
    "chat_char_delay_ms": 130,
    "chat_enter_delay_ms": 480,
    "open_attempts": 3,
    "open_timeout_ms": 1800,
    "reset_delay_ms": 350,
    # inventaris
    "bait_click_delay_ms": 280,
    "use_retry_ms": 1500,
    "inv_ready_timeout_ms": 8000,
    "bait_cell": None,
    "use_button": None,
    # verifikasi & timing adaptif inventaris
    "inv_settle_ms": 120,
    "inv_ready_frames": 1,
    "worm_click_hold_ms": 70,
    "use_verify_timeout_ms": 1200,
    "phase_stuck_timeout_ms": 6000,
    "window_grace_ms": 500,
    # pasca-mancing: ALT -> N -> Y (legacy, nonaktif secara default)
    "post_fish_enabled": False,
    "post_fish_settle_ms": 260,
    "post_fish_hold_ms": 90,
    "post_fish_gap_ms": 260,
    "post_fish_verify_ms": 450,
    "post_fish_attempts": 2,
    "post_fish_timeout_ms": 2500,
    "reset_stable_ms": 350,
    # mini-game
    "retry_same_key_ms": 550,
    "bite_end_gap_ms": 450,
    # prioritas state
    "prompt_uncertain_ms": 900,
    "fishing_grace_ms": 2500,
    "close_settle_ms": 150,
    "close_timeout_ms": 800,
    # jeda antar fase
    "pending_timeout_ms": 3000,
    "cast_loss_timeout_ms": 800,
    "after_catch_delay_ms": 1500,
    "idle_delay_ms": 300,
    "fail_retry_delay_ms": 900,
    "max_failed_cycles": 4,
    "inventory_timeout_ms": 20000,
    "beep_on_stop": True,
    "adaptive_pacing": True,
    "widescreen": "auto",
    "calibration_profiles": {},
    "debug_overlay": False,
    "input_mode": "vk",
}

# Keys shipped by v1.3.3 that no longer control behavior. Existing profiles may
# still contain them; ignore and strip them on save instead of rejecting the profile.
LEGACY_FISHING_KEYS = frozenset(
    {
        "worm_select_retries",
        "worm_verify_timeout_ms",
        "key_retry_max",
        "key_retry_backoff_ms",
        "key_retry_max_interval_ms",
        "key_stuck_reset_ms",
    }
)

_INT_LIMITS = {
    "key_hold_ms": (10, 500),
    "key_gap_ms": (0, 1000),
    "mouse_move_settle_ms": (0, 500),
    "chat_t_delay_ms": (50, 3000),
    "chat_char_delay_ms": (30, 2000),
    "chat_enter_delay_ms": (50, 3000),
    "open_attempts": (1, 10),
    "open_timeout_ms": (300, 10000),
    "reset_delay_ms": (50, 5000),
    "bait_click_delay_ms": (50, 3000),
    "use_retry_ms": (200, 5000),
    "inv_ready_timeout_ms": (1000, 30000),
    "inv_settle_ms": (0, 3000),
    "inv_ready_frames": (1, 10),
    "worm_click_hold_ms": (10, 500),
    "use_verify_timeout_ms": (200, 8000),
    "phase_stuck_timeout_ms": (1000, 60000),
    "window_grace_ms": (0, 5000),
    "post_fish_settle_ms": (0, 3000),
    "post_fish_hold_ms": (10, 500),
    "post_fish_gap_ms": (0, 2000),
    "post_fish_verify_ms": (100, 5000),
    "post_fish_attempts": (1, 5),
    "post_fish_timeout_ms": (300, 15000),
    "reset_stable_ms": (0, 3000),
    "retry_same_key_ms": (150, 3000),
    "bite_end_gap_ms": (100, 3000),
    "prompt_uncertain_ms": (200, 5000),
    "fishing_grace_ms": (300, 8000),
    "close_settle_ms": (0, 1000),
    "close_timeout_ms": (100, 3000),
    "pending_timeout_ms": (500, 15000),
    "cast_loss_timeout_ms": (200, 5000),
    "after_catch_delay_ms": (0, 10000),
    "idle_delay_ms": (0, 5000),
    "fail_retry_delay_ms": (0, 10000),
    "max_failed_cycles": (1, 50),
    "inventory_timeout_ms": (3000, 60000),
}
_BOOL_KEYS = (
    "cast_enabled",
    "beep_on_stop",
    "adaptive_pacing",
    "debug_overlay",
    "post_fish_enabled",
)
_WIDESCREEN_VALUES = ("auto", "on", "off")
_INPUT_MODES = ("vk",)
_HOTKEY_RE = re.compile(
    r"^(F([1-9]|1[0-9]|2[0-4])|[A-Z0-9]|ALT|CTRL|SHIFT|SPACE|ENTER|ESC|TAB)$", re.I
)
_CMD_RE = re.compile(r"^[A-Za-z0-9_ ]{0,24}$")
_LABEL_RE = re.compile(r"^[A-Za-z0-9_]{1,32}$")


def _say(log, msg):
    if log is not None:
        try:
            log(msg)
        except Exception:
            pass


def _as_bool(value, default):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        s = value.strip().lower()
        if s in ("1", "true", "yes", "on", "ya"):
            return True
        if s in ("0", "false", "no", "off", "tidak"):
            return False
    return default


def _as_int(value, default, lo, hi):
    if isinstance(value, bool) or value is None:
        return default
    try:
        n = int(round(float(value)))
    except (TypeError, ValueError, OverflowError):
        return default
    return max(lo, min(hi, n))


def _as_point(value):
    if isinstance(value, (list, tuple)) and len(value) == 2:
        try:
            x, y = float(value[0]), float(value[1])
        except (TypeError, ValueError):
            return None
        if 0.0 <= x <= 1.0 and 0.0 <= y <= 1.0:
            return [round(x, 4), round(y, 4)]
    return None


def normalize_config(raw, log=None) -> dict:
    """Bersihkan config pengguna: hanya kunci dikenal, tipe & rentang dijaga."""
    raw = raw if isinstance(raw, dict) else {}
    cfg = {k: deepcopy(v) for k, v in DEFAULT_CONFIG.items()}

    for key in _BOOL_KEYS:
        if key in raw:
            cfg[key] = _as_bool(raw[key], cfg[key])

    for key, (lo, hi) in _INT_LIMITS.items():
        if key in raw:
            cfg[key] = _as_int(raw[key], cfg[key], lo, hi)

    if "match_threshold" in raw:
        try:
            t = float(raw["match_threshold"])
            if t != t:  # NaN
                raise ValueError
            cfg["match_threshold"] = round(max(0.40, min(0.99, t)), 3)
        except (TypeError, ValueError, OverflowError):
            _say(log, "config: match_threshold tidak valid, pakai default")

    if "target_processes" in raw:
        items = raw["target_processes"]
        if isinstance(items, str):
            items = [items]
        clean = []
        if isinstance(items, list):
            for item in items[:8]:
                if isinstance(item, str):
                    name = os.path.basename(item.strip().replace("\\", "/")).lower()
                    if name and len(name) <= 64:
                        clean.append(name)
        cfg["target_processes"] = clean or list(DEFAULT_CONFIG["target_processes"])

    if "inventory_command" in raw:
        cmd = raw["inventory_command"]
        if isinstance(cmd, str) and _CMD_RE.fullmatch(cmd.strip()):
            cfg["inventory_command"] = cmd.strip()
        else:
            _say(
                log,
                "config: inventory_command hanya boleh huruf/angka/spasi/underscore (maks 24), pakai 'i'",
            )

    for key in ("hotkey_toggle", "hotkey_quit"):
        if key in raw:
            hk = raw[key]
            if isinstance(hk, str) and _HOTKEY_RE.fullmatch(hk.strip()):
                cfg[key] = hk.strip().upper()
            else:
                _say(
                    log,
                    "config: %s tidak valid, pakai default %s"
                    % (key, DEFAULT_CONFIG[key]),
                )

    label = raw.get("bait_label", cfg["bait_label"])
    label = label.strip() if isinstance(label, str) else ""
    if not _LABEL_RE.fullmatch(label):
        _say(log, "config: bait_label tidak valid, pakai 'Cacing'")
        label = "Cacing"
    if not (asset_dir() / ("bait_%s.png" % label.lower())).is_file():
        _say(log, "config: template umpan '%s' tidak ada, pakai 'Cacing'" % label)
        label = "Cacing"
    cfg["bait_label"] = label

    pool_raw = raw.get("key_pool", cfg["key_pool"])
    if isinstance(pool_raw, str):
        pool_raw = [pool_raw]
    pool = []
    if isinstance(pool_raw, list):
        for item in pool_raw[:8]:
            if not isinstance(item, str):
                continue
            nm = item.strip().upper()
            if (
                nm
                and nm not in pool
                and (asset_dir() / ("key_%s.png" % nm.lower())).is_file()
            ):
                pool.append(nm)
    if not pool:
        _say(log, "config: key_pool tidak valid, pakai default N/Y/ALT")
        pool = list(DEFAULT_CONFIG["key_pool"])
    cfg["key_pool"] = pool

    cfg["bait_cell"] = _as_point(raw.get("bait_cell", cfg["bait_cell"]))
    cfg["use_button"] = _as_point(raw.get("use_button", cfg["use_button"]))

    if "widescreen" in raw:
        value = raw.get("widescreen")
        text = value.strip().lower() if isinstance(value, str) else value
        if isinstance(text, bool):
            text = "on" if text else "off"
        if isinstance(text, str) and text in _WIDESCREEN_VALUES:
            cfg["widescreen"] = text
        else:
            _say(log, "config: widescreen tidak valid, pakai 'auto'")
            cfg["widescreen"] = "auto"

    if "input_mode" in raw:
        value = raw.get("input_mode")
        text = value.strip().lower() if isinstance(value, str) else ""
        if text == "scan":
            # Nilai default lama: scancode-only diabaikan game. Migrasi ke vk.
            _say(log, "config: input_mode 'scan' legacy -> pakai 'vk'")
        elif text not in _INPUT_MODES:
            _say(log, "config: input_mode tidak valid, pakai 'vk'")
        cfg["input_mode"] = "vk"

    if "calibration_profiles" in raw:
        profiles = raw.get("calibration_profiles")
        if not isinstance(profiles, dict):
            _say(log, "config: calibration_profiles harus objek, pakai {}")
            cfg["calibration_profiles"] = {}
        else:
            cfg["calibration_profiles"] = clean_profiles(profiles, log)
    return cfg


def load_config(path=None, log=None) -> dict:
    """Baca config dari path (default: config_path()); buat default bila belum ada."""
    p = Path(path) if path is not None else config_path()
    raw = {}
    existed = p.is_file()
    if existed:
        try:
            with p.open("r", encoding="utf-8") as fh:
                data = json.load(fh)
            if not isinstance(data, dict):
                raise ValueError("isi harus objek JSON")
            raw = data
        except Exception as exc:
            _say(log, "config %s tidak valid (%s), pakai default" % (p, exc))
    cfg = normalize_config(raw, log=log)
    if not existed:
        try:
            save_config(cfg, p)
            _say(log, "config default ditulis ke %s" % p)
        except Exception as exc:
            _say(log, "tidak bisa menulis config ke %s (%s)" % (p, exc))
    return cfg


def save_config(cfg: dict, path=None) -> Path:
    p = Path(path) if path is not None else config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(cfg, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp, p)
    return p
