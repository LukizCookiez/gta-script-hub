import numpy as np
import pytest

from automine.config import Settings
from automine.engine import Engine, Halt
from automine.vision import Observation, Radar


def step(bot, now, scene=0, **flags):
    return bot.step(now, Observation(scene=np.full((8, 8), scene, np.uint8), **flags))


def depart(**options):
    bot = Engine(Settings(dx_per_degree=2, **options), print)
    dx = step(bot, 0, prompt_smelt=True).dx
    assert dx and bot.state == "VERIFY_UNSTUCK"
    for i in range(1, 60):
        action = step(bot, i * 0.1, scene=30)
        dx += action.dx
        if action.walk:
            break
    assert bot.state == "WALK_TO_MINE" and action.walk
    assert dx == 360
    return bot, i * 0.1


def mining(**options):
    bot, t = depart(**options)
    assert step(bot, t + 0.2, prompt_mine=True, chat_lines=1).alt
    opened = step(bot, t + 0.4, scanner=True, chat_lines=1)
    assert not opened.walk and not opened.alt
    assert bot.state == "MINIGAME_LOOP"
    return bot, t + 0.4


def test_full_cycle_and_cooldown():
    bot, t = mining(zone_extra_sec=0.55)
    for i in range(7):
        target = (725 + i * 40, 518)
        assert step(bot, t + 0.1, scanner=True, target=target).click == target
        assert not step(bot, t + 0.2, scanner=True, target=(972, 560)).click
        assert not step(bot, t + 0.6, scanner=True, target=target).click
        step(bot, t + 0.8, scanner=True)
        t += 1
    step(bot, t, chat_lines=1, rock=True)
    assert bot.state == "CONFIRM_ROCK"
    step(bot, t + 0.4, chat_lines=1)
    assert bot.state == "TURN_TO_SMELTER"
    assert step(bot, t + 0.5, beacon=0.72).dx > 0
    assert not step(bot, t + 0.6, beacon=0.32).dx
    assert step(bot, t + 0.7, beacon=0.32).dx < 0
    assert step(bot, t + 0.9, beacon=0.52).walk
    assert step(bot, t + 0.9, red_fraction=0.8).walk
    assert step(bot, t + 1.5, red_fraction=0.1).alt
    assert bot.state == "START_SMELTING"
    assert step(bot, t + 3.1).walk
    step(bot, t + 3.2, smelter=True)
    step(bot, t + 14, smelter=True)
    step(bot, t + 14.1)
    assert bot.state == "WAIT_SMELTING"
    assert step(bot, t + 14.6).dx
    step(bot, t + 15.2, scene=18, chat_lines=1)
    assert bot.state == "BACK_UP_SMELTER" and bot.cycles == 1
    back = step(bot, t + 15.8, scene=18, chat_lines=1)
    assert back.back and not back.walk and not back.alt
    step(bot, t + 15.9, scene=18, chat_lines=1)
    assert bot.state == "TURN_TO_MINE"


def test_replay_reaches_wall_after_red_curtain_before_pressing_alt():
    bot, t = mining()
    for i in range(6):
        assert step(bot, t + 1 + i, scanner=True, target=(720 + i * 60, 610)).click
    step(bot, t + 7, rock=True, chat_lines=2)
    step(bot, t + 7.4, rock=True, chat_lines=2)
    assert step(bot, t + 8, beacon=0.47).walk
    # 34.5, 35.1, 35.5 seconds in the recording: the tint fades before the prompt.
    assert step(bot, t + 11.1, scene=20, red_fraction=0.483).walk
    assert step(bot, t + 11.7, scene=40, red_fraction=0.149).walk
    action = step(bot, t + 12.1, scene=60, red_fraction=0.407, prompt_smelt=True)
    assert action.alt and not action.walk


def test_zone_never_extends_configured_walk_limit():
    bot, t = mining(walk_smelter_sec=3, zone_extra_sec=2)
    step(bot, t + 1, rock=True)
    step(bot, t + 1.5)
    assert step(bot, t + 2, beacon=0.52).walk
    assert step(bot, t + 4.8, scene=50, red_fraction=0.8).walk
    assert step(bot, t + 5.1, scene=60, red_fraction=0.5).alt


def test_initial_rock_and_stuck_retries_are_bounded():
    bot = Engine(Settings(retries=1), print)
    assert step(bot, 0, rock=True, prompt_smelt=True).alt
    step(bot, 0.3, smelter=True)
    step(bot, 12)
    assert step(bot, 12.5).dx
    assert step(bot, 13.5).alt
    step(bot, 14, smelter=True)
    step(bot, 25)
    with pytest.raises(Halt):
        step(bot, 25.6, rock=True)


def test_wait_existing_panel_and_timeout():
    bot = Engine(Settings(), print)
    assert not step(bot, 0, smelter=True).alt
    assert bot.state == "WAIT_SMELTING"
    with pytest.raises(Halt):
        step(bot, 19, smelter=True)


def test_start_guard_no_prompt_no_input():
    bot = Engine(Settings(), print)
    assert not step(bot, 0).dx
    with pytest.raises(Halt):
        step(bot, 3)


def test_calibration_does_not_round_probe_or_steering_to_zero():
    bot = Engine(Settings(dx_per_degree=-0.1, turn_step_deg=1), print)
    assert step(bot, 0, prompt_smelt=True).dx == -1
    bot, t = mining()
    step(bot, t + 1, rock=True)
    step(bot, t + 1.5)
    bot.cfg = Settings(dx_per_degree=-0.1)
    assert step(bot, t + 2, beacon=0.565).dx == -1


def test_post_smelt_retries_when_still_inside_checkpoint():
    bot = Engine(Settings(retries=1), print)
    step(bot, 0, smelter=True)
    step(bot, 11.9)
    assert step(bot, 12.4, red_fraction=0.75).alt
    step(bot, 13, smelter=True)
    step(bot, 25)
    with pytest.raises(Halt):
        step(bot, 25.6, red_fraction=0.75)


