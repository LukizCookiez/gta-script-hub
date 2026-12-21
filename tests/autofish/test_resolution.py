"""Tes kompatibilitas resolusi: geometri, pacing, kalibrasi, dan layout struktural."""

from __future__ import annotations

import json
import types

import cv2
import numpy as np
import pytest

from autofish import calibration, geometry, pacing, vision, winput
from autofish.bot import Bot, RunResult
from autofish.calibrator import calibrate_frame
from autofish.config import DEFAULT_CONFIG, load_config

RESOLUTIONS = [
    (800, 600),
    (1024, 768),
    (1280, 720),
    (1366, 768),
    (1600, 900),
    (1920, 1080),
    (2560, 1080),
]


def synthetic_inventory(width: int, height: int) -> np.ndarray:
    """Frame inventaris sintetis: grid 5x4 terang + empat bar tombol gelap."""
    gray = np.full((height, width), 100, dtype=np.uint8)
    sx, sy = width / 1024.0, height / 768.0
    for row in range(4):
        for col in range(5):
            x0 = int(round((120 + col * 84) * sx))
            y0 = int(round((170 + row * 78) * sy))
            x1 = int(round((120 + col * 84 + 70) * sx))
            y1 = int(round((170 + row * 78 + 64) * sy))
            gray[y0:y1, x0:x1] = 255
    for row in range(4):
        x0 = int(round(545 * sx))
        x1 = int(round((545 + 100) * sx))
        y0 = int(round((205 + row * 55) * sy))
        y1 = int(round((205 + row * 55 + 22) * sy))
        gray[y0:y1, x0:x1] = 0
    return np.stack([gray, gray, gray], axis=-1)


def test_geometry_relative_coordinates_and_profiles():
    assert geometry.aspect_bucket(1024, 768) == "4:3"
    assert geometry.aspect_bucket(1920, 1200) == "16:10"
    assert geometry.aspect_bucket(1366, 768) == "16:9"
    assert geometry.aspect_bucket(2560, 1080) == "ultrawide"
    assert geometry.aspect_bucket(0, 768) == "unknown"
    assert geometry.profile_key(1024, 768, "off") == "1024x768|4:3|ws-off"
    assert geometry.profile_key(1920, 1080, "on") == "1920x1080|16:9|ws-on"
    assert geometry.profile_key(1920, 1080, True).endswith("ws-on")
    assert geometry.profile_key(1920, 1080, None).endswith("ws-off")
    assert geometry.normalize_widescreen("YA") == "on"
    assert geometry.normalize_widescreen("tidak") == "off"
    assert geometry.widescreen_flag("off") is False

    rel = geometry.relative_point(512, 384, 1024, 768)
    assert rel == [0.5, 0.5]
    assert geometry.pixel_point(rel, 1920, 1080) == (960.0, 540.0)
    assert geometry.pixel_point([2.0, -1.0], 100, 50) == (99.0, 0.0)
    box = geometry.relative_box((100, 200, 300, 150), 1000, 500)
    assert box == [0.1, 0.4, 0.4, 0.7]
    assert geometry.pixel_box(box, 1000, 500) == (100, 200, 400, 350)
    assert geometry.clamp_point(10, 10, 0, 0) == (0.0, 0.0)


def test_adaptive_pacer_scales_delay_and_timeouts():
    pacer = pacing.AdaptivePacer({"target_fps": 30, "min_fps": 10}, clock=lambda: 0.0)
    assert pacer.target_fps == 30
    assert pacer.min_fps == 10
    assert pacer.timeout_scale == 1.0
    assert pacer.delay(0.0) == pytest.approx(1 / 30, abs=1e-5)

    fast = pacer.observe(0.005)
    assert fast == 1.0
    slow = pacer.observe(0.06)
    assert 1.0 < slow <= 2.5
    assert pacer.delay(0.06) == pytest.approx(0.06 * 1.15 - 0.06, abs=1e-3)
    assert pacer.delay(0.5) == 0.004

    for _ in range(50):
        pacer.observe(0.5)
    assert pacer.timeout_scale == 2.5
    for _ in range(200):
        pacer.observe(0.0)
    assert pacer.timeout_scale == 1.0
    snap = pacer.snapshot()
    assert snap["target_fps"] == 30 and snap["min_fps"] == 10

    clamped = pacing.AdaptivePacer({"target_fps": 500, "min_fps": -1})
    assert clamped.target_fps == 60
    assert clamped.min_fps == 2
    assert pacing.AdaptivePacer().delay() >= 0.004


