"""将服务市场详情页导出为 920px 分段 PNG 和完整长图。"""

from __future__ import annotations

import os
from pathlib import Path

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "marketplace" / "poster.html"
OUTPUT = ROOT / "marketplace" / "exports"
CHROME_CANDIDATES = (
    Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
    Path("/Applications/Chromium.app/Contents/MacOS/Chromium"),
)


def chrome_path() -> str | None:
    """查找可用于稳定导出的 Chromium 浏览器。"""
    configured = os.environ.get("CHROME_BIN")
    if configured:
        return configured
    return next((str(path) for path in CHROME_CANDIDATES if path.exists()), None)


def main() -> None:
    """导出十二个海报分段和完整详情长图。"""
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for old_export in OUTPUT.glob("*.png"):
        old_export.unlink()

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=chrome_path())
        page = browser.new_page(
            viewport={"width": 1100, "height": 1000},
            device_scale_factor=1,
            color_scheme="light",
        )
        page.goto(SOURCE.as_uri(), wait_until="load")
        page.evaluate("document.fonts.ready")

        for index in range(1, 13):
            panel = page.locator(f"#poster-{index:02d}")
            panel.screenshot(path=str(OUTPUT / f"{index:02d}-service-detail.png"))

        page.locator("body").screenshot(path=str(OUTPUT / "service-detail-full.png"))

        browser.close()


if __name__ == "__main__":
    main()
