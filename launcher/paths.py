from __future__ import annotations

import os
import sys
from pathlib import Path


APP_NAME = "gta-script-hub"


def resource_dir() -> Path:
    """Return bundled read-only resources in development and frozen builds."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    """Keep mutable user data outside the bundled executable."""
    override = os.environ.get("GTA_SCRIPT_HUB_DATA_DIR", "").strip()
    if override:
        root = Path(override).expanduser()
    elif os.name == "nt":
        root = Path(os.environ.get("APPDATA") or Path.home()) / APP_NAME
    else:
        root = Path.home() / ".config" / APP_NAME
    root.mkdir(parents=True, exist_ok=True)
    return root


def bundled_path(*parts: str) -> Path:
    return resource_dir().joinpath(*parts)


def user_path(*parts: str) -> Path:
    return data_dir().joinpath(*parts)


def ensure_user_file(name: str) -> Path:
    target = user_path(name)
    if not target.exists():
        source = bundled_path("data", name)
        if source.exists():
            tmp = target.with_name(target.name + ".tmp")
            tmp.write_bytes(source.read_bytes())
            os.replace(tmp, target)
    return target
