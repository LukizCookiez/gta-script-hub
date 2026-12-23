import struct

import cv2
import numpy as np

from tools import build_brand_icon


def test_brand_icon_contains_transparent_pngs_at_all_windows_sizes(tmp_path, monkeypatch):
    (tmp_path / "web").mkdir()
    (tmp_path / "assets").mkdir()
    svg = build_brand_icon.ROOT / "web" / "command-hub.svg"
    (tmp_path / "web" / svg.name).write_bytes(svg.read_bytes())
    monkeypatch.setattr(build_brand_icon, "ROOT", tmp_path)
    build_brand_icon.main()

    icon = (tmp_path / "assets" / "command-hub.ico").read_bytes()
    sizes = (16, 24, 32, 48, 64, 128, 256)
    assert struct.unpack_from("<HHH", icon) == (0, 1, len(sizes))
    for i, size in enumerate(sizes):
        entry = struct.unpack_from("<BBBBHHII", icon, 6 + i * 16)
        assert entry[:6] == (size % 256, size % 256, 0, 0, 1, 32)
        length, offset = entry[6:]
        png = np.frombuffer(icon, dtype=np.uint8, count=length, offset=offset)
        pixels = cv2.imdecode(png, cv2.IMREAD_UNCHANGED)
        assert pixels.shape == (size, size, 4)
        assert pixels[0, 0, 3] == 0 and pixels[size // 2, size // 2, 3] == 255
