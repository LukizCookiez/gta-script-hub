"""Tes alur inventaris: settle sebelum klik, verifikasi seleksi, retry, dan ALT/N/Y."""

from __future__ import annotations

import asyncio
import json

import numpy as np
import pytest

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


def _rects():
    sx, sy = W / 1024.0, H / 768.0
    cells = []
    for row in range(4):
        for col in range(5):
            x0 = int(round((120 + col * 84) * sx))
            y0 = int(round((170 + row * 78) * sy))
            x1 = int(round((120 + col * 84 + 70) * sx))
            y1 = int(round((170 + row * 78 + 64) * sy))
            cells.append((x0, y0, x1, y1))
    buttons = []
    for row in range(4):
        x0 = int(round(545 * sx))
        x1 = int(round((545 + 100) * sx))
        y0 = int(round((205 + row * 55) * sy))
        y1 = int(round((205 + row * 55 + 22) * sy))
        buttons.append((x0, y0, x1, y1))
    return cells, buttons


def inventory_frame(highlight: int | None = None, target: int | None = None):
    gray = np.full((H, W), 100, dtype=np.uint8)
    cells, buttons = _rects()
    for x0, y0, x1, y1 in cells:
        gray[y0:y1, x0:x1] = 228
    if highlight is not None:
        x0, y0, x1, y1 = cells[highlight]
        ring = 6
        gray[y0:y1, x0 : x0 + ring] = 255
        gray[y0:y1, x1 - ring : x1] = 255
        gray[y0 : y0 + ring, x0:x1] = 255
        gray[y1 - ring : y1, x0:x1] = 255
    for x0, y0, x1, y1 in buttons:
        gray[y0:y1, x0:x1] = 0
    return np.stack([gray, gray, gray], axis=-1)


def blank_frame():
    return np.zeros((H, W), dtype=np.uint8)


def make_bot(**overrides):
    cfg = dict(DEFAULT_CONFIG)
    cfg.update(
        widescreen="off",
        bait_click_delay_ms=100,
        use_retry_ms=900,
    )
    cfg.update(overrides)
    rec = Recorder()
    bot = Bot(cfg, actuator=rec, quiet=True)
    bot.prepare(W, H)
    return bot, rec


def step(bot, now, frame):
    asyncio.run(bot.tick(now, frame))


def phase_times(bot, phase):
    return [tr["t"] for tr in bot.transitions if tr["to"] == phase]


def test_inventory_settle_before_worm_click():
    bot, rec = make_bot(inv_settle_ms=420, inv_ready_frames=2)
    frame = inventory_frame()
    bot.set_phase(bot.WAIT_INV_READY, 0.0)
    for t in (0.0, 0.1, 0.2, 0.3):
        step(bot, t, frame)
        assert rec.clicks == [], "klik terjadi sebelum settle/panel stabil"
    assert bot.phase == bot.WAIT_INV_READY
    step(bot, 0.45, frame)
    assert bot.phase == bot.SELECT_WORM
    assert rec.clicks == []
    step(bot, 0.46, frame)
    assert len(rec.clicks) == 1
    assert phase_times(bot, bot.SELECT_WORM) == [0.45]
    assert bot.phase == bot.VERIFY_WORM
    notes = [tr for tr in bot.transitions if tr["to"] == bot.SELECT_WORM]
    assert any("settle" in tr["note"] for tr in notes)


