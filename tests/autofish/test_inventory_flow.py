"""Tes alur inventaris macro: buka lewat chat, klik Cacing, lalu Gunakan."""

from __future__ import annotations

import asyncio

import cv2
import numpy as np
import pytest

from autofish import winput
from autofish.bot import Bot
from autofish.config import DEFAULT_CONFIG
from autofish.vision import read_template

W, H = 1024, 768


class Recorder:
    def __init__(self):
        self.clicks = []
        self.keys = []

    def click(self, x, y, hold=0.045):
        self.clicks.append((x, y, hold))

    def press_key(self, name, hold=0.055):
        self.keys.append((name, hold))


def blank_frame():
    return np.zeros((H, W, 3), dtype=np.uint8)


def make_bot(**overrides):
    cfg = dict(DEFAULT_CONFIG)
    cfg.update(overrides)
    rec = Recorder()
    bot = Bot(cfg, actuator=rec, quiet=True)
    bot.prepare(W, H)
    return bot, rec


def step(bot, now, frame=None):
    asyncio.run(bot.tick(now, frame if frame is not None else blank_frame()))


def patch_inventory(monkeypatch, bot, title=True):
    monkeypatch.setattr(bot, "_match_key", lambda gray: (None, 0.0))
    monkeypatch.setattr(bot, "_match_bar", lambda gray: None)
    monkeypatch.setattr(
        bot, "_match_title", lambda gray: {"score": 0.95} if title else None
    )
    monkeypatch.setattr(bot, "_locate_bait", lambda gray: (547.0, 392.0, 0.91))
    monkeypatch.setattr(bot, "_locate_use", lambda gray: (1120.0, 534.0, 0.93))


def player_inventory(*, grid=True, use=True, bait=True):
    """Panel 1920x1080 tanpa nama akun, Cacing di slot pertama."""
    gray = np.full((1080, 1920), 100, dtype=np.uint8)
    if grid:
        for y in range(331, 831, 125):
            for x in range(375, 960, 117):
                gray[y:y + 115, x:x + 111] = 255
    for y in range(459, 679, 55):
        gray[y:y + 48, 1002:1239] = 20
    if bait:
        label = read_template("bait_cacing")
        gray[337:337 + label.shape[0], 380:380 + label.shape[1]] = label
    if use:
        label = read_template("inv_gunakan")
        gray[524:524 + label.shape[0], 1048:1048 + label.shape[1]] = label
    return gray


@pytest.mark.parametrize("width,height", [(1920, 1080), (1400, 1050), (1024, 768)])
def test_other_player_inventory_uses_visible_bait_then_action(width, height):
    bot, rec = make_bot()
    panel = cv2.resize(player_inventory(), (width, height), interpolation=cv2.INTER_AREA)
    bot.set_phase(bot.OPENING, 0.0)
    bot.open_wait = True
    step(bot, 1.9, panel)
    assert bot.phase == bot.INVENTORY
    assert bot.attempts == 0
    step(bot, 2.0, panel)
    assert len(rec.clicks) == 1
    x, y, _ = rec.clicks[0]
    assert 375 < x * 1920 / width < 486 and 331 < y * 1080 / height < 446
    step(bot, 2.4, panel)
    assert len(rec.clicks) == 2
    x, y, _ = rec.clicks[1]
    assert 1002 < x * 1920 / width < 1239 and 514 < y * 1080 / height < 562
    step(bot, 2.6, np.zeros_like(panel))
    assert bot.phase == bot.PENDING
    assert rec.keys == []


@pytest.mark.parametrize("missing", ["grid", "use"])
def test_partial_panel_without_title_does_not_trigger_clicks(missing):
    bot, rec = make_bot()
    bot.set_phase(bot.OPENING, 0.0)
    bot.open_wait = True
    panel = player_inventory(**{missing: False})
    for t in (0.1, 0.2, 0.6):
        step(bot, t, panel)
    assert bot.phase == bot.OPENING
    assert rec.clicks == []


@pytest.mark.parametrize("known_title", [False, True])
def test_missing_bait_does_not_consume_unrelated_second_slot(known_title):
    bot, rec = make_bot(inv_ready_timeout_ms=1000)
    bot.set_phase(bot.OPENING, 0.0)
    panel = player_inventory(bait=False)
    if known_title:
        title = read_template("inv_title")
        panel[275:275 + title.shape[0], 375:375 + title.shape[1]] = title
    for t in (0.1, 0.2, 1.2):
        step(bot, t, panel)
    assert rec.keys == []
    assert rec.clicks == []
    assert bot.cycle_failures == 1
    assert "Cacing" in bot.last_failure


