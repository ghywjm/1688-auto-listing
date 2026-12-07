"""用隔离生图 HTTP 和真实上架 API 验证工作台，禁止真实生成／发布。"""

from datetime import UTC, datetime
import os
from pathlib import Path
import socket
import threading
import time

import httpx
import pytest
import uvicorn
from starlette.staticfiles import StaticFiles

from auto_listing.domain.agent_run import AgentRun
from auto_listing.domain.draft import DraftSku
from auto_listing.web.server import create_app
from tests.unit.test_image_api_integration import setup as _image_setup_fixture, png, info

image_setup = _image_setup_fixture

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_BROWSER_TESTS") != "1", reason="浏览器回归按需运行"
)


@pytest.fixture
def image_page(image_setup, tmp_path):
    """启动隔离的上架与生图夹具，使用随机端口运行浏览器。"""
    playwright_api = pytest.importorskip("playwright.sync_api")
    service, remote, spec = image_setup
    original_handler = remote.handle
    content = png("green")
    remote.files["candidate"] = content

    def handler(request):
        """模拟真实审核图位与定稿状态，不调用供应商。"""
        response = original_handler(request)
        if request.url.path.endswith("/review") and request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "task_id": "it_fixture",
                    "generation_revision": 1,
                    "run_no": 1,
                    "review_token": "current-token" if remote.status == "waiting_review" else None,
                    "submission_mode": "all_pending",
                    "images": [
                        {
                            "image_key": "main",
                            "image_type": "main_hook",
                            "role": "main",
                            "position": 1,
                            "client_variant_id": None,
                            "status": "passed",
                            "current_attempt_id": 1,
                            "available_decisions": ["approve", "reject", "use_attempt", "drop"]
                            if remote.status == "waiting_review"
                            else [],
                            "rework_targets": ["writer", "copy", "plan"],
                            "history": [
                                {
                                    "attempt_id": 1,
                                    "run_no": 1,
                                    "generation_status": "ok",
                                    "image": info("candidate", content),
                                    "qc": {
                                        "passed": True,
                                        "requires_human_review": False,
                                        "reason": "",
                                        "findings": [],
                                    },
                                }
                            ],
                        }
                    ],
                },
            )
        if request.url.path.endswith("/review") and request.method == "POST":
            remote.status = "done"
        return response

    service.client.client = httpx.Client(transport=httpx.MockTransport(handler))
    service.poll_seconds = 0.05
    service.create("task", 1, spec)
    service.reviews.capture({"task_id": "task"}, force=True)
    service.reviews.save(
        "task",
        service.reviews.get("task").revision,
        {
            "skus": [
                DraftSku(combination_key=k, sale_values={}).model_dump(mode="json")
                for k in ("black-S", "black-M")
            ]
        },
    )
    service.sessions.save_agent_run(
        AgentRun(
            run_id="run",
            session_id="session",
            status="COMPLETED",
            started_at=datetime.now(UTC),
            result={"session_status": "REVIEW_REQUIRED"},
        )
    )
    app = create_app(
        task_repository=service.tasks,
        agent_session_repository=service.sessions,
        session_asset_store=service.assets,
        listing_review_service=service.reviews,
        image_generation_service=service,
    )
    static = StaticFiles(directory=ROOT / "frontend/dist", html=True)

    async def serve(scope, receive, send):
        """将 API 与构建页面交给隔离的本地应用。"""
        target = (
            app
            if scope["type"] == "lifespan" or scope.get("path", "").startswith(("/api/", "/health"))
            else static
        )
        await target(scope, receive, send)

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(serve, log_level="error"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started and time.monotonic() < deadline:
            time.sleep(0.01)
        assert server.started
        with playwright_api.sync_playwright() as playwright:
            chrome = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
            browser = playwright.chromium.launch(
                headless=True, executable_path=str(chrome) if chrome.exists() else None
            )
            page = browser.new_page(viewport={"width": 1440, "height": 1050})
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            yield (
                page,
                f"http://127.0.0.1:{listener.getsockname()[1]}",
                playwright_api.expect,
                service,
                errors,
                tmp_path,
            )
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        listener.close()
        assert not thread.is_alive()


def test_whole_review_delivery_sku_adoption_and_refresh(image_page):
    """验证整轮审核、成品采用、多个 SKU 对应和刷新后恢复。"""
    page, origin, expect, service, errors, tmp_path = image_page
    page.goto(origin + "/#/task/task?session=session&run=run")
    panel = page.locator(".image-workspace")
    expect(panel.get_by_role("heading", name="图片制作与审核")).to_be_visible()
    expect(panel.locator(".image-review-card img")).to_be_visible()
    expect(panel.get_by_role("button", name="提交整轮审核")).to_be_disabled()
    panel.get_by_label("本轮决定").select_option("approve")
    panel.get_by_role("button", name="提交整轮审核").click()
    expect(panel.get_by_role("heading", name="成品与 SKU 对应")).to_be_visible(timeout=15000)
    selectors = panel.locator(".image-sku-binding select")
    expect(selectors).to_have_count(2)
    selectors.nth(0).select_option("black")
    selectors.nth(1).select_option("black")
    panel.get_by_role("button", name="保存 SKU 对应并采用此版成品").click()
    expect(panel).to_contain_text("已采用成品", timeout=15000)
    assert (
        service.reviews.get("task").product.skus[0].image_url
        == service.reviews.get("task").product.skus[1].image_url
    )
    page.reload()
    expect(panel).to_contain_text("已采用成品", timeout=15000)
    expect(panel.locator(".image-sku-binding select").nth(0)).to_have_value("black")
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.locator("body").evaluate("el => el.scrollWidth <= window.innerWidth")
    screenshot = ROOT / "output" / ".image-api-browser-qa.png"
    screenshot.parent.mkdir(parents=True, exist_ok=True)
    panel.screenshot(path=str(screenshot))
    assert errors == []
