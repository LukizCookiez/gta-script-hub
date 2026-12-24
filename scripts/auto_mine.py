import sys
from pathlib import Path

if not getattr(sys, "frozen", False):
    root = str(Path(__file__).resolve().parents[1])
    if root not in sys.path:
        sys.path.insert(0, root)

from automine.hub import main


if __name__ == "__main__":
    raise SystemExit(main())
