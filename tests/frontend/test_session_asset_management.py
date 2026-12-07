"""使用隔离的真实 Session API 验证素材管理，运行时设置 RUN_BROWSER_TESTS=1。"""

from __future__ import annotations

import os
import socket
import threading
import time
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest
import uvicorn
from fastapi.testclient import TestClient
from PIL import Image
from starlette.staticfiles import StaticFiles
from starlette.responses import Response
from openpyxl import Workbook

from auto_listing.domain.assistant import AssistantIntent, AssistantTurnIntent
from auto_listing.domain.task import TaskState
from auto_listing.services.input_upload_service import InputUploadService
from auto_listing.services.session_assistant_service import SessionAssistantService
from auto_listing.services.task_commit_service import TaskCommitService
from auto_listing.services.task_cleanup_service import TaskCleanupService
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.session_asset_store import SessionAssetStore
from auto_listing.storage.sqlite_agent_session_repository import SQLiteAgentSessionRepository
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository
from auto_listing.web.server import create_app


ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_BROWSER_TESTS") != "1", reason="浏览器回归按需运行"
)


@pytest.fixture
def asset_page(tmp_path):
    playwright_api = pytest.importorskip("playwright.sync_api")
    tasks = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")
    sessions = SQLiteAgentSessionRepository(tmp_path / "sessions.sqlite3")
    assets = SessionAssetStore(tmp_path / "assets")
    output = ArtifactStore(tmp_path / "output")
    workbook_path = tmp_path / "operations.xlsx"
    workbook = Workbook()
    workbook.active.title = 'logistics_profiles'
    workbook.active.append(['款式编码', '运费模板名称'])
    workbook.active.append(['浏览器回归款式', '回归运费模板'])
    pricing = workbook.create_sheet('pricing_rules')
    pricing.append(['款式编码', '起订量', '单价'])
    pricing.append(['浏览器回归款式', 1, 8.5])
    workbook.save(workbook_path)
    workbook.close()

    class DraftParser:
        def parse(self, content, snapshot):
            return AssistantTurnIntent(intent=AssistantIntent.UPDATE_DRAFT, arguments={'product_name': content})

    app = create_app(
        task_repository=tasks,
        agent_session_repository=sessions,
        session_asset_store=assets,
        settings=SimpleNamespace(resolved_operations_workbook=workbook_path),
        session_assistant_service=SessionAssistantService(session_repo=sessions, asset_store=assets, intent_parser=DraftParser()),
        task_commit_service=TaskCommitService(sessions, tasks, output, assets, InputUploadService(tmp_path / 'inputs')),
        task_cleanup_service=TaskCleanupService(tasks, output),
    )
    static = StaticFiles(directory=ROOT / "frontend/dist", html=True)

    async def serve(scope, receive, send):
        if scope.get('path') == '/favicon.ico':
            await Response(status_code=204)(scope, receive, send)
            return
        target = app if scope["type"] == "lifespan" or scope.get("path", "").startswith(("/api/", "/health")) else static
        await target(scope, receive, send)

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(serve, log_level="error"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(.01)
        assert server.started
        with playwright_api.sync_playwright() as playwright:
            chrome = os.environ.get("CHROME_BIN")
            if not chrome:
                installed = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
                chrome = str(installed) if installed.exists() else None
            browser = playwright.chromium.launch(headless=True, executable_path=chrome)
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{listener.getsockname()[1]}/#/create")
            playwright_api.expect(page.locator("#file-main")).to_be_enabled()
            yield page, TestClient(app), playwright_api.expect, errors
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        listener.close()
        assert not thread.is_alive()


def _image(color: str, name: str = "same-name.png") -> dict:
    stream = BytesIO()
    Image.new("RGB", (80, 80), color).save(stream, format="PNG", compress_level=0)
    return {"name": name, "mimeType": "image/png", "buffer": stream.getvalue()}


def _assets(page, client):
    session_id = page.evaluate("JSON.parse(localStorage.getItem('listing_command_create_draft_v1')).sessionId")
    return client.get(f"/api/v2/agent/sessions/{session_id}/assets").json()


def _navigate(page, path):
    toggle = page.get_by_role("button", name="打开导航", exact=True)
    if toggle.is_visible():
        toggle.click()
    page.locator(f'.topnav a[href="#{path}"]').click()


def test_delete_persists_after_refresh_and_allows_reupload(asset_page, tmp_path):
    page, client, expect, errors = asset_page
    page.locator("#product-name").fill("素材管理回归商品")
    page.locator("#category").fill("成人帽")
    page.locator("#sku-colors").fill("黑色")
    with page.expect_file_chooser() as chooser:
        page.get_by_role("button", name="添加商品原图", exact=True).click()
    chooser.value.set_files(str(ROOT / "frontend/public/sample-beret.jpg"))
    expect(page.locator("#asset-main-meta")).to_have_text("1 / 6 · 必填")
    expect(page.locator("#file-sku")).to_be_enabled()
    first, second = _image("red"), _image("blue")
    assert len(first["buffer"]) == len(second["buffer"])
    page.locator("#file-sku").set_input_files([first, second])
    expect(page.locator("#asset-sku-meta")).to_have_text("2 / 30 · 可选")
    expect(page.locator("#file-sku")).to_be_enabled()
    assert len([asset for asset in _assets(page, client) if asset["slot"] == "sku"]) == 2
    page.get_by_role("button", name="管理 SKU 图片", exact=True).click()
    expect(page.locator(".asset-item")).to_have_count(2)

    def reject_delete(route):
        if route.request.method == "DELETE":
            route.fulfill(status=503, json={"detail": "测试删除失败"})
        else:
            route.continue_()

    page.route("**/assets/*", reject_delete)
    page.locator(".asset-remove").first.click()
    expect(page.locator("#asset-manager-error")).to_contain_text("删除失败")
    expect(page.locator(".asset-item")).to_have_count(2)
    assert len(_assets(page, client)) == 3
    page.unroute("**/assets/*", reject_delete)
    page.locator(".asset-remove").first.click()
    expect(page.locator(".asset-item")).to_have_count(1)
    expect(page.locator("#asset-sku-meta")).to_have_text("1 / 30 · 可选")
    page.screenshot(path=str(tmp_path / "asset-manager-desktop.png"))
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.locator("#asset-manager").evaluate("el => el.scrollWidth <= el.clientWidth")
    page.screenshot(path=str(tmp_path / "asset-manager-mobile.png"))

    page.reload()
    expect(page.locator("#asset-sku-meta")).to_have_text("1 / 30 · 可选")
    expect(page.locator("#file-sku")).to_be_enabled()
    page.locator("#file-sku").set_input_files(first)
    expect(page.locator("#asset-sku-meta")).to_have_text("2 / 30 · 可选")
    expect(page.locator("#file-main")).to_be_enabled()
    page.get_by_role("button", name="管理商品原图", exact=True).click()
    page.locator(".asset-remove").click()
    expect(page.locator("#asset-main-meta")).to_have_text("0 / 6 · 必填")
    expect(page.locator("#main-preview-empty")).to_be_visible()
    expect(page.locator(".product-visual img")).to_be_hidden()
    expect(page.locator("#completion-count")).to_have_text("输入完整度 3 / 4")
    page.reload()
    expect(page.locator("#asset-main-meta")).to_have_text("0 / 6 · 必填")
    expect(page.locator("#file-main")).to_be_enabled()
    page.locator("#file-main").set_input_files(str(ROOT / "frontend/public/sample-beret.jpg"))
    expect(page.locator("#file-main")).to_be_enabled()
    expect(page.locator("#main-preview-empty")).to_be_hidden()
    _navigate(page, "/tasks")
    _navigate(page, "/create")
    expect(page.locator('#asset-sku-meta')).to_have_text('2 / 30 · 可选')
    assert len(_assets(page, client)) == 3
    assert not errors


def test_assistant_confirmation_survives_navigation_without_revision_drift(asset_page):
    page, client, expect, errors = asset_page
    page.locator('#product-name').fill('助手原始商品')
    page.locator('#assistant-input').fill('助手修改后的商品')
    page.locator('#assistant-form button[type="submit"]').click()
    confirm = page.get_by_role('button', name='确认执行', exact=True)
    expect(confirm).to_be_enabled()
    page.locator('.topnav a[href="#/tasks"]').click()
    page.locator('.topnav a[href="#/create"]').click()
    page.reload()
    expect(confirm).to_be_enabled()
    page.wait_for_timeout(650)
    confirm.click()
    expect(page.locator('#product-name')).to_have_value('助手修改后的商品')
    expect(confirm).to_have_count(0)
    session_id = page.evaluate("JSON.parse(localStorage.getItem('listing_command_create_draft_v1')).sessionId")
    assert client.get(f'/api/v2/agent/sessions/{session_id}').json()['product_context']['product_name'] == '助手修改后的商品'
    assert not errors


def test_commit_failure_after_task_creation_opens_persisted_workbench(asset_page):
    """调度器不可用时，已提交任务仍可定位，且不能重复提交。"""
    page, client, expect, errors = asset_page
    page.locator('#product-name').fill('提交恢复商品')
    page.locator('#category').fill('成人帽')
    page.locator('#sku-colors').fill('黑色、白色,黑色')
    page.locator('.advanced-settings summary').click()
    page.locator('#publish-policy').select_option('DRAFT_ONLY')
    page.locator('#file-main').set_input_files(_image('red', 'main.png'))
    expect(page.locator('#file-main')).to_be_enabled()
    page.locator('#file-sku').set_input_files(_image('blue', 'sku.png'))
    expect(page.locator('#file-sku')).to_be_enabled()
    page.locator('#start-button').click()
    expect(page.locator('#identity-name')).to_have_text('提交恢复商品')
    assert '/#/task/' in page.url
    response = client.get('/api/v2/tasks').json()
    assert response['total'] == 1
    session_id = response['items'][0]['session_id']
    assert client.get(f'/api/v2/agent/sessions/{session_id}').json()['goal']['publish_policy'] == 'DRAFT_ONLY'
    _navigate(page, "/tasks")
    card = page.locator('.product-card').first
    expect(card.locator('.task-id')).to_have_text('提交恢复商品')
    expect(card.locator('.product-category')).to_have_text('成人帽')
    expect(card.locator('img')).to_be_visible()
    expect(card.locator('img')).to_have_js_property('naturalWidth', 80)
    card.get_by_role('button', name='打开任务 ' + response['items'][0]['task_id'], exact=True).click()
    expect(page.locator('#identity-name')).to_have_text('提交恢复商品')
    page.locator('.topnav a[href="#/create"]').click()
    expect(page.locator('#product-name')).to_have_value('')
    expect(page.locator('#asset-main-meta')).to_have_text('0 / 6 · 必填')


def test_complete_image_input_survives_create_page_reload(asset_page):
    """验证完整生图原图与规格输入同步服务端，刷新后仍保留。"""
    page, client, expect, errors = asset_page
    page.locator("#product-name").fill("生图输入商品")
    page.locator("#category").fill("帽子")
    page.locator("#sku-colors").fill("黑色、白色")
    page.locator("#file-main").set_input_files([_image("black", "black.png"), _image("white", "white.png")])
    expect(page.locator("#asset-main-meta")).to_have_text("2 / 6 · 必填")
    panel = page.locator(".image-input")
    panel.get_by_label("使用生图服务制作商品图片").check()
    panel.locator(".image-input-grid input[type='checkbox']").nth(0).check()
    panel.locator(".image-input-grid input[type='checkbox']").nth(1).check()
    assets = _assets(page, client)
    black = next(a["asset_id"] for a in assets if a["original_name"] == "black.png")
    white = next(a["asset_id"] for a in assets if a["original_name"] == "white.png")
    panel.get_by_label("正面图", exact=True).select_option(black)
    panel.get_by_role("button", name="从 SKU 颜色添加").click()
    panel.locator(".image-variant").nth(1).get_by_label("同规格依据").select_option(white)
    page.wait_for_timeout(900)
    session_id = page.evaluate("JSON.parse(localStorage.getItem('listing_command_create_draft_v1')).sessionId")
    generation = client.get(f"/api/v2/agent/sessions/{session_id}").json()["product_context"]["image_generation"]
    assert generation["variants"][1]["reference_asset_id"] == white
    assert generation["product_asset_ids"] == [black, white]
    page.reload()
    expect(panel.get_by_label("使用生图服务制作商品图片")).to_be_checked()
    expect(panel.locator(".image-variant")).to_have_count(2)
    expect(panel.locator(".image-variant").nth(1).get_by_label("同规格依据")).to_have_value(white)
    assert errors == []


def test_task_delete_enforces_typed_id_and_server_revision(asset_page):
    page, client, expect, errors = asset_page
    repo = client.app.state.task_repository
    task = repo.create('delete-vue-task', auto_publish=False)
    task = repo.save(task.model_copy(update={'state': TaskState.CONTEXT_READY}), task.revision)
    repo.save(task.model_copy(update={'state': TaskState.WORKFLOW_STOPPED}), task.revision)
    page.locator('.topnav a[href="#/tasks"]').click()
    page.locator('[data-delete-task="delete-vue-task"]').click()
    expect(page.locator('#delete-submit')).to_be_disabled()
    page.locator('#delete-confirmation').fill('delete-vue')
    expect(page.locator('#delete-submit')).to_be_disabled()
    page.locator('#delete-confirmation').fill('delete-vue-task')
    page.locator('#delete-submit').click()
    expect(page.locator('#content')).to_contain_text('没有找到任务')
    assert client.get('/api/v2/tasks/delete-vue-task').status_code == 404
    assert page.url.endswith('/#/tasks')
    assert not errors


def test_operations_edit_save_excel_and_unsaved_navigation(asset_page, tmp_path):
    page, client, expect, errors = asset_page
    page.locator('.topnav a[href="#/operations"]').click()
    name = page.locator('[data-kind="logistics"][data-field="style_code"]')
    expect(name).to_have_value('浏览器回归款式')
    name.fill('修改后的款式')
    page.once('dialog', lambda dialog: dialog.dismiss())
    page.locator('.topnav a[href="#/tasks"]').click()
    expect(page).to_have_url(page.url.split('#')[0] + '#/operations')
    with page.expect_response(lambda response: response.url.endswith('/api/v2/operations-config') and response.request.method == 'PUT') as saved:
        page.locator('#save-button').click()
    assert saved.value.status == 200, saved.value.text()
    expect(page.locator('#toast')).to_contain_text('配置已保存')
    expect(page.locator('#save-button')).to_be_disabled()
    assert client.get('/api/v2/operations-config').json()['logistics_profiles'][0]['style_code'] == '修改后的款式'
    with page.expect_download() as download:
        page.locator('#export-button').click()
    path = tmp_path / 'export.xlsx'
    download.value.save_as(path)
    page.locator('#import-file').set_input_files(str(path))
    expect(page.locator('#toast')).to_contain_text('Excel 配置已导入')
    page.reload()
    expect(name).to_have_value('修改后的款式')
    assert not errors


def test_failed_upload_can_be_removed_without_being_uploaded_again(asset_page):
    page, client, expect, errors = asset_page

    def reject_upload(route):
        if route.request.method == "POST":
            route.fulfill(status=503, json={"detail": "测试上传失败"})
        else:
            route.continue_()

    page.route("**/assets", reject_upload)
    page.locator("#file-sku").set_input_files(_image("red", "failed-upload.png"))
    expect(page.locator("#toast")).to_contain_text("上传失败")
    page.get_by_role("button", name="管理 SKU 图片", exact=True).click()
    expect(page.locator(".asset-item")).to_have_count(1)
    page.locator(".asset-remove").click()
    expect(page.locator("#asset-manager-empty")).to_be_visible()
    page.unroute("**/assets", reject_upload)
    page.locator('#asset-manager-close').click()
    page.locator('#file-main').set_input_files(_image('blue', 'valid-main.png'))
    expect(page.locator('#file-main')).to_be_enabled()
    expect(page.locator('#asset-sku-meta')).to_have_text('0 / 30 · 可选')
    assert [asset['slot'] for asset in _assets(page, client)] == ['main']
    assert not errors
