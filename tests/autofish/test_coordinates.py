"""Tes konversi koordinat dan input multi-resolusi (termasuk 1024x768)."""

from __future__ import annotations

import numpy as np
import pytest

from autofish import geometry, winput
from autofish.bot import Bot
from autofish.config import DEFAULT_CONFIG, normalize_config

RESOLUTIONS = [
    (800, 600),
    (1024, 768),
    (1280, 720),
    (1366, 768),
    (1600, 900),
    (1920, 1080),
    (2560, 1080),
]


def make_bot(width: int, height: int, widescreen: str = "auto") -> Bot:
    cfg = dict(DEFAULT_CONFIG)
    cfg["widescreen"] = widescreen
    bot = Bot(cfg, quiet=True)
    bot.prepare(width, height)
    return bot


@pytest.mark.parametrize("width,height", RESOLUTIONS)
@pytest.mark.parametrize("widescreen", ["off", "on", "auto"])
def test_relative_rois_stay_inside_client_area(width, height, widescreen):
    bot = make_bot(width, height, widescreen)
    uniform = geometry.uniform_scale(height)
    assert bot.scales[0] == pytest.approx((uniform, uniform))
    assert bot.metrics["width"] == width
    assert bot.metrics["height"] == height
    assert bot.metrics["bucket"] == geometry.aspect_bucket(width, height)
    for name, (x0, y0, x1, y1) in bot.roi.items():
        assert 0 <= x0 < x1 <= width, name
        assert 0 <= y0 < y1 <= height, name
    assert bot.roi_candidates["bait"]
    assert bot.roi_candidates["prompt"]
    assert bot.var["bait"]


def test_1024x768_conversions_and_fallback_pixels():
    bot = make_bot(1024, 768, "off")
    assert geometry.profile_key(1024, 768, "off") == "1024x768|4:3|ws-off"
    assert bot.aspect_bucket == "4:3"
    gray = np.zeros((768, 1024), dtype=np.uint8)
    x, y, score = bot._locate_bait(gray)
    assert score == 0.0
    assert (x, y) == pytest.approx(
        (geometry.BAIT_FALLBACK[0] * 1024, geometry.BAIT_FALLBACK[1] * 768)
    )
    ux, uy, uscore = bot._locate_use(gray)
    assert uscore == 0.0
    assert (ux, uy) == pytest.approx(
        (geometry.USE_FALLBACK[0] * 1024, geometry.USE_FALLBACK[1] * 768)
    )
    assert 0 < x < 1024 and 0 < y < 768


def test_click_is_relative_to_client_origin(monkeypatch):
    bot = make_bot(1024, 768, "off")
    sent = []
    monkeypatch.setattr(
        winput, "send_click", lambda *args: sent.append(args)
    )
    bot.client_origin = (100, 50)
    bot.act.click(256.0, 192.0)
    assert sent[0][:2] == (356.0, 242.0)
    assert sent[0][3] == pytest.approx(bot.mouse_settle)
    _t, action, x, y = bot.actions[-1]
    assert (action, x, y) == ("click", 256, 192)


@pytest.mark.parametrize("width,height", RESOLUTIONS)
@pytest.mark.parametrize("widescreen", ["on", "off"])
def test_calibration_profile_uses_relative_points(width, height, widescreen):
    bot = make_bot(width, height, widescreen)
    bucket = geometry.aspect_bucket(width, height)
    key = geometry.profile_key(width, height, widescreen)
    entry = {
        "width": width,
        "height": height,
        "aspect_bucket": bucket,
        "widescreen": widescreen == "on",
        "bait": [0.2853, 0.3636],
        "use": [0.5881, 0.4981],
    }
    bot.cfg["calibration_profiles"] = {key: entry}
    bot.prepare(width, height)
    assert bot.profile_key == key
    gray = np.zeros((height, width), dtype=np.uint8)
    bx, by, bscore = bot._locate_bait(gray)
    ux, uy, uscore = bot._locate_use(gray)
    assert bscore == pytest.approx(0.82)
    assert uscore == pytest.approx(0.82)
    assert (bx, by) == pytest.approx((0.2853 * width, 0.3636 * height), abs=0.01)
    assert (ux, uy) == pytest.approx((0.5881 * width, 0.4981 * height), abs=0.01)


