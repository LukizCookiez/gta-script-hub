from __future__ import annotations

import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "tools" / "version_info.txt"
VERSION_RE = re.compile(
    r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
    r"(?:-(?:0|[1-9][0-9]*|[0-9A-Za-z-]*[A-Za-z-][0-9A-Za-z-]*)"
    r"(?:\.(?:0|[1-9][0-9]*|[0-9A-Za-z-]*[A-Za-z-][0-9A-Za-z-]*))*)?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
)


def read_app_version() -> str:
    version_text = (ROOT / "launcher" / "version.py").read_text(encoding="utf-8")
    match = re.search(r'^APP_VERSION\s*=\s*["\']([^"\'\s]+)["\']\s*$', version_text, re.M)
    if not match or not VERSION_RE.fullmatch(match.group(1)):
        raise SystemExit("launcher/version.py must define APP_VERSION as SemVer X.Y.Z or X.Y.Z-prerelease.")
    return match.group(1)


def numeric_version(version: str) -> str:
    base = version.split("-", 1)[0].split("+", 1)[0]
    if not re.fullmatch(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)", base):
        raise SystemExit(f"Invalid APP_VERSION: {version!r}.")
    return base


def version_tuple(version: str) -> tuple[int, int, int, int]:
    parts = numeric_version(version).split(".")
    return (int(parts[0]), int(parts[1]), int(parts[2]), 0)


def render_version_info(version: str) -> str:
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo,
        StringFileInfo,
        StringStruct,
        StringTable,
        VarFileInfo,
        VarStruct,
        VSVersionInfo,
    )

    filevers = version_tuple(version)
    prodvers = version_tuple(version)
    dotted = f"{numeric_version(version)}.0"

    ffi = FixedFileInfo(filevers=filevers, prodvers=prodvers)
    strings = [
        StringStruct("CompanyName", "LukizCookiez"),
        StringStruct("FileDescription", "GTA Script Hub"),
        StringStruct("FileVersion", dotted),
        StringStruct("InternalName", "gta-script-hub"),
        StringStruct("LegalCopyright", "Copyright (c) 2026 LukizCookiez"),
        StringStruct("OriginalFilename", "gta-script-hub.exe"),
        StringStruct("ProductVersion", dotted),
        StringStruct("ProductName", "GTA Script Hub"),
    ]
    string_table = StringTable(name="040904B0", kids=strings)
    string_info = StringFileInfo(kids=[string_table])
    var = VarStruct(name="Translation", kids=[1033, 1200])
    var_info = VarFileInfo(kids=[var])

    info = VSVersionInfo(ffi=ffi, kids=[string_info, var_info])
    return str(info)


def main() -> None:
    version = read_app_version()
    OUTPUT.write_text(render_version_info(version), encoding="utf-8")
    print(f"Wrote {OUTPUT} (version {version}.0).")


if __name__ == "__main__":
    main()
