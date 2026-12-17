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
        "商品编码": "001、002",
        "sku图片": [_attachment("red-copy"), _attachment("blue")],
        "类目": "解压玩具",
        "参数规格": "重量：50g, 长：12cm, 高1cm",
        "重量实测图": [_attachment("green")],
        "长宽高实测图": [_attachment("yellow")],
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
        self.shared = [_attachment("pink")]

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
            if request.url.params.get("field_id") == "店铺通用详情图":
                return httpx.Response(200, json={"code": 0, "data": {
                    "field_type_list": ["attachment"], "data": [[self.shared]] if self.shared else []
                }})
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


@pytest.mark.parametrize("authorized", [True, False])
async def test_attachment_download_with_feishu_signed_url(authorized):
    """直连 403 时仅使用同一应用取得的对应附件链接，不向临时地址传令牌。"""

    def respond(request):
        """模拟飞书鉴权和跨域附件下载。"""
        if request.url.host == "internal-api-drive-stream.feishu.cn":
            assert "Authorization" not in request.headers
            return httpx.Response(200, content=b"image")
        if request.url.path.endswith("/internal"):
            return httpx.Response(
                200, json={"code": 0, "tenant_access_token": "app", "expire": 7200}
            )
        assert request.headers["Authorization"] == "Bearer app"
        if request.url.path.endswith("/photo/download"):
            return httpx.Response(403)
        assert request.url.path.endswith("/batch_get_tmp_download_url")
        assert request.url.params["file_tokens"] == "photo"
        items = [
            {
                "file_token": "photo",
                "tmp_download_url": "https://internal-api-drive-stream.feishu.cn/image",
            }
        ]
        return httpx.Response(
            200, json={"code": 0, "data": {"tmp_download_urls": items if authorized else []}}
        )

    async with httpx.AsyncClient(
        base_url="https://open.feishu.cn", transport=httpx.MockTransport(respond)
    ) as http:
        client = FeishuBitableClient(
            http, app_id="app", app_secret="test", base_token="base", table_id="table"
        )
        if authorized:
            assert await client.download("photo") == b"image"
        else:
            with pytest.raises(FeishuAPIError, match="未返回"):
                await client.download("photo")


async def test_poll_interval_counts_time_spent_scanning(setup_intake, monkeypatch):
    """默认每十分钟开始一轮，超时则等本轮完成后继续。"""
    intake, feed, _, _, _ = setup_intake
    feed.pages[0] = ([("rec_done", _row(received=True))], False)
    assert intake.poll_seconds == 600
    clock = Mock(side_effect=[0, 7, 600, 1208])
    sleep = AsyncMock(side_effect=[None, asyncio.CancelledError()])
    monkeypatch.setattr("auto_listing.services.feishu_intake_service.monotonic", clock)
    monkeypatch.setattr(asyncio, "sleep", sleep)

    with pytest.raises(asyncio.CancelledError):
        await intake.run()

    assert sleep.await_args_list == [call(593), call(0)]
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
    assert feed.downloads == ["blue", "blue-copy", "red", "red-copy", "green", "yellow"]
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
    assert inputs["execution_input"]["sku_codes"] == ["001", "002"]
    assert session.goal.publish_policy.value == "CONFIRM_BEFORE_PUBLISH"
    assert not any(item["slot"].endswith("_video") for item in inputs["files"])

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
    ["名称", "产品图", "细节图", "sku", "商品编码", "sku图片", "类目", "参数规格"],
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


@pytest.mark.parametrize("codes", ["001", "001,001", "001,,002", "001\n002\n003"])
async def test_invalid_sku_codes_do_not_claim_or_download(setup_intake, codes):
    intake, feed, *_ = setup_intake
    feed.pages[0] = ([("bad_codes", {**_row(), "商品编码": codes})], False)
    assert await intake.sync_once() is None
    assert feed.downloads == feed.marks == []


