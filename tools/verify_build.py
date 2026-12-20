from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path


root = Path(__file__).resolve().parent.parent
parser = argparse.ArgumentParser()
parser.add_argument(
    "--executable", type=Path, default=root / "gta-script-hub.exe"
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

    version_text = (root / "launcher" / "version.py").read_text(encoding="utf-8")
    version_match = re.search(
        r'(?m)^APP_VERSION\s*=\s*["\']([^"\'\s]+)["\']\s*$', version_text
    )
    if not version_match:
        raise SystemExit(
            "launcher/version.py must define APP_VERSION as SemVer X.Y.Z or X.Y.Z-prerelease, "
            f"got {version_text!r}."
        )
    app_version = version_match.group(1)
    if not re.fullmatch(
        r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
        r"(?:-(?:0|[1-9][0-9]*|[0-9A-Za-z-]*[A-Za-z-][0-9A-Za-z-]*)"
        r"(?:\.(?:0|[1-9][0-9]*|[0-9A-Za-z-]*[A-Za-z-][0-9A-Za-z-]*))*)?"
        r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?",
        app_version,
    ):
        raise SystemExit(f"launcher/version.py has invalid APP_VERSION {app_version!r}.")
    base_version = app_version.split("-", 1)[0].split("+", 1)[0]
    major, minor, build = base_version.split(".")
    expected = f"{major}.{minor}.{build}.0"

    from PyInstaller.utils.win32.versioninfo import read_version_info_from_executable

    info = read_version_info_from_executable(str(exe))
    if info is None:
        raise SystemExit(f"EXE has no PE version resource: {exe}.")
    found: dict[str, str] = {}
    for kid in info.kids:
        if type(kid).__name__ != "StringFileInfo":
            continue
        for table in kid.kids:
            for entry in table.kids:
                found[entry.name] = entry.val
    expected_strings = {
        "CompanyName": "LukizCookiez",
        "FileDescription": "GTA Script Hub",
        "FileVersion": expected,
        "OriginalFilename": "gta-script-hub.exe",
        "ProductName": "GTA Script Hub",
        "ProductVersion": expected,
    }
    mismatches = [
        f"{name}: expected {value!r}, got {found.get(name)!r}"
        for name, value in expected_strings.items()
        if found.get(name) != value
    ]
    if "LukizCookiez" not in found.get("LegalCopyright", ""):
        mismatches.append(
            f"LegalCopyright: expected copyright containing 'LukizCookiez', "
            f"got {found.get('LegalCopyright')!r}"
        )
    if mismatches:
        raise SystemExit("EXE version metadata mismatch: " + "; ".join(mismatches))
    print(
        f"PASS: EXE carries PE version resource {expected} "
        f"(company: {found['CompanyName']}, product: {found['ProductName']})."
    )
