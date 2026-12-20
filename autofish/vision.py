"""Tangkap layar, peta kontras lokal, dan template matching (tanpa OCR)."""

from __future__ import annotations

import glob
import os
import re
from dataclasses import dataclass, field

import cv2
import numpy as np
from PIL import Image

from .paths import asset_dir

SCALES = (0.86, 0.93, 1.0, 1.07, 1.15)  # toleransi skala HUD di resolusi lain
CELL_SCALES = (0.82, 0.90, 0.96, 1.0, 1.05, 1.10, 1.18)
REF_CELL_W, REF_CELL_H = 110.0, 114.0
_NAME_RE = re.compile(r"^[a-z0-9_]+$")


@dataclass
class InventoryLayout:
    cells: list[tuple[int, int, int, int]] = field(default_factory=list)
    grid: tuple[int, int, int, int] | None = None
    buttons: list[tuple[int, int, int, int]] = field(default_factory=list)

    @property
    def cell_w(self) -> float:
        if not self.cells:
            return 0.0
        return float(np.median([cell[2] for cell in self.cells]))

    @property
    def cell_h(self) -> float:
        if not self.cells:
            return 0.0
        return float(np.median([cell[3] for cell in self.cells]))

    def is_valid(self) -> bool:
        return self.grid is not None and len(self.cells) >= 4


