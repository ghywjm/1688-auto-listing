"""隔离真实 API 的工作台回归：失败步骤、切页恢复、断线保留和新 Run。"""

from __future__ import annotations

import os
import socket
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest
import uvicorn
from starlette.staticfiles import StaticFiles
from starlette.responses import Response

from auto_listing.domain.agent_run import AgentRun, AgentRunStatus
from auto_listing.domain.agent_session import AgentSession, ProductContext
from auto_listing.domain.task import TaskState
from auto_listing.services.agent_run_scheduler import AgentRunScheduler
from auto_listing.storage.session_asset_store import SessionAssetStore
from auto_listing.storage.sqlite_agent_session_repository import SQLiteAgentSessionRepository
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository
from auto_listing.web.server import create_app


ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(os.environ.get("RUN_BROWSER_TESTS") != "1", reason="浏览器回归按需运行")


def node(repo, name, status, execution="schema-1", run_id="run-first", message=""):
    return repo.append_event("workbench-session", "NODE_" + status, {
        "node": name, "status": status, "execution_id": execution,
        "capability": "attributes", "run_id": run_id, "message": message,
    })


@pytest.fixture
def workbench(tmp_path):
    api = pytest.importorskip("playwright.sync_api")
    if not (ROOT / "frontend/dist/index.html").exists():
        pytest.fail("先运行 frontend 中的 npm run build")
    tasks = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")
    task = tasks.create("workbench-task", auto_publish=False)
    task = tasks.save(task.model_copy(update={"state": TaskState.CONTEXT_READY}), task.revision)
    tasks.save(task.model_copy(update={"state": TaskState.WORKFLOWS_RUNNING}), task.revision)
    sessions = SQLiteAgentSessionRepository(tmp_path / "sessions.sqlite3")
    sessions.save(AgentSession(session_id="workbench-session", active_task_id="workbench-task",
                              product_context=ProductContext(product_name="工作台回归商品", category_intent="成人帽")))
    sessions.link_session_task("workbench-session", "workbench-task")
    sessions.save_agent_run(AgentRun(run_id="run-first", session_id="workbench-session",
        status=AgentRunStatus.RUNNING, started_at=datetime.now(UTC)))
    node(sessions, "query_schema", "RUNNING")
    app = create_app(task_repository=tasks, agent_session_repository=sessions,
                     agent_run_scheduler=AgentRunScheduler(sessions),
                     session_asset_store=SessionAssetStore(tmp_path / "assets"))
    static = StaticFiles(directory=ROOT / "frontend/dist", html=True)

    async def serve(scope, receive, send):
        if scope.get("path") == "/favicon.ico":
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
        with api.sync_playwright() as playwright:
            chrome = os.environ.get("CHROME_BIN")
            installed = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
            browser = playwright.chromium.launch(headless=True, executable_path=chrome or (str(installed) if installed.exists() else None))
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            url = f"http://127.0.0.1:{listener.getsockname()[1]}"
            yield page, url, sessions, tasks, api.expect, errors
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        listener.close()
        assert not thread.is_alive()