def test_stuck_start_guard_ignores_small_red_objects():
    bot = Engine(Settings(), print)
    assert step(bot, 0, prompt_smelt=True, red_fraction=0.02).dx


def test_smelt_if_prompt_over_checkpoint_tint():
    bot = Engine(Settings(), print)
    assert step(bot, 0, prompt_smelt=True, red_fraction=0.31).alt


def test_smelter_flicker_during_probe_is_bounded():
    bot = Engine(Settings(retries=1), print)
    step(bot, 0, smelter=True)
    for t in (2, 5):
        step(bot, t)
        assert step(bot, t + 0.4).dx
        if t == 2:
            assert not step(bot, t + 0.5, smelter=True).alt
        else:
            with pytest.raises(Halt):
                step(bot, t + 0.5, smelter=True)


def test_failed_probe_is_not_deducted_from_next_turn():
    bot = Engine(Settings(dx_per_degree=2), print)
    assert step(bot, 0, prompt_smelt=True).dx
    assert step(bot, 1.1).dx < 0
    step(bot, 1.5, smelter=True)
    step(bot, 12.6)
    dx = step(bot, 13.1).dx
    for i in range(1, 50):
        action = step(bot, 13.1 + i * 0.1, scene=40)
        dx += action.dx
        if action.walk:
            break
    assert action.walk and dx == 360


def test_scan_timeout_closes_only_verified_x_and_waits_before_alt():
    bot, t = mining(retries=1)
    assert not step(bot, t + 6.9, scanner=True, close=(1230, 315)).click
    assert step(bot, t + 7.1, scanner=True, close=(1230, 315)).click == (1230, 315)
    assert not step(bot, t + 7.5, scanner=True).alt
    assert not step(bot, t + 8, prompt_mine=True).alt
    assert not step(bot, t + 8.99, prompt_mine=True).alt
    assert bot.state == "CLOSE_SCANNER"
    assert step(bot, t + 9.01, prompt_mine=True).alt
    assert not step(bot, t + 10.2, scanner=True).alt
    assert not step(bot, t + 17.1, scanner=True, close=(1230, 315)).click
    assert step(bot, t + 17.3, scanner=True, close=(1230, 315)).click == (1230, 315)


def test_timeout_without_close_button_is_safe():
    bot, t = mining()
    with pytest.raises(Halt):
        step(bot, t + 8, scanner=True)


def test_green_target_is_not_clicked_by_default():
    bot, t = mining(retries=1, green_target_persist_sec=0.55)
    green = (900, 520)
    assert not step(bot, t + 0.1, scanner=True, green_target=green).click
    click = step(bot, t + 0.66, scanner=True, green_target=green, close=(1230, 315))
    assert click.click is None
    assert not step(bot, t + 2, scanner=True, green_target=green).click
    red = (1100, 490)
    assert step(bot, t + 2.1, scanner=True, green_target=green, target=red).click == red
    assert bot.clicks == 1


def test_stationary_red_reclicks_but_never_closes_before_full_timeout():
    bot, t = mining(retries=2)
    red = (980, 520)
    assert step(bot, t + 0.1, scanner=True, target=red).click == red
    assert not step(bot, t + 1.09, scanner=True, target=red).click
    for attempt, when in enumerate((t + 1.11, t + 2.12, t + 3.13), start=1):
        assert step(bot, when, scanner=True, target=red).click == red
        assert bot.reclick_count == attempt
    assert (
        step(bot, t + 3.14, scanner=True, target=red, close=(1230, 315)).click is None
    )
    for delay in (4.2, 5.3, 6.4, 7.09):
        assert step(
            bot, t + delay, scanner=True, target=red, close=(1230, 315)
        ).click != (1230, 315)
    action = step(bot, t + 7.11, scanner=True, target=red, close=(1230, 315))
    assert action.click == (1230, 315)
    assert bot.state == "CLOSE_SCANNER"


def test_short_green_flash_is_ignored_and_missing_frames_do_not_reset_deadline():
    bot, t = mining()
    green = (910, 530)
    assert not step(bot, t + 0.1, scanner=True, green_target=green).click
    assert not step(bot, t + 0.35, scanner=True, green_target=green).click
    assert not step(bot, t + 0.4, scanner=True).click
    assert not step(bot, t + 6.9, scanner=True, close=(1230, 315)).click
    assert step(bot, t + 7.1, scanner=True, close=(1230, 315)).click == (1230, 315)


def test_cancelled_scanner_reopens_mining_with_alt_without_halt():
    bot, t = mining(retries=1)
    step(bot, t + 7.1, scanner=True, close=(1230, 315))
    assert not step(bot, t + 7.2).alt
    action = step(bot, t + 8.21, scanner=False, prompt_mine=True)
    assert action.alt and bot.state == "START_MINING"
    assert not bot.carrying
    for n in range(1, 6):
        assert not step(bot, t + 8.21 + n * 1.1 - 0.2).alt
        retry = step(bot, t + 8.21 + n * 1.1)
        assert retry.alt and not retry.walk and not retry.click
    assert step(bot, t + 14, scanner=True, target=(900, 520)).click == (900, 520)
    step(bot, t + 14.5, rock=True)
    step(bot, t + 15)
    assert bot.carrying and bot.scanner_reopens == 0


def test_reopen_budget_survives_successive_cancelled_panels():
    bot, t = mining(retries=0, scanner_reopen_max_retries=4)
    for n in range(5):
        assert step(bot, t + 7.1, scanner=True, close=(1230, 315)).click == (1230, 315)
        assert not step(bot, t + 7.5).alt
        if n == 4:
            with pytest.raises(Halt, match="4 percobaan"):
                step(bot, t + 8.6)
            break
        assert step(bot, t + 8.6).alt and not bot.carrying
        t += 9
        step(bot, t, scanner=True)
        assert bot.scanner_reopens == n + 1


def test_initial_retry_still_requires_prompt_until_scanner_seen():
    bot, t = depart(retries=0)
    assert step(bot, t + 0.2, prompt_mine=True).alt
    bot.guided = True
    for i in range(1, 5):
        assert step(bot, t + 0.2 + i * 1.6, prompt_mine=True).alt
    with pytest.raises(Halt, match="Prompt tambang"):
        step(bot, t + 8.3)