def test_normalize_click_handles_virtual_desktop_and_multimonitor():
    assert winput.normalize_click(0, 0, (0, 0, 1920, 1080)) == (0, 0)
    assert winput.normalize_click(1919, 1079, (0, 0, 1920, 1080)) == (65535, 65535)
    nx, ny = winput.normalize_click(100, 50, (-1920, 0, 3840, 1080))
    assert nx == round(2020 * 65535 / 3839)
    assert ny == round(50 * 65535 / 1079)
    assert winput.normalize_click(10, 10, (0, 0, 1, 1)) == (0, 0)


@pytest.mark.parametrize("width,height", RESOLUTIONS)
def test_structural_layout_detects_scaled_inventory(width, height):
    frame = synthetic_inventory(width, height)
    gray = vision.to_gray(frame)
    layout = vision.detect_inventory_layout(gray)
    assert layout is not None and layout.is_valid()
    assert len(layout.cells) == 20
    assert len(layout.buttons) >= 2
    assert 0 <= layout.grid[0] < layout.grid[2] <= width
    assert 0 <= layout.grid[1] < layout.grid[3] <= height
    sx, sy = width / 1024.0, height / 768.0
    cell = layout.cells[1]
    assert cell[0] == pytest.approx(round((120 + 84) * sx), abs=2)
    assert cell[2] == pytest.approx(round(70 * sx), abs=2)
    assert cell[3] == pytest.approx(round(64 * sy), abs=2)
    button = layout.buttons[1]
    assert button[0] >= layout.grid[2]
    assert button[2] >= int(0.7 * layout.cell_w) - 1


@pytest.mark.parametrize("width,height", RESOLUTIONS)
@pytest.mark.parametrize("widescreen", ["off", "on"])
def test_calibration_creates_profile_and_overlay_per_widescreen(
    tmp_path, monkeypatch, width, height, widescreen
):
    monkeypatch.setenv("GTA_SCRIPT_HUB_DATA_DIR", str(tmp_path / "user-data"))

    def fake_bait(self, gray):
        x, y, w, h = self.last_layout.cells[1]
        return x + w / 2.0, y + h / 2.0, 0.9

    monkeypatch.setattr(Bot, "_locate_bait", fake_bait)
    frame = synthetic_inventory(width, height)
    cfg = load_config(None)
    profile_path = tmp_path / "config.json"
    out_dir = tmp_path / "debug"
    result = calibrate_frame(
        cfg,
        frame,
        widescreen=widescreen,
        config_path=profile_path,
        out_dir=out_dir,
    )
    key = geometry.profile_key(width, height, widescreen)
    assert result["key"] == key
    assert result["profile"]["width"] == width
    assert result["profile"]["height"] == height
    assert result["profile"]["widescreen"] is (widescreen == "on")
    rel_bait = result["profile"]["bait"]
    assert rel_bait[0] == pytest.approx(((120 + 84) + 35) / 1024.0, abs=0.01)
    assert rel_bait[1] == pytest.approx((170 + 32) / 768.0, abs=0.01)
    saved = json.loads(profile_path.read_text(encoding="utf-8"))
    assert key in calibration.validate_profiles(saved["calibration_profiles"])
    overlay = result["overlay_path"]
    assert overlay and overlay.endswith(".png")
    image = cv2.imread(overlay)
    assert image is not None and image.shape == (height, width, 3)


def test_calibrate_frame_blank_frame_raises(tmp_path, monkeypatch):
    monkeypatch.setenv("GTA_SCRIPT_HUB_DATA_DIR", str(tmp_path / "user-data"))
    cfg = load_config(None)
    with pytest.raises(ValueError, match="tidak terdeteksi"):
        calibrate_frame(cfg, np.zeros((720, 1280, 3), dtype=np.uint8), save_overlay=False)


