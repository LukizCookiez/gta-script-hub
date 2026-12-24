from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import tempfile
from collections.abc import Iterable
from pathlib import Path


root = Path(__file__).resolve().parent.parent

ALLOWED_DATA = frozenset({"config.json", "autofish-config.json", "scripts.json"})
ALLOWED_WEB = frozenset(
    {
        "index.html",
        "styles.css",
        "app.js",
        "lucide.min.js",
        "command-hub.svg",
        "LUCIDE-LICENSE.txt",
    }
)
ALLOWED_SCRIPTS = frozenset({"auto_fish.py", "auto_mine.py", "standalone_template.py"})
ALLOWED_AUTOMINE_ASSETS = frozenset(
    {
        "close.png",
        "prompt_mine.png",
        "prompt_smelt.png",
        "radar.png",
        "rock.png",
        "scanner.png",
        "smelter.png",
        "success.png",
    }
)
ALLOWED_AUTOFISH_ASSETS = frozenset(
    {
        "bait_cacing.png",
        "bar_memancing.png",
        "bar_menggigit.png",
        "inv_gunakan.png",
        "inv_title.png",
        "key_alt.png",
        "key_n.png",
        "key_y.png",
    }
)
FORBIDDEN_RUNTIME_FILES = frozenset(
    {"profiles.json", "launcher.log", "update-preferences.json"}
)
FORBIDDEN_RUNTIME_PARTS = frozenset({"profiles", "debug", "artifacts", "runs", "exports"})


def bundled_path_violations(names: Iterable[str]) -> list[str]:
    """Return bundled archive paths that must never ship to users."""
    violations: set[str] = set()
    for raw in names:
        name = raw.replace("\\", "/")
        lowered = name.lower()
        parts = lowered.split("/")
        base = parts[-1]
        if (
            base in FORBIDDEN_RUNTIME_FILES
            or base.startswith("launcher.log.")
            or base == ".env"
            or base.startswith(".env.")
        ):
            violations.add(f"runtime/private file bundled: {name}")
        if any(part in FORBIDDEN_RUNTIME_PARTS for part in parts):
            violations.add(f"runtime/private path bundled: {name}")
        if name.startswith("data/"):
            if name[len("data/") :] not in ALLOWED_DATA:
                violations.add(f"unexpected data file bundled: {name}")
        elif name.startswith("web/"):
            if name[len("web/") :] not in ALLOWED_WEB:
                violations.add(f"unexpected web file bundled: {name}")
        elif name.startswith("scripts/"):
            if name[len("scripts/") :] not in ALLOWED_SCRIPTS:
                violations.add(f"unexpected script bundled: {name}")
        elif name.startswith("assets/autofish/"):
            if name[len("assets/autofish/") :] not in ALLOWED_AUTOFISH_ASSETS:
                violations.add(f"unexpected autofish asset bundled: {name}")
        elif name.startswith("assets/automine/"):
            if name[len("assets/automine/") :] not in ALLOWED_AUTOMINE_ASSETS:
                violations.add(f"unexpected automine asset bundled: {name}")
    return sorted(violations)


def verify_bundle(exe: Path) -> None:
    from PyInstaller.archive.readers import CArchiveReader

    reader = CArchiveReader(str(exe))
    entries = {name.replace("\\", "/"): name for name in reader.toc}
    violations = bundled_path_violations(entries)
    if violations:
        raise SystemExit(
            "Bundle contains private or unexpected files: " + "; ".join(violations)
        )
    required = {
        *(f"data/{name}" for name in ALLOWED_DATA),
        *(f"web/{name}" for name in ALLOWED_WEB),
        *(f"scripts/{name}" for name in ALLOWED_SCRIPTS),
        *(f"assets/autofish/{name}" for name in ALLOWED_AUTOFISH_ASSETS),
        *(f"assets/automine/{name}" for name in ALLOWED_AUTOMINE_ASSETS),
    }
    missing = sorted(required - set(entries))
    if missing:
        raise SystemExit("Bundle is missing required resources: " + ", ".join(missing))

    def load_json(name: str) -> object:
        return json.loads(reader.extract(entries[name]).decode("utf-8"))

    scripts = load_json("data/scripts.json")
    if not isinstance(scripts, list) or not scripts:
        raise SystemExit("Bundled data/scripts.json must be a non-empty list.")
    for entry in scripts:
        if (
            not isinstance(entry, dict)
            or entry.get("custom") is not False
            or entry.get("demo") is not False
            or entry.get("path") not in ALLOWED_SCRIPTS
        ):
            raise SystemExit(
                f"Bundled data/scripts.json contains a non-bundled script: {entry!r}"
            )

    autofish = load_json("data/autofish-config.json")
    if not isinstance(autofish, dict) or autofish.get("calibration_profiles") != {}:
        raise SystemExit(
            "Bundled data/autofish-config.json must not contain calibration profiles."
        )
    if set(autofish) & {"profiles", "username", "server", "role"}:
        raise SystemExit("Bundled data/autofish-config.json contains profile fields.")

    config = load_json("data/config.json")
    if not isinstance(config, dict):
        raise SystemExit("Bundled data/config.json must be an object.")
    if config.get("favorite_scripts") != [] or config.get("script_auto_restart", {}) != {}:
        raise SystemExit("Bundled data/config.json contains profile presets.")
    autofish_section = config.get("autofish")
    if isinstance(autofish_section, dict) and autofish_section.get(
        "calibration_profiles"
    ) != {}:
        raise SystemExit("Bundled data/config.json contains calibration profiles.")
    if set(config) & {"profiles", "username", "server", "role"}:
        raise SystemExit("Bundled data/config.json contains profile fields.")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--executable", type=Path, default=root / "gta-script-hub.exe"
    )
    args = parser.parse_args()
    exe = args.executable.resolve()
    verify_bundle(exe)
    mutable_names = ("profiles.json", "profiles", "launcher.log", "runs")
    adjacent_before = {
        name: (exe.parent / name).exists() for name in mutable_names
    }
    with tempfile.TemporaryDirectory(prefix="hub-build-") as directory:
        data_root = Path(directory) / "data"
        report_path = Path(directory) / "report.json"
        env = {
            **os.environ,
            "GTA_SCRIPT_HUB_DATA_DIR": str(data_root),
        }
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
        if Path(report.get("data_dir", "")).resolve() != data_root.resolve():
            raise SystemExit(
                f"Smoke test wrote outside isolated data directory: {report.get('data_dir')!r}"
            )
        profiles_path = data_root / "profiles.json"
        if not profiles_path.is_file():
            raise SystemExit("Fresh install did not create profiles.json in user data.")
        profiles = json.loads(profiles_path.read_text(encoding="utf-8"))
        stored = profiles.get("profiles") if isinstance(profiles, dict) else None
        if (
            not isinstance(stored, list)
            or len(stored) != 1
            or not str(stored[0].get("username", "")).startswith("Smoke-")
        ):
            raise SystemExit(
                f"Fresh install seeded unexpected profiles: {profiles!r}"
            )
    for name in mutable_names:
        if not adjacent_before[name] and (exe.parent / name).exists():
            raise SystemExit(
                f"Fresh launch wrote mutable data next to executable: {name}"
            )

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
    print("PASS: bundle contains only allowlisted generic data and resources; fresh launch is isolated.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