def test_reopen_retries_stay_at_mine_without_prompt_after_verified_close():
    bot, t = mining(retries=0)
    bot.guided = True
    assert step(bot, t + 7.1, scanner=True, close=(1230, 315)).click
    assert not step(bot, t + 7.2).alt
    for i in range(1, 6):
        action = step(bot, t + 7.2 + i * 1.1)
        assert action.alt and not action.walk and not bot.carrying
    assert not step(bot, t + 13, scanner=True).alt
    assert bot.state == "MINIGAME_LOOP"


def test_progress_wins_at_deadline_and_chat_or_jitter_cannot_extend_it():
    bot, t = mining()
    panel = dict(scanner=True, close=(1230, 315))
    assert step(bot, t + 7.1, target=(900, 520), **panel).click == (900, 520)
    assert step(bot, t + 14.2, target=(913, 520), **panel).click == (913, 520)
    assert not step(bot, t + 21.3, density_fill_px=115, **panel).click
    assert not step(bot, t + 28.4, density_fill_px=185, **panel).click
    action = step(bot, t + 35.3, target=(925, 520), density_fill_px=187, **panel)
    assert action.click != panel["close"]
    assert step(bot, t + 35.5, chat_lines=4, **panel).click == panel["close"]


def test_hover_update_aborts_pending_close():
    bot, t = mining()
    assert step(bot, t + 7.1, scanner=True, close=(1230, 315)).click
    fresh = Observation(np.zeros((8, 8), np.uint8), scanner=True, density_fill_px=115)
    assert not bot.verify_click(fresh, t + 7.25)
    assert bot.state == "MINIGAME_LOOP"
    assert not step(bot, t + 14.2, scanner=True, close=(1230, 315)).click


@pytest.mark.parametrize("closing", [False, True])
def test_scanner_lost_during_hover_prevents_click(closing):
    bot, t = mining()
    args = {"close": (1230, 315)} if closing else {"target": (900, 520)}
    assert step(bot, t + 7.1, scanner=True, **args).click
    fresh = Observation(np.zeros((8, 8), np.uint8), scanner=False)
    assert not bot.verify_click(fresh, t + 7.2)
    assert bot.state == "CONFIRM_ROCK" and not bot.carrying


def test_longer_timeout_and_stationary_red_after_seventh_dot():
    bot, t = mining(target_timeout_sec=8)
    for i in range(7):
        red = (750 + i * 40, 500)
        assert step(bot, t + i, scanner=True, target=red).click == red
    panel = dict(scanner=True, target=red, close=(1230, 315))
    assert step(bot, t + 13.9, **panel).click == red
    assert step(bot, t + 14.1, **panel).click == panel["close"]


def test_click_count_never_proves_a_rock_was_obtained():
    bot, t = mining()
    for i in range(7):
        assert step(bot, t + 1 + i, scanner=True, target=(750 + 40 * i, 500)).click
    step(bot, t + 8)
    step(bot, t + 8.5)
    assert bot.state == "CONFIRM_ROCK" and not bot.carrying
    assert step(bot, t + 10, prompt_mine=True).alt


def test_park_cursor_defaults_off():
    bot, t = mining()
    action = step(bot, t + 0.1, scanner=True, target=(900, 520))
    assert action.click == (900, 520)
    assert action.park_cursor is False
    bot, t = mining(park_cursor=True)
    assert step(bot, t + 0.1, scanner=True, target=(900, 520)).park_cursor


def test_smelt_walk_spams_alt_until_panel_then_waits_without_alt():
    bot = Engine(Settings(dx_per_degree=3, smelt_alt_spam_start_delay_sec=1.5), print)
    bot._start_walk(
        Observation(np.zeros((8, 8), np.uint8), radar=Radar(-8, -17, 155)), False
    )
    early = step(bot, 1.0, radar=Radar(-7, -12, 160), red_fraction=0.8)
    assert early.walk and not early.alt
    tap = step(bot, 1.6, radar=Radar(-6, -10, 160), red_fraction=0.8)
    assert tap.walk and tap.alt
    panel = step(bot, 1.8, radar=Radar(-5, -9, 160), smelter=True)
    assert not panel.walk and not panel.alt and bot.state == "WAIT_SMELTING"
    assert not step(bot, 2.1, radar=Radar(-5, -9, 160), smelter=True).alt


@pytest.mark.parametrize("state", ["WALK_TO_SMELTER", "START_SMELTING", "NUDGE_SMELT"])
def test_busy_without_panel_stops_inputs_and_finishes_without_retry(state):
    bot = guided_walk(False)
    bot.carrying = True
    bot._enter(state)
    wall = Radar(0.2, -0.1, 90)
    busy = step(bot, 2, smelt_busy=True, rock=True)
    assert not busy.alt and not busy.walk and not busy.back
    assert bot.state == "WAIT_SMELTING"
    assert not step(bot, 21, smelt_busy=True, radar=wall, rock=True).alt
    assert not step(bot, 21.1, radar=wall, rock=True).alt
    assert not step(bot, 21.5, radar=wall, rock=True).alt
    assert not step(bot, 21.6, radar=wall, smelt_busy=True).alt
    assert not step(bot, 21.7, radar=wall, red_fraction=0.6).dx
    probe = step(bot, 22.1, radar=wall, red_fraction=0.6)
    assert probe.dx and not probe.alt
    assert not step(bot, 22.7, radar=Radar(0.2, -0.1, 98), red_fraction=0.6).alt
    assert bot.state == "BACK_UP_SMELTER" and bot.cycles == 1 and bot.failures == 0
    assert step(bot, 22.8, radar=Radar(0.2, -0.1, 98)).back


def test_smelt_walk_spams_alt_with_prompt_before_corner():
    bot = guided_walk(False)
    approach = step(bot, 2, radar=Radar(-3, -4, 160), prompt_smelt=True)
    assert approach.walk and approach.alt
    assert approach.alt_hold_sec == bot.cfg.alt_hold_sec
    busy = step(bot, 2.3, radar=Radar(-2.5, -3.5, 160), smelt_busy=True)
    assert not busy.walk and not busy.alt and bot.state == "WAIT_SMELTING"