def test_inventory_clicks_land_on_visible_items_on_left_monitor(monkeypatch):
    events = []
    metrics = {
        winput.SM_XVIRTUALSCREEN: -1920, winput.SM_YVIRTUALSCREEN: 0,
        winput.SM_CXVIRTUALSCREEN: 3840, winput.SM_CYVIRTUALSCREEN: 1080,
    }
    monkeypatch.setattr(winput.user32, "GetSystemMetrics", metrics.__getitem__)
    monkeypatch.setattr(winput, "_send_input", events.append)
    monkeypatch.setattr(winput.time, "sleep", lambda _: None)
    bot = Bot(dict(DEFAULT_CONFIG), quiet=True)
    bot.client_origin = (-1920, 0)
    bot.set_phase(bot.OPENING, 0.0)
    panel = player_inventory()
    for t in (0.1, 0.2, 0.6):
        step(bot, t, panel)

    move = winput.MOUSEEVENTF_MOVE | winput.MOUSEEVENTF_ABSOLUTE | winput.MOUSEEVENTF_VIRTUALDESK
    assert [event.mi.dwFlags for event in events] == [
        move, winput.MOUSEEVENTF_LEFTDOWN, winput.MOUSEEVENTF_LEFTUP,
    ] * 2
    for event, (x, y) in zip(events[::3], [(430, 392), (1119, 534)]):
        assert event.mi.dx * 3839 / 65535 == pytest.approx(x, abs=2)
        assert event.mi.dy * 1079 / 65535 == pytest.approx(y, abs=2)


def test_open_sequence_uses_chat_command_and_macro_delays(monkeypatch):
    bot, rec = make_bot()
    monkeypatch.setattr(bot, "_match_key", lambda gray: (None, 0.0))
    monkeypatch.setattr(bot, "_match_bar", lambda gray: None)
    bot.set_phase(bot.IDLE, 0.0)
    bot.phase_time = 0.0

    step(bot, 0.31)
    assert bot.phase == bot.OPENING
    assert rec.keys == []

    for now in (0.32, 0.63, 0.77, 1.26):
        step(bot, now)

    assert [name for name, _hold in rec.keys] == ["t", "/", "i", "ENTER"]
    assert bot.open_wait is True


def test_inventory_clicks_bait_then_use_after_bait_delay(monkeypatch):
    bot, rec = make_bot(bait_click_delay_ms=280)
    patch_inventory(monkeypatch, bot)
    bot.set_phase(bot.INVENTORY, 0.0)
    bot.inv_title_seen = 0.0
    bot.inv_step = "BAIT"
    bot.inv_step_time = 0.0

    step(bot, 1.0)

    assert rec.clicks == [(547.0, 392.0, 0.045)]
    assert bot.inv_step == "USE"
    assert bot.inv_use_clicked is False

    step(bot, 1.05)
    assert bot.inv_step == "USE"
    assert len(rec.clicks) == 1

    step(bot, 1.2)
    assert len(rec.clicks) == 1

    step(bot, 1.33)
    assert rec.clicks[-1] == (1120.0, 534.0, 0.045)
    assert bot.inv_use_clicked is True
    assert bot.inv_step == "WAIT_CLOSE"


def test_inventory_clicks_use_without_cell_selection_verification(monkeypatch):
    """Alur macro dasar tidak menunggu isian cyan sel Cacing."""
    bot, rec = make_bot(bait_click_delay_ms=280)
    patch_inventory(monkeypatch, bot)
    bot.set_phase(bot.INVENTORY, 0.0)
    bot.inv_title_seen = 0.0
    bot.inv_step = "BAIT"
    bot.inv_step_time = 0.0

    step(bot, 1.0)
    assert len(rec.clicks) == 1 and bot.inv_step == "USE"
    step(bot, 1.29)
    assert rec.clicks[-1] == (1120.0, 534.0, 0.045)
    assert bot.inv_use_clicked is True
    assert bot.inv_step == "WAIT_CLOSE"


def test_inventory_waits_for_grid_before_clicking_bait(monkeypatch):
    bot, rec = make_bot(inv_ready_timeout_ms=1000)
    patch_inventory(monkeypatch, bot)
    monkeypatch.setattr(bot, "_locate_bait", lambda gray: (547.0, 392.0, 0.0))
    bot.set_phase(bot.INVENTORY, 0.0)
    bot.inv_title_seen = 0.0
    bot.inv_step = "BAIT"
    bot.inv_step_time = 0.0

    step(bot, 0.5)
    assert rec.clicks == []
    assert bot.inv_step == "BAIT"

    step(bot, 1.0)
    assert rec.clicks == [(547.0, 392.0, 0.045)]
    assert bot.inv_step == "USE"


