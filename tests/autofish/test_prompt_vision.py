"""Tests for the prompt-key reader and debug crop saver.

Covers the real 1280x1024 prompt-band fixtures (captured from the live game),
synthetic N/Y/ALT prompts at uniform and 1280x1024-style stretched scaling,
faded/low-contrast rejection, uncertain/blank handling, and debug PNG output.
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest

from autofish import vision

KEYS = ("N", "Y", "ALT")
FIXTURES = Path(__file__).resolve().parent / "fixtures"
ROI_1280 = (0.36, 0.90, 0.54, 0.97)
SCALES_1280 = ((0.95, 0.95), (0.667, 0.95))


@pytest.fixture(scope="module")
def templates():
    return {key: vision.read_template("key_" + key.lower()) for key in KEYS}


def _fixture(name: str) -> np.ndarray:
    path = FIXTURES / (name + ".png")
    image = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    assert image is not None, "fixture hilang: %s" % path
    return image


def _dim(crop: np.ndarray, factor: float) -> np.ndarray:
    dimmed = 128.0 + (crop.astype(np.float32) - 128.0) * factor
    return np.clip(dimmed, 0, 255).astype(np.uint8)


def _synthetic_prompt(
    key: str,
    templates,
    *,
    scale=(0.667, 0.95),
    strength: float = 1.0,
    size=(72, 231),
    pos=(60, 20),
    seed: int = 0,
) -> np.ndarray:
    """Buat crop prompt sintetis di atas latar bertekstur (bukan latar datar)."""
    rng = np.random.default_rng(seed)
    height, width = size
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    canvas = (
        105.0
        + 25.0 * np.sin(xx / 31.0)
        + 18.0 * np.cos(yy / 11.0)
        + rng.normal(0.0, 5.0, (height, width))
    )
    canvas = np.clip(canvas, 35, 190)
    tpl = templates[key]
    sx, sy = scale
    tw = max(4, int(round(tpl.shape[1] * sx)))
    th = max(4, int(round(tpl.shape[0] * sy)))
    interp = cv2.INTER_AREA if (tw < tpl.shape[1] or th < tpl.shape[0]) else cv2.INTER_LINEAR
    scaled = cv2.resize(tpl, (tw, th), interpolation=interp).astype(np.float32)
    background = float(np.median(scaled))
    x, y = pos
    patch = canvas[y : y + th, x : x + tw]
    patch += (scaled - background) * float(strength)
    return np.clip(canvas, 0, 255).astype(np.uint8)


# ---------------------------------------------------------------------------
# Real fixture reads at 1280x1024-like scaling
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("key", KEYS)
def test_read_prompt_key_reads_real_fixture_and_reports_confidence(
    key, templates
):
    crop = _fixture("prompt_%s_1280" % key.lower())
    result = vision.read_prompt_key(crop, templates, scale_pairs=SCALES_1280)
    assert result is not None
    assert result.key == key
    assert result.score >= 0.75
    assert result.second_key in [k for k in KEYS if k != key]
    assert result.second_score < result.score
    assert result.margin == pytest.approx(result.score - result.second_score)
    assert result.margin >= 0.25
    assert set(result.scores) == set(KEYS)
    assert result.scores[key] == pytest.approx(result.score)
    assert result.scale == (0.667, 0.95)  # uniform gagal, stretched dipakai
    assert result.factor == pytest.approx(1.0)
    assert result.location[0] >= 0 and result.location[1] >= 0
    assert result.method == vision.KEY_METHOD
    assert result.contrast >= 30.0
    assert result.confidence >= 0.80
    assert result.level == "high"

    data = result.as_dict()
    assert data["key"] == key
    assert data["score"] == pytest.approx(result.score, abs=1e-4)
    assert data["scores"][key] == pytest.approx(result.score, abs=1e-4)
    assert data["second_key"] == result.second_key
    assert data["scale"] == [0.667, 0.95]
    assert data["location"] == list(result.location)
    assert data["level"] == "high"
    assert data["contrast"] == pytest.approx(result.contrast, abs=1e-3)


def test_read_prompt_key_real_fixture_requires_stretched_scale(templates):
    crop = _fixture("prompt_y_1280")
    assert (
        vision.read_prompt_key(crop, templates, scale_pairs=((0.95, 0.95),))
        is None
    )


def test_read_prompt_key_reads_real_fixture_from_full_frame_and_roi(templates):
    crop = _fixture("prompt_y_1280")
    frame = np.full((1024, 1280), 40, dtype=np.uint8)
    x0, y0, x1, y1 = vision.roi_px(ROI_1280, 1280, 1024)
    assert (x1 - x0, y1 - y0) == (crop.shape[1], crop.shape[0])
    frame[y0:y1, x0:x1] = crop

    default = vision.read_prompt_key(frame, templates, scale_pairs=SCALES_1280)
    frac = vision.read_prompt_key(
        frame, templates, roi=ROI_1280, scale_pairs=SCALES_1280
    )
    pixels = vision.read_prompt_key(
        frame, templates, roi=(x0, y0, x1, y1), scale_pairs=SCALES_1280
    )
    for result in (default, frac, pixels):
        assert result is not None
        assert result.key == "Y"
        assert result.scale == (0.667, 0.95)
    assert default.location == frac.location == pixels.location


def test_read_prompt_key_accepts_rgb_frames(templates):
    crop = _fixture("prompt_n_1280")
    rgb = np.stack([crop, crop, crop], axis=-1)
    result = vision.read_prompt_key(rgb, templates, scale_pairs=SCALES_1280)
    assert result is not None and result.key == "N"


def test_read_prompt_key_normalizes_template_names(templates):
    crop = _fixture("prompt_alt_1280")
    aliased = {
        "key_n": templates["N"],
        "y": templates["Y"],
        "KEY_ALT": templates["ALT"],
    }
    result = vision.read_prompt_key(crop, aliased, scale_pairs=SCALES_1280)
    assert result is not None and result.key == "ALT"


# ---------------------------------------------------------------------------
# Synthetic N/Y/ALT at uniform and stretched scaling
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("key", KEYS)
def test_read_prompt_key_supports_uniform_scale(key, templates):
    crop = _synthetic_prompt(key, templates, scale=(1.0, 1.0), seed=3)
    result = vision.read_prompt_key(
        crop, templates, scale_pairs=((1.0, 1.0),)
    )
    assert result is not None
    assert result.key == key
    assert result.scale == (1.0, 1.0)
    assert result.score >= 0.90
    assert result.contrast >= 50.0


@pytest.mark.parametrize("key", KEYS)
def test_read_prompt_key_falls_back_to_stretched_scale_pair(key, templates):
    crop = _synthetic_prompt(key, templates, scale=(0.667, 0.95), seed=3)
    result = vision.read_prompt_key(crop, templates, scale_pairs=SCALES_1280)
    assert result is not None
    assert result.key == key
    assert result.scale == (0.667, 0.95)
    assert result.score >= 0.90


def test_read_prompt_key_accepts_single_scale_pair_tuple(templates):
    crop = _synthetic_prompt("Y", templates, scale=(0.667, 0.95), seed=4)
    result = vision.read_prompt_key(crop, templates, scale_pairs=(0.667, 0.95))
    assert result is not None
    assert result.key == "Y"
    assert result.scale == (0.667, 0.95)


# ---------------------------------------------------------------------------
# Low-contrast rejection and uncertain/blank handling
# ---------------------------------------------------------------------------


def test_read_prompt_key_detects_moderately_dim_prompt(templates):
    crop = _fixture("prompt_y_1280")
    dimmed = _dim(crop, 0.5)
    bright = vision.read_prompt_key(crop, templates, scale_pairs=SCALES_1280)
    dim = vision.read_prompt_key(dimmed, templates, scale_pairs=SCALES_1280)
    assert bright is not None and dim is not None
    assert dim.key == "Y"
    assert dim.score >= 0.70
    assert dim.contrast < bright.contrast
    assert dim.confidence < bright.confidence


def test_read_prompt_key_rejects_too_faint_real_prompt(templates):
    crop = _fixture("prompt_y_1280")
    assert (
        vision.read_prompt_key(
            _dim(crop, 0.25), templates, scale_pairs=SCALES_1280
        )
        is None
    )


@pytest.mark.parametrize("key", KEYS)
def test_read_prompt_key_rejects_faded_synthetic_prompt(key, templates):
    crop = _synthetic_prompt(key, templates, strength=0.05, seed=5)
    assert vision.read_prompt_key(crop, templates, scale_pairs=SCALES_1280) is None


def test_read_prompt_key_rejects_blank_and_noise(templates):
    assert (
        vision.read_prompt_key(
            _fixture("blank_1280"), templates, scale_pairs=SCALES_1280
        )
        is None
    )
    for base in (30, 90, 128, 255):
        blank = np.full((72, 231), base, dtype=np.uint8)
        assert (
            vision.read_prompt_key(blank, templates, scale_pairs=SCALES_1280)
            is None
        )
    noise = np.random.default_rng(7).integers(
        0, 256, (72, 231), dtype=np.uint8
    )
    assert (
        vision.read_prompt_key(noise, templates, scale_pairs=SCALES_1280)
        is None
    )


def test_read_prompt_key_rejects_uncertain_or_invalid_calls(templates):
    crop = _fixture("prompt_y_1280")
    assert (
        vision.read_prompt_key(
            crop, templates, scale_pairs=SCALES_1280, threshold=0.999
        )
        is None
    )
    assert (
        vision.read_prompt_key(
            crop, templates, scale_pairs=SCALES_1280, min_margin=0.9
        )
        is None
    )
    assert (
        vision.read_prompt_key(
            crop, templates, scale_pairs=SCALES_1280, min_contrast=200.0
        )
        is None
    )
    assert (
        vision.read_prompt_key(
            crop, templates, scale_pairs=SCALES_1280, threshold=float("nan")
        )
        is None
    )
    assert vision.read_prompt_key(crop, {}, scale_pairs=SCALES_1280) is None
    assert vision.read_prompt_key(None, templates) is None
    assert vision.read_prompt_key(np.zeros((0, 0), np.uint8), templates) is None
    assert (
        vision.read_prompt_key(
            crop, templates, roi=(0.9, 0.9, 0.95, 0.95), scale_pairs=SCALES_1280
        )
        is None
    )
    assert vision.read_prompt_key(crop, templates, roi="bad") is None
    huge = {"N": np.full((400, 400), 128, dtype=np.uint8)}
    assert vision.read_prompt_key(crop, huge, scale_pairs=SCALES_1280) is None


# ---------------------------------------------------------------------------
# Debug crop saving
# ---------------------------------------------------------------------------


def test_save_prompt_crop_writes_readable_annotated_and_plain_pngs(tmp_path, templates):
    crop = _fixture("prompt_y_1280")
    result = vision.read_prompt_key(crop, templates, scale_pairs=SCALES_1280)
    assert result is not None and result.key == "Y"
    roi = (0, 0, crop.shape[1], crop.shape[0])

    out_dir = tmp_path / "debug" / "nested"
    annotated_path = vision.save_prompt_crop(
        crop, crop, roi, out_dir, "prompt_y", result=result
    )
    plain_path = vision.save_prompt_crop(crop, crop, roi, out_dir, "plain")
    assert annotated_path is not None and plain_path is not None
    for value in (annotated_path, plain_path):
        path = Path(value)
        assert path.exists() and path.is_file()
        assert path.resolve().parent == out_dir.resolve()
        assert path.suffix == ".png"
        assert path.stat().st_size > 100
    annotated = cv2.imread(annotated_path)
    plain = cv2.imread(plain_path)
    assert annotated is not None and plain is not None
    assert annotated.shape[1] == plain.shape[1]
    assert annotated.shape[0] > plain.shape[0]  # strip anotasi di atas crop
    assert plain.shape[0] > crop.shape[0]  # crop diperbesar agar terbaca
    assert plain.shape[1] > crop.shape[1]


def test_save_prompt_crop_accepts_gray_only_and_sanitizes_name(tmp_path, templates):
    crop = _fixture("prompt_n_1280")
    out_dir = tmp_path / "crops"
    path = vision.save_prompt_crop(
        None, crop, (0.0, 0.0, 1.0, 1.0), out_dir, "../../stuck prompt N"
    )
    assert path is not None
    saved = Path(path).resolve()
    assert saved.parent == out_dir.resolve()
    assert saved.suffix == ".png"
    assert cv2.imread(str(saved)) is not None

    rgb = np.stack([crop, crop, crop], axis=-1)
    dict_path = vision.save_prompt_crop(
        rgb,
        vision.to_gray(rgb),
        (0, 0, crop.shape[1], crop.shape[0]),
        out_dir,
        "dict_result",
        result={"key": "N", "score": 0.91, "margin": 0.4, "second_key": "Y"},
    )
    assert dict_path is not None
    assert cv2.imread(dict_path) is not None


def test_save_prompt_crop_rejects_invalid_arguments_and_survives_io_error(
    tmp_path,
):
    crop = _fixture("prompt_y_1280")
    roi = (0, 0, crop.shape[1], crop.shape[0])
    with pytest.raises(ValueError):
        vision.save_prompt_crop(crop, crop, roi, "", "bad")
    with pytest.raises(ValueError):
        vision.save_prompt_crop(crop, crop, roi, None, "bad")
    with pytest.raises(ValueError):
        vision.save_prompt_crop(crop, crop, (0, 0, 0, 0), tmp_path, "bad")
    with pytest.raises(ValueError):
        vision.save_prompt_crop(None, None, roi, tmp_path, "bad")
    with pytest.raises(ValueError):
        vision.save_prompt_crop(
            np.zeros((0, 0), np.uint8), None, roi, tmp_path, "bad"
        )

    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory", encoding="utf-8")
    assert vision.save_prompt_crop(crop, crop, roi, blocker, "x") is None
    assert (
        vision.save_prompt_crop(crop, crop, roi, blocker / "sub", "x") is None
    )
