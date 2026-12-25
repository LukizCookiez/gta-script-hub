"""Tangkap layar, peta kontras lokal, dan template matching (tanpa OCR)."""

from __future__ import annotations

import glob
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from .paths import asset_dir

SCALES = (0.86, 0.90, 0.93, 1.0, 1.07, 1.15)  # toleransi skala HUD di resolusi lain
CELL_SCALES = (0.82, 0.90, 0.96, 1.0, 1.05, 1.10, 1.18)
REF_CELL_W, REF_CELL_H = 110.0, 114.0
_NAME_RE = re.compile(r"^[a-z0-9_]+$")

# ROI baris "Tekan [KEY] sekarang!" sebagai fraksi frame penuh. Dipakai hanya
# saat read_prompt_key() menerima frame utuh tanpa argumen roi.
PROMPT_KEY_ROI = (0.360, 0.900, 0.540, 0.970)
KEY_FACTORS = (0.93, 1.0, 1.07)
KEY_MASK_DELTA = 55
KEY_WEIGHTS = (0.70, 0.20, 0.10)  # masked rel-map, rel-map penuh, tepi (Sobel)
KEY_METHOD = "masked_rel+rel+edge"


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
        if tw == bw and th == bh:
            t = np.ascontiguousarray(base)
        else:
            interp = cv2.INTER_AREA if f < 1.0 else cv2.INTER_LINEAR
            t = cv2.resize(base, (tw, th), interpolation=interp)
        out.append((np.ascontiguousarray(t), f, tw, th))
    return out


def variants_for(base: np.ndarray, scales, factors=SCALES):
    """Varian template untuk beberapa pasangan skala ``(sx, sy)``.

    Skala seragam (tinggi) menjadi dasar; kandidat tambahan menangani HUD
    widescreen yang direntangkan horizontal. Ukuran duplikat dibuang agar
    pencocokan tetap cepat.
    """
    bh, bw = base.shape[:2]
    pairs = list(scales) if scales else [(1.0, 1.0)]
    out = []
    seen = set()
    for sx, sy in pairs:
        for factor in factors:
            tw = max(4, int(round(bw * float(sx) * factor)))
            th = max(4, int(round(bh * float(sy) * factor)))
            key = (tw, th)
            if key in seen:
                continue
            seen.add(key)
            if tw == bw and th == bh:
                template = np.ascontiguousarray(base)
            else:
                interp = cv2.INTER_AREA if (tw < bw or th < bh) else cv2.INTER_LINEAR
                template = cv2.resize(base, (tw, th), interpolation=interp)
            total_x = tw / float(max(1, bw))
            out.append((np.ascontiguousarray(template), total_x, tw, th))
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


@dataclass(frozen=True)
class PromptKeyResult:
    """Hasil baca tombol prompt yang sudah lolos ambang skor dan margin."""

    key: str
    score: float
    second_key: str | None
    second_score: float
    margin: float
    method: str
    confidence: float
    scale: tuple[float, float]
    factor: float
    location: tuple[int, int]
    contrast: float = 0.0
    scores: dict[str, float] = field(default_factory=dict)

    @property
    def level(self) -> str:
        """Label ringkas confidence: high / medium / low."""
        if self.confidence >= 0.80:
            return "high"
        if self.confidence >= 0.60:
            return "medium"
        return "low"

    def as_dict(self) -> dict:
        return {
            "key": self.key,
            "score": round(self.score, 4),
            "second_key": self.second_key,
            "second_score": round(self.second_score, 4),
            "margin": round(self.margin, 4),
            "method": self.method,
            "confidence": round(self.confidence, 4),
            "level": self.level,
            "scale": [round(self.scale[0], 4), round(self.scale[1], 4)],
            "factor": round(self.factor, 4),
            "location": list(self.location),
            "contrast": round(self.contrast, 3),
            "scores": {k: round(v, 4) for k, v in self.scores.items()},
        }


