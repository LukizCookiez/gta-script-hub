from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from tools.release_manifest import (
    installer_name,
    release_notes,
    validate_tag,
    verify_build_info,
    verify_manifest,
    write_manifest,
)


def write_build_info(directory, asset, version="1.2.3", **overrides):
    info = {
        "app_version": version,
        "app_build_performed": False,
        "app_smoke_verified": True,
        "app_smoke_version": version,
        "app_executable_sha256": "a" * 64,
        "installer_sha256": hashlib.sha256(asset.read_bytes()).hexdigest(),
        "app_signature_status": "Unsigned",
        "app_signature": "NotSigned",
        "installer_signature": "NotSigned",
        "webview2_bootstrapper_sha256": "b" * 64,
        "webview2_publisher": "Microsoft Corporation",
        "compiler_version": "Inno Setup 6.7.4",
    }
    info.update(overrides)
    path = directory / "build-info.json"
    path.write_text(json.dumps(info), encoding="utf-8")
    return path


@pytest.fixture
def release(tmp_path):
    version_file = tmp_path / "version.py"
    version_file.write_text('APP_VERSION = "1.2.3"\n', encoding="utf-8")
    asset = tmp_path / "GTA-Script-Hub-Setup-1.2.3.exe"
    asset.write_bytes(b"MZ installer fixture\x00\xff")
    write_build_info(tmp_path, asset)
    return tmp_path, version_file, asset


@pytest.mark.parametrize("version", ["0.0.0", "1.2.3", "12.345.6789"])
def test_numeric_version_asset_name(version):
    assert installer_name(version) == f"GTA-Script-Hub-Setup-{version}.exe"


@pytest.mark.parametrize(
    "version",
    ["v1.2.3", "1.2", "1.2.3.4", "01.2.3", "1.02.3", "1.2.-3",
     "1.2.3-beta", "1.2.3\n", "../1.2.3", "1.2.3/evil.exe", "١.٢.٣"],
)
def test_reject_unsafe_or_noncanonical_version(version):
    with pytest.raises(ValueError):
        installer_name(version)


def test_tag_must_match_source_version(release):
    _, version_file, _ = release
    assert validate_tag("v1.2.3", version_file) == "1.2.3"
    for tag in ("1.2.3", "v1.2.4", "v01.2.3", "v1.2.3\n", "refs/tags/v1.2.3"):
        with pytest.raises(ValueError):
            validate_tag(tag, version_file)


@pytest.mark.parametrize(
    "source",
    ["", "APP_VERSION = 123", 'APP_VERSION = "1.2.3-beta"',
     'APP_VERSION = "1.2.3"\nAPP_VERSION = "2.0.0"',
     'APP_VERSION = get_version()', 'if True:\n    APP_VERSION = "1.2.3"',
     'APP_VERSION = "1.2.3"\nthis is invalid python'],
)
def test_invalid_source_version_fails_closed(tmp_path, source):
    version_file = tmp_path / "version.py"
    version_file.write_text(source, encoding="utf-8")
    with pytest.raises(ValueError):
        validate_tag("v1.2.3", version_file)


def test_version_validation_does_not_execute_source(tmp_path):
    marker = tmp_path / "must-not-exist"
    version_file = tmp_path / "version.py"
    version_file.write_text(
        f'APP_VERSION = "1.2.3"\nopen({str(marker)!r}, "w").close()\n',
        encoding="utf-8",
    )
    assert validate_tag("v1.2.3", version_file) == "1.2.3"
    assert not marker.exists()


def test_manifest_has_only_installer_and_real_sha256(release):
    directory, _, asset = release
    (directory / "gta-script-hub.exe").write_bytes(b"portable must not be included")
    manifest = write_manifest(directory, "1.2.3")
    expected = hashlib.sha256(asset.read_bytes()).hexdigest()
    assert manifest.name == "SHA256SUMS"
    assert manifest.read_bytes() == f"{expected}  {asset.name}\n".encode("ascii")
    assert verify_manifest(directory, "1.2.3") == asset


def test_missing_empty_and_directory_assets_rejected(release):
    directory, _, asset = release
    asset.unlink()
    with pytest.raises(ValueError):
        write_manifest(directory, "1.2.3")
    asset.touch()
    with pytest.raises(ValueError):
        write_manifest(directory, "1.2.3")
    asset.unlink()
    asset.mkdir()
    with pytest.raises(ValueError):
        write_manifest(directory, "1.2.3")


def test_changed_installer_fails_verification(release):
    directory, _, asset = release
    write_manifest(directory, "1.2.3")
    asset.write_bytes(b"changed")
    with pytest.raises(ValueError, match="match"):
        verify_manifest(directory, "1.2.3")


@pytest.mark.parametrize(
    "manifest",
    ["", "not-a-hash  GTA-Script-Hub-Setup-1.2.3.exe\n",
     "0" * 64 + "  ../GTA-Script-Hub-Setup-1.2.3.exe\n",
     "0" * 64 + "  GTA-Script-Hub-Setup-9.9.9.exe\n",
     "0" * 64 + "  GTA-Script-Hub-Setup-1.2.3.exe\nextra\n"],
)
def test_malformed_or_unsafe_manifest_rejected(release, manifest):
    directory, _, _ = release
    (directory / "SHA256SUMS").write_text(manifest, encoding="ascii")
    with pytest.raises(ValueError):
        verify_manifest(directory, "1.2.3")


