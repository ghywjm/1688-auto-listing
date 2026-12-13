"""覆盖飞书记录接收、任务快照和同一条记录的断点恢复。"""

import asyncio
import json
from io import BytesIO
from pathlib import Path
from unittest.mock import AsyncMock, Mock, call

import httpx
import pytest
from PIL import Image

from auto_listing.adapters.feishu_bitable import FeishuBitableClient
from auto_listing.application.feishu import FeishuAPIError
from auto_listing.config import Settings
from auto_listing.domain.agent_run import AgentRunStatus
from auto_listing.domain.image_generation import ImageGenerationRecord, ImageTaskSnapshot
from auto_listing.services.agent_run_scheduler import AgentRunScheduler
from auto_listing.services.feishu_intake_service import FeishuIntakeService
from auto_listing.services.input_upload_service import InputUploadService
from auto_listing.services.task_commit_service import TaskCommitService
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.image_generation_repository import ImageGenerationRepository
from auto_listing.storage.session_asset_store import SessionAssetStore
from auto_listing.storage.sqlite_agent_session_repository import SQLiteAgentSessionRepository
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository
from auto_listing.web.server import create_app


def _attachment(token):
    """构造飞书接口返回的图片引用。"""
    return {"file_token": token, "name": f"{token}.png"}


def _row(product="键盘捏捏乐", received=False):
    """构造不同附件标识指向重复图片的商品记录。"""
    return {
        "名称": product,
        "产品图": [_attachment("blue")],
        "细节图": [_attachment("blue-copy"), _attachment("red")],
        "sku": "红色、蓝色",
        "sku图片": [_attachment("red-copy"), _attachment("blue")],
        "类目": "解压玩具",
        "参数规格": "重量：50g, 长：12cm, 高1cm",
        "主图视频": [{"file_token": "main-video", "name": "main.mp4"}],
        "详情视频": [{"file_token": "intro-video", "name": "intro.mp4"}],
        "文本": None,
        "复选框": received,
    }


class FeishuFeed:
    """模拟飞书认证、分页和附件响应。"""

    def __init__(self, pages):
        """保存页面并记录后续请求。"""
        self.pages = pages
        self.offsets = []
        self.downloads = []
        self.failed_token = None
        self.auth_requests = 0
        self.marks = []
        self.mark_response = None
        self.checkbox_type = "checkbox"

    def __call__(self, request: httpx.Request) -> httpx.Response:
        """根据请求路径返回相应的飞书输入。"""
        path = request.url.path
        if path == "/open-apis/auth/v3/tenant_access_token/internal":
            self.auth_requests += 1
            assert request.method == "POST"
            return httpx.Response(
                200, json={"code": 0, "tenant_access_token": "test-access", "expire": 7200}
            )
        assert request.headers["Authorization"] == "Bearer test-access"
        if path == "/open-apis/base/v3/bases/base-test/tables/tbl-test/records/batch_update":
            assert request.method == "POST"
            updates = json.loads(request.content)["update_records"]
            (record_id,) = updates
            assert updates == {record_id: {"复选框": True}}
            self.marks.append(record_id)
            if self.mark_response is not None:
                return self.mark_response
            for records, _ in self.pages.values():
                for rid, row in records:
                    if rid == record_id:
                        row.update(updates[record_id])
            return httpx.Response(200, json={"code": 0, "data": {}})
        if path == "/open-apis/base/v3/bases/base-test/tables/tbl-test/records":
            offset = int(request.url.params["offset"])
            self.offsets.append(offset)
            records, has_more = self.pages[offset]
            fields = list(records[0][1])
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "fields": fields,
                        "field_type_list": [
                            self.checkbox_type if field == "复选框" else "text" for field in fields
                        ],
                        "record_id_list": [record_id for record_id, _ in records],
                        "data": [[row.get(field) for field in fields] for _, row in records],
                        "has_more": has_more,
                    },
                },
            )
        assert path.startswith("/open-apis/drive/v1/medias/") and path.endswith("/download")
        token = path.split("/")[-2]
        self.downloads.append(token)
        if token == self.failed_token:
            return httpx.Response(503)
        if token.endswith("-video"):
            return httpx.Response(200, content=b"test-video", headers={"content-type": "video/mp4"})
        image = BytesIO()
        Image.new("RGB", (3, 3), token.removesuffix("-copy")).save(image, format="PNG")
        return httpx.Response(200, content=image.getvalue(), headers={"content-type": "image/png"})