@dataclass(frozen=True)
class _KeyVariant:
    key: str
    scale: tuple[float, float]
    factor: float
    template: np.ndarray
    mask: np.ndarray
    masked_template: np.ndarray
    edge: np.ndarray | None
    mask_sum: float
    sum_t: float
    var_t: float
    width: int
    height: int


_KEY_VARIANT_CACHE: dict[tuple, list[list[_KeyVariant]]] = {}
_KEY_VARIANT_CACHE_MAX = 32


def _coerce_gray(image) -> np.ndarray | None:
    if image is None:
        return None
    try:
        arr = np.asarray(image)
    except Exception:
        return None
    if arr.ndim == 3 and arr.shape[2] >= 1:
        arr = to_gray(arr[..., :3]) if arr.shape[2] >= 3 else arr[..., 0]
    if arr.ndim != 2 or arr.size == 0:
        return None
    if arr.dtype != np.uint8:
        arr = np.clip(arr, 0, 255).astype(np.uint8)
    return np.ascontiguousarray(arr)


def _normalize_key_templates(templates) -> dict[str, np.ndarray]:
    if not templates or not hasattr(templates, "items"):
        return {}
    out: dict[str, np.ndarray] = {}
    for raw_name, raw_tpl in templates.items():
        if raw_tpl is None:
            continue
        name = str(raw_name).strip().upper()
        if name.startswith("KEY_"):
            name = name[4:]
        if not name:
            continue
        try:
            arr = np.asarray(raw_tpl)
        except Exception:
            continue
        if arr.ndim == 3:
            arr = to_gray(arr)
        if arr.ndim != 2 or arr.size == 0:
            continue
        if arr.dtype != np.uint8:
            arr = np.clip(arr, 0, 255).astype(np.uint8)
        out[name] = np.ascontiguousarray(arr)
    return out


def _normalize_scale_pairs(scale_pairs) -> tuple[tuple[float, float], ...]:
    if scale_pairs is None:
        return ((1.0, 1.0),)
    if isinstance(scale_pairs, (tuple, list)) and len(scale_pairs) == 2 and all(
        isinstance(v, (int, float)) for v in scale_pairs
    ):
        scale_pairs = (scale_pairs,)
    out: list[tuple[float, float]] = []
    seen: set[tuple[float, float]] = set()
    try:
        iterator = iter(scale_pairs)
    except TypeError:
        return ((1.0, 1.0),)
    for pair in iterator:
        try:
            sx, sy = float(pair[0]), float(pair[1])
        except (TypeError, ValueError, IndexError):
            continue
        if not (np.isfinite(sx) and np.isfinite(sy) and sx > 0 and sy > 0):
            continue
        key = (round(sx, 4), round(sy, 4))
        if key in seen:
            continue
        seen.add(key)
        out.append((sx, sy))
    return tuple(out) or ((1.0, 1.0),)


def _normalize_factors(factors) -> tuple[float, ...]:
    if factors is None:
        return KEY_FACTORS
    out: list[float] = []
    seen: set[float] = set()
    try:
        iterator = iter(factors)
    except TypeError:
        return KEY_FACTORS
    for value in iterator:
        try:
            factor = float(value)
        except (TypeError, ValueError):
            continue
        if not (np.isfinite(factor) and factor > 0):
            continue
        key = round(factor, 4)
        if key in seen:
            continue
        seen.add(key)
        out.append(factor)
    return tuple(out) or (1.0,)


def _resolve_prompt_roi(roi, width: int, height: int):
    """ROI piksel (x0, y0, x1, y1) atau fraksi 0..1; None bila tidak valid."""
    if roi is None:
        # Frame utuh memakai band prompt bawaan; crop kecil dianggap ROI itu sendiri.
        if width >= 320 and height >= 200:
            vals = PROMPT_KEY_ROI
        else:
            return (0, 0, width, height)
    else:
        try:
            vals = tuple(float(v) for v in roi[:4])
        except (TypeError, ValueError, IndexError):
            return None
        if len(vals) < 4 or not all(np.isfinite(v) for v in vals):
            return None
    if max(vals) <= 1.0:
        x0 = int(vals[0] * width)
        y0 = int(vals[1] * height)
        x1 = int(vals[2] * width)
        y1 = int(vals[3] * height)
    else:
        x0, y0, x1, y1 = (int(v) for v in vals)
    x0, x1 = max(0, min(width, x0)), max(0, min(width, x1))
    y0, y1 = max(0, min(height, y0)), max(0, min(height, y1))
    if x1 - x0 < 4 or y1 - y0 < 4:
        return None
    return (x0, y0, x1, y1)