@pytest.mark.parametrize("legacy_videos", [False, True])
async def test_style_name_column_and_ignored_video_columns(setup_intake, legacy_videos):
    """兼容汀宝表头，旧表中的视频也不下载或提交。"""
    intake, feed, scheduler, _, _ = setup_intake
    row = _row(product="豹纹渔夫帽")
    row["名称（聚水潭款式编码）"] = row.pop("名称")
    if legacy_videos:
        row["主图视频"] = [{"file_token": "main-video", "name": "main.mp4"}]
        row["详情视频"] = [{"file_token": "intro-video", "name": "detail.mp4"}]
    feed.pages[0] = ([("rec_style", row)], False)

    result = await intake.sync_once()
    assert result and result.run_id
    await scheduler.wait_for_run(result.run_id)
    assert feed.marks == ["rec_style"]
    assert intake.sessions.load(result.session_id).product_context.product_name == "豹纹渔夫帽"
    assert feed.downloads == ["blue", "blue-copy", "red", "red-copy", "green", "yellow"]
    assert all(not asset.slot.endswith("_video") for asset in intake.assets.list(result.session_id))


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


async def test_shop_detail_only_row_is_not_a_product(setup_intake, caplog):
    """验证只有通用详情图的行不会被当作商品。"""
    intake, feed, *_ = setup_intake
    config = {"店铺通用详情图": [_attachment("red"), _attachment("blue")], "复选框": False}
    feed.pages[0] = ([("config", config)], False)
    assert await intake.sync_once() is None
    assert not feed.marks and not feed.downloads
    assert "待补资料" not in caplog.text


async def test_shop_detail_reads_one_cell_and_reuses_album_per_account(setup_intake, tmp_path):
    """验证同店同账号复用详情图且跨账号隔离。"""
    from auto_listing.services.shop_detail_images import shop_detail_urls

    intake, feed, *_ = setup_intake
    source = intake.source
    original = source._request
    cells = []

    async def request(operation, method, path, **options):
        """模拟飞书附件查询与下载。"""
        if not path.endswith("/records"):
            return await original(operation, method, path, **options)
        params = options["params"]
        assert params["field_id"] == "店铺通用详情图"
        assert json.loads(params["filter"])["conditions"] == [["店铺通用详情图", "non_empty"]]
        assert params["limit"] == 2
        return httpx.Response(200, json={"code": 0, "data": {
            "field_type_list": ["attachment"], "data": [[cell] for cell in cells]
        }})

    source._request = request
    cache = ArtifactStore(tmp_path / "shared")
    album = Mock()
    album.upload_photo.side_effect = [(str(i), f"img/{i}.png") for i in range(7)]

    async def resolve(shop="jumiao", member="A"):
        """按店铺和授权会员解析缓存地址。"""
        return await shop_detail_urls(source, shop, member, cache, album, "测试")

    assert await resolve() == ()
    cells.append([_attachment("blue")])
    assert await resolve() == ("img/0.png",)
    cells[0].append(_attachment("red"))
    assert await resolve() == ("img/0.png", "img/1.png")
    cells[0].reverse()
    assert await resolve() == ("img/1.png", "img/0.png")
    assert feed.downloads == ["blue", "red"]
    cells[0][1] = _attachment("green")
    assert await resolve() == ("img/1.png", "img/2.png")
    assert await resolve("wumai") == ("img/3.png", "img/4.png")
    assert await resolve(member="B") == ("img/5.png", "img/6.png")
    cells[0].append(_attachment("blue"))
    assert await resolve() == ("img/1.png", "img/2.png", "img/0.png")
    cells.append(cells[0])
    with pytest.raises(FeishuAPIError, match="一行"):
        await resolve()
    assert album.upload_photo.call_count == 7
    assert not feed.marks


