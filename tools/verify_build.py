from __future__ import annotations

import json
import argparse
import os
import subprocess
import tempfile
from pathlib import Path


root = Path(__file__).resolve().parent.parent
parser = argparse.ArgumentParser()
parser.add_argument(
    "--executable", type=Path, default=root / "dist" / "gta-script-hub.exe"
)
args = parser.parse_args()
exe = args.executable.resolve()
with tempfile.TemporaryDirectory(prefix="hub-build-") as directory:
    report_path = Path(directory) / "report.json"
    env = {**os.environ, "GTA_SCRIPT_HUB_DATA_DIR": str(Path(directory) / "data")}
    process = subprocess.run(
        [str(exe), "--smoke-test", "--report", str(report_path)],
        env=env,
        cwd=directory,
        timeout=90,
    )
    if not report_path.exists():
        raise SystemExit(
            f"Build smoke test tidak menghasilkan report (exit {process.returncode})."
        )
    report = json.loads(report_path.read_text(encoding="utf-8"))
    evidence = root / "artifacts" / "build-smoke.json"
    evidence.parent.mkdir(exist_ok=True)
    evidence.write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if process.returncode != 0 or not report["ok"] or not report.get("autofish_ok"):
        raise SystemExit(1)