def test_highlight_and_action_panel_confirm_selection(monkeypatch):
    bot, rec = make_bot()
    cells, buttons = _rects()
    target = 7
    cx0, cy0, cx1, cy1 = cells[target]
    center = ((cx0 + cx1) / 2.0, (cy0 + cy1) / 2.0)
    monkeypatch.setattr(bot, "_locate_bait", lambda gray: (center[0], center[1], 0.95))
    monkeypatch.setattr(bot, "_match_bar", lambda gray: None)

    bot.set_phase(bot.SELECT_WORM, 0.0)
    step(bot, 0.01, inventory_frame())
    assert rec.clicks[0][:2] == pytest.approx(center)
    assert rec.clicks[0][2] == pytest.approx(bot.select_hold)
    assert bot.phase == bot.VERIFY_WORM

    # Belum ada highlight: tetap VERIFY_WORM.
    step(bot, 0.05, inventory_frame())
    assert bot.phase == bot.VERIFY_WORM

    step(bot, 0.10, inventory_frame(highlight=target))
    assert bot.phase == bot.CLICK_USE
    assert bot.use_click_at == pytest.approx(0.10 + bot.bait_delay)
    use_note = [tr for tr in bot.transitions if tr["to"] == bot.CLICK_USE][-1]["note"]
    assert "Item terpilih" in use_note

    # Sebelum jeda Gunakan belum diklik.
    step(bot, 0.15, inventory_frame(highlight=target))
    assert len(rec.clicks) == 1

    step(bot, 0.21, inventory_frame(highlight=target))
    assert len(rec.clicks) == 2
    bx0, by0, bx1, by1 = buttons[1]
    assert rec.clicks[1][:2] == pytest.approx(
        ((bx0 + bx1) / 2.0, (by0 + by1) / 2.0)
    )
    assert bot.phase == bot.VERIFY_USE

    step(bot, 0.25, blank_frame())
    assert bot.phase == bot.WAIT_BITE


def test_worm_selection_is_retried_when_highlight_missing():
    bot, rec = make_bot(worm_verify_timeout_ms=200, worm_select_retries=2)
    monkeypatch = pytest.MonkeyPatch()
    try:
        monkeypatch.setattr(bot, "_match_bar", lambda gray: None)
        bot.set_phase(bot.SELECT_WORM, 0.0)
        step(bot, 0.01, inventory_frame())
        assert len(rec.clicks) == 1
        step(bot, 0.10, inventory_frame())
        assert bot.phase == bot.VERIFY_WORM
        assert len(rec.clicks) == 1
        step(bot, 0.25, inventory_frame())
        assert bot.phase == bot.SELECT_WORM
        step(bot, 0.26, inventory_frame())
        assert len(rec.clicks) == 2
        assert bot.phase == bot.VERIFY_WORM
    finally:
        monkeypatch.undo()


def test_use_retry_reselects_worm_when_panel_stays_open(monkeypatch):
    bot, rec = make_bot(
        use_retry_ms=100,
        use_verify_timeout_ms=1000,
        worm_select_retries=1,
        worm_verify_timeout_ms=200,
    )
    cells, _buttons = _rects()
    target = 3
    cx0, cy0, cx1, cy1 = cells[target]
    center = ((cx0 + cx1) / 2.0, (cy0 + cy1) / 2.0)
    monkeypatch.setattr(bot, "_locate_bait", lambda gray: (center[0], center[1], 0.95))
    monkeypatch.setattr(bot, "_match_bar", lambda gray: None)

    bot.set_phase(bot.CLICK_USE, 0.0)
    bot.use_click_at = 0.0
    step(bot, 0.01, inventory_frame())
    assert len(rec.clicks) == 1
    assert bot.phase == bot.VERIFY_USE

    # Panel tetap terbuka setelah use_retry_ms -> pilih ulang umpan.
    step(bot, 0.20, inventory_frame())
    assert bot.phase == bot.SELECT_WORM
    step(bot, 0.21, inventory_frame())
    assert len(rec.clicks) == 2
    assert rec.clicks[1][:2] == pytest.approx(center)
    assert bot.phase == bot.VERIFY_WORM
    step(bot, 0.22, inventory_frame(highlight=target))
    assert bot.phase == bot.CLICK_USE


