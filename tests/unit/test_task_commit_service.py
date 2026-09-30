"""TaskCommitService 的幂等提交与崩溃恢复测试。"""

from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from auto_listing.domain.agent_session import (
    AgentSession,
    ListingExecutionInput,
    PublishPolicy,
)
from auto_listing.domain.task import TaskState
from auto_listing.services.input_upload_service import InputUploadService
from auto_listing.services.task_commit_service import TaskCommitService
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.session_asset_store import SessionAssetStore
from auto_listing.storage.sqlite_agent_session_repository import (
    SQLiteAgentSessionRepository,
)
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository


def _png_bytes(color: str) -> bytes:
    """执行 _png_bytes 对应的处理逻辑。"""
    stream = BytesIO()
    Image.new("RGB", (2, 2), color).save(stream, format="PNG")
    return stream.getvalue()


def _execution_input() -> ListingExecutionInput:
    """执行 _execution_input 对应的处理逻辑。"""
    return ListingExecutionInput(
        product_name="测试商品",
        product_code="TEST-001",
        category_id=123456,
        category_intent="测试类目",
        brand_name="测试品牌",
        sku_colors=["红色", "蓝色"],
        pricing_intent="specification",
        publish_policy=PublishPolicy.CONFIRM_BEFORE_PUBLISH,
    )


def _build_service(tmp_path: Path) -> tuple[
    TaskCommitService,
    SQLiteAgentSessionRepository,
    SQLiteTaskRepository,
    SessionAssetStore,
]:
    """执行 _build_service 对应的处理逻辑。"""
    session_repo = SQLiteAgentSessionRepository(tmp_path / "db" / "sessions.sqlite3")
    task_repo = SQLiteTaskRepository(tmp_path / "db" / "tasks.sqlite3")
    asset_store = SessionAssetStore(tmp_path / "session-assets")
    upload_service = InputUploadService(tmp_path / "inputs")
    service = TaskCommitService(
        session_repo=session_repo,
        task_repo=task_repo,
        artifact_store=ArtifactStore(tmp_path / "artifacts"),
        asset_store=asset_store,
        input_upload_service=upload_service,
    )
    return service, session_repo, task_repo, asset_store


def _prepare_session_and_assets(
    session_repo: SQLiteAgentSessionRepository,
    asset_store: SessionAssetStore,
) -> AgentSession:
    """执行 _prepare_session_and_assets 对应的处理逻辑。"""
    session = AgentSession(session_id="SESSION-001")
    session_repo.save(session)
    asset_store.add(
        session.session_id,
        slot="sku",
        filename="sku.png",
        content=_png_bytes("red"),
    )
    asset_store.add(
        session.session_id,
        slot="main",
        filename="main.png",
        content=_png_bytes("blue"),
    )
    return session_repo.load(session.session_id)


@pytest.mark.asyncio
async def test_commit_creates_context_ready_task_and_both_snapshots(
    tmp_path: Path,
) -> None:
    """验证 test_commit_creates_context_ready_task_and_both_snapshots 对应的业务约束。"""
    service, session_repo, task_repo, asset_store = _build_service(tmp_path)
    session = _prepare_session_and_assets(session_repo, asset_store)

    task = await service.commit_session_to_task(
        session,
        _execution_input(),
        task_id="TASK-001",
        album_name="测试相册",
    )

    assert task.state is TaskState.CONTEXT_READY
    assert task.auto_publish is False
    assert (tmp_path / "inputs/TASK-001/input_snapshot.v1.json").is_file()
    assert (tmp_path / "inputs/TASK-001/input_snapshot.v2.json").is_file()
    snapshot = (tmp_path / "inputs/TASK-001/input_snapshot.v2.json").read_text(
        encoding="utf-8"
    )
    assert '"sku_colors"' in snapshot
    assert '"红色"' in snapshot
    assert session_repo.list_session_tasks("SESSION-001") == ["TASK-001"]
    assert session_repo.load("SESSION-001").active_task_id == "TASK-001"
    intent = session_repo.list_commit_intents("SESSION-001")[0]
    assert intent.status == "COMPLETED"
    assert task_repo.load("TASK-001").state is TaskState.CONTEXT_READY


@pytest.mark.asyncio
async def test_commit_replay_returns_existing_task_without_duplication(
    tmp_path: Path,
) -> None:
    """验证 test_commit_replay_returns_existing_task_without_duplication 对应的业务约束。"""
    service, session_repo, task_repo, asset_store = _build_service(tmp_path)
    session = _prepare_session_and_assets(session_repo, asset_store)
    first = await service.commit_session_to_task(
        session, _execution_input(), task_id="TASK-001"
    )
    second = await service.commit_session_to_task(
        session_repo.load("SESSION-001"),
        _execution_input(),
        task_id="TASK-001",
    )

    assert second == first
    assert len(task_repo.list_state_events("TASK-001")) == 2
    assert len(session_repo.list_commit_intents("SESSION-001")) == 1


@pytest.mark.asyncio
async def test_pending_commit_recovers_after_task_created_before_link(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证 test_pending_commit_recovers_after_task_created_before_link 对应的业务约束。"""
    service, session_repo, task_repo, asset_store = _build_service(tmp_path)
    session = _prepare_session_and_assets(session_repo, asset_store)
    original_link = session_repo.link_session_task
    failed_once = False

    def fail_first_link(session_id: str, task_id: str) -> None:
        """执行 fail_first_link 对应的处理逻辑。"""
        nonlocal failed_once
        if not failed_once:
            failed_once = True
            raise RuntimeError("simulated process interruption")
        original_link(session_id, task_id)

    monkeypatch.setattr(session_repo, "link_session_task", fail_first_link)
    with pytest.raises(RuntimeError, match="simulated process interruption"):
        await service.commit_session_to_task(
            session, _execution_input(), task_id="TASK-001"
        )

    assert task_repo.load("TASK-001").state is TaskState.CONTEXT_READY
    assert session_repo.list_session_tasks("SESSION-001") == []
    assert len(session_repo.list_pending_commit_intents()) == 1

    restarted = TaskCommitService(
        session_repo=SQLiteAgentSessionRepository(tmp_path / "db/sessions.sqlite3"),
        task_repo=SQLiteTaskRepository(tmp_path / "db/tasks.sqlite3"),
        artifact_store=ArtifactStore(tmp_path / "artifacts"),
        asset_store=SessionAssetStore(tmp_path / "session-assets"),
        input_upload_service=InputUploadService(tmp_path / "inputs"),
    )
    recovered = await restarted.recover_pending_intents()

    assert [task.task_id for task in recovered] == ["TASK-001"]
    restarted_repo = restarted.session_repo
    assert restarted_repo.list_session_tasks("SESSION-001") == ["TASK-001"]
    assert restarted_repo.list_pending_commit_intents() == []