def _edge_map(gray: np.ndarray) -> np.ndarray:
    f = cv2.GaussianBlur(np.ascontiguousarray(gray, dtype=np.float32), (3, 3), 0)
    gx = cv2.Sobel(f, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(f, cv2.CV_32F, 0, 1, ksize=3)
    return np.ascontiguousarray(np.sqrt(gx * gx + gy * gy), dtype=np.float32)


def _build_key_variants_uncached(
    templates: dict[str, np.ndarray],
    scale_pairs: tuple[tuple[float, float], ...],
    factors: tuple[float, ...],
    mask_delta: float,
):
    by_pair: list[list[_KeyVariant]] = []
    for sx, sy in scale_pairs:
        variants: list[_KeyVariant] = []
        for key in sorted(templates):
            base = templates[key]
            bh, bw = base.shape[:2]
            for factor in factors:
                tw = max(4, int(round(bw * sx * factor)))
                th = max(4, int(round(bh * sy * factor)))
                if tw == bw and th == bh:
                    tpl = base
                else:
                    interp = cv2.INTER_AREA if (tw < bw or th < bh) else cv2.INTER_LINEAR
                    tpl = np.ascontiguousarray(cv2.resize(base, (tw, th), interpolation=interp))
                tpl_u8 = np.ascontiguousarray(tpl)
                tpl_f64 = tpl_u8.astype(np.float64)
                background = float(np.median(tpl_f64))
                mask_bool = np.abs(tpl_f64 - background) >= float(mask_delta)
                if int(mask_bool.sum()) < max(8, int(tpl_u8.size * 0.02)):
                    mask_bool = np.ones_like(tpl_u8, dtype=bool)
                mask = np.ascontiguousarray(mask_bool.astype(np.float32))
                masked_f64 = tpl_f64 * mask_bool
                mask_sum = float(mask_bool.sum())
                sum_t = float(masked_f64.sum())
                sum_t2 = float(np.sum(masked_f64 * tpl_f64))
                var_t = float(sum_t2 - sum_t * sum_t / max(mask_sum, 1.0))
                edge = _edge_map(tpl_u8)
                if float(edge.std()) < 1e-3:
                    edge = None
                variants.append(
                    _KeyVariant(
                        key=key,
                        scale=(sx, sy),
                        factor=float(factor),
                        template=tpl_u8,
                        mask=mask,
                        masked_template=np.ascontiguousarray(masked_f64.astype(np.float32)),
                        edge=edge,
                        mask_sum=mask_sum,
                        sum_t=sum_t,
                        var_t=var_t,
                        width=tw,
                        height=th,
                    )
                )
        by_pair.append(variants)
    return by_pair


def _build_key_variants(
    templates: dict[str, np.ndarray],
    scale_pairs: tuple[tuple[float, float], ...],
    factors: tuple[float, ...],
    mask_delta: float,
):
    """Varian template per pasangan skala; cache berdasarkan isi template."""
    sig = tuple(
        (key, templates[key].shape, templates[key].tobytes()) for key in sorted(templates)
    )
    cache_key = (sig, scale_pairs, tuple(float(f) for f in factors), float(mask_delta))
    cached = _KEY_VARIANT_CACHE.get(cache_key)
    if cached is not None:
        return cached
    built = _build_key_variants_uncached(templates, scale_pairs, factors, mask_delta)
    if len(_KEY_VARIANT_CACHE) >= _KEY_VARIANT_CACHE_MAX:
        _KEY_VARIANT_CACHE.clear()
    _KEY_VARIANT_CACHE[cache_key] = built
    return built


def _clean_ncc_map(res: np.ndarray) -> np.ndarray:
    out = np.ascontiguousarray(res, dtype=np.float32)
    out[~np.isfinite(out)] = -1.0
    return np.clip(out, -1.0, 1.0)


def _template_peak_map(image: np.ndarray, template: np.ndarray) -> np.ndarray | None:
    if template.shape[0] > image.shape[0] or template.shape[1] > image.shape[1]:
        return None
    try:
        res = cv2.matchTemplate(image, template, cv2.TM_CCOEFF_NORMED)
    except cv2.error:
        return None
    return _clean_ncc_map(res)


def _masked_ncc_map(
    rel_c: np.ndarray, rel_c_sq: np.ndarray, variant: _KeyVariant
) -> np.ndarray | None:
    """Peta NCC pada piksel glyph/outline template (latar diabaikan).

    Citra rel-map sudah dipusatkan di 0 agar jumlah kuadrat kecil dan presisi
    float32 tetap aman; jendela datar (variasi nol) ditolak sebagai -1.
    """
    if variant.var_t <= 1e-3 or variant.mask_sum <= 1.0:
        return None
    try:
        sum_i = cv2.matchTemplate(rel_c, variant.mask, cv2.TM_CCORR)
        sum_i2 = cv2.matchTemplate(rel_c_sq, variant.mask, cv2.TM_CCORR)
        sum_it = cv2.matchTemplate(rel_c, variant.masked_template, cv2.TM_CCORR)
    except cv2.error:
        return None
    n = variant.mask_sum
    mean_term = (sum_i * sum_i) / n
    var_i = sum_i2 - mean_term
    cov = sum_it - (sum_i * variant.sum_t) / n
    # Ambang relatif menolak jendela nyaris datar yang rawan pembatalan float32.
    tol = 1e-4 * np.maximum(np.maximum(np.abs(sum_i2), np.abs(mean_term)), 1.0) + 1e-4
    valid = var_i > tol
    den = np.sqrt(np.maximum(var_i, 0.0) * variant.var_t)
    out = np.full(var_i.shape, -1.0, dtype=np.float32)
    np.divide(cov, den, out=out, where=valid & (den > 0.0))
    return _clean_ncc_map(out)


def _prompt_confidence(
    score: float, margin: float, contrast: float = 0.0, min_contrast: float = 0.0
) -> float:
    base = 0.5 * max(0.0, float(score)) + 0.5 * min(
        1.0, max(0.0, float(margin)) / 0.30
    )
    if min_contrast > 0.0:
        base *= min(1.0, max(0.0, float(contrast)) / (2.5 * float(min_contrast)))
    return float(np.clip(base, 0.0, 1.0))


def _masked_contrast(roi_gray: np.ndarray, variant: _KeyVariant, loc: tuple[int, int]) -> float:
    """Simpangan baku piksel glyph/outline pada ROI asli (bukan rel-map)."""
    lx, ly = int(loc[0]), int(loc[1])
    patch = roi_gray[ly : ly + variant.height, lx : lx + variant.width]
    if patch.shape[:2] != (variant.height, variant.width):
        return 0.0
    mask = variant.mask > 0.5
    if not bool(mask.any()):
        return 0.0
    values = patch[mask].astype(np.float32)
    return float(values.std())


def read_prompt_key(
    gray: np.ndarray,
    templates,
    *,
    roi=None,
    scale_pairs=((1.0, 1.0),),
    threshold: float = 0.70,
    min_margin: float = 0.08,
    min_contrast: float = 18.0,
    factors=KEY_FACTORS,
    mask_delta: float = KEY_MASK_DELTA,
) -> PromptKeyResult | None:
    """Baca tombol prompt (N/Y/ALT) dari frame abu-abu utuh atau crop ROI.

    ``templates`` adalah mapping nama tombol -> template abu-abu, mis.
    ``{"N": key_n, "Y": key_y, "ALT": key_alt}``. ``roi`` berupa kotak piksel
    ``(x0, y0, x1, y1)`` atau fraksi 0..1; bila ``None`` frame utuh memakai
    :data:`PROMPT_KEY_ROI`, sedangkan citra kecil dianggap sudah berupa ROI.

    ``scale_pairs`` dicoba berurutan: pasangan skala seragam (mis. tinggi HUD)
    lebih dulu, lalu kandidat rentang/widescreen sebagai cadangan. Setiap
    kandidat dinilai dari gabungan:
      - NCC rel-map yang di-mask hanya pada piksel glyph/outline template,
      - NCC rel-map penuh (normalisasi kontras),
      - NCC peta tepi Sobel.
    Return :class:`PromptKeyResult` hanya jika skor terbaik >= ``threshold``,
    margin atas tombol kedua >= ``min_margin``, dan kontras piksel glyph pada
    ROI asli >= ``min_contrast``; selain itu ``None``.
    """
    gray_arr = _coerce_gray(gray)
    template_map = _normalize_key_templates(templates)
    if gray_arr is None or not template_map:
        return None
    height, width = gray_arr.shape[:2]
    box = _resolve_prompt_roi(roi, width, height)
    if box is None:
        return None
    x0, y0, x1, y1 = box
    roi_gray = np.ascontiguousarray(gray_arr[y0:y1, x0:x1])
    if roi_gray.shape[0] < 4 or roi_gray.shape[1] < 4:
        return None
    pair_list = _normalize_scale_pairs(scale_pairs)
    factor_list = _normalize_factors(factors)
    try:
        threshold_f = float(threshold)
        min_margin_f = float(min_margin)
        min_contrast_f = float(min_contrast)
        mask_delta_f = float(mask_delta)
    except (TypeError, ValueError):
        return None
    if not (
        np.isfinite(threshold_f)
        and np.isfinite(min_margin_f)
        and np.isfinite(min_contrast_f)
        and np.isfinite(mask_delta_f)
        and threshold_f <= 1.0
        and min_margin_f >= 0.0
        and min_contrast_f >= 0.0
        and mask_delta_f >= 0.0
    ):
        return None

    rel_u8 = rel_map(roi_gray)
    rel_c = np.ascontiguousarray(rel_u8.astype(np.float32) - 128.0)
    rel_c_sq = np.ascontiguousarray(rel_c * rel_c)
    edge_roi = _edge_map(roi_gray)
    variants_by_pair = _build_key_variants(template_map, pair_list, factor_list, mask_delta_f)
    w_masked, w_full, w_edge = (float(w) for w in KEY_WEIGHTS)
    roi_h, roi_w = roi_gray.shape[:2]

    for pair_index, scale in enumerate(pair_list):
        best_by_key: dict[str, tuple[float, float, tuple[int, int], _KeyVariant]] = {}
        for variant in variants_by_pair[pair_index]:
            if variant.height > roi_h or variant.width > roi_w:
                continue
            parts: list[tuple[float, np.ndarray]] = []
            masked_map = _masked_ncc_map(rel_c, rel_c_sq, variant)
            if masked_map is not None:
                parts.append((w_masked, masked_map))
            full_map = _template_peak_map(rel_u8, variant.template)
            if full_map is not None:
                parts.append((w_full, full_map))
            if variant.edge is not None:
                edge_map = _template_peak_map(edge_roi, variant.edge)
                if edge_map is not None:
                    parts.append((w_edge, edge_map))
            if not parts:
                continue
            total_w = sum(weight for weight, _ in parts)
            if total_w <= 0.0:
                continue
            combined = np.zeros_like(parts[0][1], dtype=np.float32)
            for weight, score_map in parts:
                combined += (weight / total_w) * score_map
            combined = np.clip(combined, -1.0, 1.0)
            _, mx, _, loc = cv2.minMaxLoc(combined)
            if not np.isfinite(mx):
                continue
            score = float(np.clip(mx, -1.0, 1.0))
            loc_tuple = (int(loc[0]), int(loc[1]))
            current = best_by_key.get(variant.key)
            if current is None or score > current[0]:
                best_by_key[variant.key] = (
                    score,
                    variant.factor,
                    loc_tuple,
                    variant,
                )
        if not best_by_key:
            continue
        ranked = sorted(best_by_key.items(), key=lambda item: item[1][0], reverse=True)
        best_key, (best_score, best_factor, best_loc, best_variant) = ranked[0]
        if len(ranked) > 1:
            second_key = ranked[1][0]
            second_score = float(ranked[1][1][0])
        else:
            second_key = None
            second_score = 0.0
        margin = float(best_score - second_score)
        contrast = _masked_contrast(roi_gray, best_variant, best_loc)
        if (
            best_score < threshold_f
            or margin < min_margin_f
            or contrast < min_contrast_f
        ):
            continue
        return PromptKeyResult(
            key=best_key,
            score=float(best_score),
            second_key=second_key,
            second_score=second_score,
            margin=margin,
            method=KEY_METHOD,
            confidence=_prompt_confidence(
                best_score, margin, contrast, min_contrast_f
            ),
            scale=(float(scale[0]), float(scale[1])),
            factor=float(best_factor),
            location=(int(best_loc[0]), int(best_loc[1])),
            contrast=float(contrast),
            scores={key: float(data[0]) for key, data in ranked},
        )
    return None


def _prompt_annotation(result) -> str | None:
    if result is None:
        return None
    key = score = second_key = margin = None
    if isinstance(result, dict):
        key = result.get("key", result.get("best_key"))
        score = result.get("score", result.get("best_score"))
        second_key = result.get("second_key")
        margin = result.get("margin")
    elif isinstance(result, (tuple, list)) and len(result) >= 2:
        key, score = result[0], result[1]
    else:
        key = getattr(result, "key", getattr(result, "best_key", None))
        score = getattr(result, "score", getattr(result, "best_score", None))
        second_key = getattr(result, "second_key", None)
        margin = getattr(result, "margin", None)
    if key is None and score is None:
        return str(result) if isinstance(result, str) and result.strip() else None
    parts = []
    if key is not None:
        parts.append("key=%s" % key)
    if score is not None:
        try:
            parts.append("score=%.3f" % float(score))
        except (TypeError, ValueError):
            pass
    if margin is not None:
        try:
            parts.append("margin=%.3f" % float(margin))
        except (TypeError, ValueError):
            pass
    if second_key is not None:
        parts.append("second=%s" % second_key)
    return " ".join(parts) or None


def _safe_png_name(name) -> str:
    raw = "" if name is None else str(name)
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", raw).strip("._-")
    if len(safe) > 80:
        safe = safe[:80]
    if not safe:
        safe = "prompt"
    if not safe.lower().endswith(".png"):
        safe += ".png"
    return safe


def save_prompt_crop(
    frame, gray, roi, out_dir, name, *, result=None
) -> str | None:
    """Simpan crop ROI prompt yang diperbesar (opsional dianotasi hasil baca).

    ``frame`` boleh RGB/gray; bila ``None`` dipakai ``gray``. ``roi`` kotak
    piksel ``(x0, y0, x1, y1)`` atau fraksi. ``result`` boleh
    :class:`PromptKeyResult`, dict, atau pasangan ``(key, score)``.

    Return path string bila berhasil. Argumen tidak valid (gambar kosong, ROI
    tidak valid, ``out_dir`` kosong) memunculkan ``ValueError``; kegagalan I/O
    atau encoding mengembalikan ``None`` tanpa exception.
    """
    if out_dir is None or str(out_dir).strip() == "":
        raise ValueError("out_dir tidak valid")
    base = None
    if frame is not None:
        try:
            arr = np.asarray(frame)
        except Exception as exc:
            raise ValueError("frame tidak valid") from exc
        if arr.ndim == 2 and arr.size:
            if arr.dtype != np.uint8:
                arr = np.clip(arr, 0, 255).astype(np.uint8)
            base = cv2.cvtColor(np.ascontiguousarray(arr), cv2.COLOR_GRAY2BGR)
        elif arr.ndim == 3 and arr.shape[2] >= 3 and arr.size:
            if arr.dtype != np.uint8:
                arr = np.clip(arr, 0, 255).astype(np.uint8)
            base = cv2.cvtColor(np.ascontiguousarray(arr[..., :3]), cv2.COLOR_RGB2BGR)
        elif arr.ndim == 3 and arr.shape[2] == 1 and arr.size:
            gray_part = arr[..., 0]
            if gray_part.dtype != np.uint8:
                gray_part = np.clip(gray_part, 0, 255).astype(np.uint8)
            base = cv2.cvtColor(np.ascontiguousarray(gray_part), cv2.COLOR_GRAY2BGR)
        else:
            raise ValueError("frame tidak valid")
    elif gray is not None:
        gray_arr = _coerce_gray(gray)
        if gray_arr is None:
            raise ValueError("gray tidak valid")
        base = cv2.cvtColor(gray_arr, cv2.COLOR_GRAY2BGR)
    else:
        raise ValueError("frame atau gray harus diisi")
    height, width = base.shape[:2]
    box = _resolve_prompt_roi(roi, width, height)
    if box is None:
        raise ValueError("roi tidak valid")
    x0, y0, x1, y1 = box
    crop = base[y0:y1, x0:x1]
    if crop.size == 0:
        raise ValueError("roi tidak valid")
    crop_h, crop_w = crop.shape[:2]
    factor = max(2, min(6, int(round(220.0 / max(1, crop_h)))))
    enlarged = cv2.resize(
        crop,
        (max(1, crop_w * factor), max(1, crop_h * factor)),
        interpolation=cv2.INTER_NEAREST,
    )
    label = _prompt_annotation(result)
    if label:
        strip_h = 24
        strip = np.full((strip_h, enlarged.shape[1], 3), 24, dtype=np.uint8)
        font_scale = max(0.32, min(0.55, (enlarged.shape[1] - 12) / max(1, len(label)) / 11.0))
        cv2.putText(
            strip,
            label,
            (6, 17),
            cv2.FONT_HERSHEY_SIMPLEX,
            font_scale,
            (255, 255, 255),
            1,
            cv2.LINE_AA,
        )
        canvas = np.vstack([strip, enlarged])
    else:
        canvas = enlarged
    folder = Path(out_dir)
    target = folder / _safe_png_name(name)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        ok, encoded = cv2.imencode(".png", canvas)
        if not ok:
            return None
        target.write_bytes(encoded.tobytes())
    except (OSError, ValueError, cv2.error, TypeError):
        return None
    return str(target)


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


def _clip_box(box, W: int, H: int):
    x, y, w, h = (int(v) for v in box)
    x0 = max(0, min(W, x))
    y0 = max(0, min(H, y))
    x1 = max(x0 + 1, min(W, x + max(1, w)))
    y1 = max(y0 + 1, min(H, y + max(1, h)))
    return x0, y0, x1, y1


def cell_ring_score(gray: np.ndarray, cell, ring_fraction: float = 0.14):
    """Selisih kecerahan cincin border sel vs bagian dalamnya.

    Slot terpilih di SA-MP diberi border terang; nilainya positif dan jauh di
    atas median sel lain. Return None jika sel terlalu kecil.
    """
    H, W = gray.shape[:2]
    x, y, w, h = (int(v) for v in cell)
    x0, y0, x1, y1 = _clip_box((x, y, w, h), W, H)
    if x1 - x0 < 8 or y1 - y0 < 8:
        return None
    pad = max(2, int(round(min(x1 - x0, y1 - y0) * ring_fraction)))
    inner = gray[y0 + pad : y1 - pad, x0 + pad : x1 - pad]
    if inner.size < 16:
        return None
    outer_mean = float(gray[y0:y1, x0:x1].mean())
    inner_mean = float(inner.mean())
    return outer_mean - inner_mean


def detect_highlighted_cell(gray: np.ndarray, layout: InventoryLayout):
    """Indeks sel yang paling mungkin ter-highlight beserta margin skornya."""
    if layout is None or len(layout.cells) < 2:
        return None, 0.0
    scores = []
    for index, cell in enumerate(layout.cells):
        score = cell_ring_score(gray, cell)
        if score is None:
            continue
        scores.append((score, index))
    if len(scores) < 2:
        return None, 0.0
    scores.sort(reverse=True)
    best_score, best_index = scores[0]
    median = float(np.median([s for s, _ in scores]))
    return best_index, float(best_score - median)


def action_panel_visible(layout: InventoryLayout, min_buttons: int = 2) -> bool:
    """Panel kanan (Jumlah/Gunakan/Berikan/Tutup) terlihat."""
    return layout is not None and len(layout.buttons) >= max(1, min_buttons)


def button_row_center(layout: InventoryLayout, row: int):
    """Pusat tombol aksi ke-``row`` (0 = paling atas)."""
    if layout is None or not layout.buttons:
        return None
    buttons = sorted(layout.buttons, key=lambda box: box[1])
    if not 0 <= row < len(buttons):
        return None
    x, y, w, h = buttons[row]
    return (x + w // 2, y + h // 2)


def prompt_ink(gray: np.ndarray, box, threshold: int = 160) -> float:
    """Fraksi piksel terang di dalam kotak prompt/dialog (indikasi ada teks)."""
    H, W = gray.shape[:2]
    x0, y0, x1, y1 = _clip_box(box, W, H)
    region = gray[y0:y1, x0:x1]
    if region.size == 0:
        return 0.0
    return float((region >= threshold).mean())


def detect_chat_box(gray: np.ndarray) -> bool:
    """Deteksi kotak chat SA-MP secara struktural (band gelap diapit border)."""
    if gray.ndim != 2 or gray.size == 0:
        return False
    H, W = gray.shape[:2]
    x0, x1 = 0, max(8, int(0.42 * W))
    y0, y1 = int(0.70 * H), H
    band = gray[y0:y1, x0:x1]
    if band.size == 0:
        return False
    dark = (band < 55).mean(axis=1)
    best_start = None
    best_len = 0
    start = None
    for index, fraction in enumerate(dark):
        if fraction >= 0.75 and start is None:
            start = index
        elif fraction < 0.75 and start is not None:
            if index - start > best_len:
                best_len = index - start
                best_start = start
            start = None
    if start is not None and len(dark) - start > best_len:
        best_len = len(dark) - start
        best_start = start
    min_len = max(4, int(0.012 * H))
    max_len = max(min_len + 1, int(0.22 * H))
    if best_start is None or not min_len <= best_len <= max_len:
        return False
    top = y0 + best_start - 1
    bottom = y0 + best_start + best_len
    row_w = max(8, int(0.30 * W))
    if 0 <= top < H:
        if float(gray[top, :row_w].mean()) < 95:
            return False
    else:
        return False
    if bottom < H:
        if float(gray[bottom, :row_w].mean()) < 95:
            return False
    else:
        return False
    return True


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
        # MSS menyediakan buffer langsung; shot.bgra menyalin seluruh frame.
        return cv2.cvtColor(np.asarray(shot), cv2.COLOR_BGRA2RGB)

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
        self._cached_idx = -1
        self._cached = None
        self.index = 0
        self.H, self.W = self.grab_frame().shape[:2]

    def grab_frame(self, rect=None) -> np.ndarray:
        idx = self.index
        if idx != self._cached_idx:
            path = Path(self.files[idx])
            encoded = np.frombuffer(path.read_bytes(), dtype=np.uint8)
            # Koordinat replay mengikuti piksel asli, tanpa rotasi EXIF.
            flags = cv2.IMREAD_COLOR_RGB | cv2.IMREAD_IGNORE_ORIENTATION
            try:
                frame = cv2.imdecode(encoded, flags) if encoded.size else None
            except cv2.error as exc:
                raise OSError(f"Frame replay tidak valid: {path}") from exc
            if frame is None:
                raise OSError(f"Frame replay tidak valid: {path}")
            self._cached = frame
            self._cached_idx = idx
        return self._cached
