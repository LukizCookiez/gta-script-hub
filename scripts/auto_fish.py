import sys
from pathlib import Path

if not getattr(sys, "frozen", False):
    _root = str(Path(__file__).resolve().parent.parent)
    if _root not in sys.path:
        sys.path.insert(0, _root)

from autofish.hub import main


if __name__ == "__main__":
    raise SystemExit(main())
