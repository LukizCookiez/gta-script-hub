from __future__ import annotations

import math
from dataclasses import dataclass, field

import cv2
import numpy as np

from .config import Settings
from .radar import Radar, RadarLocator

Point = tuple[int, int]


@dataclass
class Observation:
    scene: np.ndarray
    prompt_mine: bool = False
    prompt_smelt: bool = False
    scanner: bool = False
    smelter: bool = False
    rock: bool = False
    chat_lines: int = 0
    target: Point | None = None
    close: Point | None = None
    beacon: float | None = None
    beacon_score: float = 0
    red_fraction: float = 0
    radar: Radar | None = None
    scores: dict[str, float] = field(default_factory=dict)
    radar_reason: str = ""
    ground_view: bool = False
    smelt_x: float | None = None
    no_rock: bool = False
    smelt_busy: bool = False
    green_target: Point | None = None
    density_fill_px: int | None = None


def movement(before: np.ndarray, after: np.ndarray) -> float:
    return float(cv2.absdiff(before, after).mean())


def _red(bgr: np.ndarray) -> np.ndarray:
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    return cv2.inRange(hsv, (0, 175, 130), (9, 255, 255)) | cv2.inRange(
        hsv, (171, 175, 130), (179, 255, 255)
    )


def _density_fill(frame: np.ndarray) -> int | None:
    # KEPADATAN BATU fills from x=702 on a 1918 px client. Compression
    # breaks up individual columns, so track the end of the connected fill.
    h, w = frame.shape[:2]
    left = round(w * 0.366)
    strip = frame[round(h * 0.704) : round(h * 0.723), left : round(w * 0.64)]
    if not strip.size:
        return None
    b, g, r = cv2.split(strip.astype(np.int16))
    blue = (b > 105) & (b - r > 38) & (b - g > 18)
    _, _, stats, _ = cv2.connectedComponentsWithStats(blue.astype(np.uint8))
    for x, _, width, height, area in stats[1:]:
        if (
            x <= w * 0.012
            and width >= w * 0.008
            and height >= strip.shape[0] * 0.5
            and area >= width * strip.shape[0] * 0.35
        ):
            return int(x + width)
    return None


