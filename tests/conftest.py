from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import AppController


@pytest.fixture
def controller(tmp_path):
    app = AppController(tmp_path)
    yield app
    app.manager.shutdown()
    for handler in app.logger.handlers[:]:
        handler.close()
        app.logger.removeHandler(handler)
