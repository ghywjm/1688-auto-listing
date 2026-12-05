"""真实本地编辑 API 的浏览器回归，平台网关使用隔离测试替身。"""

from datetime import UTC, datetime
from io import BytesIO
import os
from pathlib import Path
import socket
import threading
import time

import httpx
import pytest
import uvicorn
from starlette.staticfiles import StaticFiles

from auto_listing.adapters.alibaba_listing_mapper import AlibabaListingMapper
from auto_listing.domain.agent_session import AgentSession, ProductContext
from auto_listing.domain.agent_run import AgentRun, AgentRunStatus
from auto_listing.domain.attribute_capability import AttributeCapabilityResult
from auto_listing.domain.marketplace import CategorySelection
from auto_listing.domain.title_capability import ExecutionStatus, BusinessStatus
from auto_listing.orchestration.payload_workflow import PayloadWorkflow
from auto_listing.services.listing_review_service import ListingReviewService
from auto_listing.services.agent_run_scheduler import AgentRunScheduler
from auto_listing.services.temporary_image_workspace import TemporaryImageWorkspace
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.draft_store import DraftStore
from auto_listing.storage.session_asset_store import SessionAssetStore
from auto_listing.storage.sqlite_agent_session_repository import SQLiteAgentSessionRepository
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository
from auto_listing.storage.upload_event_store import UploadEventStore
from auto_listing.storage.upload_store import UploadStore
from auto_listing.web.server import create_app
from tests.unit.test_listing_review_service import failure_state
from tests.unit.test_payload_workflow import FakeAlbumClient

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_BROWSER_TESTS") != "1", reason="浏览器回归按需运行"
)


@pytest.fixture
def review_page(tmp_path):
    playwright_api = pytest.importorskip("playwright.sync_api")
    tasks = SQLiteTaskRepository(tmp_path / "tasks.db")
    tasks.create("recover")
    artifacts, drafts = ArtifactStore(tmp_path), DraftStore(tmp_path)
    raw = {
        "data": {
            "title": {
                "type": "title",
                "fields": {"uiType": "input", "label": "标题", "required": True},
            },
            "catProp": {
                "type": "catProp",
                "fields": {
                    "dataSource": [
                        {
                            "name": "p-1",
                            "propertyId": 1,
                            "label": "材质",
                            "uiType": "select",
                            "fieldType": "string",
                            "required": True,
                            "dataSource": [{"value": "cotton", "text": "棉"}],
                        }
                    ]
                },
            },
            "saleProp": {
                "type": "saleProp",
                "fields": {
                    "dataSource": [
                        {
                            "name": "p-2",
                            "propertyId": 2,
                            "label": "颜色",
                            "uiType": "select",
                            "fieldType": "string",
                            "required": True,
                            "dataSource": [{"value": "red", "text": "红色"}],
                        }
                    ]
                },
            },
        },
        "hierarchy": {"root": "root", "structure": {"root": ["title", "catProp", "saleProp"]}},
    }
    category = CategorySelection(category_id=1001, name="测试类目", scene="popular")

    class Category:
        def get_schema_for_category(self, _):
            return category, raw

        def get_sub_schema(self, *_):
            return {"data": {}}

    service = ListingReviewService(tasks, drafts, artifacts, Category())
    state = failure_state()
    state.pop("image_result")
    state["attribute_result"] = AttributeCapabilityResult(
        execution_status=ExecutionStatus.FAILED,
        business_status=BusinessStatus.FAILED,
        publishable=False,
        failure_reason="测试：库存来源不可用",
        partial_artifacts={"selected_category": category.model_dump(), "current_schema": raw},
    )
    service.capture(state, force=True)
    service.save(
        "recover",
        service.get("recover").revision,
        {
            "intelligent_detail": {"page_content": "<p>测试原有详情</p>"},
        },
    )
    client = httpx.Client(transport=httpx.MockTransport(lambda _: pytest.fail("不可调用远程接口")))
    service.payload_workflow = PayloadWorkflow(
        tasks,
        drafts,
        artifacts,
        UploadStore(tmp_path),
        UploadEventStore(tmp_path),
        AlibabaListingMapper(),
        lambda: TemporaryImageWorkspace(client),
        FakeAlbumClient(),
        client,
        "测试相册",
    )
    sessions = SQLiteAgentSessionRepository(tmp_path / "sessions.db")
    sessions.save(
        AgentSession(
            session_id="review-session",
            active_task_id="recover",
            goal=state["goal"],
            product_context=ProductContext(
                product_name="人工接管浏览器回归", category_intent="测试类目"
            ),
        )
    )
    sessions.link_session_task("review-session", "recover")
    sessions.save_agent_run(
        AgentRun(
            run_id="review-run",
            session_id="review-session",
            status=AgentRunStatus.COMPLETED,
            started_at=datetime.now(UTC),
            result={"session_status": "REVIEW_REQUIRED"},
        )
    )
    app = create_app(
        task_repository=tasks,
        agent_session_repository=sessions,
        listing_review_service=service,
        session_asset_store=SessionAssetStore(tmp_path / "assets"),
        agent_run_scheduler=AgentRunScheduler(sessions),
    )
    static = StaticFiles(directory=ROOT / "frontend/dist", html=True)

    async def serve(scope, receive, send):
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
        with playwright_api.sync_playwright() as p:
            chrome = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
            browser = p.chromium.launch(
                headless=True, executable_path=str(chrome) if chrome.exists() else None
            )
            page = browser.new_page(viewport={"width": 1440, "height": 1050})
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            yield (
                page,
                f"http://127.0.0.1:{listener.getsockname()[1]}",
                playwright_api.expect,
                tmp_path,
                errors,
                service,
            )
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        client.close()