def test_inventory_loss_before_use_fails_cycle(monkeypatch):
    bot, rec = make_bot(bait_click_delay_ms=280)
    patch_inventory(monkeypatch, bot)
    bot.set_phase(bot.INVENTORY, 0.0)
    bot.inv_title_seen = 0.0
    bot.inv_step = "BAIT"
    bot.inv_step_time = 0.0

    step(bot, 1.0)
    assert len(rec.clicks) == 1

    monkeypatch.setattr(bot, "_match_title", lambda gray: None)
    step(bot, 1.16)

    assert bot.phase == bot.IDLE
    assert bot.cycle_failures == 1
    assert "sebelum umpan dipakai" in bot.last_failure
    assert len(rec.clicks) == 1


def test_inventory_loss_after_use_waits_for_fishing_bar(monkeypatch):
    bot, rec = make_bot(bait_click_delay_ms=100)
    patch_inventory(monkeypatch, bot)
    bot.set_phase(bot.INVENTORY, 0.0)
    bot.inv_title_seen = 0.0
    bot.inv_step = "BAIT"
    bot.inv_step_time = 0.0

    step(bot, 1.0)
    step(bot, 1.01)
    step(bot, 1.12)
    assert len(rec.clicks) == 2
    assert bot.inv_use_clicked is True

    monkeypatch.setattr(bot, "_match_title", lambda gray: None)
    step(bot, 1.30)

    assert bot.phase == bot.PENDING
    assert bot.cycle_failures == 0


def test_use_retry_reclicks_same_point_then_fails(monkeypatch):
    bot, rec = make_bot(use_retry_ms=900)
    patch_inventory(monkeypatch, bot)
    bot.set_phase(bot.INVENTORY, 0.0)
    bot.inv_title_seen = 0.0
    bot.inv_step = "WAIT_CLOSE"
    bot.inv_step_time = 0.0
    bot.inv_bait_point = (547.0, 392.0)
    bot.inv_use_point = (1120.0, 534.0)
    bot.inv_use_clicked = True
    bot.inv_use_retries = 0

    for now, expected in ((0.9, 1), (1.8, 2)):
        step(bot, now)
        assert bot.inv_use_retries == expected
        assert rec.clicks[-1] == (1120.0, 534.0, 0.045)

    step(bot, 2.7)
    assert bot.phase == bot.IDLE
    assert bot.cycle_failures == 1
    assert "tombol Gunakan tidak bereaksi" in bot.last_failure
    assert len(rec.clicks) == 2


def test_wait_close_never_reclicks_bait(monkeypatch):
    bot, rec = make_bot(use_retry_ms=900, bait_click_delay_ms=280)
    patch_inventory(monkeypatch, bot)
    bot.set_phase(bot.INVENTORY, 0.0)
    bot.inv_title_seen = 0.0
    bot.inv_step = "WAIT_CLOSE"
    bot.inv_step_time = 0.0
    bot.inv_bait_point = (547.0, 392.0)
    bot.inv_use_point = (1120.0, 534.0)
    bot.inv_use_clicked = True
    bot.inv_use_retries = 0

    for now in (0.9, 1.8, 2.7):
        step(bot, now)

    assert bot.phase == bot.IDLE
    assert rec.clicks == [
        (1120.0, 534.0, 0.045),
        (1120.0, 534.0, 0.045),
    ]


def test_key_prompt_wins_over_inventory_and_never_clicks(monkeypatch):
    bot, rec = make_bot()
    patch_inventory(monkeypatch, bot)
    monkeypatch.setattr(bot, "_match_key", lambda gray: ("N", 0.97))
    bot.set_phase(bot.INVENTORY, 0.0)
    bot.inv_title_seen = 0.0
    bot.inv_step = "BAIT"
    bot.inv_step_time = 0.0

    step(bot, 1.0)

    assert bot.phase == bot.BITE
    assert [name for name, _hold in rec.keys] == ["N"]
    assert rec.clicks == []


def test_same_key_waits_for_retry_and_new_key_presses_immediately(monkeypatch):
    bot, rec = make_bot(retry_same_key_ms=550)
    monkeypatch.setattr(bot, "_match_bar", lambda gray: None)
    monkeypatch.setattr(bot, "_match_key", lambda gray: ("N", 0.97))
    bot.set_phase(bot.BITE, 0.0)

    step(bot, 0.0)
    step(bot, 0.2)
    step(bot, 0.7)
    assert [name for name, _hold in rec.keys] == ["N", "N"]

    monkeypatch.setattr(bot, "_match_key", lambda gray: ("Y", 0.96))
    step(bot, 0.8)
    assert [name for name, _hold in rec.keys] == ["N", "N", "Y"]


