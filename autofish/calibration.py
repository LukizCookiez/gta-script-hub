"""Profil kalibrasi per resolusi dan overlay debug beranotasi."""

from __future__ import annotations

import json
import math
import os
import re
import time
from pathlib import Path

from .geometry import (
    aspect_bucket,
    normalize_widescreen,
    pixel_point,
    profile_key,
    relative_box,
    relative_point,
    widescreen_flag,
)

_KEY_RE = re.compile(r"^(\d{3,5})x(\d{3,5})\|([^|\s]{1,16})\|ws-(on|off)$")
_FLOAT_EPS = 1e-9


def _is_number(value) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _unit(value, label: str) -> float:
    if not _is_number(value) or not 0.0 <= float(value) <= 1.0:
        raise ValueError(f"{label} harus angka 0..1.")
    return round(float(value), 6)


def _point(value, label: str) -> list[float]:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError(f"{label} harus [x,y].")
    return [_unit(value[0], label), _unit(value[1], label)]


def _box(value, label: str) -> list[float]:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        raise ValueError(f"{label} harus [x0,y0,x1,y1].")
    x0, y0, x1, y1 = (_unit(v, label) for v in value)
    if x1 <= x0 + _FLOAT_EPS or y1 <= y0 + _FLOAT_EPS:
        raise ValueError(f"{label} harus memiliki luas positif.")
    return [x0, y0, x1, y1]


def validate_profile(key: str, raw) -> dict:
    if not isinstance(key, str):
        raise ValueError("kunci profil tidak valid.")
    match = _KEY_RE.fullmatch(key)
    if not match or not isinstance(raw, dict):
        raise ValueError("kunci atau isi profil tidak valid.")
    allowed = {
        "width",
        "height",
        "aspect_bucket",
        "widescreen",
        "grid",
        "bait",
        "use",
        "buttons",
    }
    if set(raw) - allowed:
        raise ValueError("profil memiliki field tidak dikenal.")
    width, height = raw.get("width"), raw.get("height")
    if (
        type(width) is not int
        or type(height) is not int
        or not 320 <= width <= 10000
        or not 240 <= height <= 10000
    ):
        raise ValueError("ukuran profil tidak valid.")
    bucket = raw.get("aspect_bucket")
    if not isinstance(bucket, str) or not 1 <= len(bucket) <= 16:
        raise ValueError("aspect_bucket profil tidak valid.")
    ws = raw.get("widescreen")
    if type(ws) is not bool:
        raise ValueError("widescreen profil harus boolean.")
    if key != profile_key(width, height, ws):
        raise ValueError("kunci profil tidak cocok dengan isinya.")
    if bucket != aspect_bucket(width, height):
        raise ValueError("bucket aspek profil tidak cocok.")
    result = {
        "width": width,
        "height": height,
        "aspect_bucket": bucket,
        "widescreen": ws,
        "bait": _point(raw.get("bait"), "bait"),
        "use": _point(raw.get("use"), "use"),
    }
    if "grid" in raw:
        result["grid"] = _box(raw["grid"], "grid")
    if "buttons" in raw:
        buttons = raw["buttons"]
        if not isinstance(buttons, list) or len(buttons) > 8:
            raise ValueError("buttons profil tidak valid.")
        result["buttons"] = [
            _box(item, "buttons") for item in buttons
        ]
    return result


def validate_profiles(raw) -> dict:
    if not isinstance(raw, dict) or len(raw) > 64:
        raise ValueError("calibration_profiles harus objek maksimal 64 profil.")
    return {key: validate_profile(key, value) for key, value in raw.items()}


def clean_profiles(raw, log=None) -> dict:
    if not isinstance(raw, dict):
        return {}
    out = {}
    for key, value in list(raw.items())[:64]:
        try:
            out[key] = validate_profile(key, value)
        except (ValueError, TypeError):
            if log is not None:
                try:
                    log("config: profil kalibrasi %r tidak valid, dibuang" % (key,))
                except Exception:
                    pass
    return out