@pytest.fixture
async def setup_intake(tmp_path: Path):
    """使用真实存储、提交及调度器，替换飞书 HTTP 和三路模型执行。"""
    database = tmp_path / "sessions.db"
    sessions = SQLiteAgentSessionRepository(database)
    tasks = SQLiteTaskRepository(tmp_path / "tasks.db")
    assets = SessionAssetStore(tmp_path / "assets")
    images = ImageGenerationRepository(database)
    commits = TaskCommitService(
        sessions,
        tasks,
        ArtifactStore(tmp_path / "output"),
        assets,
        InputUploadService(tmp_path / "inputs"),
    )

    async def graph_executor(input_data):
        """用确认阶段代表三路自动处理交给调度器后的结果。"""
        assert "重量" not in input_data["user_instruction"]
        return {"session_status": "REVIEW_REQUIRED"}

    scheduler = AgentRunScheduler(sessions, graph_executor)
    app = create_app(
        task_repository=tasks,
        task_commit_service=commits,
        agent_run_scheduler=scheduler,
        agent_session_repository=sessions,
        session_asset_store=assets,
    )
    feed = FeishuFeed({})
    transport = httpx.MockTransport(feed)
    async with httpx.AsyncClient(base_url="https://open.feishu.cn", transport=transport) as client:
        source = FeishuBitableClient(
            client,
            app_id="app-test",
            app_secret="secret-test",
            base_token="base-test",
            table_id="tbl-test",
        )
        intake = FeishuIntakeService(
            source,
            sessions,
            assets,
            tasks,
            images.list,
            app.state.agent_session_command_service,
            received_field="复选框",
            poll_seconds=Settings(_env_file=None).feishu_poll_seconds,
            max_active_tasks=3,
        )
        yield intake, feed, scheduler, images, app


async def test_poll_interval_counts_time_spent_scanning(setup_intake, monkeypatch):
    """默认每两分钟开始一轮，超时则等本轮完成后继续。"""
    intake, feed, _, _, _ = setup_intake
    feed.pages[0] = ([("rec_done", _row(received=True))], False)
    assert intake.poll_seconds == 120
    clock = Mock(side_effect=[0, 7, 120, 248])
    sleep = AsyncMock(side_effect=[None, asyncio.CancelledError()])
    monkeypatch.setattr("auto_listing.services.feishu_intake_service.monotonic", clock)
    monkeypatch.setattr(asyncio, "sleep", sleep)

    with pytest.raises(asyncio.CancelledError):
        await intake.run()

    assert sleep.await_args_list == [call(113), call(0)]
    assert feed.offsets == [0, 0]


