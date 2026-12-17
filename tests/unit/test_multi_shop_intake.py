"""验证多店飞书接收按店隔离、轮换且共享并发配额。"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from hashlib import sha256
from types import SimpleNamespace

import pytest

from auto_listing.application.feishu import FeishuAPIError, FeishuAttachment, FeishuRecord
from auto_listing.domain.agent_run import AgentRunStatus
from auto_listing.domain.agent_session import (
    AgentEvent,
    AgentSession,
    ListingAction,
    ListingGoal,
    PublishPolicy,
)
from auto_listing.domain.listing_shop import ListingShop
from auto_listing.domain.session_asset import SessionAsset
from auto_listing.domain.task import TaskState
from auto_listing.services.agent_session_command_service import CommandResult
from auto_listing.services.feishu_intake_service import MultiShopIntakeService
from auto_listing.services.listing_shop_service import ListingShopService


def _shop(shop_id: str, **overrides) -> ListingShop:
    """构造每店独立的飞书来源。"""
    return ListingShop(
        shop_id=shop_id,
        shop_name=shop_id,
        **{
            "auto_receive": True,
            "feishu_app_id": "app",
            "feishu_app_secret": "secret",
            "feishu_base_token": f"base-{shop_id}",
            "feishu_table_id": f"table-{shop_id}",
            "feishu_ready_field": "复选框",
            **overrides,
        },
    )


def _attachment(token: str, suffix: str = "png") -> dict[str, str]:
    """构造可识别的附件标识。"""
    return {"file_token": token, "name": f"{token}.{suffix}"}


def _row() -> dict[str, object]:
    """构造满足商品接收规则的来源行。"""
    return {
        "名称": "模拟商品",
        "产品图": [_attachment("main")],
        "细节图": [_attachment("detail"), _attachment("main-copy")],
        "sku": "红色、蓝色",
        "商品编码": "001，002",
        "sku图片": [_attachment("red"), _attachment("main")],
        "类目": "解压玩具",
        "参数规格": "重量50g",
        "重量实测图": [_attachment("weight")],
        "长宽高实测图": [_attachment("dimensions")],
        "主图视频": [_attachment("main-video", "mp4")],
        "详情视频": [_attachment("intro-video", "mp4")],
        "复选框": False,
    }


class MemorySource:
    """模拟各店铺独立的飞书表格。"""

    def __init__(self, shop: ListingShop, records: dict[str, dict[str, object]]) -> None:
        """保留店铺来源与写回记录。"""
        self.base_token = shop.base_token
        self.table_id = shop.table_id
        self.records = records
        self.marks: list[str] = []
        self.downloads: list[str] = []
        self.close_count = 0
        self.shared = [FeishuAttachment.model_validate(_attachment("shared"))]

    async def detail_images(self) -> list[FeishuAttachment]:
        """返回该测试店铺独立配置的通用图片。"""
        return self.shared

    async def unreceived_records(self, received_field: str) -> AsyncIterator[FeishuRecord]:
        """按店铺配置的勾选字段读取未接收记录。"""
        for record_id, fields in self.records.items():
            if not fields.get(received_field):
                yield FeishuRecord(record_id, fields)

    async def mark_received(self, record_id: str, received_field: str) -> None:
        """只更新收到的店铺和字段。"""
        self.marks.append(record_id)
        self.records[record_id][received_field] = True

    async def download(self, file_token: str) -> bytes:
        """复用本地字节模拟附件下载。"""
        self.downloads.append(file_token)
        return file_token.removesuffix("-copy").encode()

    async def aclose(self) -> None:
        """记录本轮关闭客户端的次数。"""
        self.close_count += 1


class MemorySessions:
    """按店铺保存会话及已启动的运行记录。"""

    def __init__(self) -> None:
        """初始化空会话和事件日志。"""
        self.values: dict[str, AgentSession] = {}
        self.runnable: list[SimpleNamespace] = []
        self.started_session_ids: set[str] = set()
        self.events: list[AgentEvent] = []

    def save(self, session: AgentSession) -> None:
        """保存一个会话快照。"""
        self.values[session.session_id] = session

    def load(self, session_id: str) -> AgentSession:
        """读取指定会话。"""
        return self.values[session_id]

    def exists(self, session_id: str) -> bool:
        """检查指定来源是否已建会话。"""
        return session_id in self.values

    def list_unstarted_source_sessions(self, source: str, *, shop_id=None) -> list[AgentSession]:
        """只恢复本店从未启动的来源会话。"""
        return [
            session
            for session in self.values.values()
            if session.metadata.get("source") == source
            and (shop_id is None or session.shop_id == shop_id)
            and session.session_id not in self.started_session_ids
        ]

    def list_runnable_agent_runs(self, *, shop_id=None) -> list[SimpleNamespace]:
        """列出店铺仍在运行中的会话。"""
        return [
            run
            for run in self.runnable
            if shop_id is None or self.load(run.session_id).shop_id == shop_id
        ]

    def append_event(
        self,
        session_id: str,
        event_type: str,
        payload: dict[str, object] | None = None,
    ) -> AgentEvent:
        """记录任务成功接收事件。"""
        event = AgentEvent(
            event_id=len(self.events) + 1,
            session_id=session_id,
            event_type=event_type,
            payload=payload or {},
        )
        self.events.append(event)
        return event


class MemoryAssets:
    """提供会话级素材去重和清理能力。"""

    def __init__(self) -> None:
        """初始化会话素材集合。"""
        self.values: dict[str, list[SessionAsset]] = {}

    def add(self, session_id, *, slot, filename, content) -> SessionAsset:
        """以内容摘要复用同一会话的素材。"""
        digest = sha256(content).hexdigest()
        items = self.values.setdefault(session_id, [])
        existing = next((item for item in items if item.sha256 == digest), None)
        if existing:
            return existing
        asset = SessionAsset(
            asset_id=f"asset_{digest[:24]}",
            session_id=session_id,
            slot=slot,
            original_name=filename,
            media_type="video/mp4" if filename.endswith(".mp4") else "image/png",
            size_bytes=len(content),
            sha256=digest,
            stored_name=f"{digest}.asset",
            created_at=datetime.now(UTC),
        )
        items.append(asset)
        return asset

    def list(self, session_id: str) -> list[SessionAsset]:
        """列出指定会话已有的素材。"""
        return list(self.values.get(session_id, []))

    def delete(self, session_id: str, asset_id: str) -> bool:
        """删除已不在快照中的素材。"""
        items = self.values.get(session_id, [])
        remaining = [item for item in items if item.asset_id != asset_id]
        self.values[session_id] = remaining
        return len(remaining) < len(items)


class MemoryTasks:
    """只提供可恢复任务的状态。"""

    def load(self, task_id: str) -> SimpleNamespace:
        """模拟任务已创建但尚未开始执行。"""
        return SimpleNamespace(state=TaskState.CREATED)


class MemoryCommands:
    """模拟生图记录在会话提交后立即可见的工作流。"""

    def __init__(self, sessions: MemorySessions, images: list[SimpleNamespace]) -> None:
        """准备会话和在途任务引用。"""
        self.sessions = sessions
        self.images = images
        self.next_task = 0

    async def commit_task(self, session_id: str, *, task_id: str) -> CommandResult:
        """把会话绑定到刚创建的生图任务。"""
        self.next_task += 1
        session = self.sessions.load(session_id)
        session.active_task_id = task_id
        self.sessions.save(session)
        self.images.append(SimpleNamespace(task_id=task_id, phase="queued", remote=None))
        return CommandResult(
            command="commit_task", session_id=session_id, status="COMMITTED", task_id=task_id
        )

    async def start_run(self, session_id: str, *, user_instruction: str = "") -> CommandResult:
        """记录运行历史和当前活跃状态。"""
        session = self.sessions.load(session_id)
        run_id = f"run-{self.next_task}"
        self.sessions.started_session_ids.add(session_id)
        self.sessions.runnable.append(SimpleNamespace(session_id=session_id, run_id=run_id))
        return CommandResult(
            command="start_run",
            session_id=session_id,
            status=AgentRunStatus.PENDING.value,
            task_id=session.active_task_id,
            run_id=run_id,
        )


def _session_for(shop: ListingShop, record_id: str) -> AgentSession:
    """构造已提交但尚未开始运行的店铺会话。"""
    source_key = f"{shop.base_token}:{shop.table_id}:{record_id}"
    session_id = "sess_feishu_" + sha256(source_key.encode()).hexdigest()[:24]
    return AgentSession(
        session_id=session_id,
        shop_id=shop.shop_id,
        active_task_id=f"FEISHU-existing-{shop.shop_id}",
        goal=ListingGoal(
            action=ListingAction.CREATE_LISTING,
            publish_policy=PublishPolicy.CONFIRM_BEFORE_PUBLISH,
        ),
        metadata={
            "source": "feishu",
            "source_record_id": record_id,
        },
    )


def _service(
    shops: list[ListingShop],
    sources: dict[str, MemorySource],
    *,
    max_active_tasks: int = 3,
    failures: set[str] | None = None,
) -> tuple[MultiShopIntakeService, MemorySessions, list[SimpleNamespace]]:
    """把真实的店铺筛选逻辑和接收服务接入内存测试数据。"""
    sessions = MemorySessions()
    assets = MemoryAssets()
    tasks = MemoryTasks()
    images: list[SimpleNamespace] = []
    commands = MemoryCommands(sessions, images)
    failures = failures or set()

    def source_factory(shop: ListingShop) -> MemorySource:
        """按店铺选择独立来源，支持模拟单店故障。"""
        if shop.shop_id in failures:
            raise FeishuAPIError("模拟连接失败")
        return sources[shop.shop_id]

    service = MultiShopIntakeService(
        ListingShopService(SimpleNamespace(list_all=lambda: shops)).list_intake_shops,
        source_factory,
        sessions,
        assets,
        tasks,
        lambda: list(images),
        commands,
        poll_seconds=600,
        max_active_tasks=max_active_tasks,
    )
    return service, sessions, images


@pytest.mark.asyncio
async def test_shops_intake_independently_rotate_fairly_and_keep_source_identity():
    """两家店可用相同记录 ID，各店按自己的勾选列读取和更新。"""
    shops = [_shop("jumiao"), _shop("second-shop", feishu_ready_field="已接收")]
    sources = {shop.shop_id: MemorySource(shop, {"record-1": _row()}) for shop in shops}
    sources["second-shop"].records["record-1"]["复选框"] = True
    service, sessions, images = _service(shops, sources)

    first_round = await service.sync_once()

    assert len(first_round) == 2
    assert [sessions.load(result.session_id).shop_id for result in first_round] == [
        "jumiao",
        "second-shop",
    ]
    assert len({result.session_id for result in first_round}) == 2
    assert [sources[shop.shop_id].marks for shop in shops] == [["record-1"], ["record-1"]]
    assert all(sources[shop.shop_id].close_count == 1 for shop in shops)

    sources["jumiao"].records["record-2"] = _row()
    sources["second-shop"].records["record-2"] = _row()
    sessions.runnable = [sessions.runnable[0]]  # 巨妙任务仍在运行，另一店已完成。

    second_round = await service.sync_once()

    assert len(second_round) == 1
    assert sessions.load(second_round[0].session_id).shop_id == "second-shop"
    assert sources["jumiao"].records["record-2"]["复选框"] is False
    assert sources["second-shop"].records["record-2"]["已接收"] is True
    assert sources["second-shop"].records["record-2"]["复选框"] is False
    assert len(images) == 3


@pytest.mark.asyncio
async def test_only_complete_enabled_shops_scan_and_recover_pending_sessions():
    """暂停、禁用和未配齐来源的店铺均不请求飞书，恢复后可续跑。"""
    paused = _shop("paused", auto_receive=False)
    active = _shop("second-shop")
    shops = [paused, active, _shop("inactive", is_active=False), _shop("empty", feishu_table_id="")]
    sources = {
        shop.shop_id: MemorySource(shop, {"unfinished": _row(), "new": _row()}) for shop in shops
    }
    service, sessions, _ = _service(shops, sources)
    pending = _session_for(paused, "unfinished")
    sessions.save(pending)

    results = await service.sync_once()

    assert [sessions.load(result.session_id).shop_id for result in results] == [active.shop_id]
    assert all(source.close_count == 0 for key, source in sources.items() if key != active.shop_id)
    shops[0] = paused.model_copy(update={"auto_receive": True})
    results = await service.sync_once()
    assert [result.session_id for result in results] == [pending.session_id]
    assert sessions.load(pending.session_id).active_task_id == pending.active_task_id
    assert sources[paused.shop_id].marks == ["unfinished"]
    assert sources[paused.shop_id].records["new"]["复选框"] is False
    assert sources[paused.shop_id].downloads == []


@pytest.mark.asyncio
async def test_one_shop_failure_does_not_prevent_other_shop_intake(caplog):
    """单店请求失败后仍接收其他可用店铺。"""
    shops = [_shop("offline"), _shop("available")]
    sources = {"available": MemorySource(shops[1], {"record-1": _row()})}
    service, sessions, _ = _service(shops, sources, failures={"offline"})

    results = await service.sync_once()

    assert len(results) == 1
    assert sessions.load(results[0].session_id).shop_id == "available"
    assert "模拟连接失败" in caplog.text
    assert sources["available"].records["record-1"]["复选框"] is True


@pytest.mark.asyncio
async def test_rebound_table_does_not_claim_or_mark_previous_shops_sessions():
    """同一张表改绑到另一店后，旧任务归属和未处理勾选均保持原样。"""
    old = _shop("old")
    current = _shop("new", feishu_base_token=old.base_token, feishu_table_id=old.table_id)
    source = MemorySource(current, {"existing": _row(), "new": _row()})
    service, sessions, _ = _service([current], {current.shop_id: source})
    pending = _session_for(old, "existing")
    sessions.save(pending)

    (result,) = await service.sync_once()

    assert source.marks == ["new"]
    assert sessions.load(result.session_id).shop_id == current.shop_id
    assert sessions.load(pending.session_id).shop_id == old.shop_id
    assert pending.session_id not in sessions.started_session_ids


@pytest.mark.asyncio
async def test_single_available_slot_rotates_between_eligible_shops():
    """只剩一个名额时，下一轮另一家店优先接收。"""
    shops = [_shop("first"), _shop("second")]
    sources = {shop.shop_id: MemorySource(shop, {"a": _row(), "b": _row()}) for shop in shops}
    service, sessions, images = _service(shops, sources, max_active_tasks=1)

    (first,) = await service.sync_once()
    sessions.runnable.clear()
    images.clear()
    (second,) = await service.sync_once()

    assert sessions.load(first.session_id).shop_id == "first"
    assert sessions.load(second.session_id).shop_id == "second"
    assert sources["first"].marks == sources["second"].marks == ["a"]


@pytest.mark.asyncio
@pytest.mark.parametrize("immediately_visible", [True, False])
async def test_active_task_quota_is_shared_across_shops(immediately_visible):
    """不论任务何时出现在生图列表，同轮都只占一次并发名额。"""
    shops = [_shop("jumiao"), _shop("second-shop"), _shop("third-shop")]
    sources = {shop.shop_id: MemorySource(shop, {"record-1": _row()}) for shop in shops}
    service, sessions, images = _service(shops, sources, max_active_tasks=2)
    if not immediately_visible:
        service.list_images = lambda: []

    results = await service.sync_once()

    assert len(results) == 2
    assert len(images) == 2
    assert sum(source.records["record-1"]["复选框"] is True for source in sources.values()) == 2
    assert len(sessions.values) == 2


@pytest.mark.asyncio
async def test_shop_without_shared_images_does_not_block_other_shops():
    """每家店单独检查通用图，未配置的店补图后才领取。"""
    shops = [_shop("jumiao"), _shop("second-shop")]
    sources = {s.shop_id: MemorySource(s, {"record-1": _row()}) for s in shops}
    sources["jumiao"].shared = []
    service, _, _ = _service(shops, sources)
    assert len(await service.sync_once()) == 1
    assert sources["second-shop"].marks == ["record-1"]
    assert sources["jumiao"].marks == sources["jumiao"].downloads == []
    sources["jumiao"].shared = [FeishuAttachment.model_validate(_attachment("shared"))]
    assert len(await service.sync_once()) == 1
    assert sources["jumiao"].marks == ["record-1"]