def test_smelt_retry_outside_checkpoint_reacquires_beacon_route():
    bot = Engine(Settings(dx_per_degree=3), print)
    bot.guided = True
    bot.carrying = True
    bot._enter("START_SMELTING")
    action = step(bot, 2, radar=Radar(-5, -7, 30), beacon=None)
    assert action.dx and bot.state == "TURN_TO_SMELTER"


def test_old_chat_and_panel_flicker_cannot_confirm_rock():
    bot, t = mining()
    step(bot, t + 0.5, chat_lines=1)
    step(bot, t + 0.6, scanner=True, chat_lines=1)
    assert bot.state == "MINIGAME_LOOP"
    step(bot, t + 1, chat_lines=1)
    step(bot, t + 1.5, chat_lines=1)
    assert bot.state == "CONFIRM_ROCK"
    step(bot, t + 1.6, chat_lines=2)
    assert bot.state == "TURN_TO_SMELTER"


def test_missing_beacon_does_not_start_blind_walk():
    bot, t = mining(retries=0)
    step(bot, t + 1, rock=True)
    step(bot, t + 1.5)
    assert step(bot, t + 2).dx
    with pytest.raises(Halt):
        step(bot, t + 15)


def test_beacon_sweep_keeps_one_direction_and_pauses_for_render():
    bot = Engine(
        Settings(
            dx_per_degree=3,
            turn_timeout_sec=1,
            beacon_render_pause_sec=0.12,
            retries=3,
        ),
        print,
    )
    bot._enter("TURN_TO_SMELTER")

    first = step(bot, 0.0)
    pause = step(bot, 0.04)
    second = step(bot, 0.13)
    retry_step = step(bot, 1.1)
    timeout_pause = step(bot, 1.15)
    after_timeout = step(bot, 1.23)

    assert first.dx > 0
    assert not pause.dx and retry_step.dx > 0 and not timeout_pause.dx
    assert second.dx > 0 and after_timeout.dx > 0


def test_mine_stall_recovers_with_back_left_and_can_run_past_7_5_seconds():
    bot = Engine(
        Settings(
            dx_per_degree=3,
            max_walk_sec=12,
            mine_stall_recovery_sec=0.35,
            mine_stall_max_retries=12,
        ),
        print,
    )
    bot._start_walk(
        Observation(np.zeros((8, 8), np.uint8), radar=Radar(0, 0, -80)), True
    )
    assert step(bot, 4.1, radar=Radar(-6, -8.6, -18)).walk

    release = step(bot, 5.2, radar=Radar(-6, -8.6, -18))
    recovery = step(bot, 5.4, radar=Radar(-6, -8.6, -18))
    resumed = step(bot, 5.8, radar=Radar(-6.5, -9.2, -18))
    late_progress = step(bot, 8.2, radar=Radar(-7.2, -13, -18))

    assert not release.walk and not release.back and not release.left
    assert recovery.back and recovery.left and not recovery.walk
    assert resumed.walk
    assert late_progress.walk and not late_progress.back


def test_mine_stall_retry_budget_is_separate_from_general_retry_limit():
    bot = Engine(Settings(dx_per_degree=3, retries=0, mine_stall_max_retries=2), print)
    bot._start_walk(
        Observation(np.zeros((8, 8), np.uint8), radar=Radar(0, 0, -80)), True
    )
    first = step(bot, 1.2, radar=Radar(0, 0, -80))
    assert not first.walk
    step(bot, 1.5, radar=Radar(0, 0, -80))
    second = step(bot, 2.7, radar=Radar(0, 0, -80))
    assert not second.walk
    step(bot, 3.0, radar=Radar(0, 0, -80))
    with pytest.raises(Halt, match="pemulihan macet"):
        step(bot, 4.2, radar=Radar(0, 0, -80))


def test_timed_walk_nudge_and_limit():
    bot, t = depart(stop_on_prompt=False, retries=1, walk_mine_sec=1.0)
    assert step(bot, t + 0.5, prompt_mine=True).walk
    assert step(bot, t + 1.1).alt
    assert step(bot, t + 2.7).walk
    assert step(bot, t + 3).alt
    with pytest.raises(Halt):
        step(bot, t + 5)


def test_stuck_walk_releases_w_recovers_and_uses_own_retry_limit():
    bot, t = depart(retries=1, mine_stall_max_retries=1)
    release = step(bot, t + 1.6, scene=30)
    assert not release.walk and not release.back and not release.left
    recovery = step(bot, t + 1.8, scene=30)
    assert recovery.back and recovery.left and not recovery.walk
    assert step(bot, t + 2.1, scene=30).walk
    with pytest.raises(Halt):
        step(bot, t + 3.2, scene=30)


def test_missing_mine_prompt_stops_before_alt():
    bot, t = depart()
    with pytest.raises(Halt, match="prompt"):
        step(bot, t + 6, scene=20)


def test_radar_follows_wall_then_turns_into_corridor():
    bot = Engine(Settings(dx_per_degree=3), print)
    assert step(bot, 0, prompt_smelt=True, radar=Radar(0, 0, 0)).dx
    assert not step(bot, 1.1, radar=Radar(0, 0, 8)).alt
    assert step(bot, 1.2, radar=Radar(0, 0, 8)).dx < 0
    assert step(bot, 1.7, radar=Radar(0, 0, -80)).walk
    assert step(bot, 1.9, radar=Radar(-1, 0, -80)).dx == 0
    corner = step(bot, 2.8, radar=Radar(-2.5, 0, -80))
    assert corner.walk and 0 < corner.dx <= 45
    assert step(bot, 3.1, scene=10, radar=Radar(-3, -1, -21)).walk
    assert not step(bot, 3.2).walk
    with pytest.raises(Halt, match="radar"):
        step(bot, 4)


