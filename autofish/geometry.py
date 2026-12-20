"""Geometri layar: koordinat relatif, bucket aspek, dan kunci profil.

Semua posisi UI game disimpan sebagai fraksi 0..1 terhadap **client area**
window (bukan monitor), lalu dikonversi ke piksel saat dipakai. Skala template
HUD memakai rasio tinggi (perilaku GTA SA), bukan rasio lebar, supaya tulisan
tidak gepeng di 4:3 maupun ultrawide.
"""

from __future__ import annotations

REF_W, REF_H = 1918, 1078

# Titik cadangan relatif (dipakai hanya bila anchor struktural, profil, dan
# template semuanya gagal). Nilai ini mengikuti panel inventaris GTA SA yang
# dipusatkan secara horizontal, jadi tetap masuk akal di 4:3 maupun ultrawide.
BAIT_FALLBACK = (0.2853, 0.3636)
USE_FALLBACK = (0.5881, 0.4981)

# Kandidat ROI per elemen. Setiap elemen punya beberapa lebar/posisi karena
# lebar relatif HUD berubah mengikuti aspek layar. Urutan dipilih sesuai bucket
# aspek oleh :func:`roi_candidates`.
_ROI_FRACTIONS = {
    "bar": (
        (0.38, 0.780, 0.58, 0.895),
        (0.33, 0.775, 0.63, 0.900),
        (0.28, 0.760, 0.68, 0.910),
    ),
    "key": (
        (0.38, 0.890, 0.48, 0.958),
        (0.34, 0.885, 0.52, 0.968),
        (0.30, 0.880, 0.56, 0.975),
    ),
    "title": (
        (0.32, 0.180, 0.56, 0.320),
        (0.28, 0.150, 0.52, 0.300),
        (0.36, 0.200, 0.62, 0.350),
    ),
    "bait": (
        (0.180, 0.290, 0.510, 0.790),
        (0.140, 0.260, 0.500, 0.820),
        (0.220, 0.300, 0.580, 0.840),
    ),
    "use": (
        (0.450, 0.380, 0.700, 0.660),
        (0.420, 0.340, 0.720, 0.700),
        (0.480, 0.400, 0.780, 0.720),
    ),
    # Band prompt pasca-mancing / dialog server (ALT, N, Y).
    "prompt": (
        (0.180, 0.700, 0.820, 0.975),
        (0.280, 0.740, 0.720, 0.960),
    ),
}

_ULTRAWIDE_ORDER = (0, 1, 2)
_WIDE_ORDER = (1, 0, 2)
_NARROW_ORDER = (2, 1, 0)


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
    """Rasio skala lama (per sumbu). Dipertahankan untuk kompatibilitas."""
    return (width / float(REF_W), height / float(REF_H))


def uniform_scale(height: int, ref_height: int = REF_H) -> float:
    """Skala HUD GTA SA: mengikuti tinggi layar (rasio tunggal)."""
    if height <= 0 or ref_height <= 0:
        return 1.0
    return float(height) / float(ref_height)


def hud_scales(width: int, height: int, widescreen="auto"):
    """Daftar pasangan skala ``(sx, sy)`` kandidat template HUD.

    Skala utama seragam mengikuti tinggi. Saat widescreen SA-MP aktif, teks
    buatan server sering direntangkan horizontal mengikuti aspek layar, jadi
    kandidat tambahan dengan ``sx`` lebih besar disertakan.
    """
    s = uniform_scale(height)
    scales = [(s, s)]
    mode = normalize_widescreen(widescreen)
    if width > 0 and height > 0:
        ratio = width / float(height)
        if mode == "on":
            stretch = max(1.0, ratio / (4.0 / 3.0))
            scales.append((s * stretch, s))
        elif mode == "auto":
            stretch = max(1.0, ratio / 1.5)
            if stretch > 1.02:
                scales.append((s * stretch, s))
    # Buang duplikat sambil menjaga urutan.
    seen = set()
    unique = []
    for sx, sy in scales:
        key = (round(sx, 4), round(sy, 4))
        if key in seen:
            continue
        seen.add(key)
        unique.append((sx, sy))
    return unique


def _candidate_order(width: int, height: int):
    bucket = aspect_bucket(width, height)
    if bucket == "ultrawide":
        return _ULTRAWIDE_ORDER, bucket
    if bucket in ("16:9", "16:10"):
        return _WIDE_ORDER, bucket
    return _NARROW_ORDER, bucket


def roi_candidates(name: str, width: int, height: int):
    """Kotak ROI piksel kandidat untuk satu elemen, urut sesuai bucket aspek."""
    spec = _ROI_FRACTIONS.get(str(name))
    if not spec or width <= 0 or height <= 0:
        return ()
    order, _bucket = _candidate_order(width, height)
    boxes = []
    for index in order:
        if index >= len(spec):
            continue
        x0f, y0f, x1f, y1f = spec[index]
        boxes.append(
            (
                max(0, int(round(x0f * width))),
                max(0, int(round(y0f * height))),
                min(width, int(round(x1f * width))),
                min(height, int(round(y1f * height))),
            )
        )
    return tuple(box for box in boxes if box[2] > box[0] and box[3] > box[1])


def primary_roi(name: str, width: int, height: int):
    boxes = roi_candidates(name, width, height)
    return boxes[0] if boxes else (0, 0, 1, 1)


def roi_table(width: int, height: int):
    """Peta ROI utama per elemen (untuk overlay/debug dan kompatibilitas)."""
    return {name: primary_roi(name, width, height) for name in _ROI_FRACTIONS}


def client_metrics(width: int, height: int, widescreen="auto") -> dict:
    """Ringkasan geometri client area untuk log/diagnostik."""
    return {
        "width": int(width),
        "height": int(height),
        "aspect": round(width / float(height), 4) if height else 0.0,
        "bucket": aspect_bucket(width, height),
        "widescreen": normalize_widescreen(widescreen),
        "scale": round(uniform_scale(height), 4),
        "profile": profile_key(width, height, widescreen),
    }
