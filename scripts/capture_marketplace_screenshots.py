"""捕获服务市场海报所需的当前前端真实界面。"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from playwright.sync_api import Page, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "marketplace" / "assets"
HELP_OUTPUT = ROOT / "frontend" / "public" / "help-assets"
BASE_URL = os.environ.get("MARKETPLACE_CAPTURE_URL", "http://127.0.0.1:4174")
HELP_ASSETS = {
    "create-page.png",
    "workbench-page.png",
    "operations-page.png",
    "contact-dialog.png",
    "mobile-support.png",
}
CHROME_CANDIDATES = (
    Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
    Path("/Applications/Chromium.app/Contents/MacOS/Chromium"),
)


def chrome_path() -> str | None:
    """优先使用环境变量，其次使用 macOS 已安装浏览器。"""
    configured = os.environ.get("CHROME_BIN")
    if configured:
        return configured
    return next((str(path) for path in CHROME_CANDIDATES if path.exists()), None)


def open_page(page: Page, path: str, wait_ms: int = 1200) -> None:
    """打开一个页面并等待布局和字体稳定。"""
    page.goto(f"{BASE_URL}{path}", wait_until="domcontentloaded")
    page.wait_for_timeout(wait_ms)


def screenshot(page: Page, name: str) -> None:
    """以固定视口捕获页面，保证海报内截图比例一致。"""
    target = OUTPUT / name
    page.screenshot(path=str(target), full_page=False)
    if name in HELP_ASSETS:
        shutil.copy2(target, HELP_OUTPUT / name)


def main() -> None:
    """依次捕获创建、执行、配置、教程和客服窗口。"""
    OUTPUT.mkdir(parents=True, exist_ok=True)
    HELP_OUTPUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=chrome_path())
        context = browser.new_context(
            viewport={"width": 1440, "height": 900},
            device_scale_factor=1,
            color_scheme="light",
        )
        page = context.new_page()

        open_page(page, "/#/create")
        screenshot(page, "create-page.png")

        open_page(page, "/#/workbench", wait_ms=3800)
        screenshot(page, "workbench-page.png")

        open_page(page, "/#/operations", wait_ms=3800)
        page.locator('#logistics-rules .panel-head [data-add="logistics"]').click()
        page.locator('#pricing-rules .panel-head [data-add="pricing"]').click()
        screenshot(page, "operations-page.png")

        page.on("dialog", lambda dialog: dialog.accept())
        open_page(page, "/#/help")
        screenshot(page, "help-page.png")

        open_page(page, "/#/create")
        page.locator("#contact-support").click()
        page.locator(".marketplace-contact-dialog").wait_for(state="visible")
        screenshot(page, "contact-dialog.png")

        context.close()

        mobile_context = browser.new_context(
            viewport={"width": 390, "height": 844},
            device_scale_factor=1,
            color_scheme="light",
        )
        mobile_page = mobile_context.new_page()
        open_page(mobile_page, "/#/create")
        screenshot(mobile_page, "mobile-support.png")
        mobile_context.close()
        browser.close()


if __name__ == "__main__":
    main()
