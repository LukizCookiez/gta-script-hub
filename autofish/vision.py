"""Tangkap layar, peta kontras lokal, dan template matching (tanpa OCR)."""

from __future__ import annotations

import glob
import os
import re

import cv2
import numpy as np
from PIL import Image

from .paths import asset_dir

SCALES = (0.92, 1.0, 1.08)  # toleransi skala HUD di resolusi lain
_NAME_RE = re.compile(r"^[a-z0-9_]+$")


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
