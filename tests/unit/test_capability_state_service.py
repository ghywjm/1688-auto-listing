"""工作台、助手和命令共用能力事实的契约测试。"""

from datetime import UTC, datetime

from auto_listing.domain.ai_workflows import RemoteRunResult, RemoteRunStatus
from auto_listing.domain.agent_run import AgentRun, AgentRunStatus
from auto_listing.domain.agent_session import AgentSession
from auto_listing.services.assistant_context_service import AssistantContextService
from auto_listing.services.capability_state_service import CapabilityStateService
from auto_listing.services.workflow_execution_budget import WorkflowExecutionBudget
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.session_asset_store import SessionAssetStore
from auto_listing.storage.sqlite_agent_session_repository import (
    SQLiteAgentSessionRepository,
)


def test_assistant_snapshot_reuses_workbench_capability_facts(tmp_path) -> None:
    """验证助手快照逐项复用工作台能力事实。"""
    repository = SQLiteAgentSessionRepository(tmp_path / "sessions.sqlite3")
    repository.save(
        AgentSession(session_id="SESSION-CAPABILITY", active_task_id="TASK-CAPABILITY")
    )
    repository.save_agent_run(
        AgentRun(
            run_id="RUN-CAPABILITY",
            session_id="SESSION-CAPABILITY",
            status=AgentRunStatus.WAITING_EXTERNAL,
            started_at=datetime.now(UTC),
        )
    )
    artifacts = ArtifactStore(tmp_path / "output")
    budget = WorkflowExecutionBudget(artifacts)
    budget.reserve("TASK-CAPABILITY", "images")
    budget.mark_result(
        "TASK-CAPABILITY",
        "images",
        RemoteRunResult(
            remote_id="IMAGE-FAILED",
            status=RemoteRunStatus.FAILED,
            raw_response={},
            error_message="图片服务失败",
        ),
    )
    capability_service = CapabilityStateService(
        session_repo=repository,
        artifact_store=artifacts,
    )
    context_service = AssistantContextService(
        session_repo=repository,
        asset_store=SessionAssetStore(tmp_path / "assets"),
        capability_state_service=capability_service,
    )

    workbench = capability_service.get("SESSION-CAPABILITY")
    snapshot = context_service.build("SESSION-CAPABILITY")

    assert snapshot.capabilities == [
        item.model_dump(mode="json") for item in workbench.capabilities
    ]
    assert snapshot.available_actions == workbench.available_actions


def test_available_actions_provider_comes_from_same_capability_result(tmp_path) -> None:
    """验证命令权限来源与能力状态返回一致。"""
    repository = SQLiteAgentSessionRepository(tmp_path / "sessions.sqlite3")
    repository.save(AgentSession(session_id="SESSION-ACTIONS"))
    service = CapabilityStateService(session_repo=repository)

    states = service.get("SESSION-ACTIONS")

    for capability in ("title", "attributes", "images"):
        expected = next(
            item.available_actions
            for item in states.capabilities
            if item.name == capability
        )
        assert service.available_actions("SESSION-ACTIONS", capability) == set(expected)


def test_failed_code_capability_exposes_checkpoint_resume(tmp_path) -> None:
    """标题或属性失败后应允许从各自 checkpoint 单独恢复。"""
    repository = SQLiteAgentSessionRepository(tmp_path / "sessions.sqlite3")
    repository.save(
        AgentSession(session_id="SESSION-FAILED-TITLE", active_task_id="TASK-1")
    )
    repository.save_agent_run(
        AgentRun(
            run_id="RUN-FAILED-TITLE",
            session_id="SESSION-FAILED-TITLE",
            status=AgentRunStatus.WAITING_EXTERNAL,
            started_at=datetime.now(UTC),
            result={
                "title_result": {
                    "execution_status": "FAILED",
                    "business_status": "FAILED",
                    "publishable": False,
                    "failure_reason": "模型供应端暂时不可用",
                }
            },
        )
    )
    service = CapabilityStateService(session_repo=repository)

    state = next(
        item
        for item in service.get("SESSION-FAILED-TITLE").capabilities
        if item.name == "title"
    )

    assert state.available_actions == ["resume"]


def test_completed_image_exposes_resume_until_latest_run_absorbs_result(tmp_path) -> None:
    """图片已有规范化产物但主 Run 尚未吸收时应允许恢复汇合。"""
    repository = SQLiteAgentSessionRepository(tmp_path / "sessions.sqlite3")
    repository.save(
        AgentSession(session_id="SESSION-IMAGE-READY", active_task_id="TASK-IMAGE")
    )
    repository.save_agent_run(
        AgentRun(
            run_id="RUN-IMAGE-MISSING",
            session_id="SESSION-IMAGE-READY",
            status=AgentRunStatus.FAILED,
            started_at=datetime.now(UTC),
            result={"image_result": None},
        )
    )
    artifacts = ArtifactStore(tmp_path / "output")
    artifacts.write_json(
        "TASK-IMAGE",
        "images/status.json",
        {"status": "COMPLETED", "remote_id": "IMAGE-READY"},
    )
    artifacts.write_json(
        "TASK-IMAGE",
        "images/groups.json",
        {
            "image_urls": ["https://img.example/main.jpg"],
            "image_urls_id": ["主图1"],
            "main_images": ["https://img.example/main.jpg"],
            "detail_images": [],
            "sku_images": [],
            "sku_image_bindings": {},
        },
    )
    service = CapabilityStateService(
        session_repo=repository,
        artifact_store=artifacts,
    )

    state = next(
        item
        for item in service.get("SESSION-IMAGE-READY").capabilities
        if item.name == "images"
    )

    assert state.technical_status == "COMPLETED"
    assert state.business_status == "SUCCESS"
    assert state.available_actions == ["resume", "view"]


def test_capability_state_backfills_latest_nonempty_result_from_session_history(
    tmp_path,
) -> None:
    """选择性恢复 Run 缺少兄弟结果时仍应展示该能力最近的真实终态。"""
    repository = SQLiteAgentSessionRepository(tmp_path / "sessions.sqlite3")
    repository.save(
        AgentSession(session_id="SESSION-HISTORY", active_task_id="TASK-HISTORY")
    )
    repository.save_agent_run(
        AgentRun(
            run_id="RUN-INITIAL",
            session_id="SESSION-HISTORY",
            status=AgentRunStatus.CANCELLED,
            started_at=datetime(2026, 10, 2, 5, 0, tzinfo=UTC),
            result={
                "attribute_result": {
                    "execution_status": "COMPLETED",
                    "business_status": "SUCCESS",
                    "publishable": True,
                    "selected_attributes": {"p-364": 29572},
                }
            },
        )
    )
    repository.save_agent_run(
        AgentRun(
            run_id="RUN-TITLE-RECOVERY",
            session_id="SESSION-HISTORY",
            status=AgentRunStatus.FAILED,
            started_at=datetime(2026, 10, 2, 6, 0, tzinfo=UTC),
            result={
                "title_result": {
                    "execution_status": "COMPLETED",
                    "business_status": "SUCCESS",
                    "publishable": True,
                },
                "attribute_result": None,
            },
        )
    )
    service = CapabilityStateService(session_repo=repository)

    state = next(
        item
        for item in service.get("SESSION-HISTORY").capabilities
        if item.name == "attributes"
    )

    assert state.technical_status == "COMPLETED"
    assert state.business_status == "SUCCESS"
