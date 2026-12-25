import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from automine.config import Settings, load_config
from automine.vision import Vision, movement


@pytest.fixture(scope="module")
def vision():
    return Vision(Settings())


def empty():
    return np.zeros((1078, 1918, 3), dtype=np.uint8)


def paste(frame, name, x, y):
    path = Settings().template_dir / (name + ".png")
    img = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    h, w = img.shape[:2]
    frame[y : y + h, x : x + w] = img


def test_example_and_snapshot(tmp_path):
    example = Path(__file__).parents[2] / "automine" / "config.example.json"
    assert load_config(example) == Settings()
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "autofish": {"hotkey_quit": "F2"},
                "automine": {
                    "template_dir": "images",
                    "hotkey_toggle": "f6",
                    "hotkey_quit": "f7",
                    "dry_run": False,
                    "dx_per_degree": -3.4,
                },
            }
        )
    )
    cfg = load_config(path)
    assert (cfg.hotkey_toggle, cfg.hotkey_quit) == ("F6", "F7")
    assert cfg.template_dir == tmp_path / "images"
    assert not cfg.dry_run and cfg.dx_per_degree == -3.4


@pytest.mark.parametrize(
    "options",
    [
        {"target_roi": [0, 0.2, 1, 0.6]},
        {"target_roi": [0.6, 0.37, 0.2, 0.64]},
        {"target_roi": [0, 0.37, 0.00001, 0.64]},
        {"hotkey_quit": "F8"},
        {"hotkey_toggle": "ALT"},
        {"retries": -1},
        {"dry_run": "false"},
        {"dry_run": False},
        {"target_timeout_sec": float("nan")},
        {"park_cursor": 1},
        {"scanner_reopen_max_retries": True},
        {"scanner_reopen_delay_sec": 0.2},
        {"alt_hold_sec": 1.0},
        {"pitch_dy": 0.5},
        {"max_walk_sec": 99},
        {"allow_alt_probe": 1},
        {"dx_per_degree": 0},
        {"template_dir": []},
        {"unknown": True},
        [],
    ],
)
def test_reject_bad_config(tmp_path, options):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"automine": options}))
    with pytest.raises(ValueError):
        load_config(path)


def test_missing_template_fails_closed(tmp_path):
    with pytest.raises(FileNotFoundError, match="png"):
        Vision(Settings(template_dir=tmp_path))


def test_verified_close_button_recovers_scanner_when_title_score_is_low(vision):
    frame = empty()
    paste(frame, "close", 1199, 293)
    cv2.ellipse(frame, (1153, 680), (29, 23), 0, 0, 360, (0, 0, 185), -1)
    obs = vision.read(frame, "MINIGAME_LOOP")
    assert obs.scores["scanner"] < vision.cfg.match_threshold
    assert obs.scanner and not obs.smelter
    assert obs.close == pytest.approx((1230, 315), abs=1)
    assert obs.target == pytest.approx((1153, 680), abs=1)


def test_target_and_close_require_scanner_or_verified_close(vision):
    frame = empty()
    cv2.ellipse(frame, (1153, 680), (29, 23), 0, 0, 360, (0, 0, 185), -1)
    obs = vision.read(frame)
    assert not obs.scanner and obs.close is None and obs.target is None
    paste(frame, "scanner", 801, 304)
    obs = vision.read(frame)
    assert obs.scanner and not obs.smelter
    assert obs.close is None
    assert obs.target == pytest.approx((1153, 680), abs=1)
    paste(frame, "close", 1199, 293)
    obs = vision.read(frame)
    assert obs.close == pytest.approx((1230, 315), abs=1)
    assert obs.beacon is None