def test_post_fish_alt_n_y_gated_ordered_and_retried(tmp_path):
    bot, rec = make_bot(
        post_fish_settle_ms=100,
        post_fish_gap_ms=100,
        post_fish_verify_ms=200,
        post_fish_attempts=2,
        post_fish_timeout_ms=2000,
        reset_stable_ms=100,
        post_fish_hold_ms=90,
    )
    state = {"key": "ALT"}
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(
            bot,
            "_match_key",
            lambda gray: (state["key"], 0.9 if state["key"] else 0.0),
        )
        mp.setattr(bot, "_match_bar", lambda gray: None)
        mp.setattr(bot, "_anchor_signature", lambda gray: None)

        bot._start_post_fish(10.0)
        step(bot, 10.05, blank_frame())
        assert rec.keys == []

        step(bot, 10.15, blank_frame())
        assert [k for k, _h in rec.keys] == ["ALT"]
        assert rec.keys[-1][1] == pytest.approx(bot.post_hold)
        assert bot.phase == bot.POST_FISH_ALT

        # Prompt belum berubah setelah post_verify -> retry ALT.
        step(bot, 10.40, blank_frame())
        assert [k for k, _h in rec.keys] == ["ALT", "ALT"]
        assert bot.phase == bot.POST_FISH_ALT

        # Prompt berganti ke N -> maju ke POST_FISH_N, kirim setelah gap.
        state["key"] = "N"
        step(bot, 10.45, blank_frame())
        assert bot.phase == bot.POST_FISH_N
        step(bot, 10.50, blank_frame())
        assert len(rec.keys) == 2
        step(bot, 10.60, blank_frame())
        assert [k for k, _h in rec.keys][-1] == "N"

        state["key"] = "Y"
        step(bot, 10.65, blank_frame())
        assert bot.phase == bot.POST_FISH_Y
        step(bot, 10.70, blank_frame())
        assert len(rec.keys) == 3
        step(bot, 10.80, blank_frame())
        assert [k for k, _h in rec.keys][-1] == "Y"
        assert bot.phase == bot.POST_FISH_Y

        state["key"] = None
        step(bot, 10.85, blank_frame())
        assert bot.phase == bot.VERIFY_RESET
        assert bot.post_done == ["ALT", "N", "Y"]

        step(bot, 10.90, blank_frame())
        assert bot.phase == bot.VERIFY_RESET
        step(bot, 11.05, blank_frame())
        assert bot.phase == bot.RECAST

    names = [k for k, _h in rec.keys]
    assert names == ["ALT", "ALT", "N", "Y"]
    assert all(hold == pytest.approx(bot.post_hold) for _k, hold in rec.keys)
    phase_sequence = [tr["to"] for tr in bot.transitions]
    for expected in (
        bot.POST_FISH_ALT,
        bot.POST_FISH_N,
        bot.POST_FISH_Y,
        bot.VERIFY_RESET,
        bot.RECAST,
    ):
        assert expected in phase_sequence
    assert phase_sequence.index(bot.POST_FISH_ALT) < phase_sequence.index(bot.POST_FISH_N)
    assert phase_sequence.index(bot.POST_FISH_N) < phase_sequence.index(bot.POST_FISH_Y)

    diag = bot.save_diagnostics(tmp_path / "diag.json")
    payload = json.loads(diag.read_text(encoding="utf-8"))
    assert payload["post_done"] == ["ALT", "N", "Y"]
    assert [name for _t, name in payload["press_log"]] == ["ALT", "ALT", "N", "Y"]
    assert payload["metrics"]["width"] == W
    assert payload["transitions"][-1]["to"] == bot.RECAST


def test_post_fish_skipped_when_prompt_absent():
    bot, rec = make_bot(post_fish_settle_ms=100, post_fish_timeout_ms=2000)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(bot, "_match_key", lambda gray: (None, 0.0))
        mp.setattr(bot, "_match_bar", lambda gray: None)
        mp.setattr(bot, "_anchor_signature", lambda gray: None)
        bot._start_post_fish(0.0)
        step(bot, 0.05, blank_frame())
        assert bot.phase == bot.POST_FISH_ALT
        step(bot, 0.20, blank_frame())
        assert bot.phase == bot.VERIFY_RESET
        assert rec.keys == []
        assert bot.key_presses == 0


