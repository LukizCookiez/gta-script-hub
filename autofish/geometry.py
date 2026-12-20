"""Geometri layar: koordinat relatif, bucket aspek, dan kunci profil."""

from __future__ import annotations

REF_W, REF_H = 1918, 1078

BAIT_FALLBACK = (0.2853, 0.3636)
USE_FALLBACK = (0.5881, 0.4981)


def aspect_bucket(width: int, height: int) -> str:
    if width <= 0 or height <= 0:
        return "unknown"
    ratio = width / float(height)
    if ratio < 1.45:
        return "4:3"
    if ratio < 1.68:
        return "16:10"
    if ratio < 2.15:
        return "16:9"
    return "ultrawide"


def normalize_widescreen(value) -> str:
    if isinstance(value, bool):
        return "on" if value else "off"
    if value is None:
        return "auto"
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "ya", "on"):
        return "on"
    if text in ("0", "false", "no", "tidak", "off"):
        return "off"
    return "auto"


def widescreen_flag(value) -> bool:
    return normalize_widescreen(value) == "on"


def profile_key(width: int, height: int, widescreen=False) -> str:
    ws = "on" if widescreen_flag(widescreen) else "off"
    return f"{int(width)}x{int(height)}|{aspect_bucket(int(width), int(height))}|ws-{ws}"


def clamp_point(x: float, y: float, width: int, height: int):
    if width <= 0 or height <= 0:
        return (0.0, 0.0)
    return (
        min(max(float(x), 0.0), max(0.0, float(width - 1))),
        min(max(float(y), 0.0), max(0.0, float(height - 1))),
    )


def relative_point(x: float, y: float, width: int, height: int):
    if width <= 0 or height <= 0:
        return [0.0, 0.0]
    return [round(float(x) / width, 6), round(float(y) / height, 6)]


def pixel_point(relative, width: int, height: int):
    x, y = clamp_point(float(relative[0]) * width, float(relative[1]) * height, width, height)
    return x, y


def relative_box(box, width: int, height: int):
    x, y, w, h = box[:4]
    return [
        round(float(x) / width, 6),
        round(float(y) / height, 6),
        round(float(x + w) / width, 6),
        round(float(y + h) / height, 6),
    ]


def pixel_box(relative, width: int, height: int):
    rx0, ry0, rx1, ry1 = relative[:4]
    x0 = int(round(float(rx0) * width))
    y0 = int(round(float(ry0) * height))
    x1 = int(round(float(rx1) * width))
    y1 = int(round(float(ry1) * height))
    return (x0, y0, max(x0 + 1, x1), max(y0 + 1, y1))


def scale_factors(width: int, height: int):
    return (width / float(REF_W), height / float(REF_H))