def test_profile_validation_cleanup_and_lookup(tmp_path):
    layout = vision.InventoryLayout(
        cells=[(10, 20, 30, 40)] * 4,
        grid=(0, 0, 400, 300),
        buttons=[(400, 50, 100, 24), (400, 90, 100, 24)],
    )
    key_off, entry_off = calibration.build_profile(
        1024, 768, layout, (100, 100), (450, 102), False
    )
    key_on, entry_on = calibration.build_profile(
        1024, 768, layout, (110, 100), (460, 102), "on"
    )
    assert key_off == "1024x768|4:3|ws-off"
    assert key_on == "1024x768|4:3|ws-on"
    profiles = {key_off: entry_off, key_on: entry_on}
    assert calibration.find_profile(profiles, 1024, 768, "off")[0] == key_off
    assert calibration.find_profile(profiles, 1024, 768, "on")[0] == key_on
    assert calibration.find_profile(profiles, 1024, 768, "auto")[0] in profiles
    assert calibration.find_profile(profiles, 1280, 720, "off") is None
    px = calibration.point_from_profile(entry_off, "bait", 2048, 1536)
    assert px == pytest.approx((200.0, 200.0), abs=0.01)

    broken = dict(profiles)
    broken["rusak"] = {"width": 1}
    broken[key_off] = dict(entry_off, widescreen="yes")
    cleaned = calibration.clean_profiles(broken)
    assert cleaned == {key_on: entry_on}

    config_path = tmp_path / "full-config.json"
    config_path.write_text(
        json.dumps({"autofish": {"calibration_profiles": {}, "bait_label": "Cacing"}}),
        encoding="utf-8",
    )
    calibration.merge_profile_json(config_path, key_off, entry_off)
    calibration.merge_profile_json(config_path, key_on, entry_on)
    raw = json.loads(config_path.read_text(encoding="utf-8"))
    assert raw["autofish"]["bait_label"] == "Cacing"
    assert set(raw["autofish"]["calibration_profiles"]) == {key_off, key_on}
    assert not list(tmp_path.glob("*.tmp"))
    with pytest.raises(ValueError):
        calibration.merge_profile_json(
            tmp_path / "flat.json", key_off, dict(entry_off, grid=[0.5, 0.5, 0.5, 0.9])
        )

    assert calibration._unit(1, "x") == 1.0
    with pytest.raises(ValueError):
        calibration._unit(True, "x")
    with pytest.raises(ValueError):
        calibration._unit(float("nan"), "x")
    with pytest.raises(ValueError):
        calibration.validate_profiles([])


def test_annotate_and_overlay_files_are_saved_uniquely(tmp_path):
    frame = synthetic_inventory(1024, 768)
    gray = vision.to_gray(frame)
    layout = vision.detect_inventory_layout(gray)
    annotated = calibration.annotate_frame(
        frame,
        layout=layout,
        bait_px=(293, 277),
        use_px=(588.5, 383),
        lines=["uji kalibrasi"],
        rois={"grid": (0, 0, 100, 100)},
    )
    assert annotated.shape == (768, 1024, 3)
    assert not np.array_equal(cv2.cvtColor(frame, cv2.COLOR_RGB2BGR), annotated)
    gray_png = calibration.annotate_frame(gray)
    assert gray_png.shape == (768, 1024, 3)
    with pytest.raises(ValueError):
        calibration.annotate_frame(None)

    first = calibration.save_debug_overlay(
        frame, layout=layout, lines=["satu"], out_dir=tmp_path, name="same"
    )
    second = calibration.save_debug_overlay(
        frame, layout=layout, lines=["dua"], out_dir=tmp_path, name="same"
    )
    assert first != second
    assert first.is_file() and second.is_file()
    assert first.exists()


