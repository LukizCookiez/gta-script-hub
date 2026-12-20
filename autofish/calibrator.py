"""Kalibrasi satu frame: profil koordinat relatif + overlay debug."""

from __future__ import annotations

from . import vision
from .bot import Bot
from .calibration import build_profile, merge_profile_json, save_calibration_screenshot
from .geometry import widescreen_flag


def calibrate_frame(
    cfg: dict,
    frame,
    *,
    widescreen=None,
    config_path=None,
    out_dir=None,
    save_overlay: bool = True,
    log=None,
) -> dict:
    """Deteksi layout inventaris, hitung titik relatif, simpan profil & overlay."""
    import numpy as np

    if frame is None:
        raise ValueError("frame kosong.")
    frame = np.asarray(frame)
    if frame.ndim == 2:
        gray = frame.astype(np.uint8, copy=False)
    else:
        gray = vision.to_gray(frame)
    height, width = gray.shape[:2]
    if width < 320 or height < 240:
        raise ValueError("frame terlalu kecil untuk kalibrasi.")

    bot = Bot(cfg, quiet=True, log=log)
    bot.prepare(width, height)
    layout = vision.detect_inventory_layout(gray)
    if layout is None or not layout.is_valid():
        raise ValueError(
            "tata letak inventaris tidak terdeteksi; buka inventory dan pastikan "
            "grid serta tombol terlihat."
        )
    bot._layout_ready = True
    bot.last_layout = layout
    bait = bot._locate_bait(gray)
    use = bot._locate_use(gray)
    if bait[2] <= 0.0 or use[2] <= 0.0:
        raise ValueError("titik umpan atau tombol Gunakan tidak dapat ditentukan.")

    chosen_ws = (
        cfg.get("widescreen", "auto") if widescreen is None else widescreen
    )
    ws = widescreen_flag(chosen_ws)
    if str(chosen_ws).strip().lower() not in ("on", "off"):
        # Mode auto: anggap 4:3 standar; pengguna dapat memaksa --widescreen on.
        ws = False
    key, entry = build_profile(
        width, height, layout, (bait[0], bait[1]), (use[0], use[1]), ws
    )
    saved_config = None
    if config_path is not None:
        saved_config = str(merge_profile_json(config_path, key, entry, log=log))

    overlay_path = None
    if save_overlay:
        lines = [
            "kalibrasi %dx%d bucket=%s ws=%s"
            % (width, height, entry["aspect_bucket"], "on" if ws else "off"),
            "bait=(%.0f,%.0f) use=(%.0f,%.0f) sel=%d"
            % (bait[0], bait[1], use[0], use[1], len(layout.cells)),
            "profil=%s" % key,
        ]
        overlay_path = str(
            save_calibration_screenshot(
                frame,
                key,
                layout=layout,
                bait_px=(bait[0], bait[1]),
                use_px=(use[0], use[1]),
                lines=lines,
                rois=bot.roi,
                out_dir=out_dir,
            )
        )
    return {
        "key": key,
        "profile": entry,
        "bait": (float(bait[0]), float(bait[1]), float(bait[2])),
        "use": (float(use[0]), float(use[1]), float(use[2])),
        "layout": layout,
        "width": width,
        "height": height,
        "config_path": saved_config,
        "overlay_path": overlay_path,
    }
