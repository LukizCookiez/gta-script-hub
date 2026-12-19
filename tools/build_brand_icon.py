from __future__ import annotations

import io
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 256, "height": 256})
        page.set_content(
            '<style>body{margin:0}svg{display:block;width:256px;height:256px}</style>'
            + (ROOT / "web" / "command-hub.svg").read_text(encoding="utf-8")
        )
        pixels = page.screenshot(omit_background=True)
        browser.close()
    output = ROOT / "assets" / "command-hub.ico"
    with Image.open(io.BytesIO(pixels)) as image:
        image.save(
            output,
            format="ICO",
            sizes=[(size, size) for size in (16, 24, 32, 48, 64, 128, 256)],
        )
    print(output)


if __name__ == "__main__":
    main()