async def test_unchecked_row_is_ingested_once_and_exposed_through_task_api(setup_intake, tmp_path):
    """勾选已建任务，手动清勾后仅补写接收标记，列表和详情返回同一来源。"""
    intake, feed, scheduler, _, app = setup_intake
    bad = {**_row(), "产品图": [_attachment("red"), _attachment("blue")]}
    feed.pages = {
        0: ([("rec_done", _row(received=True)), ("rec_bad", bad)], True),
        2: ([("rec_ready", _row())], False),
    }

    result = await intake.sync_once()
    assert result and result.run_id and result.task_id
    assert feed.offsets == [0, 2]
    assert feed.marks == ["rec_ready"]
    assert feed.pages[2][0][0][1]["复选框"] is True
    assert bad["复选框"] is False
    assert await intake.sync_once() is None
    run = await scheduler.wait_for_run(result.run_id)
    assert run.status is AgentRunStatus.COMPLETED
    assert len(feed.downloads) == 6
    assert feed.auth_requests == 1
    session = intake.sessions.load(result.session_id)
    image = session.product_context.image_generation
    assert image is not None
    assert image.front_asset_id == image.product_asset_ids[0]
    assert image.variants[0].reference_asset_id == image.detail_asset_ids[0]
    assert image.variants[1].reference_asset_id == image.front_asset_id
    assert image.variants[1].is_main
    assert image.params == {"参数规格": "重量：50g, 长：12cm, 高1cm"}
    inputs = json.loads(
        (tmp_path / "inputs" / result.task_id / "input_snapshot.v2.json").read_text()
    )
    assert inputs["execution_input"]["publish_policy"] == "CONFIRM_BEFORE_PUBLISH"
    assert session.goal.publish_policy.value == "CONFIRM_BEFORE_PUBLISH"
    video_files = [item for item in inputs["files"] if item["slot"].endswith("_video")]
    assert {item["slot"] for item in video_files} == {"main_video", "intro_video"}
    for item in video_files:
        assert (
            tmp_path / "inputs" / result.task_id / item["relative_path"]
        ).read_bytes() == b"test-video"

    feed.pages[2] = ([("rec_ready", _row(product="飞书上稍后修改的名称"))], False)
    assert await intake.sync_once() is None
    assert feed.marks == ["rec_ready", "rec_ready"]
    assert len(feed.downloads) == 6
    assert len(intake.sessions.list_agent_runs(result.session_id)) == 1

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://listing"
    ) as client:
        tasks = (await client.get("/api/v2/tasks")).json()
        detail = (await client.get(f"/api/v2/tasks/{result.task_id}")).json()
    assert tasks["total"] == 1
    for item in (tasks["items"][0], detail):
        assert item["product_name"] == "键盘捏捏乐"
        assert item["source"] == "feishu"
        assert item["source_record_id"] == "rec_ready"
        assert item["auto_publish"] is False


async def test_retry_after_attachment_failure_and_resume_committed_record(
    setup_intake,
    monkeypatch,
):
    """修正失败记录后用新素材提交，已提交记录可以继续启动。"""
    intake, feed, scheduler, _, _ = setup_intake
    feed.pages[0] = ([("rec_ready", _row())], False)
    feed.failed_token = "red"
    assert await intake.sync_once() is None
    assert intake.tasks.list_tasks()[1] == 0
    assert feed.marks == []
    feed.failed_token = None
    change = {
        **_row(),
        "产品图": [_attachment("green")],
        "细节图": [_attachment("green")],
        "主规格": "蓝色",
    }
    feed.pages[0] = ([("rec_ready", change)], False)
    with monkeypatch.context() as patch:

        async def interrupt_start(*args, **kwargs):
            """在任务提交完成后模拟进程中断。"""
            raise RuntimeError("提交完成后进程退出")

        patch.setattr(intake.commands, "start_run", interrupt_start)
        with pytest.raises(RuntimeError, match="提交完成后进程退出"):
            await intake.sync_once()
    (session,) = intake.sessions.list_unstarted_source_sessions("feishu")
    assert session.active_task_id
    assert change["复选框"] is True
    assert len(intake.assets.list(session.session_id)) == 5
    assert sum(asset.slot == "main" for asset in intake.assets.list(session.session_id)) == 1
    change["复选框"] = False
    result = await intake.sync_once()
    assert result and result.task_id == session.active_task_id
    assert result.run_id
    assert change["复选框"] is True
    await scheduler.wait_for_run(result.run_id)
    assert intake.tasks.list_tasks()[1] == 1
    assert intake.sessions.list_unstarted_source_sessions("feishu") == []