def build_profile(width, height, layout, bait_px, use_px, widescreen=False) -> tuple[str, dict]:
    ws = widescreen_flag(widescreen)
    bucket = aspect_bucket(width, height)
    entry = {
        "width": int(width),
        "height": int(height),
        "aspect_bucket": bucket,
        "widescreen": ws,
        "bait": relative_point(bait_px[0], bait_px[1], width, height),
        "use": relative_point(use_px[0], use_px[1], width, height),
    }
    if layout is not None and getattr(layout, "grid", None):
        gx0, gy0, gx1, gy1 = layout.grid
        entry["grid"] = relative_box(
            (gx0, gy0, max(1, gx1 - gx0), max(1, gy1 - gy0)), width, height
        )
    buttons = getattr(layout, "buttons", None) if layout is not None else None
    if buttons:
        entry["buttons"] = [
            relative_box((x, y, w, h), width, height) for x, y, w, h in buttons[:4]
        ]
    key = profile_key(width, height, ws)
    return key, validate_profile(key, entry)


def find_profile(profiles, width, height, widescreen="auto"):
    if not isinstance(profiles, dict):
        return None
    pref = normalize_widescreen(widescreen)
    bucket = aspect_bucket(width, height)
    if pref in ("on", "off"):
        key = profile_key(width, height, pref == "on")
        if key in profiles:
            try:
                return key, validate_profile(key, profiles[key])
            except (ValueError, TypeError):
                return None
    for key, raw in profiles.items():
        try:
            entry = validate_profile(key, raw)
        except (ValueError, TypeError):
            continue
        if (
            entry["width"] == width
            and entry["height"] == height
            and entry["aspect_bucket"] == bucket
        ):
            if pref in ("on", "off") and entry["widescreen"] != (pref == "on"):
                continue
            return key, entry
    return None


def point_from_profile(entry, name: str, width: int, height: int):
    if not isinstance(entry, dict):
        return None
    rel = entry.get(name)
    if not isinstance(rel, (list, tuple)) or len(rel) != 2:
        return None
    return pixel_point(rel, width, height)


def annotate_frame(
    frame,
    layout=None,
    bait_px=None,
    use_px=None,
    lines=None,
    rois=None,
):
    import cv2
    import numpy as np

    if frame is None:
        raise ValueError("frame kosong.")
    if frame.ndim == 2:
        image = cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)
    elif frame.shape[2] == 4:
        image = cv2.cvtColor(frame, cv2.COLOR_RGBA2BGR)
    else:
        image = cv2.cvtColor(np.ascontiguousarray(frame), cv2.COLOR_RGB2BGR)
    height, width = image.shape[:2]
    scale = max(0.32, min(0.75, width / 2600.0))
    thick = max(1, int(round(width / 1400.0)))

    if rois:
        for name, box in dict(rois).items():
            x0, y0, x1, y1 = (int(v) for v in box[:4])
            cv2.rectangle(image, (x0, y0), (x1, y1), (0, 150, 255), thick)
            cv2.putText(
                image,
                str(name),
                (x0 + 2, max(10, y0 - 3)),
                cv2.FONT_HERSHEY_SIMPLEX,
                scale * 0.75,
                (0, 150, 255),
                thick,
                cv2.LINE_AA,
            )

    if layout is not None:
        for index, (x, y, w, h) in enumerate(getattr(layout, "cells", ())):
            cv2.rectangle(image, (int(x), int(y)), (int(x + w), int(y + h)), (0, 210, 0), thick)
            cv2.putText(
                image,
                str(index),
                (int(x) + 2, int(y) + max(10, int(h * 0.18))),
                cv2.FONT_HERSHEY_SIMPLEX,
                scale * 0.7,
                (0, 210, 0),
                thick,
                cv2.LINE_AA,
            )
        grid = getattr(layout, "grid", None)
        if grid:
            cv2.rectangle(
                image,
                (int(grid[0]), int(grid[1])),
                (int(grid[2]), int(grid[3])),
                (0, 220, 255),
                thick + 1,
            )
        labels = ("Jumlah", "Gunakan", "Berikan", "Tutup")
        for index, (x, y, w, h) in enumerate(getattr(layout, "buttons", ())):
            cv2.rectangle(image, (int(x), int(y)), (int(x + w), int(y + h)), (255, 200, 0), thick)
            label = labels[index] if index < len(labels) else f"btn{index}"
            cv2.putText(
                image,
                label,
                (int(x), max(10, int(y) - 3)),
                cv2.FONT_HERSHEY_SIMPLEX,
                scale * 0.7,
                (255, 200, 0),
                thick,
                cv2.LINE_AA,
            )

    if bait_px is not None:
        bx, by = int(round(bait_px[0])), int(round(bait_px[1]))
        cv2.circle(image, (bx, by), max(6, int(width * 0.007)), (255, 0, 255), thick + 1)
        cv2.drawMarker(image, (bx, by), (255, 0, 255), cv2.MARKER_CROSS, 18, thick + 1)
        cv2.putText(
            image,
            "bait",
            (bx + 10, by - 8),
            cv2.FONT_HERSHEY_SIMPLEX,
            scale,
            (255, 0, 255),
            thick,
            cv2.LINE_AA,
        )
    if use_px is not None:
        ux, uy = int(round(use_px[0])), int(round(use_px[1]))
        cv2.circle(image, (ux, uy), max(6, int(width * 0.007)), (0, 0, 255), thick + 1)
        cv2.drawMarker(image, (ux, uy), (0, 0, 255), cv2.MARKER_TILTED_CROSS, 18, thick + 1)
        cv2.putText(
            image,
            "use",
            (ux + 10, uy - 8),
            cv2.FONT_HERSHEY_SIMPLEX,
            scale,
            (0, 0, 255),
            thick,
            cv2.LINE_AA,
        )

    text_lines = [str(line) for line in (lines or []) if line]
    if text_lines:
        line_height = max(16, int(round(24 * scale)))
        panel_height = line_height * len(text_lines) + 10
        overlay = image.copy()
        cv2.rectangle(overlay, (0, 0), (width, panel_height), (0, 0, 0), -1)
        image = cv2.addWeighted(overlay, 0.62, image, 0.38, 0)
        for index, line in enumerate(text_lines):
            cv2.putText(
                image,
                line,
                (8, 6 + line_height * (index + 1) - 6),
                cv2.FONT_HERSHEY_SIMPLEX,
                scale,
                (255, 255, 255),
                thick,
                cv2.LINE_AA,
            )
    return image