@pytest.mark.parametrize(
    ("codes", "filenames", "expected"),
    [
        (["NNL-001"], ("称重.png", "尺量.png"), "NNL-001"),
        (["NNL-0010", "NNL-001"], ("NNL-001_重量.png", "NNL-001_尺寸.png"), "NNL-001"),
        (["NNL-001", "NNL-002"], ("NNL-002.png", "NNL-002.png"), "NNL-002"),
        (["NNL-001", "NNL-002"], ("NNL-001.png", "NNL-002.png"), None),
        (["NNL-001", "NNL-002"], ("称重.png", "尺量.png"), None),
    ],
)
async def test_measurement_from_feishu_to_review(setup_intake, tmp_path, codes, filenames, expected):
    """飞书照片进入专用快照和审核素材，匹配唯一编码且不覆盖人工选择。"""
    from auto_listing.services.listing_review_service import ListingReviewService
    from auto_listing.storage.draft_store import DraftStore

    intake, feed, scheduler, _, app = setup_intake
    row = {
        **_row(),
        "重量实测图": [{"file_token": "green", "name": filenames[0]}],
        "长宽高实测图": [{"file_token": "yellow", "name": filenames[1]}],
        "店铺通用详情图": [_attachment("pink"), _attachment("gray")],
    }
    feed.pages = {0: ([("rec_measure", row)], False)}
    result = await intake.sync_once()
    assert result and result.task_id and result.run_id
    await scheduler.wait_for_run(result.run_id)
    task = result.task_id
    assert feed.marks == ["rec_measure"]
    assert feed.downloads == ["blue", "blue-copy", "red", "red-copy", "green", "yellow"]
    snapshot = json.loads((tmp_path / "inputs" / task / "input_snapshot.v2.json").read_text())
    entries = {e["slot"]: e for e in snapshot["files"]}
    assert {"measure_weight", "measure_dimensions"} <= entries.keys()
    session = intake.sessions.load(result.session_id)
    inputs = session.product_context.image_generation.model_dump_json()
    assert "measure_" not in inputs
    output = tmp_path / "output"
    service = ListingReviewService(
        app.state.task_repository, DraftStore(output), ArtifactStore(output), input_dir=tmp_path / "inputs"
    )
    skus = [
        {"sku_code": c, "combination_key": "key-" + c, "sale_values": {},
         "weight_g": 58, "length_cm": 15, "width_cm": 6, "height_cm": 6}
        for c in codes
    ]
    state = {"task_id": task, "draft": {"skus": skus, "trade": {"officialLogistics": {"measuredImageVerify": True}}}}
    service.capture(state, force=True)
    review = service.get(task)
    if expected:
        assert review.product.measurement.sku_key == "key-" + expected
        assert review.pending_measurement is None
        assert not any(i.field == "measurement" for i in review.issues)
        from auto_listing.services.asset_service import build_upload_plan
        from auto_listing.services.payload_service import _build_logistics_weight_values

        with httpx.Client(transport=httpx.MockTransport(lambda _: pytest.fail("不得联网"))) as http:
            plan = build_upload_plan(
                task, review.product.images, http, measurement=review.product.measurement,
                local_root=output / task,
            )
        urls = {e.source_url: f"https://cbu01.alicdn.com/local-{i}.jpg" for i, e in enumerate(plan.entries)}
        assert list(urls) == list(review.product.measurement.paths)
        result_form = _build_logistics_weight_values(review.product, {}, {}, urls)["officialLogistics"]
        assert result_form["measuredImageVerify"] is True
        for code, logistics in zip(codes, result_form["skuInfo"], strict=True):
            if code == expected:
                assert logistics["weightMeasureImageUrl"].endswith("local-0.jpg")
                assert logistics["dimensionMeasureImageUrl"].endswith("local-1.jpg")
            else:
                assert "weightMeasureImageUrl" not in logistics
                assert "dimensionMeasureImageUrl" not in logistics
    else:
        assert review.product.measurement is None
        assert review.pending_measurement
        assert any(i.field == "measurement" for i in review.issues)
    pair = review.product.measurement or review.pending_measurement
    for field in ("weight", "dimensions"):
        entry = entries["measure_" + field]
        assert (output / task / "review/media" / getattr(pair, field)).read_bytes() == (
            tmp_path / "inputs" / task / entry["relative_path"]
        ).read_bytes()
    changed = service.upload_image(task, (tmp_path / "inputs" / task / entries["main"]["relative_path"]).read_bytes())
    manual = {"sku_key": skus[0]["combination_key"], "weight": changed["preview_url"].split("/")[-1],
              "dimensions": pair.dimensions}
    service.save(task, review.revision, {"measurement": manual})
    service.capture(state, force=True)
    restored = service.get(task)
    assert restored.product.measurement.model_dump() == manual
    assert restored.pending_measurement is None
    assert restored.sources["measurement"] == "manual"