def test_hud_scales_uniform_by_height_and_widescreen_stretch():
    for width, height in RESOLUTIONS:
        uniform = height / 1078.0
        off = geometry.hud_scales(width, height, "off")
        assert off == [(uniform, uniform)]
        auto = geometry.hud_scales(width, height, "auto")
        assert auto[0] == (uniform, uniform)
        assert all(sx >= uniform for sx, _ in auto)
    stretched = geometry.hud_scales(2560, 1080, "on")
    assert len(stretched) == 2
    assert stretched[1][0] > stretched[0][0]
    assert stretched[1][1] == pytest.approx(stretched[0][1])


def test_send_key_scan_code_alt(monkeypatch):
    sent = []
    monkeypatch.setattr(winput, "_send_input", lambda inp: sent.append(inp))
    monkeypatch.setattr(winput.time, "sleep", lambda _s: None)
    previous = winput.set_input_mode("scan")
    try:
        assert previous == "scan"
        winput.send_key("ALT", 0.09)
        assert len(sent) == 2
        down, up = sent
        assert down.ki.dwFlags & winput.KEYEVENTF_SCANCODE
        assert not down.ki.dwFlags & winput.KEYEVENTF_KEYUP
        assert down.ki.wVk == 0
        assert down.ki.wScan == 0x38
        assert up.ki.dwFlags & winput.KEYEVENTF_SCANCODE
        assert up.ki.dwFlags & winput.KEYEVENTF_KEYUP
        assert up.ki.wScan == 0x38
    finally:
        winput.set_input_mode("vk")


def test_send_key_vk_mode_keeps_virtual_key(monkeypatch):
    sent = []
    monkeypatch.setattr(winput, "_send_input", lambda inp: sent.append(inp))
    monkeypatch.setattr(winput.time, "sleep", lambda _s: None)
    winput.set_input_mode("vk")
    try:
        winput.send_key("N", 0.05)
        assert sent[0].ki.wVk == winput.key_spec("N")[0]
        assert not sent[0].ki.dwFlags & winput.KEYEVENTF_SCANCODE
    finally:
        winput.set_input_mode("vk")


def test_default_input_mode_is_vk_with_scancode(monkeypatch):
    sent = []
    monkeypatch.setattr(winput, "_send_input", lambda inp: sent.append(inp))
    monkeypatch.setattr(winput.time, "sleep", lambda _s: None)
    winput.set_input_mode("vk")
    try:
        assert winput.INPUT_MODE == "vk"
        winput.send_key("N")
        assert sent[0].ki.wVk == winput.key_spec("N")[0]
        assert sent[0].ki.wScan == winput.key_spec("N")[1]
        assert not sent[0].ki.dwFlags & winput.KEYEVENTF_SCANCODE
    finally:
        winput.set_input_mode("vk")


def test_input_mode_config_normalization_migrates_legacy_scan():
    assert normalize_config({})["input_mode"] == "vk"
    assert normalize_config({"input_mode": "VK"})["input_mode"] == "vk"
    # 'scan' adalah default lama yang diabaikan game; profil lama harus pulih.
    assert normalize_config({"input_mode": "scan"})["input_mode"] == "vk"
    assert normalize_config({"input_mode": "bogus"})["input_mode"] == "vk"
    assert normalize_config({"input_mode": None})["input_mode"] == "vk"


def test_press_sequence_alt_n_y_order_and_gap(monkeypatch):
    pressed = []
    slept = []
    monkeypatch.setattr(winput, "send_key", lambda name, hold: pressed.append((name, hold)))
    monkeypatch.setattr(winput.time, "sleep", lambda delay: slept.append(delay))
    winput.press_sequence(["ALT", "N", "Y"], hold=0.09, gap=0.26)
    assert pressed == [("ALT", 0.09), ("N", 0.09), ("Y", 0.09)]
    assert slept == [0.26, 0.26]
