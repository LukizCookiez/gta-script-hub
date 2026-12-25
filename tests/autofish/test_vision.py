from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest


def test_screen_capture_converts_raw_bgra_without_intermediate_bytes(monkeypatch):
    import mss
    from mss.screenshot import ScreenShot
    from autofish.vision import ScreenSource

    class RawShot(ScreenShot):
        @property
        def bgra(self):
            raise MemoryError("extra full-frame copy")

    shot = RawShot.from_size(bytearray([1, 2, 3, 0, 4, 5, 6, 255]), 2, 1)
    monkeypatch.setattr(mss, "MSS", lambda: SimpleNamespace(grab=lambda rect: shot))
    frame = ScreenSource().grab_frame((0, 0, 2, 1))
    shot.raw[0] = 100
    assert frame.flags.c_contiguous
    assert frame.tolist() == [[[3, 2, 1], [6, 5, 4]]]


def test_templates_unicode_path_and_matching_coordinates(tmp_path, monkeypatch):
    from autofish import vision
    from autofish.resources import prepare_assets

    assets = prepare_assets(tmp_path / "Pemain ümpan")
    monkeypatch.setenv("GTA_HUB_ASSET_DIR", str(assets))
    template = vision.read_template("key_n")
    canvas = np.zeros((100, 300), dtype=np.uint8)
    h, w = template.shape
    canvas[20 : 20 + h, 40 : 40 + w] = template
    score, x, y, *_ = vision.match_variants(
        canvas, vision.scaled_variants(template, 1, 1)
    )
    assert score > 0.99
    assert (x, y) == (40, 20)
    assert (
        vision.match_variants(
            np.zeros((2, 2), dtype=np.uint8), vision.scaled_variants(template, 1, 1)
        )
        is None
    )
    assert vision.to_gray(np.full((10, 10, 3), 90, dtype=np.uint8)).mean() == 90
    assert vision.rel_map(np.full((20, 20), 90, dtype=np.uint8)).mean() == 128
    with pytest.raises(ValueError):
        vision.read_template("../secret")
    with pytest.raises(RuntimeError):
        vision.read_template("missing")


def test_bot_inventory_fallback_coordinates_and_open_retry():
    from autofish.bot import Bot
    from autofish.config import DEFAULT_CONFIG

    bot = Bot(DEFAULT_CONFIG, quiet=True, clock=lambda: 0.0)
    gray = np.zeros((1078, 1918), dtype=np.uint8)
    bot._match = lambda *args: None

    bait = bot._locate_bait(gray)
    use = bot._locate_use(gray)
    assert bait[2] == use[2] == 0.0
    assert 0 < bait[0] < 1918 and 0 < bait[1] < 1078
    assert 0 < use[0] < 1918 and 0 < use[1] < 1078

    bot.set_phase(bot.OPENING, 0.0)
    bot.open_wait = True
    bot.stage_time = 0.0
    bot.attempts = 2
    bot._match_title = lambda frame: None
    bot._opening_step(2.0, gray)
    assert bot.cycle_failures == 1
    assert bot.phase == bot.IDLE
    assert "inventaris tidak terbuka" in bot.last_failure


def test_chat_box_detection_and_live_actuator_releases_to_input_layer(monkeypatch):
    from autofish import bot as module
    from autofish.config import DEFAULT_CONFIG

    bot = module.Bot(DEFAULT_CONFIG, quiet=True, clock=lambda: 1.0)
    sent = []
    monkeypatch.setattr(
        module.winput, "send_key", lambda *args: sent.append(("key", args))
    )
    monkeypatch.setattr(
        module.winput, "send_click", lambda *args: sent.append(("click", args))
    )
    bot.client_origin = (20, 30)
    bot.act.press_key("N")
    bot.act.click(100, 120)
    assert sent[1][1][:2] == (120, 150)
    assert len(bot.actions) == 2


@pytest.mark.parametrize("width,height", [(1024, 768), (1918, 1078)])
def test_chat_box_detection_is_resolution_independent(width, height):
    from autofish import bot as module
    from autofish.config import DEFAULT_CONFIG

    bot = module.Bot(DEFAULT_CONFIG, quiet=True, clock=lambda: 1.0)
    gray = np.zeros((height, width), dtype=np.uint8)
    assert not bot._chat_box_open(gray)
    x0, x1 = int(0.06 * width), int(0.35 * width)
    y0 = int(0.26 * height)
    y1 = y0 + max(12, int(0.04 * height))
    gray[y0:y1, x0:x1] = 10
    gray[y0 - 2:y0, x0:x1] = 200
    gray[y1:y1 + 2, x0:x1] = 200
    assert bot._chat_box_open(gray)