def test_catch_goes_to_post_fish_or_recast_when_disabled():
    bot, _rec = make_bot(post_fish_enabled=False)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(bot, "_match_bar", lambda gray: None)
        mp.setattr(bot, "_match_key", lambda gray: (None, 0.0))
        bot.last_bite = 0.0
        bot.set_phase(bot.BITE, 0.0)
        step(bot, 0.5, blank_frame())
        assert bot.catches == 1
        assert bot.phase == bot.RECAST

    bot2, _rec2 = make_bot(post_fish_enabled=True)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(bot2, "_match_bar", lambda gray: None)
        mp.setattr(bot2, "_match_key", lambda gray: (None, 0.0))
        bot2.last_bite = 0.0
        bot2.set_phase(bot2.BITE, 0.0)
        step(bot2, 0.5, blank_frame())
        assert bot2.catches == 1
        assert bot2.phase == bot2.POST_FISH_ALT


def test_idle_respects_cast_toggle_and_delay():
    bot, _rec = make_bot(cast_enabled=False, idle_delay_ms=300)
    bot.phase = bot.IDLE
    bot.phase_time = 0.0
    step(bot, 10.0, blank_frame())
    assert bot.phase == bot.IDLE
    assert bot.cycle_count == 0

    bot2, _rec2 = make_bot(cast_enabled=True, idle_delay_ms=300)
    bot2.phase = bot2.IDLE
    bot2.phase_time = 0.0
    step(bot2, 0.1, blank_frame())
    assert bot2.phase == bot2.IDLE
    assert bot2.cycle_count == 0
    step(bot2, 0.35, blank_frame())
    assert bot2.phase == bot2.OPEN_INV
    assert bot2.cycle_count == 1


def test_fail_cycle_pauses_and_stops_after_max_failures():
    bot, _rec = make_bot(
        idle_delay_ms=300, fail_retry_delay_ms=900, max_failed_cycles=2
    )
    bot.set_phase(bot.OPEN_INV, 0.0)
    bot._fail_cycle(5.0, "inventaris tidak terbuka")
    assert bot.phase == bot.IDLE
    assert bot.cycle_failures == 1
    assert bot.last_failure == "inventaris tidak terbuka"
    assert bot.phase_time == pytest.approx(5.0 - bot.idle_delay + bot.fail_pause)

    step(bot, 5.5, blank_frame())
    assert bot.phase == bot.IDLE
    assert bot.cycle_count == 0
    step(bot, 6.25, blank_frame())
    assert bot.phase == bot.OPEN_INV
    assert bot.cycle_count == 1

    bot.cycle_failures = 2
    bot.set_phase(bot.IDLE, 10.0)
    bot.phase_time = 10.0 - bot.idle_delay - bot.fail_pause
    step(bot, 10.1, blank_frame())
    assert bot.stopped is True
    assert bot.stop_ok is False
    assert "terlalu banyak siklus gagal" in bot.stop_reason


def test_key_prompt_spam_guard_retries_only_after_interval():
    bot, rec = make_bot(retry_same_key_ms=500, key_hold_ms=80)
    bot.set_phase(bot.IDLE, 0.0)
    bot._on_key_prompt(1.0, "N", 0.95)
    assert bot.phase == bot.BITE
    assert [k for k, _h in rec.keys] == ["N"]
    assert rec.keys[-1][1] == pytest.approx(bot.key_hold)

    bot._on_key_prompt(1.05, "N", 0.95)
    bot._on_key_prompt(1.20, "N", 0.95)
    assert [k for k, _h in rec.keys] == ["N"]

    bot._on_key_prompt(1.70, "N", 0.95)
    assert [k for k, _h in rec.keys] == ["N", "N"]

    bot._on_key_prompt(1.71, "Y", 0.95)
    assert [k for k, _h in rec.keys] == ["N", "N", "Y"]
    assert bot.cur_key == "Y"
    assert bot.key_presses == 3
