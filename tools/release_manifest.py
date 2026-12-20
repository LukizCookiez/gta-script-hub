from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
VERSION_PATTERN = (
    r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
    r"(?:-(?:0|[1-9][0-9]*|[0-9A-Za-z-]*[A-Za-z-][0-9A-Za-z-]*)"
    r"(?:\.(?:0|[1-9][0-9]*|[0-9A-Za-z-]*[A-Za-z-][0-9A-Za-z-]*))*)?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
)
SHA256_PATTERN = re.compile(r"[0-9a-f]{64}\Z")
TIMESTAMP_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z")
MAX_RELEASE_NOTE_LENGTH = 200
MAX_RELEASE_NOTES = 50
UPDATE_MANIFEST_FIELDS = {
    "version",
    "required",
    "release_notes",
    "download_url",
    "sha256",
    "published_at",
}
REQUIRED_MARKER_PATTERN = re.compile(
    r"<!--\s*required\s*:\s*(?P<comment>true|false)\s*-->"
    r"|^[ \t]*(?:##[ \t]+[^\n]*?[ \t]+)?(?:required-update|required)\s*:\s*(?P<line>true|false)[ \t]*$"
    r"|\[required(?:\s*[:=]\s*(?P<bracket>true|false))?\]",
    re.IGNORECASE | re.MULTILINE,
)


def installer_name(version: str) -> str:
    if not re.fullmatch(VERSION_PATTERN, version) or len(version) > 128:
        raise ValueError("Version must be a canonical SemVer X.Y.Z or X.Y.Z-prerelease string.")
    return f"GTA-Script-Hub-Setup-{version}.exe"


def download_url(version: str) -> str:
    installer = installer_name(version)
    return f"https://github.com/LukizCookiez/gta-script-hub/releases/download/v{version}/{installer}"


def validate_tag(tag: str, version_file: Path) -> str:
    if not re.fullmatch(f"v{VERSION_PATTERN}", tag) or len(tag) > 129:
        raise ValueError("Release tag must be vX.Y.Z or vX.Y.Z-prerelease.")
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


def _checksum_text_path(asset_dir: Path) -> Path:
    path = asset_dir / "SHA256SUMS.txt"
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError(f"Checksum manifest must be a regular file, without a symlink: {path}")
    return path


def _update_manifest_path(asset_dir: Path) -> Path:
    path = asset_dir / "update-manifest.json"
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError(f"update-manifest.json must be a regular file, without a symlink: {path}")
    return path


def _sha256(asset: Path) -> str:
    with asset.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _checksum_line(asset: Path) -> str:
    return f"{_sha256(asset)}  {asset.name}\n"


def write_manifest(asset_dir: Path, version: str) -> Path:
    asset = _asset_path(asset_dir, version)
    manifest = _manifest_path(asset_dir)
    checksum_text_path = _checksum_text_path(asset_dir)
    checksum = _checksum_line(asset)
    manifest.write_text(checksum, encoding="ascii", newline="\n")
    checksum_text_path.write_text(checksum, encoding="ascii", newline="\n")
    return manifest


def verify_manifest(asset_dir: Path, version: str) -> Path:
    asset = _asset_path(asset_dir, version)
    manifest = _manifest_path(asset_dir)
    if not manifest.is_file():
        raise ValueError(f"Checksum manifest is missing: {manifest}")
    if manifest.read_text(encoding="ascii") != _checksum_line(asset):
        raise ValueError("SHA256SUMS does not match the installer filename and SHA-256.")
    checksum_text_path = _checksum_text_path(asset_dir)
    if checksum_text_path.is_file() and checksum_text_path.read_bytes() != manifest.read_bytes():
        raise ValueError("SHA256SUMS.txt does not match SHA256SUMS.")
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