@pytest.mark.parametrize("width,height", RESOLUTIONS)
def test_bot_uses_calibration_profile_and_structural_buttons(
    width, height, tmp_path, monkeypatch
):
    monkeypatch.setenv("GTA_SCRIPT_HUB_DATA_DIR", str(tmp_path / "user-data"))
    frame = synthetic_inventory(width, height)
    gray = vision.to_gray(frame)
    layout = vision.detect_inventory_layout(gray)
    assert layout is not None
    cell = layout.cells[1]
    bait_px = (cell[0] + cell[2] / 2.0, cell[1] + cell[3] / 2.0)
    button = layout.buttons[1]
    use_px = (button[0] + button[2] / 2.0, button[1] + button[3] / 2.0)
    key, entry = calibration.build_profile(
        width, height, layout, bait_px, use_px, False
    )
    cfg = load_config(None)
    cfg["calibration_profiles"] = {key: entry}
    cfg["widescreen"] = "off"
    bot = Bot(cfg, quiet=True)
    bot.prepare(width, height)
    assert bot.profile_key == key
    bx, by, bscore = bot._locate_bait(gray)
    assert bscore == pytest.approx(0.82)
    assert (bx, by) == pytest.approx(bait_px, abs=0.01)
    ux, uy, uscore = bot._locate_use(gray)
    assert uscore == pytest.approx(0.82)
    assert (ux, uy) == pytest.approx(use_px, abs=0.01)


def test_engine_run_calibration_with_frame_and_hub_flag(tmp_path, monkeypatch):
    from autofish import engine, hub

    def fake_bait(self, gray):
        x, y, w, h = self.last_layout.cells[1]
        return x + w / 2.0, y + h / 2.0, 0.9

    monkeypatch.setattr(Bot, "_locate_bait", fake_bait)
    monkeypatch.setenv("GTA_SCRIPT_HUB_DATA_DIR", str(tmp_path / "user-data"))
    cfg = load_config(None)
    frame = synthetic_inventory(1280, 720)
    logs = []
    result = engine.run_calibration(
        cfg,
        frame=frame,
        out_dir=tmp_path,
        log=logs.append,
        config_file=tmp_path / "cfg.json",
    )
    assert isinstance(result, RunResult) and result.ok
    assert result.mode == "calibrate"
    assert result.profile_key == "1280x720|16:9|ws-off"
    from pathlib import Path

    assert result.overlay_path and Path(result.overlay_path).is_file()
    assert any("Kalibrasi selesai" in line for line in logs)

    captured = {}

    def fake_calibrate(config, *, config_file=None, stop_event=None, log=None, widescreen=None):
        captured.update(
            config=config, config_file=config_file, widescreen=widescreen, log=log
        )
        return RunResult(mode="calibrate", ok=True, reason="ok", profile_key="k")

    import autofish.engine as engine_module

    original = engine_module.run_calibration
    engine_module.run_calibration = fake_calibrate
    try:
        from launcher.config_store import DEFAULT_CONFIG

        config_path = tmp_path / "full.json"
        config_path.write_text(json.dumps(DEFAULT_CONFIG), encoding="utf-8")
        hub_logs = []
        code = hub.run(
            config_path,
            tmp_path / "stop",
            "full",
            calibrate=True,
            widescreen="off",
            log=hub_logs.append,
        )
    finally:
        engine_module.run_calibration = original
    assert code == 0
    assert captured["config_file"] == config_path
    assert captured["widescreen"] == "off"
    assert any("Kalibrasi selesai" in line for line in hub_logs)


class _FakeDpiCall:
    def __init__(self, result):
        self.result = result
        self.calls = 0
        self.argtypes = None
        self.restype = None

    def __call__(self, *args):
        self.calls += 1
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


class _FakeUser32:
    def __init__(self, v2=None, system=None):
        if v2 is not None:
            self.SetProcessDpiAwarenessContext = _FakeDpiCall(v2)
        if system is not None:
            self.SetProcessDPIAware = _FakeDpiCall(system)


def _fake_shcore(result):
    def set_process_dpi_awareness(mode):
        if isinstance(result, BaseException):
            raise result
        return result

    return types.SimpleNamespace(SetProcessDpiAwareness=set_process_dpi_awareness)


def test_dpi_awareness_prefers_per_monitor_v2_and_caches(monkeypatch):
    monkeypatch.setattr(winput, "_DPI_MODE", None)
    user32 = _FakeUser32(v2=1, system=1)
    monkeypatch.setattr(winput, "user32", user32)
    assert winput.enable_dpi_awareness() == "per-monitor-v2"
    assert winput.enable_dpi_awareness() == "per-monitor-v2"
    assert user32.SetProcessDpiAwarenessContext.calls == 1
    assert user32.SetProcessDPIAware.calls == 0
    assert winput._DPI_MODE == "per-monitor-v2"