def _target(frame: np.ndarray, roi: tuple[float, ...]) -> Point | None:
    h, w = frame.shape[:2]
    left, top, right, bottom = roi
    x0, y0 = round(w * left), round(h * max(top, 0.35))
    mask = _red(frame[y0 : round(h * bottom), x0 : round(w * right)])
    candidates = []
    for contour in cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[
        0
    ]:
        area = cv2.contourArea(contour)
        if not 0.0006 <= area / (w * h) <= 0.0016:
            continue
        x, y, bw, bh = cv2.boundingRect(contour)
        if not 0.8 <= bw / bh <= 1.55 or not 0.63 <= area / (bw * bh) <= 0.86:
            continue
        # Compressed edges add small steps to the perimeter of a solid disk.
        outline = cv2.convexHull(contour)
        perimeter = cv2.arcLength(outline, True)
        if perimeter == 0 or 4 * math.pi * area / perimeter**2 < 0.72:
            continue
        inner = mask[y + bh // 4 : y + 3 * bh // 4, x + bw // 4 : x + 3 * bw // 4]
        if cv2.countNonZero(inner) >= inner.size * 0.85:
            candidates.append((x0 + x + bw // 2, y0 + y + bh // 2))
    return candidates[0] if len(candidates) == 1 else None


def _green_target(frame: np.ndarray, roi: tuple[float, ...]) -> Point | None:
    h, w = frame.shape[:2]
    left, top, right, bottom = roi
    x0, y0 = round(w * left), round(h * max(top, 0.35))
    crop = frame[y0 : round(h * bottom), x0 : round(w * right)]
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (42, 145, 105), (88, 255, 255))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    candidates = []
    for contour in cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[
        0
    ]:
        area = cv2.contourArea(contour)
        if not 0.0006 <= area / (w * h) <= 0.0016:
            continue
        x, y, bw, bh = cv2.boundingRect(contour)
        circularity = 4 * math.pi * area / max(cv2.arcLength(contour, True) ** 2, 1)
        if not 0.8 <= bw / bh <= 1.55 or not 0.63 <= area / (bw * bh) <= 0.86:
            continue
        if circularity < 0.72:
            continue
        inner = mask[y + bh // 4 : y + 3 * bh // 4, x + bw // 4 : x + 3 * bw // 4]
        if inner.size and cv2.countNonZero(inner) >= inner.size * 0.85:
            candidates.append((x0 + x + bw // 2, y0 + y + bh // 2))
    return candidates[0] if len(candidates) == 1 else None


def _beacon(small: np.ndarray) -> tuple[float | None, float, float]:
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    red = cv2.inRange(hsv, (0, 130, 140), (12, 255, 255)) | cv2.inRange(
        hsv, (168, 130, 140), (179, 255, 255)
    )
    magenta = cv2.inRange(hsv, (128, 70, 140), (167, 255, 255))
    mask = red | magenta
    h, w = mask.shape
    contours = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]
    largest = max(contours, key=cv2.contourArea, default=None)
    center = None
    score = 0.0
    if largest is not None and cv2.contourArea(largest) >= mask.size * 0.025:
        x, y, bw, bh = cv2.boundingRect(largest)
        if bh >= h * 0.24 and bw >= w * 0.10 and y < h * 0.4:
            center = (x + bw / 2) / w
            score = min(1.0, cv2.contourArea(largest) / (mask.size * 0.25))
    # In the checkpoint, the scene stays tinted even when the bright column disappears.
    b, g, r = cv2.split(small.astype(np.int16))
    tinted = (r > 65) & (r - g > 35) & (2 * r > 3 * g) & (20 * r > 29 * b)
    return center, float(tinted.mean()), score


_REGIONS = {
    "scanner": (0.38, 0.25, 0.62, 0.33),
    "close": (0.59, 0.24, 0.69, 0.34),
    "smelter": (0.38, 0.25, 0.62, 0.33),
    # At close range the world-space ALT text can drop below the player's feet.
    "prompt_mine": (0.06, 0.25, 0.94, 1.00),
    # The smelt prompt sits further left; 0.06 clipped the leading "Tekan".
    "prompt_smelt": (0.00, 0.25, 0.94, 1.00),
    "rock": (0.40, 0.68, 0.65, 0.89),
    "success": (0.0, 0.0, 0.36, 0.25),
}

_SMELT_STATES = {
    "CHECK_INITIAL_ROCK",
    "WALK_TO_SMELTER",
    "START_SMELTING",
    "NUDGE_SMELT",
    "WAIT_SMELTING",
    "VERIFY_UNSTUCK",
}


def _features(name: str, image: np.ndarray) -> np.ndarray:
    # The smelter template has a maroon background that cancels the title when
    # only the red channel is used. The scanner template does not; keeping its
    # raw-red high-pass avoids dropping the title below threshold on live panels.
    if name == "smelter":
        channel = cv2.subtract(image[:, :, 2], image[:, :, 1])
        return cv2.subtract(channel, cv2.blur(channel, (15, 15)))
    if name == "scanner":
        channel = image[:, :, 2]
        return cv2.subtract(channel, cv2.blur(channel, (9, 9)))
    if name in ("prompt_mine", "prompt_smelt"):
        # The green channel retains the outline when the red channel clips.
        channel = cv2.extractChannel(image, 1)
        cross = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
        return cv2.subtract(cv2.dilate(channel, cross), channel)
    channel = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    if name == "rock":
        return channel
    return cv2.subtract(channel, cv2.blur(channel, (9, 9)))


def _small_text(image: np.ndarray) -> np.ndarray:
    # Downsampling merges the one-pixel outlines. Match the wider bright strokes.
    green = cv2.extractChannel(image, 1)
    strokes = cv2.subtract(green, cv2.blur(green, (9, 9)))
    return cv2.convertScaleAbs(cv2.GaussianBlur(strokes, (7, 7), 1.3), alpha=2)


def scoreboard(frame: np.ndarray) -> bool:
    # A full checkpoint can look like red rows on black. Require the light
    # divider above the selected row while TAB fades out.
    h, w = frame.shape[:2]
    left, right = round(w * 0.31), round(w * 0.69)
    header = frame[round(h * 0.272) : round(h * 0.284), left:right:6, 1]
    if not header.size or not ((header > 100).mean(axis=1) > 0.9).any():
        return False
    table = frame[round(h * 0.28) : round(h * 0.76) : 3, left:right:6]
    red = cv2.inRange(table, (0, 0, 135), (85, 85, 225))
    return bool(
        (red.mean(axis=1) > 200).sum() >= 2 and (table[:, :, 1] < 30).mean() > 0.80
    )


# 1-bit glyph mask for "Anda tidak membawa batu.", without the card background.
# Compact glyph mask captured from the in-game empty-inventory notification.
_NOTICE = np.unpackbits(
    np.frombuffer(
        bytes.fromhex(
            "01e0000e000000c07001c000000000001c00000000001800000000"
            "01e0000e000018c07001c000000000001c00000000001800038000"
            "01f0000e000018007001c000000000001c00000000001800038000"
            "03b1b87e3b007cc3f1d9cc01fdc3e3f71f83f3119f801f87e7dcc0"
            "0331fcfe7f007cc7f3f9dc01ffc673ff9fc7f3333f801fcfe7dcc0"
            "03399dce630018ce7319f801ccc7733b9cee71bb318019cc639cc0"
            "07f99dc6630018ce3319f001cccff33b98ee31ff318010cc639cc0"
            "07f99dce730018ce73b9f801ccc6033b9cee71ee398019cce39cce"
            "061d9cfe7f0018c7f3f9dc01ccc7f33b9fc7f0ce3f801f8fe38fce"
            "0e0d9c763b0018c3f1d9ce01ccc3c33b9b83b0c40d801b07638786"
        ),
        dtype=np.uint8,
    )
).reshape(10, 216)[:, 4:]

# 1-bit glyph mask for the error toast "Peleburan masih berjalan.".
_BUSY = np.unpackbits(
    np.frombuffer(
        bytes.fromhex(
            "fc001800e0000000000000000000660006000001800c000003f800600380000000000000000003980018000006003000000ce001800c0000000000000000000060006000000000c000003187861e371ccf87eee006ee1d8f19b801b83c3663b30fcdc0fe3398ccfe733e3fbf801fdcfe6ce7f007f198f99fcc7f3f83f8c666331dcce1cee700667319c398c018ee338663338cc60c07f99fec3733071b9c0198cc63ce630063bfcc198cce3318300c066039dcce1cee7006633981b98c01cce030673339cc67c03f18fcfe3f383fb9c0199cfe7ce63007f1f8c19fcc7f319f007861c37078c066e7006670d8e198c01b83c3061b30ecc63000000000000000000000000000000000000000180000000000000000000000000000000000000000000000006000000000"
        ),
        dtype=np.uint8,
    )
).reshape(12, 198)


def _smelt_busy_score(frame: np.ndarray) -> float:
    h, w = frame.shape[:2]
    roi = frame[: round(h * 0.30), : round(w * 0.50)]
    if roi.shape[0] < _BUSY.shape[0] or roi.shape[1] < _BUSY.shape[1]:
        return 0.0
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    white = cv2.threshold(gray, 130, 255, cv2.THRESH_BINARY)[1]
    return cv2.minMaxLoc(cv2.matchTemplate(white, _BUSY, cv2.TM_CCOEFF_NORMED))[1]


def _notice_score(frame: np.ndarray) -> float:
    h, w = frame.shape[:2]
    roi = frame[: h // 4, w // 2 :]
    if roi.shape[1] < _NOTICE.shape[1] or roi.shape[0] < _NOTICE.shape[0]:
        return 0.0
    white = cv2.inRange(roi, (129, 129, 129), (255, 255, 255))
    return cv2.minMaxLoc(cv2.matchTemplate(white, _NOTICE, cv2.TM_CCOEFF_NORMED))[1]


def _prompt_rows(edges: np.ndarray):
    # Locate dense rows of lettering at quarter resolution before searching at 1:1.
    mask = cv2.inRange(edges, 45, 255)
    small = cv2.resize(mask, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
    dense = cv2.inRange(cv2.blur(small, (32, 4)), 22, 255)
    contours = cv2.findContours(dense, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        if w < 12 or h > 18:
            continue
        left, top = max(0, 4 * x - 40), max(0, 4 * y - 18)
        yield left, top, edges[top : 4 * (y + h) + 18, left : 4 * (x + w) + 40]


def _prompt_match(
    edges: np.ndarray, templates: dict[int, np.ndarray], threshold: float
) -> tuple[float, float]:
    best = (0.0, 0.0)
    for x, y, row in _prompt_rows(edges):
        # The prompts share a prefix. Locate the last few letters first, then
        # refine the scale locally: a 1% width error already shifts two pixels.
        anchor = (0.0, 0, 0, 0)
        for scale in (800, 900, 1000, 1100, 1200):
            template = templates[scale]
            suffix = template[:, -round(template.shape[1] * 0.12) :]
            if suffix.shape[0] > row.shape[0] or suffix.shape[1] > row.shape[1]:
                continue
            _, score, _, (u, v) = cv2.minMaxLoc(
                cv2.matchTemplate(row, suffix, cv2.TM_CCOEFF_NORMED)
            )
            anchor = max(anchor, (score, scale, x + u + suffix.shape[1], y + v))
        confidence, scale, right, top = anchor
        if confidence < 0.56:
            continue
        for size in sorted(templates, key=lambda s: abs(s - scale)):
            if abs(scale - size) > 75:
                break
            template = templates[size]
            th, tw = template.shape
            left = max(0, right - tw - 2)
            roi = edges[max(0, top - 2) : top + th + 2, left : right + 2]
            if th > roi.shape[0] or tw > roi.shape[1]:
                continue
            scores = cv2.matchTemplate(roi, template, cv2.TM_CCOEFF_NORMED)
            _, score, _, (u, v) = cv2.minMaxLoc(scores)
            if 0.52 <= score < threshold:
                # The shared prefix includes "Tekan ALT Untuk Me". Never accept
                # an occluded match without the distinctive final quarter.
                match = roi[v : v + th, u : u + tw]
                pieces = zip(
                    np.array_split(match, 4, axis=1),
                    np.array_split(template, 4, axis=1),
                )
                partial = [
                    float(cv2.matchTemplate(a, b, cv2.TM_CCOEFF_NORMED)[0, 0])
                    for a, b in pieces
                ]
                score = max(score, min(partial[-1], sorted(partial)[1]))
            best = max(best, (score, left + u + tw / 2))
            if best[0] >= threshold:
                return best
    return best


class Vision:
    def __init__(self, cfg: Settings):
        self.cfg = cfg
        self.templates = {}
        self.prompts = {}
        self.small_prompts = {}
        for name in _REGIONS:
            path = cfg.template_dir / f"{name}.png"
            image = cv2.imdecode(
                np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR
            )
            if image is None or min(image.shape[:2]) < 5:
                raise ValueError(f"PNG rusak atau terlalu kecil: {path}")
            template = _features(name, image)
            if template.std() < 1:
                raise ValueError(f"Template tanpa detail: {path}")
            self.templates[name] = template
            if name in ("prompt_mine", "prompt_smelt"):
                self.prompts[name] = {}
                self.small_prompts[name] = {}
                for s in range(800, 1201, 2):
                    scaled = cv2.resize(image, None, fx=s / 1000, fy=s / 1000)
                    self.prompts[name][s] = _features(name, scaled)
                    self.small_prompts[name][s] = _small_text(scaled)
        path = cfg.template_dir / "radar.png"
        self.radar = None
        if path.exists():
            reference = cv2.imdecode(
                np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR
            )
            if reference is None or reference.shape[:2] != (200, 200):
                raise ValueError("Ukuran radar.png harus 200 × 200.")
            self.radar = RadarLocator(reference)

    def read(self, frame: np.ndarray, state: str | None = None) -> Observation:
        client_h, client_w = frame.shape[:2]
        # 1918×1078 captures omit two border pixels; their HUD is already 1:1.
        if (client_w, client_h) not in ((1920, 1080), (1918, 1078)):
            frame = cv2.resize(frame, (1920, 1080), interpolation=cv2.INTER_CUBIC)
        h, w = frame.shape[:2]
        small = cv2.resize(frame, (320, 180), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        scene = np.hstack((gray[58:122, 44:116], gray[58:122, 206:278]))
        obs = Observation(scene)
        if self.radar is None:
            obs.radar_reason = "radar.png tidak ada"
        else:
            obs.radar, obs.radar_reason = self.radar.read(frame)
        if state == "WALK_TO_MINE":
            # Sample above the player, clear of the white container on the left.
            b, g, r = cv2.split(small[44:72, 112:220].astype(np.int16))
            dirt = (r - b > 14) & (r - b < 45) & (r - g > 6) & (r < 130) & (r > 35)
            obs.ground_view = bool(dirt.mean() > 0.85)
        if state is None or state in _SMELT_STATES:
            obs.scores["no_rock"] = _notice_score(frame)
            obs.no_rock = obs.scores["no_rock"] >= 0.72
            obs.scores["smelt_busy"] = _smelt_busy_score(frame)
            obs.smelt_busy = obs.scores["smelt_busy"] >= 0.72
        obs.beacon, obs.red_fraction, obs.beacon_score = _beacon(small)
        for name, (left, top, right, bottom) in _REGIONS.items():
            if state is not None:
                if name == "prompt_mine" and state not in (
                    "WALK_TO_MINE",
                    "WALK_TO_SMELTER",
                    "START_MINING",
                ):
                    continue
                if name == "prompt_smelt" and state not in _SMELT_STATES:
                    continue
                if name == "success" and state not in (
                    "WALK_TO_MINE",
                    "START_MINING",
                    "MINIGAME_LOOP",
                    "CLOSE_SCANNER",
                    "CONFIRM_ROCK",
                ):
                    continue
            x0, y0 = round(w * left), round(h * top)
            crop = frame[y0 : round(h * bottom), x0 : round(w * right)]
            template = self.templates[name]
            th, tw = template.shape
            if th > crop.shape[0] or tw > crop.shape[1]:
                raise ValueError(f"Template {name} terlalu besar untuk client {w}x{h}.")
            if name in self.prompts:
                small_text = client_w < 1700 or client_h < 960
                score, center = _prompt_match(
                    _small_text(crop) if small_text else _features(name, crop),
                    self.small_prompts[name] if small_text else self.prompts[name],
                    self.cfg.match_threshold,
                )
                obs.scores[name] = score
                if score >= self.cfg.match_threshold:
                    setattr(obs, name, True)
                    if name == "prompt_smelt":
                        obs.smelt_x = (x0 + center) / w
                continue
            features = _features(name, crop)
            scores = cv2.matchTemplate(features, template, cv2.TM_CCOEFF_NORMED)
            _, score, _, (x, y) = cv2.minMaxLoc(scores)
            if (
                name == "rock"
                and score < self.cfg.match_threshold
                and (th, tw) == (93, 83)
            ):
                # Some texture packs replace the rock icon but keep its item label.
                label = template[72:90, 30:61]
                text = cv2.matchTemplate(features, label, cv2.TM_CCOEFF_NORMED)
                score = max(score, cv2.minMaxLoc(text)[1])
            obs.scores[name] = score
            if score < self.cfg.match_threshold:
                continue
            if name == "close":
                button = _red(crop[y : y + th, x : x + tw])
                if cv2.countNonZero(button) > button.size * 0.45:
                    obs.close = (x0 + x + tw // 2, y0 + y + th // 2)
                    # The title can dip under threshold on live translucent
                    # panels; a verified red X button still proves the scanner
                    # is open and prevents ALT-reopening it in place.
                    obs.scanner = True
            elif name == "success":
                rows = np.flatnonzero(scores.max(axis=1) >= self.cfg.match_threshold)
                obs.chat_lines = 1 + int(np.count_nonzero(np.diff(rows) > th / 2))
            else:
                setattr(obs, name, True)
        if obs.scanner:
            obs.target = _target(frame, self.cfg.target_roi)
            obs.green_target = _green_target(frame, self.cfg.target_roi)
            obs.density_fill_px = _density_fill(frame)
            for attr in ("target", "green_target", "close"):
                point = getattr(obs, attr)
                if point is not None:
                    setattr(
                        obs,
                        attr,
                        (
                            round(point[0] * client_w / w),
                            round(point[1] * client_h / h),
                        ),
                    )
        return obs
