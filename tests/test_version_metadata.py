from __future__ import annotations

from pathlib import Path

import pytest

from tools.make_version_info import read_app_version, render_version_info


ROOT = Path(__file__).resolve().parents[1]


def test_version_info_matches_app_version():
    version = read_app_version()
    committed = (ROOT / "tools" / "version_info.txt").read_text(encoding="utf-8")
    assert committed == render_version_info(version)


def test_version_metadata_is_complete():
    text = render_version_info("2.3.4")
    for expected in (
        "CompanyName",
        "LukizCookiez",
        "ProductName",
        "GTA Script Hub",
        "FileDescription",
        "OriginalFilename",
        "gta-script-hub.exe",
        "LegalCopyright",
        "ProductVersion",
        "FileVersion",
    ):
        assert expected in text
    assert "filevers=(2, 3, 4, 0)" in text
    assert "prodvers=(2, 3, 4, 0)" in text
    assert text.count("'2.3.4.0'") == 2


def test_prerelease_version_metadata_uses_numeric_pe_fields():
    text = render_version_info("2.3.4-rc.1+build.7")
    assert "filevers=(2, 3, 4, 0)" in text
    assert "prodvers=(2, 3, 4, 0)" in text
    assert text.count("'2.3.4.0'") == 2
    with pytest.raises(SystemExit):
        render_version_info("2.3")
