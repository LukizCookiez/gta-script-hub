"""Tes prioritas mini-game dengan template asli (tanpa monkeypatch deteksi)."""

from __future__ import annotations

import asyncio

import numpy as np

from autofish.bot import Bot
from autofish.config import DEFAULT_CONFIG
from autofish.vision import read_template, to_gray

W, H = 1918, 1078


class Recorder:
    def __init__(self):
        self.clicks = []
        self.keys = []

    def click(self, x, y, hold=0.045):
        self.clicks.append((x, y, hold))

    def press_key(self, name, hold=0.055):
        self.keys.append((name, hold))


def minigame_frame(key=None, bar=None):
    frame = np.full((H, W, 3), 30, dtype=np.uint8)
    if bar:
        tpl = read_template("bar_" + bar)
        x = 831 if bar == "menggigit" else 855
        y = 883
        frame[y : y + tpl.shape[0], x : x + tpl.shape[1], 0] = tpl
        frame[y : y + tpl.shape[0], x : x + tpl.shape[1], 1] = tpl
        frame[y : y + tpl.shape[0], x : x + tpl.shape[1], 2] = tpl
    if key:
        tpl = read_template("key_" + key.lower())
        x = 900 if key == "ALT" else 903
        y = 975
        frame[y : y + tpl.shape[0], x : x + tpl.shape[1], 0] = tpl
        frame[y : y + tpl.shape[0], x : x + tpl.shape[1], 1] = tpl
        frame[y : y + tpl.shape[0], x : x + tpl.shape[1], 2] = tpl
    return frame


def make_bot(**overrides):
    cfg = dict(DEFAULT_CONFIG)
    cfg.update(overrides)
    rec = Recorder()
    bot = Bot(cfg, actuator=rec, quiet=True)
    bot.prepare(W, H)
    return bot, rec


def step(bot, now, frame):
    asyncio.run(bot.tick(now, frame))


def test_real_templates_detect_n_y_alt_and_memancing():
    bot, _rec = make_bot()
    for key in ("N", "Y", "ALT"):
        found, score = bot._match_key(
            to_gray(minigame_frame(key=key, bar="menggigit"))
        )
        assert found == key
        assert score >= bot.thr
    assert bot._match_bar(to_gray(minigame_frame(bar="menggigit"))) == "bite"
    assert bot._match_bar(to_gray(minigame_frame(bar="memancing"))) == "mem"
    assert bot._match_bar(to_gray(minigame_frame())) is None


def test_detected_letters_press_once_and_bar_gap_ends_bite():
    bot, rec = make_bot(retry_same_key_ms=5000, bite_end_gap_ms=450)
    step(bot, 0.0, minigame_frame(key="N", bar="menggigit"))
    step(bot, 0.2, minigame_frame(key="Y", bar="menggigit"))
    step(bot, 0.4, minigame_frame(key="ALT", bar="menggigit"))
    assert [name for name, _hold in rec.keys] == ["N", "Y", "ALT"]
    assert bot.phase == bot.BITE

    step(bot, 0.6, minigame_frame(bar="memancing"))
    assert bot.phase == bot.BITE
    assert bot.catches == 0

    step(bot, 1.1, minigame_frame())
    assert bot.phase == bot.COOLDOWN
    assert bot.catches == 1
    assert rec.clicks == []

    step(bot, 1.2, minigame_frame(bar="menggigit"))
    assert bot.phase == bot.COOLDOWN
    assert [name for name, _hold in rec.keys] == ["N", "Y", "ALT"]


def test_unrecognized_prompt_never_presses_blind_keys():
    bot, rec = make_bot()
    bot.set_phase(bot.BITE, 0.0)
    bot.last_bite = 0.0
    step(bot, 0.15, minigame_frame(bar="menggigit"))
    assert rec.keys == []
    step(bot, 0.80, minigame_frame(bar="menggigit"))
    assert rec.keys == []
    assert rec.clicks == []
    assert bot.phase == bot.BITE
