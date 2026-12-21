"""Regression tests for the prompt-key reader and debug crop helper.

The Output.log v1.3.2 capture showed repeated mini-game key prompts being
misread or retried forever.  ``autofish.vision.read_prompt_key`` is the
dedicated prompt reader for the N/Y/ALT key row; these tests pin its contract
using only synthetic frames composed from the real template assets:

* clear N / Y / ALT prompts are read correctly from a full frame, a cropped
  prompt band, and an explicit ROI;
* blank prompts and low-contrast (faded) prompts return ``None`` instead of a
  guessed key;
* ``save_prompt_crop`` writes a readable PNG and rejects invalid arguments.
"""

from __future__ import annotations

import os

import cv2
import numpy as np
import pytest

from autofish import vision
from autofish.vision import read_template, to_gray

REF_W, REF_H = 1918, 1078
KEYS = ("N", "Y", "ALT")
# Same placement as tests/autofish/test_priority_flow.py (reference frame).
KEY_X = {"N": 903, "Y": 903, "ALT": 900}
KEY_Y = 975
# Prompt band from autofish.vision.PROMPT_KEY_ROI (fractions of the frame).
BAND = (690, 970, 1036, 1046)


def _require(name):
    obj = getattr(vision, name, None)
    if obj is None:
        pytest.fail(
            "autofish.vision.%s belum diimplementasikan (fitur produksi belum ada)" % name
        )
    return obj


def _read(gray, templates, **kwargs):
    reader = _require("read_prompt_key")
    return reader(gray, templates, **kwargs)


@pytest.fixture(scope="module")
def key_templates():
    return {key: read_template("key_" + key.lower()) for key in KEYS}


def _blank_frame(base=30, width=REF_W, height=REF_H):
    return np.full((height, width), base, dtype=np.uint8)


def _key_frame(key, templates, base=30):
    frame = _blank_frame(base)
    tpl = templates[key]
    x, y = KEY_X[key], KEY_Y
    frame[y : y + tpl.shape[0], x : x + tpl.shape[1]] = tpl
    return frame


def _faded_key_frame(key, templates, amplitude, base=30):
    frame = np.full((REF_H, REF_W), float(base), dtype=np.float32)
    tpl = templates[key].astype(np.float32)
    x, y = KEY_X[key], KEY_Y
    frame[y : y + tpl.shape[0], x : x + tpl.shape[1]] += (tpl / 255.0) * amplitude
    return np.clip(frame, 0, 255).astype(np.uint8)


# ---------------------------------------------------------------------------
# Clear prompt recognition
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("key", KEYS)
def test_read_prompt_key_detects_clear_key_in_full_frame(key, key_templates):
    frame = _key_frame(key, key_templates)
    result = _read(frame, key_templates)
    assert result is not None, "%s tidak terbaca dari frame penuh" % key
    assert result.key == key, "salah baca: %r" % (result,)
    assert result.score >= 0.70, result
    assert result.margin > 0.0, result
    assert result.scores[key] == pytest.approx(result.score)


@pytest.mark.parametrize("key", KEYS)
def test_read_prompt_key_detects_clear_key_from_prompt_band_crop(key, key_templates):
    frame = _key_frame(key, key_templates)
    x0, y0, x1, y1 = BAND
    crop = np.ascontiguousarray(frame[y0:y1, x0:x1])
    result = _read(crop, key_templates)
    assert result is not None, "%s tidak terbaca dari crop band prompt" % key
    assert result.key == key, "salah baca crop: %r" % (result,)


@pytest.mark.parametrize("key", KEYS)
def test_read_prompt_key_detects_clear_key_with_explicit_roi(key, key_templates):
    frame = _key_frame(key, key_templates)
    result = _read(frame, key_templates, roi=BAND)
    assert result is not None, "%s tidak terbaca dengan ROI piksel" % key
    assert result.key == key, "salah baca ROI: %r" % (result,)


def test_read_prompt_key_accepts_rgb_frame(key_templates):
    gray = _key_frame("Y", key_templates)
    rgb = np.stack([gray, gray, gray], axis=-1)
    result = _read(rgb, key_templates)
    assert result is not None and result.key == "Y", result


