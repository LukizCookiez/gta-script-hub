"""Auto Fishing untuk SA-MP (template matching tanpa OCR)."""

from __future__ import annotations

__version__ = "3.0.0"

from .config import DEFAULT_CONFIG, load_config, save_config
from .paths import app_dir, asset_dir, bundle_dir, config_path, is_frozen

_LAZY_BOT = ("Bot", "RunResult")
_LAZY_ENGINE = ("run_fishing", "run_inventory", "run_minigame", "run_replay")
_LAZY = _LAZY_BOT + _LAZY_ENGINE

__all__ = [
    "__version__",
    "DEFAULT_CONFIG",
    "load_config",
    "save_config",
    "app_dir",
    "asset_dir",
    "bundle_dir",
    "config_path",
    "is_frozen",
    *_LAZY,
]


def __getattr__(name):
    # bot mengimpor cv2/numpy; jangan bebani startup GUI sebelum benar-benar dipakai.
    if name in _LAZY_BOT:
        from . import bot

        return getattr(bot, name)
    if name in _LAZY_ENGINE:
        from . import engine

        return getattr(engine, name)
    raise AttributeError("module %r tidak punya atribut %r" % (__name__, name))
