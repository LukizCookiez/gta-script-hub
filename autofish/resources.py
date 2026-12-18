from __future__ import annotations

import shutil
from pathlib import Path

from .paths import bundle_dir


def prepare_assets(data_root: Path) -> Path:
    """Seed editable copies once; updates never replace a user's calibrated templates."""
    target = data_root / "assets" / "autofish"
    target.mkdir(parents=True, exist_ok=True)
    for source in (bundle_dir() / "assets" / "autofish").glob("*.png"):
        destination = target / source.name
        if not destination.exists():
            shutil.copyfile(source, destination)
    return target