def test_navigation_back_refresh_and_new_run_restore_latest_status(workbench, tmp_path):
    page, url, sessions, tasks, expect, errors = workbench
    page.goto(url + "/#/task/workbench-task")
    frame = page
    expect(frame.locator('.workflow-nodes [data-node="query_schema"]')).to_have_attribute("data-state", "RUNNING")
    expect(page).to_have_url(url + "/#/task/workbench-task?session=workbench-session&run=run-first")
    frame.locator('.topnav a[href="#/tasks"]').click()
    expect(page).to_have_url(url + "/#/tasks")
    node(sessions, "query_schema", "FAILED", message="类目表单服务超时 <script>window.injected=true</script>")
    frame.locator('.topnav a[href="#/workbench"]').click()
    failed = frame.locator('.workflow-nodes [data-node="query_schema"]')
    expect(failed).to_have_attribute("data-state", "FAILED")
    failed.locator('summary').click()
    expect(failed).to_contain_text("类目表单服务超时 <script>")
    expect(frame.locator('[data-capability="attributes"].workflow-lane')).to_contain_text("该节点失败，其他节点继续")
    assert page.evaluate("window.injected") is None
    expect(frame.locator('.workflow-nodes [data-node="query_schema"]')).to_have_count(1)
    page.reload()
    expect(frame.locator('.workflow-nodes [data-node="query_schema"]')).to_have_attribute("data-state", "FAILED")
    page.screenshot(path=str(tmp_path / "workbench-desktop.png"), full_page=True)
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.evaluate("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    page.screenshot(path=str(tmp_path / "workbench-mobile.png"), full_page=True)
    page.set_viewport_size({"width": 1440, "height": 1000})

    # 离开后服务端切换 Run；通用工作台入口必须重新取最新任务上下文。
    frame.locator('.topnav a[href="#/create"]').click()
    expect(page).to_have_url(url + "/#/create")
    sessions.save_agent_run(AgentRun(run_id="run-recovered", session_id="workbench-session",
        status=AgentRunStatus.RUNNING, started_at=datetime.now(UTC)))
    node(sessions, "query_schema", "RUNNING", execution="schema-2", run_id="run-recovered")
    frame.locator('.topnav a[href="#/workbench"]').click()
    expect(page).to_have_url(url + "/#/task/workbench-task?session=workbench-session&run=run-recovered")
    expect(frame.locator('.workflow-nodes [data-node="query_schema"]')).to_have_count(1)
    expect(frame.locator('.workflow-nodes [data-node="query_schema"]').last).to_have_attribute("data-state", "RUNNING")
    node(sessions, "query_schema", "COMPLETED", execution="schema-2", run_id="run-recovered")
    expect(frame.locator('.workflow-nodes [data-node="query_schema"]').last).to_have_attribute("data-state", "COMPLETED", timeout=6000)
    assert not errors


def test_partial_api_error_keeps_nodes_and_recovers_without_reload(workbench):
    page, url, sessions, tasks, expect, errors = workbench
    page.goto(url + "/workbench-sample.html?task_id=workbench-task")
    expect(page.locator('.workflow-nodes [data-node="query_schema"]')).to_have_attribute("data-state", "RUNNING")
    page.route("**/capabilities*", lambda route: route.fulfill(status=503, json={"detail": "暂时不可用"}))
    page.route("**/events?*", lambda route: route.fulfill(status=503, json={"detail": "暂时不可用"}))
    page.locator('#refresh-button').click()
    expect(page.locator('#load-error')).to_contain_text("保留上次结果")
    expect(page.locator('.workflow-nodes [data-node="query_schema"]')).to_have_attribute("data-state", "RUNNING")
    node(sessions, "query_schema", "FAILED", message="真实事件回放")
    page.unroute("**/capabilities*")
    page.unroute("**/events?*")
    expect(page.locator('.workflow-nodes [data-node="query_schema"]')).to_have_attribute("data-state", "FAILED", timeout=6000)
    expect(page.locator('#load-error')).to_be_hidden()
    assert not errors


def test_native_image_review_submits_current_round_and_fits_mobile(workbench, tmp_path):
    page, url, sessions, tasks, expect, errors = workbench
    run = sessions.latest_agent_run("workbench-session")
    run.status = AgentRunStatus.WAITING_USER
    run.result = {"image_review": {"interrupt_id": "review-1", "pending_image_keys": ["main_1"]}, "session_status": "WAITING_FOR_USER"}
    sessions.save_agent_run(run)
    submitted = []
    def image_api(route):
        if route.request.method == "POST":
            submitted.append(route.request.post_data_json)
            route.fulfill(status=202, json={"run_id": "run-next"})
        else:
            route.fulfill(json={"targets": [{"image_key": "main_1", "status": "failed", "final_image_id": None}], "attempts": {"main_1": []}, "has_unresolved_requests": False})
    page.route("**/image-agent**", image_api)
    page.goto(url + "/#/task/workbench-task")
    form = page.locator('.image-agent-review')
    expect(form).to_be_visible()
    form.get_by_label('处理方式').select_option('reject')
    form.get_by_label('修改要求').fill('保留原帽型，去掉错误文字')
    for width, height, name in [(1440, 1000, "desktop"), (390, 844, "mobile")]:
        page.set_viewport_size({"width": width, "height": height})
        form.scroll_into_view_if_needed()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(path=str(tmp_path / f"image-review-{name}.png"))
    form.get_by_role('button', name='确认图片并继续').click()
    expect(form.get_by_role('button')).to_be_enabled()
    assert submitted == [{"interrupt_id": "review-1", "decision": {"reviewer": "上架工作台", "items": [{"image_key": "main_1", "decision": "reject", "reason": "保留原帽型，去掉错误文字", "target": "writer", "attempt_id": None}]}}]
    assert not errors


def test_unbound_and_deleted_tasks_never_show_sample_progress(workbench):
    page, url, sessions, tasks, expect, errors = workbench
    page.goto(url + "/#/workbench")
    frame = page
    expect(frame.locator('#empty-state')).to_be_visible()
    expect(frame.locator('#task-content')).to_be_hidden()
    expect(frame.locator('body')).not_to_contain_text("TASK-BERET-001")
    page.goto(url + "/workbench-sample.html?task_id=missing-task")
    expect(page.locator('#load-error')).to_contain_text("已删除或不存在")
    expect(page.locator('#task-content')).to_be_hidden()
    assert page.evaluate("localStorage.getItem('listing_command_workbench_v1')") is None
    assert not errors


def test_event_cursor_loads_failure_beyond_first_page(workbench):
    page, url, sessions, tasks, expect, errors = workbench
    for _ in range(1000):
        sessions.append_event("workbench-session", "AGENT_RUN_WAITING_EXTERNAL", {"run_id": "run-first"})
    node(sessions, "query_schema", "FAILED", message="分页之后的失败原因")
    page.goto(url + "/workbench-sample.html?task_id=workbench-task")
    failed = page.locator('.workflow-nodes [data-node="query_schema"]')
    expect(failed).to_have_attribute("data-state", "FAILED", timeout=10000)
    failed.locator('summary').click()
    expect(failed).to_contain_text("分页之后的失败原因")
    expect(failed).to_have_count(1)
    assert not errors


def test_completed_node_does_not_hide_invalid_business_result(workbench):
    page, url, sessions, tasks, expect, errors = workbench
    run = sessions.load_agent_run("run-first")
    sessions.save_agent_run(run.model_copy(update={"result": {
        "title_result": {"execution_status": "COMPLETED", "publishable": False},
    }}))
    sessions.append_event("workbench-session", "NODE_COMPLETED", {
        "node": "execute_title", "capability": "main", "status": "COMPLETED",
        "execution_id": "title-parent", "run_id": "run-first", "message": "",
    })
    page.goto(url + "/workbench-sample.html?task_id=workbench-task")
    title = page.locator('.workflow-lane[data-capability="title"]')
    expect(title).to_have_attribute("data-state", "FAILED")
    expect(title).to_contain_text("结果不可用")
    assert not errors
