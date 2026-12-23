from __future__ import annotations

import struct
from pathlib import Path

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[1]
SIZES = (16, 24, 32, 48, 64, 128, 256)


def main() -> None:
    header = struct.pack("<HHH", 0, 1, len(SIZES))
    entry = struct.Struct("<BBBBHHII")
    offset = len(header) + len(SIZES) * entry.size
    directory = bytearray(header)
    images = bytearray()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        page.set_content(
            '<style>body{margin:0}svg{display:block;width:100vw;height:100vh}</style>'
            + (ROOT / "web" / "command-hub.svg").read_text(encoding="utf-8")
        )
        for size in SIZES:
            page.set_viewport_size({"width": size, "height": size})
            png = page.screenshot(omit_background=True)
            # ICO stores 256 as zero and uses absolute offsets for each PNG.
            side = 0 if size == 256 else size
            directory.extend(entry.pack(side, side, 0, 0, 1, 32, len(png), offset))
            images.extend(png)
            offset += len(png)
        browser.close()
    output = ROOT / "assets" / "command-hub.ico"
    output.write_bytes(directory + images)
    print(output)


if __name__ == "__main__":
    main()