# ---------------------------------------------------------------------------
# Blank / low-contrast prompts must not produce a guessed key
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("base", [30, 90, 128])
def test_read_prompt_key_blank_full_frame_returns_none(base, key_templates):
    result = _read(_blank_frame(base), key_templates)
    assert result is None, (
        "prompt kosong (latar %d) salah dibaca sebagai %r" % (base, result)
    )


def test_read_prompt_key_blank_crop_returns_none(key_templates):
    crop = _blank_frame(30, width=346, height=76)
    result = _read(crop, key_templates)
    assert result is None, "crop kosong salah dibaca sebagai %r" % (result,)


@pytest.mark.parametrize("key", KEYS)
@pytest.mark.parametrize("amplitude", [8, 16])
def test_read_prompt_key_low_contrast_prompt_returns_none(
    key, amplitude, key_templates
):
    frame = _faded_key_frame(key, key_templates, amplitude)
    result = _read(frame, key_templates)
    assert result is None, (
        "prompt pudar (delta %d) salah dibaca sebagai %r" % (amplitude, result)
    )


def test_read_prompt_key_wrong_template_shape_is_ignored(key_templates):
    """Templates that are taller than the ROI must not crash or false-positive."""
    huge = {"N": np.full((200, 200), 200, dtype=np.uint8)}
    result = _read(_blank_frame(), huge)
    assert result is None, result


def test_read_prompt_key_near_unity_factor_does_not_crash_on_blank(key_templates):
    """Varian yang ukurannya beda 1 px dari template dasar harus konsisten.

    Regresi live 1280x1024: skala 0.95 x faktor 1.07 menghasilkan 57x33,
    sementara template dasar 56x32. Metadata varian tidak boleh berbeda dari
    bentuk array-nya, karena kontras dihitung dengan mask varian.
    """
    result = _read(
        _blank_frame(),
        key_templates,
        scale_pairs=((0.95, 0.95),),
        factors=(1.07,),
    )
    assert result is None, result


def test_scaled_variant_metadata_matches_array_shapes(key_templates):
    tpl = key_templates["N"]
    for variants in (
        vision.scaled_variants(tpl, 0.95, 0.95),
        vision.variants_for(tpl, ((0.95, 0.95),)),
        [
            v
            for pair in vision._build_key_variants_uncached(
                {"N": tpl}, ((0.95, 0.95),), (0.93, 1.0, 1.07), vision.KEY_MASK_DELTA
            )
            for v in pair
        ],
    ):
        assert variants
        for item in variants:
            if hasattr(item, "template"):
                assert item.template.shape[:2] == (item.height, item.width)
                assert item.mask.shape[:2] == (item.height, item.width)
                assert item.masked_template.shape[:2] == (item.height, item.width)
            else:
                template, _factor, width, height = item
                assert template.shape[:2] == (height, width)


# ---------------------------------------------------------------------------
# Debug crop saving
# ---------------------------------------------------------------------------


def test_save_prompt_crop_writes_readable_png_and_sanitizes_name(
    tmp_path, key_templates
):
    save_prompt_crop = _require("save_prompt_crop")
    frame = _key_frame("Y", key_templates)
    gray = to_gray(frame)
    result = _read(gray, key_templates)
    path = save_prompt_crop(
        frame, gray, BAND, tmp_path, "../../stuck prompt Y", result=result
    )
    assert path is not None, "save_prompt_crop gagal menulis berkas"
    saved = os.path.abspath(path)
    assert saved.startswith(os.path.abspath(str(tmp_path)) + os.sep), saved
    assert saved.endswith(".png")
    assert os.path.getsize(saved) > 100
    img = cv2.imread(saved)
    assert img is not None and img.size > 0


def test_save_prompt_crop_rejects_invalid_arguments(tmp_path, key_templates):
    save_prompt_crop = _require("save_prompt_crop")
    frame = _key_frame("N", key_templates)
    gray = to_gray(frame)
    with pytest.raises(ValueError):
        save_prompt_crop(frame, gray, BAND, "", "bad")
    with pytest.raises(ValueError):
        save_prompt_crop(frame, gray, (0, 0, 0.001, 0.001), tmp_path, "bad")
    with pytest.raises(ValueError):
        save_prompt_crop(None, None, BAND, tmp_path, "bad")