def test_radar_steers_back_to_wall_after_beacon():
    bot, t = mining()
    step(bot, t + 1, rock=True)
    step(bot, t + 1.5)
    assert step(bot, t + 2, beacon=0.5, radar=Radar(-8, -16, 153)).walk
    assert step(bot, t + 2.3, radar=Radar(-7, -14, 153)).dx > 0
    assert step(bot, t + 3.5, scene=20, radar=Radar(-2, -1, 160)).dx < 0
    settle = step(bot, t + 4, prompt_smelt=True, radar=Radar(0, 0, 90))
    assert not settle.walk and not settle.alt
    assert step(bot, t + 4.4, prompt_smelt=True, radar=Radar(0, 0, 90)).alt


def guided_walk(mine):
    bot = Engine(Settings(dx_per_degree=3), print)
    start = Radar(0, 0, -80) if mine else Radar(-8, -17, 155)
    bot._start_walk(Observation(np.zeros((8, 8), np.uint8), radar=start), mine)
    return bot


def test_walk_progress_outlives_the_old_midpoint_deadline():
    bot = guided_walk(True)
    assert step(bot, 4.1, scene=20, radar=Radar(-6, -8.6, -18)).walk
    assert step(bot, 5.8, scene=40, radar=Radar(-7, -13, -18)).walk
    assert step(bot, 9.7, scene=60, radar=Radar(-8, -15, -18)).walk
    assert step(bot, 11.1, scene=80, radar=Radar(-8.5, -15.6, -18)).walk
    bot = guided_walk(False)
    assert step(bot, 5.6, scene=20, radar=Radar(-7, -12, 160)).walk


def test_on_arrival_release_w_face_wall_and_wait_for_delayed_prompt():
    bot = guided_walk(False)
    step(bot, 3.8, scene=20, radar=Radar(-5, -8, 160))
    step(bot, 5.3, scene=40, radar=Radar(-2.5, -2.4, 160))
    turn = step(bot, 7.3, scene=70, radar=Radar(-0.05, 0.0, 90))
    assert not turn.walk and not turn.alt and not turn.dx
    settle = step(bot, 7.5, radar=Radar(-0.05, 0.0, 30), prompt_smelt=True)
    assert not settle.walk and not settle.alt
    assert step(bot, 7.9, radar=Radar(-0.05, 0.0, 0), prompt_smelt=True).alt


def test_late_mine_prompt_does_not_cause_overshoot_or_unverified_retry():
    bot = guided_walk(True)
    stop = step(bot, 4.4, scene=20, radar=Radar(-9, -16.6, -20))
    assert not stop.walk and not stop.alt
    assert step(bot, 4.8, radar=Radar(-9, -17, -20), prompt_mine=True).alt
    with pytest.raises(Halt, match="Prompt tambang"):
        step(bot, 6.5, radar=Radar(-9, -17, -20))


def test_stuck_camera_without_rock_does_not_spam_smelter():
    bot = Engine(Settings(dx_per_degree=3), print)
    initial = Radar(0, 0, 0)
    assert step(bot, 0, prompt_smelt=True, radar=initial).dx
    assert not step(bot, 0.21, prompt_smelt=True, radar=initial).dx
    retry = step(bot, 1.1, prompt_smelt=True, radar=initial)
    assert retry.dx == -24 and not retry.alt
    with pytest.raises(Halt, match="kamera"):
        step(bot, 2.2, prompt_smelt=True, radar=initial)


def test_second_camera_probe_uses_new_heading_even_on_plain_wall():
    bot = Engine(Settings(dx_per_degree=3), print)
    initial = Radar(0, 0, 0)
    assert step(bot, 0, prompt_smelt=True, radar=initial).dx == 24
    assert step(bot, 1, scene=10, radar=initial).dx == -24
    step(bot, 1.6, scene=10, radar=Radar(0, 0, -8))
    assert bot.state == "TURN_TO_MINE"


def test_one_degree_camera_calibration_can_pass_on_flat_wall():
    bot = Engine(Settings(dx_per_degree=3, turn_step_deg=1), print)
    assert step(bot, 0, prompt_smelt=True, radar=Radar(0, 0, 0)).dx == 3
    step(bot, 0.7, radar=Radar(0, 0, 1.2))
    assert bot.state == "TURN_TO_MINE"


def test_gradual_steering_and_progress_before_midpoint():
    bot = guided_walk(True)
    observed = Radar(-5, -3.44, -8.1)
    turn = step(bot, 3.8, radar=observed)
    assert turn.walk and -20 < turn.dx < 0
    assert step(bot, 3.91, radar=observed).dx == 0
    assert step(bot, 5.6, radar=Radar(-6, -7.19, -5)).walk
    assert step(bot, 6.3, radar=Radar(-6.4, -8.6, -16)).walk
    assert step(bot, 9.6, radar=Radar(-8.7, -16.2, -16), prompt_mine=True).alt


def test_stationary_radar_beats_moving_crowd_and_recovers_once_per_stall():
    bot = guided_walk(True)
    stuck = Radar(-5.63, -4.94, -22)
    assert step(bot, 2, radar=stuck, scene=30, ground_view=True).dy < 0
    assert not step(bot, 2.3, radar=stuck, ground_view=True).dy
    release = step(bot, 3.3, radar=stuck, scene=70)
    assert not release.walk and not release.back and not release.left
    recover = step(bot, 3.5, radar=stuck)
    assert recover.back and recover.left and not recover.walk
    assert step(bot, 3.9, radar=stuck).walk
    assert not step(bot, 4.1, radar=stuck).dx


def test_escape_start_wall_before_steering_right_into_corridor():
    bot = guided_walk(True)
    stuck = Radar(0.2, 0.1, -80)
    release = step(bot, 1.2, radar=stuck)
    assert not release.walk and not release.back and not release.left
    recovery = step(bot, 1.5, radar=stuck)
    assert recovery.back and recovery.left and not recovery.walk
    escape = step(bot, 1.8, radar=Radar(0.1, 0.2, -95))
    assert escape.walk and escape.dx > 0
    assert step(bot, 2.5, radar=Radar(-2.3, 0.6, -110)).dx > 0
    assert step(bot, 5.6, radar=Radar(-5.13, -3.04, -16.5)).walk
    assert step(bot, 7.1, radar=Radar(-6, -6.1, -16.5)).walk


