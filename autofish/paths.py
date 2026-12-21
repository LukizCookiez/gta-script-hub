"""Lokasi file yang konsisten untuk mode source maupun .exe (PyInstaller)."""

from __future__ import annotations

import sys
import os
from pathlib import Path


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_dir() -> Path:
    """Folder aplikasi: folder .exe saat frozen, folder proyek saat source."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def bundle_dir() -> Path:
    """Folder read-only bawaan; saat frozen berisi hasil ekstrak _MEIPASS (assets)."""
    from launcher.paths import resource_dir

    return resource_dir()


def asset_dir() -> Path:
    override = os.environ.get("GTA_HUB_ASSET_DIR")
    return (
        Path(override).resolve() if override else bundle_dir() / "assets" / "autofish"
    )


def config_path() -> Path:
    """Worker reads its immutable snapshot; standalone calls use per-user config."""
    snapshot = os.environ.get("GTA_HUB_CONFIG")
    if snapshot:
        return Path(snapshot).resolve()
    from launcher.paths import ensure_user_file

    return ensure_user_file("autofish-config.json")


def debug_dir() -> Path:
    override = os.environ.get("GTA_HUB_DEBUG_DIR")
    if override:
        folder = Path(override).resolve()
    else:
        from launcher.paths import data_dir

        folder = data_dir() / "debug" / "autofish"
    folder.mkdir(parents=True, exist_ok=True)
    return folder
