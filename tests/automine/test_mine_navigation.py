import cv2
import numpy as np
import pytest

from automine.config import Settings
from automine.engine import Action, Engine, Halt
from automine.vision import Observation, Radar, Vision


def observe(radar=None, **flags):
    return Observation(np.zeros((8, 8), np.uint8), radar=radar, **flags)


def live(**options):
    return Engine(Settings(dry_run=False, dx_per_degree=3, **options), lambda _: None)


def test_unrecognized_hud_cannot_trigger_blind_rotation():
    bot = live()
    missing = observe(prompt_smelt=True, radar_reason="north=0.531")
    assert bot.step(0, missing) == Action()
    with pytest.raises(Halt, match="radar"):
        bot.step(2.1, missing)
    bot = live()
    bot._enter("TURN_TO_SMELTER")
    assert bot.step(0, observe(beacon=0.5)) == Action()
    with pytest.raises(Halt, match="radar"):
        bot.step(1, observe())


@pytest.mark.parametrize("prompt", [True, False])
def test_progress_and_panel_override_timers_and_alt(prompt):
    bot = live(walk_mine_sec=0.5, max_walk_sec=3, stop_on_prompt=prompt)
    bot._start_walk(observe(Radar(0, 0, -80)), True)
    assert not bot.step(0.7, observe(Radar(-1, 0, -80))).alt
    a = bot.step(1.5, observe(Radar(-4, -3, -20)))
    assert a.walk and a.alt and a.alt_hold_sec == bot.cfg.alt_spam_hold_sec
    assert not bot.step(1.6, observe(Radar(-4, -3, -20))).alt
    for t, y in [(2, -6), (4, -9), (6, -12), (8, -15.3)]:
        a = bot.step(t, observe(Radar(-8, y, -15)))
        assert a.walk and a.alt
    panel = bot.step(8.3, observe(scanner=True, target=(900, 530)))
    assert not panel.walk and not panel.alt and panel.click == (900, 530)
    assert bot.state == "MINIGAME_LOOP"


def test_return_turn_uses_short_arc_and_never_needs_beacon():
    bot = live()
    bot._begin_scan(observe(scanner=True, chat_lines=1))
    pile = Radar(-8.9, -16.8, -16)
    assert not bot.step(1, observe(pile, chat_lines=2)).alt
    bot.step(1.3, observe(pile, chat_lines=2))
    assert bot.state == "TURN_TO_SMELTER" and bot.carrying
    for i, angle in enumerate([-16, 10, 40, 70, 100, 130]):
        turn = bot.step(1.4 + i * 0.2, observe(Radar(-8.9, -16.8, angle), beacon=0.5))
        assert 0 < turn.dx <= 45 and not turn.walk and not turn.alt
    start = bot.step(2.7, observe(Radar(-8.9, -16.8, 158)))
    assert start.walk and not start.alt
    # Delay elapsed, but the character is still in the mine interaction zone.
    assert not bot.step(4.7, observe(Radar(-8.6, -16, 158), prompt_mine=True)).alt
    assert not bot.step(5, observe(Radar(-8.5, -15.5, 158))).alt
    assert bot.step(5.3, observe(Radar(-7, -12, 158))).alt
    assert not bot.step(5.4, observe(Radar(-7, -12, 158))).alt
    assert bot.step(5.8, observe(smelter=True)) == Action()
    assert bot.state == "WAIT_SMELTING"


def test_turn_across_north_wrap_and_loss_of_radar():
    bot = live()
    bot._enter("TURN_TO_SMELTER")
    assert bot.step(0, observe(Radar(-9, -17, -176))).dx < 0
    assert bot.step(0.2, observe(beacon=0.5)) == Action()
    with pytest.raises(Halt, match="radar"):
        bot.step(0.8, observe(beacon=0.5))


def test_mine_alt_continues_at_prompt_until_scanner():
    bot = live()
    bot._start_walk(observe(Radar(0, 0, -80)), True)
    pile = observe(Radar(-8.9, -16.7, -16), prompt_mine=True)
    first = bot.step(5, pile)
    assert first.alt and not first.walk
    assert not bot.step(5.1, pile).alt
    assert bot.step(5.3, pile).alt
    assert bot.step(5.6, observe(scanner=True)) == Action()


def test_stalled_final_approach_is_bounded_even_with_prompt():
    bot = live(max_walk_sec=2)
    stuck = observe(Radar(-1.2, 0, 90), prompt_smelt=True)
    bot._start_walk(stuck, False)
    bot.step(1, stuck)
    with pytest.raises(Halt, match="macet"):
        bot.step(2.1, stuck)


def template(name):
    return cv2.imread(str(Settings().template_dir / f"{name}.png"))


def paste(image, x, y, patch):
    h, w = patch.shape[:2]
    image[y : y + h, x : x + w] = patch


@pytest.mark.parametrize("size", [(1920, 1080), (1280, 720), (1024, 768), (2560, 1440)])
@pytest.mark.parametrize("oval", [False, True])
def test_radar_styles_and_scaled_clicks(size, oval):
    frame = np.full((1080, 1920, 3), 128, np.uint8)
    radar = template("radar")
    if oval:
        gray = cv2.cvtColor(radar, cv2.COLOR_BGR2GRAY)
        interior = np.zeros((200, 200), np.uint8)
        cv2.circle(interior, (100, 100), 88, 255, -1)
        interior[:24] = 0
        radar[(gray < 60) & (interior > 0)] = (166, 187, 181)
        radar[(gray > 140) & (interior > 0)] = (245, 250, 246)
        paste(frame, 111, 822, cv2.resize(radar, (301, 200)))
    else:
        paste(frame, 72, 822, radar)
    paste(frame, 811, 659, template("prompt_smelt"))
    paste(frame, 801, 304, template("scanner"))
    paste(frame, 1199, 293, template("close"))
    cv2.ellipse(frame, (1153, 630), (29, 23), 0, 0, 360, (0, 0, 190), -1)
    vision = Vision(Settings(mine_turn_deg=179))
    obs = vision.read(cv2.resize(frame, size, interpolation=cv2.INTER_AREA))
    assert obs.radar, obs.radar_reason
    assert abs(obs.radar.x) < 1 and abs(obs.radar.y) < 1 and abs(obs.radar.heading) < 2
    assert obs.prompt_smelt and not obs.prompt_mine
    assert obs.scanner and not obs.smelter
    sx, sy = size[0] / 1920, size[1] / 1080
    assert obs.close == pytest.approx((1230 * sx, 315 * sy), abs=2)
    assert obs.target == pytest.approx((1153 * sx, 630 * sy), abs=2)


def test_popup_label_survives_replaced_rock_texture():
    frame = np.zeros((1080, 1920, 3), np.uint8)
    patch = template("rock")
    patch[:71] = (125, 60, 15)
    paste(frame, 1011, 833, patch)
    assert Vision(Settings()).read(frame, "CONFIRM_ROCK").rock