def test_mine_probe_only_at_pile_and_never_repeats_blindly():
    bot = guided_walk(True)
    pile = Radar(-8.8, -16.6, -18)
    assert not step(bot, 5.1, radar=pile).walk
    assert step(bot, 6.1, radar=pile).alt
    with pytest.raises(Halt, match="Prompt tambang"):
        step(bot, 8.1, radar=pile)
    bot = guided_walk(True)
    off_route = Radar(-5, -16.6, -15)
    assert not step(bot, 5.1, radar=off_route).alt
    with pytest.raises(Halt):
        step(bot, 7, radar=off_route)


def test_recent_checkpoint_and_wall_can_replace_obscured_prompt():
    bot = guided_walk(False)
    bot.carrying = True
    step(bot, 3.6, radar=Radar(-5, -8, 160))
    step(bot, 5.6, radar=Radar(-2, -1, 115), red_fraction=0.96)
    wall = Radar(0.25, -0.18, 40)
    tap = step(bot, 6.1, radar=wall, red_fraction=0.26)
    assert not tap.walk and not tap.alt
    assert step(bot, 6.95, radar=wall).alt
    assert bot.state == "START_SMELTING"
    retry_wait = step(bot, 8.55, radar=wall)
    assert not retry_wait.walk and not retry_wait.back
    assert step(bot, 8.95, radar=wall).alt


def test_stale_red_does_not_authorize_smelt():
    bot = guided_walk(False)
    bot.cfg = Settings(dx_per_degree=3, allow_alt_probe=False)
    assert step(bot, 2, radar=Radar(-6, -9, 160), red_fraction=0.9).walk
    step(bot, 4, radar=Radar(-3, -2, 140))
    wall = Radar(0.25, -0.18, -10)
    wait = step(bot, 6.5, radar=wall)
    assert not wait.walk and not wait.alt
    with pytest.raises(Halt, match="[Pp]rompt"):
        step(bot, 7.4, radar=wall)


def test_walk_timeout_cannot_force_probe_while_facing_away_from_wall():
    bot = guided_walk(False)
    bot.cfg = Settings(dx_per_degree=3, allow_alt_probe=False)
    step(bot, 4, radar=Radar(-5, -8, 160))
    step(bot, 9, radar=Radar(-2, -1, 115), red_fraction=0.96)
    arrived = step(bot, 11.1, radar=Radar(0.25, -0.18, 110))
    assert not arrived.walk and not arrived.alt
    with pytest.raises(Halt, match="[Pp]rompt"):
        step(bot, 12.0, radar=Radar(0.25, -0.18, 110))


def test_smelt_retry_aims_at_prompt_and_stops_for_server_notice():
    bot = guided_walk(False)
    bot.carrying = True
    wall = Radar(0.25, -0.18, 45)
    assert not step(bot, 4, radar=wall, prompt_smelt=True).alt
    assert step(bot, 4.4, radar=wall, prompt_smelt=True).alt
    nudge = step(bot, 6.0, radar=wall, prompt_smelt=True, smelt_x=0.31)
    assert not nudge.walk and not nudge.back and nudge.dx < 0 and not nudge.alt
    assert not step(bot, 6.2, radar=wall).walk
    retry = step(bot, 6.4, radar=wall)
    assert retry.alt and not retry.walk
    clear = step(bot, 6.7, radar=wall, no_rock=True, red_fraction=0.34)
    assert not clear.alt and not clear.walk and not bot.carrying
    step(bot, 7.4, radar=Radar(0.28, 0.71, 53), red_fraction=0.3)
    assert bot.state == "TURN_TO_MINE" and bot.cycles == 0


def test_no_rock_on_start_never_presses_alt_over_tint():
    bot = Engine(Settings(), print)
    action = step(bot, 0, prompt_smelt=True, red_fraction=0.31, no_rock=True)
    assert not action.alt and action.dx


def test_radar_can_lock_after_a_late_hud_render():
    bot, t = depart()
    turn = step(bot, t + 0.2, radar=Radar(-3, -1, -80))
    assert turn.walk and turn.dx > 0
    assert not step(bot, t + 0.4).walk


def test_route_limit_also_bounds_walk_without_radar():
    bot, t = depart(max_walk_sec=2, walk_mine_sec=5)
    with pytest.raises(Halt, match="prompt"):
        step(bot, t + 2.1, scene=20)


def test_disabled_probe_never_sends_alt_on_red_alone():
    bot = Engine(Settings(allow_alt_probe=False), print)
    bot._start_walk(Observation(np.zeros((8, 8), np.uint8)), False)
    assert step(bot, 0.1, red_fraction=0.9).walk
    with pytest.raises(Halt, match="prompt"):
        step(bot, 1.4, scene=20)


def test_lost_radar_blocks_nudge_even_if_prompt_is_visible():
    bot = guided_walk(False)
    assert step(bot, 5, radar=Radar(0, 0, 20), prompt_smelt=True).alt is False
    assert step(bot, 5.4, radar=Radar(0, 0, 20), prompt_smelt=True).alt
    with pytest.raises(Halt, match="radar"):
        step(bot, 7.0, prompt_smelt=True)


def test_second_probe_cannot_drop_an_existing_radar_lock():
    bot = Engine(Settings(dx_per_degree=3), print)
    assert step(bot, 0, prompt_smelt=True, radar=Radar(0, 0, 0)).dx == 24
    assert step(bot, 1).dx == -24
    step(bot, 1.6, scene=20)
    assert not step(bot, 1.7).dx
    with pytest.raises(Halt, match="radar"):
        step(bot, 2.3)


