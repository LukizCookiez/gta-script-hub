from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
VERSION_PATTERN = r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
SHA256_PATTERN = re.compile(r"[0-9a-f]{64}\Z")


def installer_name(version: str) -> str:
    if not re.fullmatch(VERSION_PATTERN, version):
        raise ValueError("Version must be a canonical numeric X.Y.Z string.")
    return f"GTA-Script-Hub-Setup-{version}.exe"


def validate_tag(tag: str, version_file: Path) -> str:
    if not re.fullmatch(f"v{VERSION_PATTERN}", tag):
        raise ValueError("Release tag must be vX.Y.Z with numeric version components.")
    try:
        tree = ast.parse(version_file.read_text(encoding="utf-8"))
    except SyntaxError as exc:
        raise ValueError(f"Invalid version source: {version_file}") from exc
    assignments = [
        node for node in tree.body
        if isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id == "APP_VERSION"
    ]
    stores = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.Name)
        and node.id == "APP_VERSION"
        and isinstance(node.ctx, ast.Store)
    ]
    if len(assignments) != 1 or len(stores) != 1:
        raise ValueError("Version source must assign APP_VERSION exactly once at module scope.")
    value = assignments[0].value
    if not isinstance(value, ast.Constant) or not isinstance(value.value, str):
        raise ValueError("APP_VERSION must be a literal string.")
    version = value.value
    installer_name(version)
    if tag != f"v{version}":
        raise ValueError(f"Tag {tag} does not match APP_VERSION {version}.")
    return version


def _asset_path(asset_dir: Path, version: str) -> Path:
    asset = asset_dir / installer_name(version)
    if asset_dir.is_symlink() or not asset_dir.is_dir():
        raise ValueError(f"Release directory must be an existing directory: {asset_dir}")
    if asset.is_symlink() or not asset.is_file() or asset.stat().st_size == 0:
        raise ValueError(f"Installer must be an existing, nonempty regular file, without a symlink: {asset}")
    return asset


def _manifest_path(asset_dir: Path) -> Path:
    manifest = asset_dir / "SHA256SUMS"
    if manifest.is_symlink() or (manifest.exists() and not manifest.is_file()):
        raise ValueError(f"Checksum manifest must be a regular file, without a symlink: {manifest}")
    return manifest


def _sha256(asset: Path) -> str:
    with asset.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _checksum_line(asset: Path) -> str:
    return f"{_sha256(asset)}  {asset.name}\n"


def write_manifest(asset_dir: Path, version: str) -> Path:
    asset = _asset_path(asset_dir, version)
    manifest = _manifest_path(asset_dir)
    manifest.write_text(_checksum_line(asset), encoding="ascii", newline="\n")
    return manifest


def verify_manifest(asset_dir: Path, version: str) -> Path:
    asset = _asset_path(asset_dir, version)
    manifest = _manifest_path(asset_dir)
    if not manifest.is_file():
        raise ValueError(f"Checksum manifest is missing: {manifest}")
    if manifest.read_text(encoding="ascii") != _checksum_line(asset):
        raise ValueError("SHA256SUMS does not match the installer filename and SHA-256.")
    return asset


def verify_build_info(asset_dir: Path, version: str) -> Path:
    asset = _asset_path(asset_dir, version)
    path = asset_dir / "build-info.json"
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError(f"build-info.json must be a regular file, without a symlink: {path}")
    if not path.is_file():
        raise ValueError(f"build-info.json is missing: {path}")
    try:
        info = json.loads(path.read_text(encoding="utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"build-info.json is not valid UTF-8 JSON: {path}") from exc
    if not isinstance(info, dict):
        raise ValueError("build-info.json must contain a JSON object.")
    if info.get("app_version") != version:
        raise ValueError(
            f"build-info.json app_version {info.get('app_version')!r} does not match {version}."
        )
    if info.get("installer_sha256") != _sha256(asset):
        raise ValueError("build-info.json installer_sha256 does not match the installer.")
    for field in ("app_executable_sha256", "webview2_bootstrapper_sha256"):
        value = info.get(field)
        if not isinstance(value, str) or not SHA256_PATTERN.fullmatch(value):
            raise ValueError(
                f"build-info.json {field} must be a lowercase SHA-256 hex digest."
            )
    if info.get("app_smoke_verified") is not True or info.get("app_smoke_version") != version:
        raise ValueError(
            "build-info.json must record a successful frozen smoke test for APP_VERSION."
        )
    if not isinstance(info.get("app_build_performed"), bool):
        raise ValueError("build-info.json app_build_performed must be a boolean.")
    status = info.get("app_signature_status")
    app_signature = info.get("app_signature")
    installer_signature = info.get("installer_signature")
    if status == "Signed":
        if app_signature != "Valid" or installer_signature != "Valid":
            raise ValueError(
                "build-info.json claims signed artifacts without Valid Authenticode "
                "status for both executable and installer."
            )
    elif status == "Unsigned":
        if app_signature not in {"NotSigned", "Valid"} or installer_signature != "NotSigned":
            raise ValueError("build-info.json unsigned build has inconsistent Authenticode status.")
    else:
        raise ValueError(
            f"build-info.json has an unrecognized app_signature_status: {status!r}."
        )
    if info.get("webview2_publisher") != "Microsoft Corporation":
        raise ValueError(
            "build-info.json webview2_publisher must be Microsoft Corporation."
        )
    compiler_version = info.get("compiler_version")
    if not isinstance(compiler_version, str) or not compiler_version.strip():
        raise ValueError("build-info.json compiler_version must be a nonempty string.")
    return path


def release_notes(changelog: Path, version: str) -> str:
    installer_name(version)
    pattern = (
        rf"^##[ \t]+v?{re.escape(version)}(?=[ \t:]|$)[^\n]*\n"
        r"(?P<body>.*?)(?=^##[ \t]+|\Z)"
    )
    matches = list(re.finditer(pattern, changelog.read_text(encoding="utf-8"), re.M | re.S))
    if len(matches) != 1 or not matches[0]["body"].strip():
        raise ValueError(f"CHANGELOG must contain one nonempty section for v{version}.")
    return matches[0]["body"].strip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate release versions and installer checksums.")
    parser.add_argument("command", choices=("check-version", "generate", "verify", "notes"))
    parser.add_argument("--tag", required=True)
    parser.add_argument("--version-file", type=Path, default=ROOT / "launcher" / "version.py")
    parser.add_argument("--asset-dir", type=Path, default=ROOT / "artifacts" / "release")
    parser.add_argument("--changelog", type=Path, default=ROOT / "CHANGELOG.md")
    parser.add_argument("--output", type=Path, help="Output file for the notes command.")
    args = parser.parse_args(argv)
    try:
        version = validate_tag(args.tag, args.version_file)
        if args.command == "check-version":
            print(version)
        elif args.command == "generate":
            print(write_manifest(args.asset_dir, version))
        elif args.command == "verify":
            asset = verify_manifest(args.asset_dir, version)
            verify_build_info(args.asset_dir, version)
            print(asset)
        else:
            notes = release_notes(args.changelog, version)
            if args.output:
                args.output.write_text(notes, encoding="utf-8", newline="\n")
            else:
                print(notes, end="")
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Release validation failed: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