def test_bite_finishes_only_after_bar_gap(monkeypatch):
    bot, rec = make_bot(bite_end_gap_ms=450)
    monkeypatch.setattr(bot, "_match_key", lambda gray: (None, 0.0))
    monkeypatch.setattr(bot, "_match_bar", lambda gray: None)
    bot.set_phase(bot.BITE, 0.0)
    bot.last_bite = 0.0

    step(bot, 0.44)
    assert bot.phase == bot.BITE
    assert bot.catches == 0

    step(bot, 0.46)
    assert bot.phase == bot.COOLDOWN
    assert bot.catches == 1
    assert rec.clicks == []


def test_pending_bar_moves_to_casting_then_bite(monkeypatch):
    bot, _rec = make_bot()
    monkeypatch.setattr(bot, "_match_key", lambda gray: (None, 0.0))
    monkeypatch.setattr(bot, "_match_bar", lambda gray: "mem")
    bot.set_phase(bot.PENDING, 0.0)

    step(bot, 0.2)
    assert bot.phase == bot.CASTING

    monkeypatch.setattr(bot, "_match_bar", lambda gray: "bite")
    step(bot, 0.5)
    assert bot.phase == bot.BITE
    assert bot.last_bite == 0.5


def test_casting_loss_and_pending_timeout_fail_cycle(monkeypatch):
    bot, _rec = make_bot(cast_loss_timeout_ms=800, pending_timeout_ms=3000)
    monkeypatch.setattr(bot, "_match_key", lambda gray: (None, 0.0))
    monkeypatch.setattr(bot, "_match_bar", lambda gray: None)

    bot.set_phase(bot.CASTING, 0.0)
    bot.last_bar = 0.0
    step(bot, 0.7)
    assert bot.phase == bot.CASTING
    step(bot, 0.9)
    assert bot.phase == bot.IDLE
    assert bot.cycle_failures == 1

    bot.set_phase(bot.PENDING, 2.0)
    step(bot, 4.9)
    assert bot.phase == bot.PENDING
    step(bot, 5.1)
    assert bot.cycle_failures == 2
    assert "bar MEMANCING tidak muncul" in bot.last_failure


def test_focus_loss_shifts_macro_timers():
    bot, _rec = make_bot()
    bot.phase_time = 2.0
    bot.stage_time = 3.0
    bot.inv_step_time = 4.0
    bot.inv_title_seen = 5.0
    bot.last_press = 6.0
    bot.last_bar = 7.0
    bot.last_bite = 8.0

    bot.handle_focus_loss(10.0)
    bot.handle_focus_regained(13.0)

    assert bot.phase_time == 5.0
    assert bot.stage_time == 6.0
    assert bot.inv_step_time == 7.0
    assert bot.inv_title_seen == 8.0
    assert bot.last_press == 9.0
    assert bot.last_bar == 10.0
    assert bot.last_bite == 11.0
    assert bot._focus_lost_at is None


def test_too_many_failed_cycles_stops_bot(monkeypatch):
    bot, _rec = make_bot(max_failed_cycles=4)
    monkeypatch.setattr(bot, "_match_key", lambda gray: (None, 0.0))
    monkeypatch.setattr(bot, "_match_bar", lambda gray: None)
    bot.set_phase(bot.IDLE, 0.0)
    bot.phase_time = 0.0
    bot.cycle_failures = 4

    step(bot, 1.0)

    assert bot.stopped is True
    assert bot.stop_ok is False
    assert "siklus gagal" in bot.stop_reason

def test_late_panel_enters_inventory_without_resending_chat(monkeypatch):
    bot, rec = make_bot()
    monkeypatch.setattr(bot, "_match_key", lambda gray: (None, 0.0))
    monkeypatch.setattr(bot, "_match_bar", lambda gray: None)
    bot.set_phase(bot.OPENING, 0.0)
    bot.open_wait = True
    bot.stage_time = 0.0
    bot.attempts = 0

    monkeypatch.setattr(bot, "_match_title", lambda gray: None)
    step(bot, 1.9)
    assert bot.phase == bot.OPENING
    assert bot.open_wait is False
    assert rec.keys == []

    monkeypatch.setattr(bot, "_match_title", lambda gray: {"score": 0.9})
    step(bot, 2.0)
    assert bot.phase == bot.INVENTORY
    assert rec.keys == []
    assert bot.inv_step == "BAIT"
    assert bot.inv_title_seen == 2.0