def _changelog_text(changelog: Path | str) -> str:
    if isinstance(changelog, Path):
        return changelog.read_text(encoding="utf-8")
    if hasattr(changelog, "read_text"):
        return changelog.read_text(encoding="utf-8")
    return str(changelog)


def _section_matches(changelog: Path | str, version: str) -> list[re.Match[str]]:
    installer_name(version)
    pattern = (
        rf"^(?P<heading>##[ \t]+v?{re.escape(version)}(?=[ \t:]|$)[^\n]*)\n"
        r"(?P<body>.*?)(?=^##[ \t]+|\Z)"
    )
    return list(re.finditer(pattern, _changelog_text(changelog), re.M | re.S))


def _select_section(changelog: Path | str, version: str) -> re.Match[str]:
    matches = _section_matches(changelog, version)
    if len(matches) != 1:
        raise ValueError(f"CHANGELOG must contain one section for v{version}.")
    return matches[0]


def release_notes(changelog: Path, version: str) -> str:
    match = _select_section(changelog, version)
    if not match["body"].strip():
        raise ValueError(f"CHANGELOG must contain one nonempty section for v{version}.")
    return match["body"].strip() + "\n"


def parse_changelog_section(changelog: Path | str, version: str) -> tuple[list[str], bool]:
    match = _select_section(changelog, version)
    heading = match["heading"]
    body = match["body"]
    bullets: list[str] = []
    for line in body.splitlines():
        if not line.startswith(("- ", "* ")):
            continue
        text = line[2:].strip()
        if not text:
            continue
        bullets.append(text[:MAX_RELEASE_NOTE_LENGTH])
        if len(bullets) >= MAX_RELEASE_NOTES:
            break
    required_values: list[bool] = []
    for marker in REQUIRED_MARKER_PATTERN.finditer(f"{heading}\n{body}"):
        raw = marker.group("comment") or marker.group("line") or marker.group("bracket")
        required_values.append(True if raw is None else raw.lower() == "true")
    required = required_values[-1] if required_values else False
    return bullets, required


def _validate_release_notes(notes: object) -> list[str]:
    if not isinstance(notes, list):
        raise ValueError("release_notes must be a list of strings.")
    if len(notes) > MAX_RELEASE_NOTES:
        raise ValueError(f"release_notes must contain at most {MAX_RELEASE_NOTES} items.")
    cleaned: list[str] = []
    for note in notes:
        if not isinstance(note, str) or not note.strip():
            raise ValueError("release_notes must contain only nonempty strings.")
        text = note.strip()
        if len(text) > MAX_RELEASE_NOTE_LENGTH:
            raise ValueError(
                f"Each release note must be at most {MAX_RELEASE_NOTE_LENGTH} characters."
            )
        cleaned.append(text)
    return cleaned


def _validate_published_at(value: object) -> str:
    if not isinstance(value, str) or not TIMESTAMP_PATTERN.fullmatch(value):
        raise ValueError("published_at must use the UTC format YYYY-MM-DDTHH:MM:SSZ.")
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError as exc:
        raise ValueError("published_at must be a valid UTC timestamp.") from exc
    return value


def write_update_manifest(
    asset_dir: Path,
    version: str,
    *,
    changelog: Path | str | None = None,
    required: bool | None = None,
    release_notes: list[str] | None = None,
    published_at: str | None = None,
) -> Path:
    asset = _asset_path(asset_dir, version)
    parsed_notes: list[str] = []
    parsed_required = False
    if changelog is not None:
        parsed_notes, parsed_required = parse_changelog_section(changelog, version)
    if release_notes is None:
        notes = parsed_notes
    else:
        notes = _validate_release_notes(release_notes)
    if required is None:
        is_required = parsed_required
    else:
        if type(required) is not bool:
            raise ValueError("required must be a boolean.")
        is_required = required
    if published_at is None:
        timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    else:
        timestamp = _validate_published_at(published_at)
    path = _update_manifest_path(asset_dir)
    manifest = {
        "version": version,
        "required": is_required,
        "release_notes": notes,
        "download_url": download_url(version),
        "sha256": _sha256(asset),
        "published_at": timestamp,
    }
    path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return path