def test_close_button_without_red_fill_does_not_enable_scanner(vision):
    frame = empty()
    path = Settings().template_dir / "close.png"
    image = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    gray = cv2.cvtColor(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
    frame[293 : 293 + gray.shape[0], 1199 : 1199 + gray.shape[1]] = gray
    cv2.ellipse(frame, (1153, 680), (29, 23), 0, 0, 360, (0, 0, 185), -1)
    obs = vision.read(frame, "MINIGAME_LOOP")
    assert obs.scores["close"] >= vision.cfg.match_threshold
    assert not obs.scanner and obs.close is None and obs.target is None


def test_scanner_matches_live_translucent_panel(vision):
    frame = empty()
    fixture = Path(__file__).parent / "fixtures" / "scanner_panel.png"
    crop = cv2.imdecode(np.frombuffer(fixture.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    frame[270 : 270 + crop.shape[0], 730 : 730 + crop.shape[1]] = crop
    obs = vision.read(frame, "START_MINING")
    assert obs.scanner and not obs.smelter
    assert obs.scores["scanner"] >= vision.cfg.match_threshold


def test_scanner_density_bar_tracks_fill_and_ignores_other_blue_objects(vision):
    frame = empty()
    frame[760:778, 702:768] = (190, 111, 68)
    assert vision.read(frame, "MINIGAME_LOOP").density_fill_px is None
    paste(frame, "scanner", 801, 304)
    first = vision.read(frame, "MINIGAME_LOOP").density_fill_px
    assert first is not None
    frame[760:778, 768:835] = (190, 111, 68)
    assert vision.read(frame, "MINIGAME_LOOP").density_fill_px == first + 67
    frame[760:778, 702:835] = (73, 76, 81)
    frame[760:778, 990:1010] = (190, 111, 68)
    assert vision.read(frame, "MINIGAME_LOOP").density_fill_px is None


def test_density_bar_with_fragmented_left_columns_keeps_same_endpoint(vision):
    frame = empty()
    paste(frame, "scanner", 801, 304)
    frame[760:778, 702:768] = (147, 83, 55)
    frame[760:778:2, 702:729] = (73, 76, 81)
    obs = vision.read(frame, "MINIGAME_LOOP")
    assert obs.density_fill_px == 66
    frame[760:778, 702:708] = (73, 76, 81)
    assert vision.read(frame, "MINIGAME_LOOP").density_fill_px == 66


def test_green_target_is_detected_only_as_solid_round_disk(vision):
    frame = empty()
    paste(frame, "scanner", 801, 304)
    cv2.circle(frame, (900, 520), 25, (0, 220, 0), -1)
    assert vision.read(frame).green_target == pytest.approx((900, 520), abs=1)
    cv2.rectangle(frame, (850, 490), (950, 510), (0, 220, 0), -1)
    assert vision.read(frame).green_target is None


@pytest.mark.parametrize(
    "kind", ["outside", "header", "green", "ring", "tiny", "bar", "square", "two"]
)
def test_false_targets(vision, kind):
    frame = empty()
    paste(frame, "scanner", 801, 304)
    paste(frame, "close", 1199, 293)
    red = (0, 0, 190)
    if kind == "bar":
        cv2.rectangle(frame, (800, 500), (930, 515), red, -1)
    elif kind == "square":
        cv2.rectangle(frame, (800, 500), (845, 545), red, -1)
    else:
        pos = {"outside": (300, 500), "header": (700, 320)}.get(kind, (800, 500))
        cv2.circle(
            frame,
            pos,
            6 if kind == "tiny" else 25,
            (0, 200, 0) if kind == "green" else red,
            4 if kind == "ring" else -1,
        )
        if kind == "two":
            cv2.circle(frame, (1100, 470), 25, red, -1)
    assert vision.read(frame).target is None


def test_prompts_chat_and_rock(vision):
    frame = empty()
    paste(frame, "prompt_smelt", 811, 659)
    paste(frame, "smelter", 804, 304)
    paste(frame, "success", 98, 189)
    paste(frame, "success", 98, 169)
    obs = vision.read(frame)
    assert obs.smelter and obs.prompt_smelt and not obs.prompt_mine
    assert not obs.rock and obs.chat_lines == 2 and not obs.scanner
    frame = empty()
    paste(frame, "prompt_mine", 821, 592)
    paste(frame, "rock", 1011, 833)
    obs = vision.read(frame)
    assert obs.prompt_mine and not obs.prompt_smelt and obs.rock


@pytest.mark.parametrize(
    ("prompt", "other"),
    (("prompt_mine", "prompt_smelt"), ("prompt_smelt", "prompt_mine")),
)
def test_prompt_texts_do_not_cross_match_at_shared_alt_prefix(vision, prompt, other):
    frame = empty()
    paste(frame, prompt, 721, 939)
    obs = vision.read(
        frame, "WALK_TO_MINE" if prompt == "prompt_mine" else "WALK_TO_SMELTER"
    )
    assert getattr(obs, prompt)
    assert not getattr(obs, other)
    assert obs.scores[prompt] >= vision.cfg.match_threshold


@pytest.mark.parametrize(
    "prompt, state, other",
    [
        ("prompt_mine", "WALK_TO_MINE", "prompt_smelt"),
        ("prompt_smelt", "WALK_TO_SMELTER", "prompt_mine"),
    ],
)
def test_low_alt_prompt_at_arrival(vision, prompt, state, other):
    frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
    paste(frame, prompt, 721, 939)
    assert getattr(vision.read(frame, state), prompt)
    assert not getattr(vision.read(frame), other)


def test_beacon_and_movement_ignore_hud(vision):
    frame = empty()
    base = vision.read(frame)
    frame[900:, 600:1400] = 220
    frame[:180, 1550:] = 255
    frame[400:800, 870:1020] = 180
    frame[320:344, 1230:1290, 2] = 200
    obs = vision.read(frame)
    assert obs.beacon is None and movement(base.scene, obs.scene) == 0
    frame[:480, 480:970, 2] = 192
    obs = vision.read(frame)
    assert obs.beacon == pytest.approx(725 / 1918, abs=0.01)
    frame[300:750] = 130
    assert movement(base.scene, vision.read(frame).scene) > 5


def test_dark_checkpoint_tint_is_distinct_from_beacon(vision):
    frame = empty()
    frame[:, 1000:] = (56, 48, 108)
    obs = vision.read(frame)
    assert obs.red_fraction == pytest.approx(0.48, abs=0.01)
    assert obs.beacon is None


def test_magenta_beacon_is_detected_and_scored(vision):
    frame = empty()
    magenta = np.array([[[255, 0, 128]]], dtype=np.uint8)
    frame[:480, 480:970] = magenta[0, 0]

    obs = vision.read(frame)

    assert obs.beacon == pytest.approx(725 / 1918, abs=0.01)
    assert obs.beacon_score > 0


def test_radar_requires_north_and_matching_streets(vision):
    frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
    paste(frame, "radar", 72, 822)
    radar = vision.read(frame).radar
    assert (
        radar and abs(radar.heading) < 1 and abs(radar.x) < 0.1 and abs(radar.y) < 0.1
    )
    frame[850:1000, 85:260] = 0
    assert vision.read(frame).radar is None
    paste(frame, "radar", 72, 822)
    frame[820:845, 156:186] = 0
    obs = vision.read(frame)
    assert obs.radar is None and "north" in obs.radar_reason


@pytest.mark.parametrize("scale", [0.8, 0.85, 0.9, 0.973, 1, 1.05, 1.1, 1.15, 1.2])
@pytest.mark.parametrize("name", ["prompt_mine", "prompt_smelt"])
def test_world_prompt_scaled_occluded_and_tinted(vision, scale, name):
    frame = empty()
    frame[:] = (20, 15, 180)
    source = cv2.imread(str(Settings().template_dir / f"{name}.png"))
    text = cv2.resize(source, None, fx=scale, fy=scale)
    h, w = text.shape[:2]
    text[:, w // 4 : w // 2] = (20, 15, 180)
    frame[1020 : 1020 + h, 310 : 310 + w] = cv2.addWeighted(
        text, 0.7, frame[1020 : 1020 + h, 310 : 310 + w], 0.3, 0
    )
    obs = vision.read(frame)
    assert obs.prompt_smelt == (name == "prompt_smelt")
    assert obs.prompt_mine == (name == "prompt_mine")
    if obs.prompt_smelt:
        assert obs.smelt_x == pytest.approx((310 + w / 2) / 1918, abs=0.01)


def test_ground_cue_is_specific_to_mine_walk(vision):
    frame = empty()
    frame[:] = (49, 57, 73)
    assert vision.read(frame, "WALK_TO_MINE").ground_view
    # The container fills the left edge at 03:38.8 in the recording.
    frame[:, :700] = (130, 140, 130)
    assert vision.read(frame, "WALK_TO_MINE").ground_view
    assert not vision.read(frame, "START_SMELTING").ground_view
    assert not vision.read(empty(), "WALK_TO_MINE").ground_view


def test_notice_requires_the_whole_phrase_in_the_notification_area(vision):
    from automine.vision import _NOTICE

    frame = empty()
    text = _NOTICE[:, :, None] * 235
    frame[35:45, 120:332] = text
    frame[35:45, 1126:1216] = text[:, :90]
    assert not vision.read(frame, "START_SMELTING").no_rock
    frame[35:45, 1126:1338] = text
    assert vision.read(frame, "NUDGE_SMELT").no_rock
    assert not vision.read(frame, "MINIGAME_LOOP").no_rock


def test_smelt_busy_toast_detection_uses_top_left_chat_phrase(vision):
    from automine.vision import _BUSY, _NOTICE

    frame = empty()
    patch = _BUSY[:, :, None] * 255
    # Chat box sits at the upper left, after the [ERROR] prefix.
    frame[55:67, 120:318] = patch
    obs = vision.read(frame, "START_SMELTING")
    assert obs.smelt_busy
    assert obs.scores["smelt_busy"] > 0.9
    clear = vision.read(empty(), "START_SMELTING")
    assert not clear.smelt_busy
    assert clear.scores["smelt_busy"] < 0.5
    other = empty()
    other[55:65, 120:332] = _NOTICE[:, :, None] * 235
    assert not vision.read(other, "START_SMELTING").smelt_busy
    outside = empty()
    outside[33:45, 1126:1324] = patch
    assert not vision.read(outside, "START_SMELTING").smelt_busy
