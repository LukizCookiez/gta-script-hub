from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from tools.release_manifest import (
    installer_name,
    parse_changelog_section,
    release_notes,
    validate_tag,
    verify_build_info,
    verify_manifest,
    verify_update_manifest,
    write_manifest,
    write_update_manifest,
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


@pytest.mark.parametrize("version", ["0.0.0", "1.2.3", "12.345.6789",
                                     "1.2.3-beta", "1.2.3-rc.1", "1.2.3+build.5"])
def test_semver_asset_name(version):
    assert installer_name(version) == f"GTA-Script-Hub-Setup-{version}.exe"


@pytest.mark.parametrize(
    "version",
    ["v1.2.3", "1.2", "1.2.3.4", "01.2.3", "1.02.3", "1.2.-3",
     "1.2.3-", "1.2.3-01", "1.2.3_beta", "1.2.3+bad_meta",
     "1.2.3\n", "../1.2.3", "1.2.3/evil.exe", "١.٢.٣"],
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
    version_file.write_text('APP_VERSION = "1.2.3-rc.1"\n', encoding="utf-8")
    assert validate_tag("v1.2.3-rc.1", version_file) == "1.2.3-rc.1"
    with pytest.raises(ValueError):
        validate_tag("v1.2.3", version_file)


@pytest.mark.parametrize(
    "source",
    ["", "APP_VERSION = 123", 'APP_VERSION = "1.2.3-"',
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


def test_manifest_also_writes_identical_sha256sums_txt(release):
    directory, _, _ = release
    manifest = write_manifest(directory, "1.2.3")
    checksum_txt = directory / "SHA256SUMS.txt"
    assert manifest == directory / "SHA256SUMS"
    assert checksum_txt.is_file()
    assert checksum_txt.read_bytes() == manifest.read_bytes()
    assert verify_manifest(directory, "1.2.3") == directory / "GTA-Script-Hub-Setup-1.2.3.exe"
    checksum_txt.write_bytes(checksum_txt.read_bytes() + b"tampered\n")
    with pytest.raises(ValueError, match="match"):
        verify_manifest(directory, "1.2.3")


def test_manifest_without_sha256sums_txt_still_verifies(release):
    directory, _, _ = release
    manifest = write_manifest(directory, "1.2.3")
    (directory / "SHA256SUMS.txt").unlink()
    assert verify_manifest(directory, "1.2.3") == directory / "GTA-Script-Hub-Setup-1.2.3.exe"
    assert manifest.is_file()


def test_manifest_rejects_linked_sha256sums_txt(release):
    directory, _, _ = release
    external = directory / "external.txt"
    external.write_text("do not change", encoding="ascii")
    link = directory / "SHA256SUMS.txt"
    try:
        link.symlink_to(external)
    except OSError as exc:
        pytest.skip(f"Symlinks unavailable: {exc}")
    with pytest.raises(ValueError):
        write_manifest(directory, "1.2.3")
    with pytest.raises(ValueError):
        verify_manifest(directory, "1.2.3")
    assert external.read_text(encoding="ascii") == "do not change"


@pytest.mark.parametrize(
    ("heading", "body", "expected_required"),
    [
        ("## v1.2.3: Update", "- Fix one.\n", False),
        ("## v1.2.3 Required-Update: true", "- Fix one.\n", True),
        ("## v1.2.3 Required: false", "- Fix one.\n", False),
        ("## v1.2.3 [required]", "- Fix one.\n", True),
        ("## v1.2.3", "- Fix one.\n<!-- required: true -->\n", True),
        ("## v1.2.3", "- Fix one.\n<!-- required: false -->\n", False),
        ("## v1.2.3", "- Fix one.\nRequired-Update: true\n", True),
        ("## v1.2.3", "- Fix one.\nRequired: true\n", True),
        ("## v1.2.3", "- Fix one.\nRequired-Update: false\n", False),
        ("## v1.2.3", "- Fix one.\nRequired: false\n", False),
        ("## v1.2.3", "- Fix one.\n[required]\n", True),
        ("## v1.2.3", "- Fix one.\n[required: false]\n", False),
    ],
)
def test_parse_changelog_section_required_markers(heading, body, expected_required):
    changelog = f"# Changelog\n\n{heading}\n\n{body}\n## v1.2.2\nOld\n"
    notes, required = parse_changelog_section(changelog, "1.2.3")
    assert notes == ["Fix one."]
    assert required is expected_required


def test_parse_changelog_section_extracts_bullets_only():
    long_bullet = "x" * 250
    changelog = (
        "# Changelog\n\n"
        "## v1.2.3: Update [required]\n\n"
        "### Details\n"
        "Paragraph text is ignored.\n"
        "- First item\n"
        "* Second item\n"
        "-   \n"
        "  - Indented item is ignored\n"
        "- " + long_bullet + "\n"
        "<!-- required: true -->\n"
        "## v1.2.2\n"
        "- Old item\n"
    )
    notes, required = parse_changelog_section(changelog, "1.2.3")
    assert notes == ["First item", "Second item", "x" * 200]
    assert required is True


def test_update_manifest_generated_from_changelog(release):
    directory, _, asset = release
    changelog = directory / "CHANGELOG.md"
    changelog.write_text(
        "# Changelog\n\n## v1.2.3: Update\n\n"
        "- First fix.\n* Second fix.\n\n<!-- required: true -->\n\n## v1.2.2\nOld\n",
        encoding="utf-8",
    )
    write_manifest(directory, "1.2.3")
    path = write_update_manifest(
        directory,
        "1.2.3",
        changelog=changelog,
        published_at="2026-01-02T03:04:05Z",
    )
    assert path == directory / "update-manifest.json"
    raw = path.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    assert raw.endswith(b"\n")
    manifest = json.loads(raw.decode("utf-8"))
    assert set(manifest) == {
        "version",
        "required",
        "release_notes",
        "download_url",
        "sha256",
        "published_at",
    }
    assert manifest == {
        "version": "1.2.3",
        "required": True,
        "release_notes": ["First fix.", "Second fix."],
        "download_url": (
            "https://github.com/LukizCookiez/gta-script-hub/releases/download/"
            "v1.2.3/GTA-Script-Hub-Setup-1.2.3.exe"
        ),
        "sha256": hashlib.sha256(asset.read_bytes()).hexdigest(),
        "published_at": "2026-01-02T03:04:05Z",
    }
    assert verify_update_manifest(directory, "1.2.3") == path


def test_update_manifest_explicit_arguments_override_changelog(release):
    directory, _, _ = release
    changelog = "## v1.2.3\n\n- Changelog item\n\n<!-- required: true -->\n"
    path = write_update_manifest(
        directory,
        "1.2.3",
        changelog=changelog,
        required=False,
        release_notes=["Explicit note"],
        published_at="2026-05-06T07:08:09Z",
    )
    manifest = json.loads(path.read_text(encoding="utf-8"))
    assert manifest["required"] is False
    assert manifest["release_notes"] == ["Explicit note"]
    assert manifest["published_at"] == "2026-05-06T07:08:09Z"
    verify_update_manifest(directory, "1.2.3")


def test_update_manifest_defaults_and_validation(release):
    directory, _, _ = release
    path = write_update_manifest(directory, "1.2.3")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    assert manifest["required"] is False
    assert manifest["release_notes"] == []
    assert len(manifest["published_at"]) == 20
    assert manifest["published_at"].endswith("Z")
    verify_update_manifest(directory, "1.2.3")
    for notes in ("not a list", ["ok", ""], ["ok", 3], ["x" * 201]):
        with pytest.raises(ValueError):
            write_update_manifest(directory, "1.2.3", release_notes=notes)
    for bad_required in ("true", 1, 0):
        with pytest.raises(ValueError):
            write_update_manifest(directory, "1.2.3", required=bad_required)
    for bad_time in ("2026-01-02 03:04:05", "2026-13-02T03:04:05Z", "2026-01-02T03:04:05+00:00"):
        with pytest.raises(ValueError):
            write_update_manifest(directory, "1.2.3", published_at=bad_time)


@pytest.mark.parametrize(
    "overrides",
    [
        {"sha256": "0" * 64},
        {"version": "1.2.4"},
        {"download_url": "https://example.com/GTA-Script-Hub-Setup-1.2.3.exe"},
        {"required": "true"},
        {"required": 1},
        {"published_at": "2026-01-02 03:04:05"},
        {"release_notes": "not a list"},
        {"release_notes": [""]},
        {"release_notes": [1]},
        {"release_notes": ["x" * 201]},
        {"extra": "field"},
        {"sha256": None},
    ],
)
def test_verify_update_manifest_rejects_tampering(release, overrides):
    directory, _, _ = release
    write_manifest(directory, "1.2.3")
    path = write_update_manifest(directory, "1.2.3", published_at="2026-01-02T03:04:05Z")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    for key, value in overrides.items():
        if value is None:
            manifest.pop(key, None)
        else:
            manifest[key] = value
    path.write_text(json.dumps(manifest), encoding="utf-8", newline="\n")
    with pytest.raises(ValueError):
        verify_update_manifest(directory, "1.2.3")


def test_verify_update_manifest_requires_fields(release):
    directory, _, _ = release
    path = write_update_manifest(directory, "1.2.3")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest.pop("published_at")
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError):
        verify_update_manifest(directory, "1.2.3")


def test_verify_update_manifest_rejects_missing_or_linked_file(release):
    directory, _, _ = release
    with pytest.raises(ValueError, match="missing"):
        verify_update_manifest(directory, "1.2.3")
    path = write_update_manifest(directory, "1.2.3")
    external = directory / "external-manifest.json"
    external.write_bytes(path.read_bytes())
    path.unlink()
    try:
        path.symlink_to(external)
    except OSError as exc:
        pytest.skip(f"Symlinks unavailable: {exc}")
    with pytest.raises(ValueError):
        verify_update_manifest(directory, "1.2.3")


def test_cli_generate_writes_update_manifest_for_changelog_section(release):
    directory, version_file, _ = release
    changelog = directory / "CHANGELOG.md"
    changelog.write_text(
        "# Changelog\n\n## v1.2.3\n\n- CLI note.\n\nRequired-Update: true\n",
        encoding="utf-8",
    )
    tool = Path(__file__).resolve().parents[1] / "tools" / "release_manifest.py"
    result = subprocess.run(
        [
            sys.executable, str(tool), "generate", "--tag", "v1.2.3",
            "--version-file", str(version_file), "--asset-dir", str(directory),
            "--changelog", str(changelog), "--published-at", "2026-03-04T05:06:07Z",
        ],
        capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert (directory / "SHA256SUMS").read_bytes() == (directory / "SHA256SUMS.txt").read_bytes()
    manifest = json.loads((directory / "update-manifest.json").read_text(encoding="utf-8"))
    assert manifest["release_notes"] == ["CLI note."]
    assert manifest["required"] is True
    assert manifest["published_at"] == "2026-03-04T05:06:07Z"
    verify = subprocess.run(
        [
            sys.executable, str(tool), "verify", "--tag", "v1.2.3",
            "--version-file", str(version_file), "--asset-dir", str(directory),
            "--require-update-manifest",
        ],
        capture_output=True, text=True, timeout=10,
    )
    assert verify.returncode == 0, verify.stderr


def test_cli_generate_skips_update_manifest_without_changelog_section(release):
    directory, version_file, _ = release
    changelog = directory / "CHANGELOG.md"
    changelog.write_text("# Changelog\n\n## v1.2.2\n\n- Older.\n", encoding="utf-8")
    tool = Path(__file__).resolve().parents[1] / "tools" / "release_manifest.py"
    result = subprocess.run(
        [
            sys.executable, str(tool), "generate", "--tag", "v1.2.3",
            "--version-file", str(version_file), "--asset-dir", str(directory),
            "--changelog", str(changelog),
        ],
        capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert (directory / "SHA256SUMS").is_file()
    assert (directory / "SHA256SUMS.txt").is_file()
    assert not (directory / "update-manifest.json").exists()


def test_cli_verify_requires_update_manifest_only_with_flag(release):
    directory, version_file, _ = release
    write_manifest(directory, "1.2.3")
    tool = Path(__file__).resolve().parents[1] / "tools" / "release_manifest.py"
    base = [
        sys.executable, str(tool), "verify", "--tag", "v1.2.3",
        "--version-file", str(version_file), "--asset-dir", str(directory),
    ]
    result = subprocess.run(base, capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
    required = subprocess.run(
        base + ["--require-update-manifest"],
        capture_output=True, text=True, timeout=10,
    )
    assert required.returncode != 0
    assert "update-manifest.json is missing" in required.stderr
    write_update_manifest(directory, "1.2.3", published_at="2026-01-02T03:04:05Z")
    required = subprocess.run(
        base + ["--require-update-manifest"],
        capture_output=True, text=True, timeout=10,
    )
    assert required.returncode == 0, required.stderr