def test_partial_save_image_delete_prepare_and_mobile_layout(review_page):
    page, url, expect, tmp_path, errors, service = review_page
    page.goto(url + "/#/task/recover")
    panel = page.locator("#listing-review")
    expect(panel).to_be_visible()
    expect(panel).to_have_js_property("tagName", "FORM")
    expect(panel.locator(".review-tabs")).to_have_count(0)
    expect(page.locator(".workflow-branches")).to_be_hidden()
    expect(page.get_by_role("textbox", name="商品标题", exact=True)).to_be_in_viewport()
    expect(panel.get_by_role("heading", name="规格与库存", exact=True)).to_be_visible()
    expect(panel.get_by_role("heading", name="商品图片", exact=True)).to_be_visible()
    expect(panel.locator(".review-evidence")).not_to_have_attribute("open", "")
    expect(page.locator("#run-history")).not_to_have_attribute("open", "")
    expect(page.locator("#task-error")).to_be_hidden()
    requests = []
    page.on("request", lambda request: requests.append(request.url))
    page.get_by_role("textbox", name="商品标题", exact=True).fill("人工补全商品")
    page.get_by_label("材质", exact=True).select_option(label="棉")
    page.get_by_role("button", name="保存资料", exact=True).click()
    expect(page.get_by_role("button", name="保存资料", exact=True)).to_be_disabled()
    page.reload()
    expect(page.get_by_role("textbox", name="商品标题", exact=True)).to_have_value("人工补全商品")
    page.get_by_label("添加规格值", exact=True).select_option(label="红色")
    page.get_by_role("button", name="补充规格组合", exact=True).click()
    page.get_by_label("SKU 价格", exact=True).fill("9.9")
    page.get_by_label("SKU 库存", exact=True).fill("30")
    expect(
        page.frame_locator('iframe[title="商品详情预览"]').get_by_text("测试原有详情")
    ).to_be_visible()
    panel.get_by_text("编辑详情内容", exact=True).click()
    page.get_by_label("详情 HTML", exact=True).fill("<p>人工修改后的详情</p>")
    expect(
        page.frame_locator('iframe[title="商品详情预览"]').get_by_text("人工修改后的详情")
    ).to_be_visible()
    from PIL import Image

    image = BytesIO()
    Image.new("RGB", (100, 100), "#bd3146").save(image, format="PNG")
    upload = panel.locator('input[type="file"]').first
    upload.set_input_files(
        {"name": "test.png", "mimeType": "image/png", "buffer": image.getvalue()}
    )
    expect(panel.locator("figure")).to_have_count(1)
    expect(panel.get_by_title("删除图片", exact=True)).to_be_enabled()
    panel.get_by_title("删除图片", exact=True).scroll_into_view_if_needed()
    panel.get_by_title("删除图片", exact=True).click()
    expect(panel.locator("figure")).to_have_count(0)
    upload.set_input_files(
        {"name": "test.png", "mimeType": "image/png", "buffer": image.getvalue()}
    )
    expect(panel.locator("figure")).to_have_count(1)
    page.get_by_role("button", name="保存并继续", exact=True).click()
    expect(panel.get_by_text("当前版本已通过发布准备", exact=True)).to_be_visible(timeout=15000)
    page.get_by_label("我已审阅当前版本的商品资料").check()
    expect(page.get_by_role("button", name="确认发布当前版本", exact=True)).to_be_enabled()
    # 本测试到确认门禁为止，不发送发布请求。
    footer = panel.locator(".review-footer")
    footer.scroll_into_view_if_needed()
    checkbox = page.get_by_label("我已审阅当前版本的商品资料")
    assert checkbox.evaluate("el => el.getBoundingClientRect().width") == 16
    assert checkbox.evaluate("el => el.getBoundingClientRect().height") == 16
    page.screenshot(path=str(tmp_path / "review-desktop.png"))
    panel.screenshot(path=str(tmp_path / "review-panel.png"))
    page.set_viewport_size({"width": 390, "height": 844})
    footer.scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path / "review-mobile.png"))
    assert checkbox.evaluate("el => el.getBoundingClientRect().width") == 16
    assert checkbox.evaluate("el => el.getBoundingClientRect().height") == 16
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    page.reload()
    expect(panel.get_by_text("当前版本已通过发布准备", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="确认发布当前版本", exact=True)).to_be_disabled()
    assert service.get("recover").product.skus[0].stock == 30
    assert any(url.endswith("/review/assemble") for url in requests)
    assert any(url.endswith("/review/prepare") for url in requests)
    assert (
        service.get("recover").product.intelligent_detail.page_content == "<p>人工修改后的详情</p>"
    )
    assert not errors