async def test_failed_commit_leaves_checkbox_available_for_recovery(setup_intake, monkeypatch):
    """任务提交失败时不打勾，恢复成功后用同一份商品资料建任务并勾选。"""
    intake, feed, scheduler, _, _ = setup_intake
    row = _row(received=None)
    feed.pages[0] = ([("rec_fix", row)], False)
    with monkeypatch.context() as patch:
        patch.setattr(
            intake.commands, "commit_task", AsyncMock(side_effect=RuntimeError("提交中断"))
        )
        with pytest.raises(RuntimeError, match="提交中断"):
            await intake.sync_once()
    assert feed.marks == []
    assert row["复选框"] is None
    assert intake.tasks.list_tasks()[1] == 0

    result = await intake.sync_once()
    assert result and result.run_id
    await scheduler.wait_for_run(result.run_id)
    assert row["复选框"] is True
    assert intake.tasks.list_tasks()[1] == 1


@pytest.mark.parametrize(
    "failure",
    [
        httpx.Response(503),
        httpx.Response(200, json={"code": 0, "data": {"ignored_fields": ["复选框"]}}),
    ],
)
async def test_receipt_write_is_retried_while_run_is_busy(setup_intake, monkeypatch, failure):
    """写入失败时仍调度原任务，即使主流程正忙也能补勾该行。"""
    intake, feed, scheduler, _, _ = setup_intake
    finish = asyncio.Event()

    async def hold_run(input_data):
        """让主流程保持运行，直到测试完成复选框回写。"""
        await finish.wait()
        return {"session_status": "REVIEW_REQUIRED"}

    monkeypatch.setattr(scheduler, "default_graph_executor", hold_run)
    first, second = _row(), _row()
    feed.pages[0] = ([("rec_first", first), ("rec_second", second)], False)
    feed.mark_response = failure
    result = await intake.sync_once()
    assert result and result.run_id
    try:
        assert first["复选框"] is False
        assert intake.tasks.list_tasks()[1] == 1
        downloads = list(feed.downloads)
        feed.mark_response = None
        assert await intake.sync_once() is None
        assert first["复选框"] is True and second["复选框"] is False
        assert feed.marks == ["rec_first", "rec_first"]
        assert feed.downloads == downloads
        assert len(intake.sessions.list_agent_runs(result.session_id)) == 1
    finally:
        finish.set()
        await scheduler.wait_for_run(result.run_id)


async def test_blank_row_is_skipped_until_filled_in(setup_intake, caplog):
    """空行保持未勾选，补齐必填资料后可在下一轮接收。"""
    intake, feed, scheduler, _, _ = setup_intake
    row = dict.fromkeys(_row())
    row["复选框"] = False
    feed.pages[0] = ([("rec_empty", row)], False)
    assert await intake.sync_once() is None
    assert feed.downloads == feed.marks == []
    assert "待补资料" not in caplog.text
    row.update(_row())
    result = await intake.sync_once()
    assert result and result.run_id
    await scheduler.wait_for_run(result.run_id)
    assert row["复选框"] is True


@pytest.mark.parametrize(
    "field",
    ["名称", "产品图", "细节图", "sku", "sku图片", "类目", "参数规格", "主图视频", "详情视频"],
)
@pytest.mark.parametrize("empty", [None, "", "   ", []])
async def test_missing_input_waits_without_claiming_until_completed(setup_intake, field, empty):
    """任一商品输入缺值时不下载、不建任务、不打勾，补齐后再领取。"""
    intake, feed, scheduler, _, _ = setup_intake
    row = _row()
    complete = row.pop(field)
    feed.pages[0] = ([("rec_incomplete", row)], False)

    assert await intake.sync_once() is None
    row[field] = empty
    assert await intake.sync_once() is None
    assert feed.downloads == feed.marks == []
    assert intake.tasks.list_tasks()[1] == 0
    assert intake.sessions.list_unstarted_source_sessions("feishu") == []
    assert row["复选框"] is False

    row[field] = complete
    result = await intake.sync_once()
    assert result and result.run_id
    await scheduler.wait_for_run(result.run_id)
    assert row["复选框"] is True