def _stamp() -> str:
    return time.strftime("%Y%m%d-%H%M%S")


def _unique_path(folder: Path, stem: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    candidate = folder / f"{stem}.png"
    if not candidate.exists():
        return candidate
    for index in range(1, 1000):
        candidate = folder / f"{stem}-{index:02d}.png"
        if not candidate.exists():
            return candidate
    return folder / f"{stem}-{int(time.time() * 1000)}.png"


def save_png(path: Path, image_bgr) -> Path:
    import cv2

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    ok, encoded = cv2.imencode(".png", image_bgr)
    if not ok:
        raise RuntimeError("gagal encode PNG overlay.")
    encoded.tofile(str(path))
    return path


def save_debug_overlay(
    frame,
    layout=None,
    bait_px=None,
    use_px=None,
    lines=None,
    rois=None,
    out_dir=None,
    name=None,
):
    from .paths import debug_dir

    folder = Path(out_dir) if out_dir is not None else debug_dir()
    stem = name or f"overlay_{_stamp()}"
    if name is not None:
        stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(stem)).strip("_") or f"overlay_{_stamp()}"
    path = _unique_path(folder, stem)
    image = annotate_frame(
        frame,
        layout=layout,
        bait_px=bait_px,
        use_px=use_px,
        lines=lines,
        rois=rois,
    )
    return save_png(path, image)


def save_calibration_screenshot(
    frame,
    key: str,
    layout=None,
    bait_px=None,
    use_px=None,
    lines=None,
    rois=None,
    out_dir=None,
):
    safe = re.sub(r"[^A-Za-z0-9]+", "_", str(key)).strip("_")
    return save_debug_overlay(
        frame,
        layout=layout,
        bait_px=bait_px,
        use_px=use_px,
        lines=lines,
        rois=rois,
        out_dir=out_dir,
        name=f"calibrate_{safe}_{_stamp()}",
    )


def merge_profile_json(path, key: str, entry: dict, log=None) -> Path:
    target = Path(path)
    raw = {}
    if target.is_file():
        raw = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("config bukan objek JSON.")
    section = raw.get("autofish") if isinstance(raw.get("autofish"), dict) else raw
    profiles = section.get("calibration_profiles")
    profiles = dict(profiles) if isinstance(profiles, dict) else {}
    profiles[key] = validate_profile(key, entry)
    section["calibration_profiles"] = profiles
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        json.dump(raw, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    os.replace(tmp, target)
    return target
