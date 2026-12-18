from __future__ import annotations


TEMPLATES = (
    "bar_memancing",
    "bar_menggigit",
    "key_y",
    "key_n",
    "key_alt",
    "inv_title",
    "bait_cacing",
    "inv_gunakan",
)


def selftest(config: dict, log) -> None:
    import cv2
    import numpy
    import mss
    import PIL
    from .bot import Bot, NullActuator
    from .vision import read_template, ScreenSource

    log(
        f"[INFO] Selftest tanpa input game. OpenCV={cv2.__version__}, NumPy={numpy.__version__}, Pillow={PIL.__version__}, MSS={mss.__version__}"
    )
    for name in TEMPLATES:
        image = read_template(name)
        log(f"[OK] Template {name}: {image.shape[1]}x{image.shape[0]}")
    bot = Bot(config, quiet=True)
    bot.act = NullActuator(bot)
    assert [key for key, delay in bot.open_seq][:2] == ["t", "/"]
    log(f"[OK] Urutan inventory: {bot.open_seq}")
    source = ScreenSource()
    try:
        frame = source.grab_frame((0, 0, 32, 32))
        if frame.shape != (32, 32, 3):
            raise RuntimeError("Ukuran frame capture tidak sesuai.")
        log("[OK] Screen capture 32x32 tersedia; gambar tidak disimpan.")
    finally:
        source.close()
    log("[OK] Auto Fishing selftest selesai, tidak ada input keyboard/mouse dikirim.")