def test_dpi_awareness_falls_back_through_shcore_and_system(monkeypatch):
    monkeypatch.setattr(winput, "_DPI_MODE", None)
    monkeypatch.setattr(winput, "user32", _FakeUser32(v2=0, system=1))
    monkeypatch.setattr(
        winput.ctypes,
        "windll",
        types.SimpleNamespace(shcore=_fake_shcore(0)),
        raising=False,
    )
    assert winput.enable_dpi_awareness() == "per-monitor"

    monkeypatch.setattr(winput, "_DPI_MODE", None)
    user32 = _FakeUser32(v2=OSError("missing"), system=1)
    monkeypatch.setattr(winput, "user32", user32)
    monkeypatch.setattr(
        winput.ctypes,
        "windll",
        types.SimpleNamespace(shcore=_fake_shcore(OSError("no shcore"))),
        raising=False,
    )
    assert winput.enable_dpi_awareness() == "system"
    assert user32.SetProcessDPIAware.calls == 1

    monkeypatch.setattr(winput, "_DPI_MODE", None)
    monkeypatch.setattr(winput, "user32", _FakeUser32(v2=0, system=0))
    monkeypatch.setattr(
        winput.ctypes,
        "windll",
        types.SimpleNamespace(shcore=_fake_shcore(1)),
        raising=False,
    )
    assert winput.enable_dpi_awareness() == "unavailable"


@pytest.mark.parametrize("scale", [1.0, 1.25, 1.5, 1.75, 2.0])
def test_relative_click_maps_to_physical_pixels_under_dpi_scaling(scale):
    width = int(round(1024 * scale))
    height = int(round(768 * scale))
    desktop = (0, 0, 1920, 1080)
    px, py = geometry.pixel_point(geometry.BAIT_FALLBACK, width, height)
    nx, ny = winput.normalize_click(px, py, desktop)
    back_x = nx * (desktop[2] - 1) / 65535.0
    back_y = ny * (desktop[3] - 1) / 65535.0
    assert back_x == pytest.approx(px, abs=1.0)
    assert back_y == pytest.approx(py, abs=1.0)


@pytest.mark.parametrize("width,height", RESOLUTIONS)
@pytest.mark.parametrize("widescreen", ["off", "on", "auto"])
def test_multiscale_template_matching_for_resolution_and_widescreen(
    width, height, widescreen, tmp_path, monkeypatch
):
    from autofish.resources import prepare_assets

    assets = prepare_assets(tmp_path / "assets")
    monkeypatch.setenv("GTA_HUB_ASSET_DIR", str(assets))
    template = vision.read_template("key_n")
    scales = geometry.hud_scales(width, height, widescreen)
    sx, sy = scales[-1]
    tw = max(4, int(round(template.shape[1] * sx)))
    th = max(4, int(round(template.shape[0] * sy)))
    scaled = cv2.resize(
        template,
        (tw, th),
        interpolation=(
            cv2.INTER_AREA
            if (tw < template.shape[1] or th < template.shape[0])
            else cv2.INTER_LINEAR
        ),
    )
    pad = 24
    canvas = np.full((th + pad * 2, tw + pad * 2), 90, dtype=np.uint8)
    canvas[pad : pad + th, pad : pad + tw] = scaled
    found = vision.match_variants(canvas, vision.variants_for(template, scales))
    assert found is not None
    score, lx, ly, _factor, fw, fh = found
    assert score > 0.98
    assert (lx, ly) == (pad, pad)
    assert (fw, fh) == (tw, th)


def test_best_match_finds_scaled_key_template_at_1024():
    bot = Bot(dict(DEFAULT_CONFIG), quiet=True)
    bot.prepare(1024, 768)
    template = bot.var_keys["N"][3][0]
    th, tw = template.shape
    x0, y0, x1, y1 = bot.roi["key"]
    assert tw < x1 - x0 and th < y1 - y0

    x = x0 + (x1 - x0 - tw) // 2
    y = y0 + (y1 - y0 - th) // 2
    gray = np.full((768, 1024), 90, dtype=np.uint8)
    gray[y : y + th, x : x + tw] = template

    found = bot._best_match(gray, "key", bot.var_keys["N"])
    assert found is not None
    assert found["score"] > 0.99
    assert (found["x"], found["y"]) == (x, y)