def test_nudge_guard_waits_without_alt_when_radar_stalls_near_panel(capsys):
    bot = guided_walk(False)
    bot.carrying = True
    wall = Radar(0.25, -0.18, 64)
    assert step(bot, 4, radar=wall, prompt_smelt=True).alt is False
    assert step(bot, 4.4, radar=wall, prompt_smelt=True).alt
    assert bot.state == "START_SMELTING"
    scores = {"smelter": 0.806, "scanner": 0.315}
    nudge = step(bot, 6.0, radar=wall, prompt_smelt=True, scores=scores)
    assert not nudge.walk and not nudge.back and bot.state == "NUDGE_SMELT"
    wait = step(bot, 6.4, radar=Radar(0.26, -0.18, 64), scores=scores)
    assert not wait.alt and not wait.walk
    assert bot.state == "WAIT_SMELTING"
    assert bot.smelt_retries == 0
    assert "Panel peleburan belum muncul" not in bot.attempts
    out = capsys.readouterr().out
    assert "delta_posisi=0.01" in out
    assert "Reset retry peleburan" in out
    hidden = step(bot, 6.9, radar=Radar(0.26, -0.18, 64), scores=scores)
    assert not hidden.alt and not hidden.dx


def test_smelt_prompt_off_target_homes_instead_of_alt(monkeypatch):
    bot = guided_walk(False)
    step(bot, 4, radar=Radar(-5, -8, 160))
    step(bot, 5, radar=Radar(-2.6, -2.2, 120))
    prompt = step(bot, 5.2, radar=Radar(-0.8, -0.2, 95), prompt_smelt=True)
    assert not prompt.walk and not prompt.alt and prompt.walk_hold_sec == 0.12
    assert prompt.dx < 0
    assert bot.state == "WALK_TO_SMELTER"
    near = step(bot, 5.5, radar=Radar(0.25, -0.18, 95), prompt_smelt=True)
    assert not near.alt and not near.walk
    assert step(bot, 5.9, radar=Radar(0.25, -0.18, 95), prompt_smelt=True).alt


def test_smelt_prompt_at_y_over_limit_steers_toward_target():
    bot = guided_walk(False)
    step(bot, 4, radar=Radar(-5, -8, 160))
    step(bot, 5, radar=Radar(-2.6, -2.2, 120))
    # Live failure: prompt visible at (-0.14, 0.32), too early and y > 0.30.
    off = step(bot, 5.2, radar=Radar(-0.14, 0.32, 95), prompt_smelt=True)
    assert not off.alt and off.walk_hold_sec == 0.12
    # Heading 38° (north-east in radar coords) lowers y back into range.
    assert off.dx < 0
    assert bot.state == "WALK_TO_SMELTER"


def test_smelt_walk_stops_by_two_dimensional_radius_after_legacy_timers():
    bot = guided_walk(False)
    bot.cfg = Settings(walk_smelter_sec=0.5, zone_extra_sec=0, max_walk_sec=4)
    assert step(bot, 1, radar=Radar(-4, -6, 160), red_fraction=0.8).walk
    assert step(bot, 3, radar=Radar(-2, -2, 122)).walk
    far_up = step(bot, 5, radar=Radar(0.1, 1.2, 90))
    assert not far_up.walk and far_up.walk_hold_sec == 0.12 and not far_up.alt
    assert not step(bot, 5.1, radar=Radar(0.1, 0.1, 90)).walk
    far = step(bot, 5.2, radar=Radar(0.99, 0.1, 90), prompt_smelt=True)
    assert not far.walk and not far.alt and far.walk_hold_sec == 0.12


def test_smelt_walk_max_timeout_still_protects_against_stuck_radar():
    bot = guided_walk(False)
    bot.cfg = Settings(walk_smelter_sec=0.5, max_walk_sec=4)
    stuck = Radar(-4, -6, 160)
    assert step(bot, 1, radar=stuck).walk
    assert step(bot, 4.9, radar=stuck).walk
    with pytest.raises(Halt, match="macet"):
        step(bot, 5.1, radar=stuck)


def test_final_arrival_rotation_caps_dx_even_with_large_calibration():
    bot = guided_walk(False)
    bot.cfg = Settings(dx_per_degree=8)
    route = step(bot, 4, radar=Radar(-5, -8, 100))
    assert route.walk and route.dx == 45
    step(bot, 5.2, radar=Radar(-2.5, -2.4, 160))
    turn = step(bot, 7.3, radar=Radar(-0.3, -0.2, 90))
    assert not turn.walk and not turn.alt
    assert -45 <= turn.dx <= 45 and turn.walk_hold_sec == 0.12


def test_smelt_retry_off_target_repositions_instead_of_alt():
    bot = guided_walk(False)
    bot.carrying = True
    good = Radar(0.25, -0.18, 95)
    assert not step(bot, 4, radar=good, prompt_smelt=True).alt
    assert step(bot, 4.4, radar=good, prompt_smelt=True).alt
    bot.cfg = Settings(dx_per_degree=3, panel_timeout_sec=1.5)
    bad = Radar(0.65, 0.45, 95)
    retry = step(bot, 6.0, radar=bad, prompt_smelt=True)
    assert not retry.alt and not retry.walk
    assert bot.state == "WALK_TO_SMELTER"
    homing = step(bot, 6.1, radar=bad, prompt_smelt=True)
    assert not homing.alt and not homing.walk
    assert homing.walk_hold_sec == 0.12 and homing.dx < 0


def test_smelt_endgame_releases_w_then_alts_from_the_prompt_window():
    bot = guided_walk(False)
    bot.carrying = True
    edge = step(bot, 4, radar=Radar(-0.12, 0.45, 78.8), prompt_smelt=True)
    assert not edge.walk and not edge.alt and edge.walk_hold_sec == 0.12
    assert edge.dx < 0
    # Live failure: prompt seen while still moving at the window edge
    # (0.85, 0.23); release W and settle instead of ALT-ing mid-slide.
    stop = step(bot, 4.5, radar=Radar(0.85, 0.23, 63.7), prompt_smelt=True)
    assert not stop.walk and not stop.alt and stop.walk_hold_sec is None
    assert not step(bot, 4.6, radar=Radar(0.85, 0.23, 63.7), prompt_smelt=True).alt
    # The server accepts ALT from a wider area than the radar target, so a
    # settled prompt still taps here instead of walking past the spot.
    assert step(bot, 4.9, radar=Radar(0.85, 0.23, 63.7), prompt_smelt=True).alt

    # Prompt at the calibrated target: brake first, ALT only after settling.
    inside = guided_walk(False)
    inside.carrying = True
    brake = step(inside, 2, radar=Radar(0.55, -0.05, 30), prompt_smelt=True)
    assert not brake.walk and not brake.alt
    assert step(inside, 2.5, radar=Radar(0.55, -0.05, 30), prompt_smelt=True).alt