@pytest.mark.parametrize("present", [[], ["重量实测图"], ["长宽高实测图"]])
@pytest.mark.parametrize("empty", [None, "", "   ", [], "missing"])
async def test_optional_measurements_are_claimed_without_verification(
    setup_intake, tmp_path, present, empty,
):
    """实测图选填，缺任一类时正常领取，审核和发布参数均不要求验真。"""
    from auto_listing.services.listing_review_service import ListingReviewService
    from auto_listing.services.payload_service import _build_logistics_weight_values
    from auto_listing.services.attribute_result_v2_assembler import build_preflight_data_body
    from auto_listing.storage.draft_store import DraftStore

    intake, feed, scheduler, _, app = setup_intake
    row = _row()
    for field in ("重量实测图", "长宽高实测图"):
        if field not in present:
            if empty == "missing":
                row.pop(field)
            else:
                row[field] = empty
    feed.pages = {0: ([("rec_partial", row)], False)}
    result = await intake.sync_once()
    assert result and result.run_id and feed.marks == ["rec_partial"]
    await scheduler.wait_for_run(result.run_id)
    assert ("green" in feed.downloads) == ("重量实测图" in present)
    assert ("yellow" in feed.downloads) == ("长宽高实测图" in present)
    output = tmp_path / "output"
    service = ListingReviewService(
        app.state.task_repository, DraftStore(output), ArtifactStore(output),
        input_dir=tmp_path / "inputs",
    )
    service.capture({
        "task_id": result.task_id,
        "draft": {
            "skus": [{
                "sku_code": "001", "combination_key": "001", "sale_values": {},
                "weight_g": 58, "length_cm": 15, "width_cm": 6, "height_cm": 6,
            }],
            "trade": {"officialLogistics": {"measuredImageVerify": True}},
        },
    }, force=True)
    review = service.get(result.task_id)
    assert review.product.trade["officialLogistics"]["measuredImageVerify"] is False
    assert review.product.measurement is None and review.pending_measurement is None
    assert not any(i.field == "measurement" for i in review.issues)
    preflight = build_preflight_data_body(review.product)["data"]
    assert preflight["officialLogistics"]["measuredImageVerify"] is False
    payload = _build_logistics_weight_values(review.product, preflight, {}, {})
    assert payload["officialLogistics"]["measuredImageVerify"] is False
    assert payload["officialLogistics"]["skuInfo"][0]["weight"] == 58


async def test_required_shop_detail_and_extra_product_field(setup_intake):
    """巨妙内置图片不代替飞书配置，新增商品列也不能留空。"""
    intake, feed, scheduler, _, _ = setup_intake
    row = {**_row(), "店铺通用详情图": None, "额外资料": "已填"}
    feed.pages[0] = ([("rec_ready", row)], False)
    feed.shared = []
    assert await intake.sync_once() is None
    assert not feed.downloads and not feed.marks
    feed.shared = [_attachment("pink")]
    row["额外资料"] = "   "
    assert await intake.sync_once() is None
    assert not feed.downloads and not feed.marks
    row["额外资料"] = "补齐"
    result = await intake.sync_once()
    await scheduler.wait_for_run(result.run_id)
    assert feed.marks == ["rec_ready"]


