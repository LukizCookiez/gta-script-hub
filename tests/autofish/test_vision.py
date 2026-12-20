from __future__ import annotations

import numpy as np
import pytest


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


def test_bot_inventory_retry_and_fallback_coordinates():
    from autofish.bot import Bot, NullActuator
    from autofish.config import DEFAULT_CONFIG

    bot = Bot(DEFAULT_CONFIG, quiet=True, clock=lambda: 0.0)
    bot.act = NullActuator(bot)
    gray = np.zeros((1078, 1918), dtype=np.uint8)
    bot._match = lambda *args: None
    bait = bot._locate_bait(gray)
    use = bot._locate_use(gray)
    assert bait[2] == use[2] == 0.0
    assert 0 < bait[0] < 1918 and 0 < use[1] < 1078
    bot._anchor_signature = lambda frame: ("grid",)
    bot.set_phase(bot.SELECT_WORM, 0.0)
    bot._process(0.0, gray)
    assert bot.phase == bot.VERIFY_WORM
    bot._process(0.5, gray)
    assert bot.phase == bot.VERIFY_WORM
    bot._process(0.8, gray)
    assert bot.phase == bot.CLICK_USE
    bot._process(1.1, gray)
    assert bot.phase == bot.VERIFY_USE
    bot.use_retries = 0
    bot._process(2.2, gray)
    assert bot.phase == bot.VERIFY_USE
    bot._process(2.4, gray)
    assert bot.cycle_failures == 1
    assert bot.phase == bot.IDLE
    bot._begin_cycle(4.0)
    bot.open_wait = True
    bot.stage_time = 4.0
    bot.attempts = 2
    bot._anchor_signature = lambda frame: None
    bot._opening_step(6.0, gray)
    assert bot.cycle_failures == 2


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
    gray = np.zeros((1078, 1918), dtype=np.uint8)
    assert not bot._chat_box_open(gray)
    x0, x1 = [int(x * 1918) for x in module.CHAT_X]
    for band in (module.CHAT_TOP_Y, module.CHAT_BOTTOM_Y):
        gray[int(band[0] * 1078) : int(band[1] * 1078), x0:x1] = 255
    assert bot._chat_box_open(gray)
