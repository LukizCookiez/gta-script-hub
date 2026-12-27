from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np


@dataclass(frozen=True)
class Radar:
    x: float
    y: float
    heading: float


def _lot(image: np.ndarray) -> np.ndarray:
    # The yard keeps its outline even when a map pack replaces black roads
    # with pale grey. Use the red/blue contrast, independent of brightness.
    contrast = cv2.subtract(image[:, :, 2], image[:, :, 0])
    return cv2.GaussianBlur(
        np.clip((contrast.astype(np.float32) - 23) / 34, 0, 1), (5, 5), 1
    )


def _offset(scores: np.ndarray, x: int, y: int) -> tuple[float, float]:
    # A single map pixel spans most of the ALT interaction area.
    peak = float(scores[y, x])

    def fit(left: float, right: float) -> float:
        curvature = 2 * peak - left - right
        return 0.5 * (right - left) / curvature if curvature > 1e-5 else 0.0

    return (
        fit(float(scores[y, x - 1]), float(scores[y, x + 1])),
        fit(float(scores[y - 1, x]), float(scores[y + 1, x])),
    )


def _locate(scores: np.ndarray, origin: int, threshold: float):
    _, score, _, (x, y) = cv2.minMaxLoc(scores)
    if not threshold <= score <= 1.001 or abs(x - origin) > 16 or abs(y - origin) > 24:
        return None
    dx, dy = _offset(scores, x, y)
    return round(x - origin + dx, 2), round(y - origin + dy, 2)


def _rings(frame: np.ndarray):
    # Common HUDs first, including renders where the rim blends into the world.
    yield 72, 822, 200, 200
    yield 111, 822, 301, 199
    dark = cv2.inRange(cv2.cvtColor(frame[600:, :760], cv2.COLOR_BGR2GRAY), 0, 52)
    contours = cv2.findContours(dark, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)[0]
    for contour in sorted(contours, key=cv2.contourArea, reverse=True):
        x, y, w, h = cv2.boundingRect(contour)
        if not (115 <= h <= 365 and 0.7 <= w / h <= 2.3 and x + w < 760):
            continue
        if not 0.7 < cv2.contourArea(contour) / (w * h) < 0.85:
            continue
        # Ignore the protruding N when fitting the ellipse.
        points = contour[:, 0].astype(np.float32)
        for _ in range(3):
            (cx, cy), (a, b), angle = cv2.fitEllipse(points)
            width, height = (b, a) if 45 < angle < 135 else (a, b)
            radius = np.hypot((points[:, 0] - cx) / width, (points[:, 1] - cy) / height)
            points = points[np.abs(radius - 0.5) < 0.018]
            if len(points) < 50:
                break
        else:
            yield (
                round(cx - width / 2),
                round(600 + cy - height / 2),
                round(width),
                round(height),
            )


class RadarLocator:
    def __init__(self, reference: np.ndarray):
        self.gray = cv2.cvtColor(reference, cv2.COLOR_BGR2GRAY)
        self.lot = _lot(reference)
        self.mask = np.ones((118, 118), np.uint8)
        # Player arrow, other players and the red waypoint rotate over the map.
        cv2.circle(self.mask, (59, 59), 29, 0, -1)
        self.bounds = None

    def _position(self, crop: np.ndarray) -> tuple[Radar | None, str]:
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        north = cv2.matchTemplate(gray, self.gray[:17, 91:109], cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(north)
        radius = math.hypot(x - 106, y - 107)
        if score < 0.72 or not 86 < radius < 99:
            return None, f"north={score:.3f},radius={radius:.1f}"
        angle = math.degrees(math.atan2(106 - x, 107 - y))
        matrix = cv2.getRotationMatrix2D((99.5, 99.5), -angle, 1)
        upright = cv2.warpAffine(crop[15:215, 15:215], matrix, (200, 200))
        streets = cv2.matchTemplate(
            self.gray,
            cv2.cvtColor(upright[46:154, 46:154], cv2.COLOR_BGR2GRAY),
            cv2.TM_CCOEFF_NORMED,
        )
        point = _locate(streets, 46, 0.85)
        if point is None:
            lot = cv2.matchTemplate(
                self.lot,
                _lot(upright)[41:159, 41:159],
                cv2.TM_CCOEFF_NORMED,
                mask=self.mask,
            )
            # The ALT banner of some map packs is drawn over the minimap and
            # costs about 0.1 of the lot score, so keep the crop gate tight
            # but accept a lower peak than the unobstructed streets.
            point = _locate(lot, 41, 0.83)
        if point is None:
            best = max(cv2.minMaxLoc(streets)[1], cv2.minMaxLoc(lot)[1])
            return None, f"peta={best:.3f}"
        return Radar(*point, round(angle, 1)), ""

    def read(self, frame: np.ndarray) -> tuple[Radar | None, str]:
        candidates = (self.bounds,) if self.bounds else _rings(frame)
        reason = "north tidak terdeteksi"
        for bounds in candidates:
            x, y, w, h = bounds
            # Leave a margin around the rim for the N glyph at any heading.
            transform = np.float32(
                [[w / 200, 0, x - 15 * w / 200], [0, h / 200, y - 15 * h / 200]]
            )
            crop = cv2.warpAffine(
                frame,
                transform,
                (230, 230),
                flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
            )
            radar, error = self._position(crop)
            if radar is not None:
                self.bounds = bounds
                return radar, ""
            if not reason.startswith("peta"):
                reason = error
        return None, reason