@pytest.mark.parametrize("field", ["主图视频", "详情视频"])
async def test_video_download_failure_leaves_record_unclaimed(setup_intake, field):
    """视频下载失败保持未领取，恢复后两个视频都进入固定快照。"""
    intake, feed, scheduler, _, _ = setup_intake
    row = _row()
    feed.pages[0] = ([("rec_video", row)], False)
    feed.failed_token = row[field][0]["file_token"]

    assert await intake.sync_once() is None
    assert feed.marks == []
    assert intake.tasks.list_tasks()[1] == 0
    assert row["复选框"] is False

    feed.failed_token = None
    result = await intake.sync_once()
    assert result and result.run_id
    await scheduler.wait_for_run(result.run_id)
    assert row["复选框"] is True
    assert {asset.slot for asset in intake.assets.list(result.session_id)} >= {
        "main_video",
        "intro_video",
    }


@pytest.mark.parametrize("field", ["主图视频", "详情视频"])
@pytest.mark.parametrize("problem", ["multiple", "invalid_format", "empty_file"])
async def test_invalid_video_keeps_record_unclaimed(setup_intake, monkeypatch, field, problem):
    """每个视频槽位只接受一个有效附件，输入失败时保留未领取状态。"""
    intake, feed, _, _, _ = setup_intake
    row = _row()
    if problem == "multiple":
        row[field] *= 2
    elif problem == "invalid_format":
        row[field][0]["name"] = "video.txt"
    else:
        download = intake.source.download
        empty_token = row[field][0]["file_token"]

        async def with_empty_video(token):
            """为目标视频返回空内容，其余附件使用正常下载结果。"""
            return b"" if token == empty_token else await download(token)

        monkeypatch.setattr(intake.source, "download", with_empty_video)
    feed.pages[0] = ([("rec_invalid_video", row)], False)

    assert await intake.sync_once() is None
    assert feed.marks == []
    assert row["复选框"] is False
    assert intake.tasks.list_tasks()[1] == 0
    if problem == "multiple":
        assert feed.downloads == []


@pytest.mark.parametrize("field_type", [None, "text"])
async def test_receipt_column_must_be_a_checkbox(setup_intake, field_type):
    """接收列缺失或类型错误时，不能接收表中的商品。"""
    intake, feed, _, _, _ = setup_intake
    current = _row()
    if field_type is None:
        del current["复选框"]
    else:
        feed.checkbox_type = field_type
    feed.pages[0] = ([("rec_old", current)], False)

    with pytest.raises(FeishuAPIError, match="类型为复选框"):
        await intake.sync_once()
    assert feed.downloads == []
    assert feed.marks == []
    assert intake.tasks.list_tasks()[1] == 0


async def test_three_running_image_tasks_hold_pickup_until_one_needs_review(setup_intake):
    """生图并行额度用满后暂停接收，人工复核阶段释放名额。"""
    intake, feed, scheduler, images, _ = setup_intake
    records = [(f"rec_{index}", _row()) for index in range(4)]
    feed.pages[0] = (records, False)
    for _ in range(3):
        result = await intake.sync_once()
        assert result and result.run_id and result.task_id
        await scheduler.wait_for_run(result.run_id)
        image_input = intake.sessions.load(result.session_id).product_context.image_generation
        assert image_input
        image = ImageGenerationRecord(
            task_id=result.task_id,
            session_id=result.session_id,
            generation_revision=1,
            client_request_id=result.task_id,
            input=image_input,
            materials={},
        )
        images.add(image)
    downloads_at_capacity = len(feed.downloads)
    assert await intake.sync_once() is None
    assert len(feed.downloads) == downloads_at_capacity
    assert feed.marks == ["rec_0", "rec_1", "rec_2"]
    image.phase = "active"
    image.remote = ImageTaskSnapshot(
        protocol_version="2.0",
        client_request_id=image.client_request_id,
        client_task_id=image.task_id,
        task_id="image-remote",
        generation_revision=1,
        run_no=1,
        status="waiting_review",
        available_actions=["review"],
        progress={},
        command={},
    )
    images.save(image)
    fourth = await intake.sync_once()
    assert fourth and fourth.run_id
    await scheduler.wait_for_run(fourth.run_id)
    assert intake.tasks.list_tasks()[1] == 4