@pytest.mark.parametrize("link_name", ["GTA-Script-Hub-Setup-1.2.3.exe", "SHA256SUMS"])
def test_linked_assets_and_manifest_rejected(release, link_name):
    directory, _, _ = release
    external = directory / "external"
    external.write_bytes(b"do not change")
    link = directory / link_name
    link.unlink(missing_ok=True)
    try:
        link.symlink_to(external)
    except OSError as exc:
        pytest.skip(f"Symlinks unavailable: {exc}")
    with pytest.raises(ValueError):
        write_manifest(directory, "1.2.3")
    with pytest.raises(ValueError):
        verify_manifest(directory, "1.2.3")
    assert external.read_bytes() == b"do not change"


def test_release_notes_select_exact_version_section(tmp_path):
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(
        "# Changes\n\n## v1.2.30: Other\nWrong version\n\n"
        "## v1.2.3: Update\n\n- Fixed updates.\n\n### Details\nMore.\n\n"
        "## v1.2.2\nOld notes\n",
        encoding="utf-8",
    )
    assert release_notes(changelog, "1.2.3") == "- Fixed updates.\n\n### Details\nMore.\n"
    with pytest.raises(ValueError):
        release_notes(changelog, "2.0.0")
    changelog.write_text("## v1.2.3\n\n## v1.2.2\nOld", encoding="utf-8")
    with pytest.raises(ValueError):
        release_notes(changelog, "1.2.3")


def test_cli_validates_tag_before_writing_manifest(release):
    directory, version_file, _ = release
    tool = Path(__file__).resolve().parents[1] / "tools" / "release_manifest.py"
    command = [sys.executable, str(tool), "generate", "--tag", "v1.2.4",
               "--version-file", str(version_file), "--asset-dir", str(directory)]
    result = subprocess.run(command, capture_output=True, text=True, timeout=10)
    assert result.returncode != 0
    assert "does not match" in result.stderr
    assert not (directory / "SHA256SUMS").exists()
    command[command.index("v1.2.4")] = "v1.2.3"
    result = subprocess.run(command, capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
    command[2] = "verify"
    result = subprocess.run(command, capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr


def test_cli_verify_requires_build_info(release):
    directory, version_file, _ = release
    write_manifest(directory, "1.2.3")
    (directory / "build-info.json").unlink()
    tool = Path(__file__).resolve().parents[1] / "tools" / "release_manifest.py"
    result = subprocess.run(
        [sys.executable, str(tool), "verify", "--tag", "v1.2.3",
         "--version-file", str(version_file), "--asset-dir", str(directory)],
        capture_output=True, text=True, timeout=10,
    )
    assert result.returncode != 0
    assert "build-info.json is missing" in result.stderr


def test_valid_build_info_accepted(release):
    directory, _, asset = release
    assert verify_build_info(directory, "1.2.3") == directory / "build-info.json"
    write_build_info(
        directory, asset, app_signature_status="Signed",
        app_signature="Valid", installer_signature="Valid",
    )
    assert verify_build_info(directory, "1.2.3") == directory / "build-info.json"


@pytest.mark.parametrize(
    "overrides",
    [
        {"app_version": "1.2.4"},
        {"installer_sha256": "0" * 64},
        {"app_executable_sha256": "A" * 64},
        {"webview2_bootstrapper_sha256": "short"},
        {"app_smoke_verified": False},
        {"app_smoke_version": "1.2.2"},
        {"app_build_performed": "no"},
        {"app_signature_status": "Signed"},
        {"app_signature_status": "Signed", "app_signature": "Valid"},
        {"app_signature_status": "Unsigned", "installer_signature": "Valid"},
        {"app_signature_status": "Signed", "app_signature": "NotSigned",
         "installer_signature": "Valid"},
        {"app_signature_status": "Unsigned", "installer_signature": "Valid"},
        {"app_signature_status": "Unknown"},
        {"webview2_publisher": "Example Corp"},
        {"compiler_version": " "},
    ],
)
def test_inconsistent_build_info_rejected(release, overrides):
    directory, _, asset = release
    write_build_info(directory, asset, **overrides)
    with pytest.raises(ValueError):
        verify_build_info(directory, "1.2.3")


@pytest.mark.parametrize("content", ["not-json", "[]", '"text"'])
def test_malformed_build_info_rejected(release, content):
    directory, _, _ = release
    (directory / "build-info.json").write_text(content, encoding="utf-8")
    with pytest.raises(ValueError):
        verify_build_info(directory, "1.2.3")


def test_build_info_with_utf8_bom_accepted(release):
    directory, _, asset = release
    path = write_build_info(directory, asset)
    path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
    assert verify_build_info(directory, "1.2.3") == path


def test_linked_build_info_rejected(release):
    directory, _, _ = release
    external = directory / "external.json"
    external.write_text((directory / "build-info.json").read_text(encoding="utf-8"), encoding="utf-8")
    (directory / "build-info.json").unlink()
    link = directory / "build-info.json"
    try:
        link.symlink_to(external)
    except OSError as exc:
        pytest.skip(f"Symlinks unavailable: {exc}")
    with pytest.raises(ValueError):
        verify_build_info(directory, "1.2.3")