def test_cycle_completion_resets_smelt_retry_counters():
    bot = Engine(Settings(), print)
    bot.carrying = True
    bot.smelt_retries = 2
    bot.attempts["Panel peleburan belum muncul"] = 1
    bot._enter("VERIFY_UNSTUCK")
    bot.entered = 0
    bot.scene = np.zeros((8, 8), np.uint8)
    bot.probe_heading = None
    bot.probe_attempt = 1
    action = step(bot, 1, scene=40)
    assert not action.alt and bot.state == "BACK_UP_SMELTER"
    assert bot.cycles == 1
    assert bot.smelt_retries == 0
    assert "Panel peleburan belum muncul" not in bot.attempts


def test_post_smelt_backs_up_before_turning_to_mine():
    bot = guided_walk(False)
    bot.carrying = True
    bot._enter("VERIFY_UNSTUCK")
    bot.entered = 0
    bot.scene = np.zeros((8, 8), np.uint8)
    bot.probe_heading = None
    bot.probe_attempt = 1
    wall = Radar(0.25, -0.18, 45)
    step(bot, 1, scene=40, radar=wall)
    assert bot.state == "BACK_UP_SMELTER" and bot.cycles == 1
    back = step(bot, 1.1, radar=wall)
    assert back.back and not back.walk and not back.dx and not back.alt
    still = step(bot, 1.6, radar=Radar(0.05, -0.4, 45))
    assert still.back and bot.state == "BACK_UP_SMELTER"
    done = step(bot, 1.66, radar=Radar(0.05, -0.4, 45))
    assert not done.back and bot.state == "TURN_TO_MINE"
    turn = step(bot, 1.76, radar=Radar(0.05, -0.4, 5))
    assert turn.dx and not turn.back and bot.state == "TURN_TO_MINE"


def test_hovered_green_disk_parks_cursor_without_waiting_for_timeout():
    bot, t = mining()
    green = (945, 562)
    first = step(bot, t + 0.1, scanner=True, green_target=green)
    assert first.park and not first.click
    # The park must not repeat while the pointer is already off the disk.
    assert not step(bot, t + 0.2, scanner=True, green_target=green).park
    # Fresh frame after the park: the same disk is red again and clickable.
    assert step(bot, t + 0.3, scanner=True, target=green).click == green
    assert bot.state == "MINIGAME_LOOP"


def test_green_target_park_stays_off_when_cursor_is_parked_after_click():
    bot, t = mining(park_cursor=True)
    assert not step(bot, t + 0.1, scanner=True, green_target=(945, 562)).park


def test_arrival_keeps_a_shallow_turn_instead_of_steering_to_minus_ten():
    bot = guided_walk(False)
    step(bot, 4, radar=Radar(-5, -8, 160))
    step(bot, 5.2, radar=Radar(-2.5, -2.4, 160))
    turn = step(bot, 7.3, radar=Radar(-0.39, -0.24, 90))
    assert not turn.walk and not turn.alt
    assert 0 <= turn.dx <= 45 and turn.walk_hold_sec == 0.12
    # A second frame at the target must not slam the camera further.
    again = step(bot, 7.5, radar=Radar(-0.03, -0.06, 90))
    assert not again.walk and not again.alt and again.dx <= turn.dx


def test_turn_to_smelter_caps_dx_and_waits_for_a_new_beacon_reading(capsys):
    bot = Engine(Settings(dx_per_degree=5, turn_step_deg=15), print)
    bot._enter("TURN_TO_SMELTER")
    beacon = 0.928125
    first = step(bot, 0.0, beacon=beacon)
    assert first.dx == 45
    # Same rendered frame: no repeat correction.
    assert not step(bot, 0.2, beacon=beacon).dx
    moved = step(bot, 0.4, beacon=0.901)
    assert moved.dx and abs(moved.dx) <= 45
    assert "batasi dx=75->45" in capsys.readouterr().out


def test_nudge_smelt_backs_off_instead_of_pushing_w_inside_red_zone(capsys):
    bot = guided_walk(False)
    bot.carrying = True
    wall = Radar(0.92, 0.28, 76)
    assert not step(bot, 4, radar=Radar(0.25, -0.18, 45), prompt_smelt=True).alt
    assert step(bot, 4.4, radar=Radar(0.25, -0.18, 45), prompt_smelt=True).alt
    retry = step(bot, 6.0, radar=wall, red_fraction=0.825)
    assert retry.back and not retry.walk and bot.state == "NUDGE_SMELT"
    assert "back=True" in capsys.readouterr().out
    # Mid-nudge keeps reversing, then releases the key for a fresh frame.
    assert step(bot, 6.1, radar=wall, red_fraction=0.825).back
    settle = step(bot, 6.4, radar=Radar(0.60, 0.24, 76), red_fraction=0.700)
    assert not settle.back and not settle.walk and not settle.alt
    assert "tunggu frame segar" in capsys.readouterr().out


def test_nudge_smelt_does_not_push_w_inside_smelter_zone():
    bot = guided_walk(False)
    bot.carrying = True
    wall = Radar(0.25, -0.18, 45)
    assert not step(bot, 4, radar=wall, prompt_smelt=True).alt
    assert step(bot, 4.4, radar=wall, prompt_smelt=True).alt
    retry = step(
        bot, 6.0, radar=wall, prompt_smelt=True, smelt_x=0.70, red_fraction=0.80
    )
    assert not retry.walk and not retry.back and not retry.alt
    settled = step(
        bot, 6.4, radar=wall, prompt_smelt=True, smelt_x=0.70, red_fraction=0.80
    )
    assert settled.alt and not settled.walk