@pytest.mark.parametrize("ambiguous", [False, True])
async def test_multiple_measurements_match_codes_and_keep_all_choices(setup_intake, tmp_path, ambiguous):
    """错序两列按编码配对，冲突保留全部，人工选择经过持久化进入对应 SKU 的发布参数。"""
    from auto_listing.domain.errors import PublishPreconditionError
    from auto_listing.services.asset_service import build_upload_plan
    from auto_listing.services.listing_review_service import ListingReviewService
    from auto_listing.services.payload_service import _build_logistics_weight_values
    from auto_listing.storage.draft_store import DraftStore

    intake, feed, scheduler, _, app = setup_intake
    weights = [
        {"file_token": "purple", "name": "A_重量实测图.png"},
        {"file_token": "green", "name": "B_重量.png"},
    ]
    sizes = [
        {"file_token": "yellow", "name": "B_尺寸.png"},
        {"file_token": "pink", "name": "A_长宽高实测图.png"},
    ]
    if ambiguous:
        weights.extend([{"file_token": "orange", "name": "B.png"}, _attachment("black")])
    row = {**_row(), "重量实测图": weights, "长宽高实测图": sizes}
    feed.pages[0] = ([("rec_pair", row)], False)
    result = await intake.sync_once()
    await scheduler.wait_for_run(result.run_id)
    assert feed.marks == ["rec_pair"]
    task = result.task_id
    output = tmp_path / "output"
    service = ListingReviewService(
        app.state.task_repository, DraftStore(output), ArtifactStore(output), input_dir=tmp_path / "inputs"
    )
    skus = [
        {"sku_code": c, "combination_key": "key-" + c, "sale_values": {},
         "weight_g": 58, "length_cm": 15, "width_cm": 6, "height_cm": 6}
        for c in ["B", "A"]
    ]
    state = {"task_id": task, "draft": {"skus": skus, "trade": {"officialLogistics": {"measuredImageVerify": True}}}}
    service.capture(state, force=True)
    review = service.get(task)
    photos = review.measurement_choices
    assert [item["name"] for item in photos["weight"]] == [item["name"] for item in weights]
    assert [item["name"] for item in photos["dimensions"]] == [item["name"] for item in sizes]
    if ambiguous:
        assert review.product.measurement is None
        assert [i.sku_key for i in review.measurement_suggestions] == ["key-A"]
        with pytest.raises(PublishPreconditionError, match="实测图"):
            service.confirm(task, review.revision)
        pick = {"sku_key": "key-B", "weight": photos["weight"][2]["file"],
                "dimensions": photos["dimensions"][0]["file"]}
        with pytest.raises(ValueError, match="同一规格"):
            service.save(task, review.revision, {"measurement": [pick, pick]})
        pairs = [review.measurement_suggestions[0].model_dump(), pick]
        service.save(task, review.revision, {"measurement": pairs})
        service.capture(state, force=True)
        review = service.get(task)
        assert review.measurement_choices == photos
        assert not review.measurement_suggestions
    assert len(review.product.measurement_pairs) == 2
    with httpx.Client(transport=httpx.MockTransport(lambda _: pytest.fail("不得联网"))) as http:
        plan = build_upload_plan(task, review.product.images, http,
                                 measurement=review.product.measurement, local_root=output / task)
    assert len(plan.entries) == 4
    urls = {e.source_url: "https://cbu01.alicdn.com/" + Path(e.source_url).name for e in plan.entries}
    form = _build_logistics_weight_values(review.product, {}, {}, urls)
    rows = form["officialLogistics"]["skuInfo"]
    for index, (w, d) in enumerate([(2 if ambiguous else 1, 0), (0, 1)]):
        assert rows[index]["weightMeasureImageUrl"].endswith(photos["weight"][w]["file"])
        assert rows[index]["dimensionMeasureImageUrl"].endswith(photos["dimensions"][d]["file"])