def to_gray(rgb: np.ndarray) -> np.ndarray:
    """RGB uint8 -> gray uint8 (rata-rata 3 kanal)."""
    if rgb.ndim == 2:
        return rgb
    s = rgb[..., 0].astype(np.uint16) + rgb[..., 1] + rgb[..., 2]
    return (s // 3).astype(np.uint8)


def rel_map(gray_u8: np.ndarray, k: float = 4.0, med: int = 11) -> np.ndarray:
    """Peta kontras lokal: (gray - medianBlur(gray)) * k + 128."""
    g = np.ascontiguousarray(gray_u8)
    m = cv2.medianBlur(g, med).astype(np.float32)
    return np.clip((g.astype(np.float32) - m) * k + 128.0, 0, 255).astype(np.uint8)


def read_template(name: str) -> np.ndarray:
    """Muat template dari folder assets; nama dibatasi agar tidak keluar folder."""
    if not isinstance(name, str) or not _NAME_RE.fullmatch(name):
        raise ValueError("nama template tidak valid: %r" % (name,))
    path = asset_dir() / (name + ".png")
    try:
        encoded = np.frombuffer(path.read_bytes(), dtype=np.uint8)
    except OSError as exc:
        raise RuntimeError("template hilang: %s" % path) from exc
    img = cv2.imdecode(encoded, cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise RuntimeError("template hilang: %s" % path)
    return img


def scaled_variants(base: np.ndarray, sx: float, sy: float, factors=SCALES):
    """Daftar (tpl, faktor, w, h) untuk beberapa skala di sekitar sx/sy."""
    bh, bw = base.shape[:2]
    out = []
    for f in factors:
        tw = max(4, int(round(bw * sx * f)))
        th = max(4, int(round(bh * sy * f)))
        if abs(tw - bw) <= 1 and abs(th - bh) <= 1:
            t = np.ascontiguousarray(base)
        else:
            interp = cv2.INTER_AREA if f < 1.0 else cv2.INTER_LINEAR
            t = cv2.resize(base, (tw, th), interpolation=interp)
        out.append((np.ascontiguousarray(t), f, tw, th))
    return out


def match_variants(rel_roi: np.ndarray, variants):
    """Cari template terbaik di ROI. Return (skor, x_lokal, y_lokal, faktor, w, h) atau None."""
    rh, rw = rel_roi.shape[:2]
    best = None
    for tpl, f, tw, th in variants:
        if th > rh or tw > rw:
            continue
        res = cv2.matchTemplate(
            np.ascontiguousarray(rel_roi), tpl, cv2.TM_CCOEFF_NORMED
        )
        _, mx, _, loc = cv2.minMaxLoc(res)
        if not np.isfinite(mx):
            continue
        if best is None or mx > best[0]:
            best = (float(mx), int(loc[0]), int(loc[1]), f, tw, th)
    return best


def roi_px(frac, W: int, H: int):
    return (int(frac[0] * W), int(frac[1] * H), int(frac[2] * W), int(frac[3] * H))


def cell_text_variants(
    base: np.ndarray, cell_w: float, cell_h: float, factors=CELL_SCALES
):
    bh, bw = base.shape[:2]
    out = []
    for f in factors:
        tw = max(4, int(round(bw * max(cell_w, 1.0) / REF_CELL_W * f)))
        th = max(4, int(round(bh * max(cell_h, 1.0) / REF_CELL_H * f)))
        if tw == bw and th == bh:
            tpl = np.ascontiguousarray(base)
        else:
            interp = cv2.INTER_AREA if tw < bw or th < bh else cv2.INTER_LINEAR
            tpl = cv2.resize(base, (tw, th), interpolation=interp)
        out.append((np.ascontiguousarray(tpl), f, tw, th))
    return out


def _cluster_indices(values, tolerance: float):
    order = sorted(range(len(values)), key=lambda idx: values[idx])
    clusters = []
    for idx in order:
        value = values[idx]
        if clusters and abs(value - clusters[-1][1]) <= tolerance:
            clusters[-1][0].append(idx)
            clusters[-1][1] = value
        else:
            clusters.append([[idx], value])
    ids = [0] * len(values)
    for cluster_id, (members, _) in enumerate(clusters):
        for idx in members:
            ids[idx] = cluster_id
    return ids


def _bright_cells(gray: np.ndarray, threshold: int):
    H, W = gray.shape[:2]
    bright = (gray >= threshold).astype(np.uint8)
    count, _labels, stats, _ = cv2.connectedComponentsWithStats(bright, 8)
    min_area = max(80, int(W * H * 0.00012))
    min_w = max(10, int(round(W * 0.012)))
    min_h = max(12, int(round(H * 0.015)))
    candidates = []
    for index in range(1, count):
        x, y, w, h, area = (int(v) for v in stats[index])
        if area < min_area or w < min_w or h < min_h:
            continue
        ratio = w / float(max(1, h))
        if not 0.35 <= ratio <= 2.2:
            continue
        if area / float(max(1, w * h)) < 0.5:
            continue
        candidates.append((x, y, w, h))
    if len(candidates) < 4:
        return []
    med_w = float(np.median([c[2] for c in candidates]))
    med_h = float(np.median([c[3] for c in candidates]))
    col_ids = _cluster_indices([c[0] for c in candidates], max(3.0, med_w * 0.25))
    row_ids = _cluster_indices([c[1] for c in candidates], max(3.0, med_h * 0.25))
    col_counts = {}
    row_counts = {}
    for col, row in zip(col_ids, row_ids):
        col_counts[col] = col_counts.get(col, 0) + 1
        row_counts[row] = row_counts.get(row, 0) + 1
    kept = [
        cell
        for cell, col, row in zip(candidates, col_ids, row_ids)
        if col_counts[col] >= 2 and row_counts[row] >= 2
    ]
    kept = sorted(set(kept), key=lambda c: (row_ids[candidates.index(c)], c[0]))
    return kept if len(kept) >= 4 else []


def _detect_action_buttons(
    gray: np.ndarray, grid: tuple[int, int, int, int], cell_w: float, cell_h: float
):
    H, W = gray.shape[:2]
    gx0, gy0, gx1, gy1 = grid
    rx0 = gx1 + int(round(0.05 * cell_w))
    rx1 = min(W, gx1 + int(round(3.2 * cell_w)))
    ry0 = max(0, gy0)
    ry1 = min(H, gy1)
    if rx1 - rx0 < max(8, int(0.8 * cell_w)):
        rx1 = max(0, gx0 - int(round(0.05 * cell_w)))
        rx0 = max(0, gx0 - int(round(4.0 * cell_w)))
    if ry1 - ry0 < 3 or rx1 - rx0 < 3:
        return []
    region = gray[ry0:ry1, rx0:rx1]
    dark = region < 45
    row_fraction = dark.mean(axis=1)
    runs = []
    start = None
    for index, fraction in enumerate(row_fraction):
        if fraction >= 0.32 and start is None:
            start = index
        elif fraction < 0.32 and start is not None:
            runs.append([start, index - 1])
            start = None
    if start is not None:
        runs.append([start, len(row_fraction) - 1])
    merged = []
    gap = max(2, int(round(0.025 * cell_h)))
    for run in runs:
        if merged and run[0] - merged[-1][1] <= gap:
            merged[-1][1] = run[1]
        else:
            merged.append(run[:])
    min_height = max(4, int(round(0.12 * cell_h)))
    max_height = max(min_height + 1, int(round(0.70 * cell_h)))
    min_width = max(6, int(round(0.70 * cell_w)))
    buttons = []
    for a, b in merged:
        height = b - a + 1
        if not min_height <= height <= max_height:
            continue
        columns = dark[a : b + 1].mean(axis=0)
        xs = np.where(columns >= 0.35)[0]
        if len(xs) == 0:
            continue
        x0 = rx0 + int(xs.min())
        x1 = rx0 + int(xs.max()) + 1
        if x1 - x0 < min_width:
            continue
        buttons.append((x0, ry0 + a, x1 - x0, height))
    buttons.sort(key=lambda box: (box[1], box[0]))
    return buttons[:6]


def detect_inventory_layout(gray: np.ndarray) -> InventoryLayout | None:
    """Deteksi grid inventaris dan panel tombol aksi secara struktural."""
    if gray.ndim != 2 or gray.size == 0:
        return None
    if int(gray.max()) < 150:
        return None
    best_without_buttons = None
    for threshold in (236, 230, 224):
        cells = _bright_cells(gray, threshold)
        if not cells:
            continue
        gx0 = min(c[0] for c in cells)
        gy0 = min(c[1] for c in cells)
        gx1 = max(c[0] + c[2] for c in cells)
        gy1 = max(c[1] + c[3] for c in cells)
        cell_w = float(np.median([c[2] for c in cells]))
        cell_h = float(np.median([c[3] for c in cells]))
        buttons = _detect_action_buttons(gray, (gx0, gy0, gx1, gy1), cell_w, cell_h)
        layout = InventoryLayout(
            cells=cells, grid=(gx0, gy0, gx1, gy1), buttons=buttons
        )
        if len(buttons) >= 2:
            return layout
        if best_without_buttons is None:
            best_without_buttons = layout
    return best_without_buttons if best_without_buttons and best_without_buttons.is_valid() else None


def match_in_cells(
    gray: np.ndarray, cells, base: np.ndarray, top_fraction: float = 0.45
):
    """Cocokkan template label dengan tiap sel; hasil (skor, indeks, ...)."""
    matches = []
    for index, (x, y, w, h) in enumerate(cells):
        crop_h = max(4, min(h, int(round(h * top_fraction))))
        crop = np.ascontiguousarray(gray[y : y + crop_h, x : x + w])
        variants = cell_text_variants(base, w, h)
        found = match_variants(crop, variants)
        if found is None:
            continue
        score, lx, ly, factor, tw, th = found
        matches.append((score, index, lx, ly, factor, tw, th))
    return matches


class ScreenSource:
    def __init__(self):
        import mss

        self.sct = mss.mss() if not hasattr(mss, "MSS") else mss.MSS()

    def grab_frame(self, rect) -> np.ndarray:
        ox, oy, w, h = rect
        shot = self.sct.grab({"left": ox, "top": oy, "width": w, "height": h})
        arr = np.frombuffer(shot.bgra, dtype=np.uint8).reshape(h, w, 4)
        return np.ascontiguousarray(arr[:, :, 2::-1])

    def close(self):
        self.sct.close()


class ReplaySource:
    """Urutan frame JPG/PNG (mis. hasil tests/extract_frames.py)."""

    def __init__(self, folder: str):
        self.files = sorted(
            glob.glob(os.path.join(folder, "*.jpg"))
            + glob.glob(os.path.join(folder, "*.png"))
        )
        if not self.files:
            raise FileNotFoundError("tidak ada frame di %s" % folder)
        with Image.open(self.files[0]) as im:
            self.W, self.H = im.size
        self._cached_idx = -1
        self._cached = None
        self.index = 0

    def grab_frame(self, rect=None) -> np.ndarray:
        idx = self.index
        if idx != self._cached_idx:
            with Image.open(self.files[idx]) as im:
                self._cached = np.asarray(im.convert("RGB"))
            self._cached_idx = idx
        return self._cached
