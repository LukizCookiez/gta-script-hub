"""Tes alur inventaris macro: buka lewat chat, klik Cacing, lalu Gunakan."""

from __future__ import annotations

import asyncio

import numpy as np

from autofish.bot import Bot
from autofish.config import DEFAULT_CONFIG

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


def patch_inventory(monkeypatch, bot, title=True, selected=True):
    monkeypatch.setattr(bot, "_match_key", lambda gray: (None, 0.0))
    monkeypatch.setattr(bot, "_match_bar", lambda gray: None)
    monkeypatch.setattr(
        bot, "_match_title", lambda gray: {"score": 0.95} if title else None
    )
    monkeypatch.setattr(bot, "_locate_bait", lambda gray: (547.0, 392.0, 0.91))
    monkeypatch.setattr(bot, "_locate_use", lambda gray: (1120.0, 534.0, 0.93))
    state = {"selected": selected}
    monkeypatch.setattr(bot, "_bait_selected", lambda frame, point: state["selected"])
    return state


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


def test_inventory_clicks_bait_then_use_after_selection_delay(monkeypatch):
    bot, rec = make_bot(bait_click_delay_ms=280)
    patch_inventory(monkeypatch, bot)
    bot.set_phase(bot.INVENTORY, 0.0)
    bot.inv_title_seen = 0.0
    bot.inv_step = "BAIT"
    bot.inv_step_time = 0.0

    step(bot, 1.0)

    assert rec.clicks == [(547.0, 392.0, 0.045)]
    assert bot.inv_step == "SELECT"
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
    assert bot.inv_step == "SELECT"


def test_inventory_selection_lost_before_use_reclicks_bait(monkeypatch):
    bot, rec = make_bot(bait_click_delay_ms=280)
    state = patch_inventory(monkeypatch, bot)
    bot.set_phase(bot.INVENTORY, 0.0)
    bot.inv_title_seen = 0.0
    bot.inv_step = "BAIT"
    bot.inv_step_time = 0.0

    step(bot, 1.0)
    step(bot, 1.05)
    assert bot.inv_step == "USE"

    state["selected"] = False
    step(bot, 1.10)
    assert bot.inv_step == "SELECT"
    assert bot.inv_select_retries == 1
    assert rec.clicks == [(547.0, 392.0, 0.045), (547.0, 392.0, 0.045)]

    state["selected"] = True
    step(bot, 1.15)
    assert bot.inv_step == "USE"
    step(bot, 1.43)
    assert rec.clicks[-1] == (1120.0, 534.0, 0.045)
    assert bot.inv_step == "WAIT_CLOSE"


def test_inventory_selection_never_registers_fails_after_retries(monkeypatch):
    bot, rec = make_bot(worm_verify_timeout_ms=700, worm_select_retries=2)
    patch_inventory(monkeypatch, bot, selected=False)
    bot.set_phase(bot.INVENTORY, 0.0)
    bot.inv_title_seen = 0.0
    bot.inv_step = "BAIT"
    bot.inv_step_time = 0.0

    step(bot, 1.0)
    assert bot.inv_step == "SELECT"
    step(bot, 1.7)
    assert bot.inv_select_retries == 1
    assert bot.inv_step == "SELECT"
    step(bot, 2.4)
    assert bot.inv_select_retries == 2
    step(bot, 3.1)
    assert bot.phase == bot.IDLE
    assert bot.cycle_failures == 1
    assert "Cacing tidak terpilih" in bot.last_failure
    assert len(rec.clicks) == 3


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
    assert "tidak tertutup" in bot.last_failure
    assert len(rec.clicks) == 2


def test_wait_close_reselects_bait_when_selection_cleared(monkeypatch):
    bot, rec = make_bot(use_retry_ms=900, bait_click_delay_ms=280)
    state = patch_inventory(monkeypatch, bot, selected=False)
    bot.set_phase(bot.INVENTORY, 0.0)
    bot.inv_title_seen = 0.0
    bot.inv_step = "WAIT_CLOSE"
    bot.inv_step_time = 0.0
    bot.inv_bait_point = (547.0, 392.0)
    bot.inv_use_point = (1120.0, 534.0)
    bot.inv_use_clicked = True
    bot.inv_use_retries = 0

    step(bot, 0.9)
    assert bot.inv_step == "SELECT"
    assert bot.inv_use_clicked is False
    assert bot.inv_select_retries == 1
    assert rec.clicks == [(547.0, 392.0, 0.045)]

    state["selected"] = True
    step(bot, 0.95)
    assert bot.inv_step == "USE"
    step(bot, 1.23)
    assert rec.clicks[-1] == (1120.0, 534.0, 0.045)
    assert bot.inv_step == "WAIT_CLOSE"
    assert bot.inv_use_clicked is True


def test_bait_selected_reads_cyan_cell_fill():
    bot, _rec = make_bot()
    frame = np.zeros((H, W, 3), dtype=np.uint8)
    point = (547.0, 392.0)
    assert bot._bait_selected(frame, point) is False
    hw = int(round(0.030 * W))
    hh = int(round(0.052 * H))
    frame[
        int(point[1]) - hh : int(point[1]) + hh,
        int(point[0]) - hw : int(point[0]) + hw,
    ] = (76, 155, 140)
    assert bot._bait_selected(frame, point) is True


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
