from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import AppController


@pytest.fixture(autouse=True)
def isolate_debug_dir(tmp_path, monkeypatch):
    """Keep diagnostic crops out of the real user data directory during tests."""
    monkeypatch.setenv("GTA_HUB_DEBUG_DIR", str(tmp_path / "debug"))


@pytest.fixture
def controller(tmp_path):
    app = AppController(tmp_path)
    yield app
    app.shutdown()
    for handler in app.logger.handlers[:]:
        handler.close()
        app.logger.removeHandler(handler)