def verify_update_manifest(asset_dir: Path, version: str) -> Path:
    asset = _asset_path(asset_dir, version)
    path = _update_manifest_path(asset_dir)
    if not path.is_file():
        raise ValueError(f"update-manifest.json is missing: {path}")
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"update-manifest.json is not valid UTF-8 JSON: {path}") from exc
    if not isinstance(manifest, dict):
        raise ValueError("update-manifest.json must contain a JSON object.")
    if set(manifest) != UPDATE_MANIFEST_FIELDS:
        raise ValueError("update-manifest.json must contain exactly the required fields.")
    if manifest["version"] != version:
        raise ValueError(
            f"update-manifest.json version {manifest['version']!r} does not match {version}."
        )
    if type(manifest["required"]) is not bool:
        raise ValueError("update-manifest.json required must be a boolean.")
    _validate_release_notes(manifest["release_notes"])
    if manifest["download_url"] != download_url(version):
        raise ValueError("update-manifest.json download_url does not match the release asset URL.")
    sha256 = manifest["sha256"]
    if not isinstance(sha256, str) or not SHA256_PATTERN.fullmatch(sha256):
        raise ValueError("update-manifest.json sha256 must be a lowercase SHA-256 hex digest.")
    if sha256 != _sha256(asset):
        raise ValueError("update-manifest.json sha256 does not match the installer.")
    _validate_published_at(manifest["published_at"])
    checksum = asset_dir / "SHA256SUMS"
    if checksum.exists() or checksum.is_symlink():
        verify_manifest(asset_dir, version)
    return path


def _changelog_has_section(changelog: Path, version: str) -> bool:
    if not changelog.is_file():
        return False
    matches = _section_matches(changelog, version)
    if len(matches) > 1:
        raise ValueError(f"CHANGELOG must contain one section for v{version}.")
    return len(matches) == 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate release versions and installer checksums.")
    parser.add_argument(
        "command",
        choices=("check-version", "generate", "verify", "notes", "update-manifest"),
    )
    parser.add_argument("--tag", required=True)
    parser.add_argument("--version-file", type=Path, default=ROOT / "launcher" / "version.py")
    parser.add_argument("--asset-dir", type=Path, default=ROOT / "artifacts" / "release")
    parser.add_argument("--changelog", type=Path, default=ROOT / "CHANGELOG.md")
    parser.add_argument("--output", type=Path, help="Output file for the notes command.")
    parser.add_argument("--published-at", help="Override the UTC timestamp for update-manifest.json.")
    parser.add_argument(
        "--require-update-manifest",
        action="store_true",
        help="Require update-manifest.json during the verify command.",
    )
    args = parser.parse_args(argv)
    try:
        version = validate_tag(args.tag, args.version_file)
        if args.command == "check-version":
            print(version)
        elif args.command == "generate":
            print(write_manifest(args.asset_dir, version))
            if _changelog_has_section(args.changelog, version):
                print(
                    write_update_manifest(
                        args.asset_dir,
                        version,
                        changelog=args.changelog,
                        published_at=args.published_at,
                    )
                )
        elif args.command == "verify":
            asset = verify_manifest(args.asset_dir, version)
            verify_build_info(args.asset_dir, version)
            manifest_path = args.asset_dir / "update-manifest.json"
            if args.require_update_manifest or manifest_path.exists() or manifest_path.is_symlink():
                verify_update_manifest(args.asset_dir, version)
            print(asset)
        elif args.command == "update-manifest":
            changelog = args.changelog if _changelog_has_section(args.changelog, version) else None
            print(
                write_update_manifest(
                    args.asset_dir,
                    version,
                    changelog=changelog,
                    published_at=args.published_at,
                )
            )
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
