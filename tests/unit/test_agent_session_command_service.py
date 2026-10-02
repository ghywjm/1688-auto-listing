"""统一 Session 命令执行器的幂等和 revision 测试。"""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from auto_listing.domain.agent_run import AgentRun, AgentRunStatus
from auto_listing.domain.agent_session import (
    AgentSession,
    AgentSessionStatus,
    ProductContext,
)
from auto_listing.domain.assistant import (
    AssistantAction,
    AssistantActionStatus,
    AssistantIntent,
)
from auto_listing.services.agent_session_command_service import (
    AgentSessionCommandService,
)
from auto_listing.storage.sqlite_agent_session_repository import (
    SQLiteAgentSessionRepository,
)


class CommitService:
    """记录 Commit 调用并模拟任务落库。"""

    def __init__(self, repository) -> None:
        """保存 Session 仓储和调用计数。"""
        self.repository = repository
        self.prepare_calls = 0
        self.commit_calls = 0

    async def prepare_commit_intent(self, session, execution_input, **kwargs):
        """记录准备提交并返回固定意图 ID。"""
        self.prepare_calls += 1
        return "intent-1"

    async def commit_to_task(self, session, intent_id):
        """记录提交并把固定任务关联到 Session。"""
        self.commit_calls += 1
        self.repository.save(
            session.model_copy(
                update={
                    "active_task_id": "TASK-1",
                    "status": AgentSessionStatus.COMPLETED,
                }
            )
        )
        return SimpleNamespace(task_id="TASK-1", updated_at=datetime.now(UTC))


class Scheduler:
    """记录主 Run 启动与恢复请求。"""

    def __init__(self, repository) -> None:
        """保存仓储和两类调度调用。"""
        self.repository = repository
        self.schedule_calls = []
        self.resume_calls = []

    async def schedule_run(self, session_id, input_data):
        """创建固定待运行记录并返回 Run ID。"""
        self.schedule_calls.append((session_id, input_data))
        run = AgentRun(
            run_id="RUN-1",
            session_id=session_id,
            status=AgentRunStatus.PENDING,
            started_at=datetime.now(UTC),
            input_data=input_data,
        )
        self.repository.save_agent_run(run)
        return run.run_id

    async def schedule_resume_run(self, session_id, input_data):
        """记录恢复参数并返回固定 Run ID。"""
        self.resume_calls.append((session_id, input_data))
        return "RUN-RESUME"


class StopService:
    """记录停止任务时使用的 revision。"""

    def __init__(self) -> None:
        """初始化停止调用列表。"""
        self.calls = []

    def stop(self, task_id, *, expected_revision):
        """记录停止请求并返回递增后的任务状态。"""
        self.calls.append((task_id, expected_revision))
        return SimpleNamespace(
            task_id=task_id,
            revision=expected_revision + 1,
            state=SimpleNamespace(value="WORKFLOW_STOPPED"),
        )


def _command_service(tmp_path: Path):
    """组装命令服务及其可观察测试依赖。"""
    repository = SQLiteAgentSessionRepository(tmp_path / "sessions.sqlite3")
    commit = CommitService(repository)
    scheduler = Scheduler(repository)
    stop = StopService()
    service = AgentSessionCommandService(
        session_repo=repository,
        task_commit_service=commit,
        agent_run_scheduler=scheduler,
        task_stop_service=stop,
    )
    return service, repository, commit, scheduler, stop


@pytest.mark.asyncio
async def test_confirm_create_is_idempotent(tmp_path: Path) -> None:
    """验证重复确认创建动作只提交和调度一次。"""
    service, repository, commit, scheduler, _ = _command_service(tmp_path)
    repository.save(
        AgentSession(
            session_id="SESSION-1",
            product_context=ProductContext(
                product_name="贝雷帽",
                category_intent="成人帽",
                sku_colors=["黑色"],
            ),
        )
    )
    repository.save_assistant_action(
        AssistantAction(
            action_id="ACTION-CREATE",
            session_id="SESSION-1",
            intent=AssistantIntent.CREATE_TASK,
            idempotency_key="SESSION-1:create:0",
            session_revision=0,
            expires_at=datetime.now(UTC) + timedelta(minutes=10),
        )
    )

    first = await service.confirm_assistant_action("ACTION-CREATE")
    second = await service.confirm_assistant_action("ACTION-CREATE")

    assert first == second
    assert first.task_id == "TASK-1"
    assert first.run_id == "RUN-1"
    assert commit.prepare_calls == 1
    assert commit.commit_calls == 1
    assert len(scheduler.schedule_calls) == 1
    assert repository.load_assistant_action(
        "ACTION-CREATE"
    ).status is AssistantActionStatus.EXECUTED


@pytest.mark.asyncio
async def test_confirm_rejects_session_revision_drift(tmp_path: Path) -> None:
    """验证 Session revision 漂移时拒绝确认动作。"""
    service, repository, commit, _, _ = _command_service(tmp_path)
    session = AgentSession(session_id="SESSION-DRIFT")
    repository.save(session)
    repository.save_assistant_action(
        AssistantAction(
            action_id="ACTION-DRIFT",
            session_id="SESSION-DRIFT",
            intent=AssistantIntent.CREATE_TASK,
            idempotency_key="SESSION-DRIFT:create:0",
            session_revision=0,
            expires_at=datetime.now(UTC) + timedelta(minutes=10),
        )
    )
    repository.save(repository.load("SESSION-DRIFT"))

    result = await service.confirm_assistant_action("ACTION-DRIFT")

    assert result.status == "REJECTED"
    assert "revision" in result.detail
    assert commit.commit_calls == 0


@pytest.mark.asyncio
async def test_resume_capability_preserves_peer_task_id(tmp_path: Path) -> None:
    """验证恢复能力时保留同行外部任务 ID。"""
    service, repository, _, scheduler, _ = _command_service(tmp_path)
    repository.save(
        AgentSession(session_id="SESSION-RESUME", active_task_id="TASK-RESUME")
    )
    repository.save_agent_run(
        AgentRun(
            run_id="RUN-WAITING",
            session_id="SESSION-RESUME",
            status=AgentRunStatus.WAITING_EXTERNAL,
            started_at=datetime.now(UTC),
        )
    )

    result = await service.resume_capability(
        "SESSION-RESUME",
        "attributes",
        peer_task_id="PEER-123",
    )

    assert result.run_id == "RUN-RESUME"
    assert scheduler.resume_calls[0][1]["peer_task_id"] == "PEER-123"
    assert scheduler.resume_calls[0][1]["resume_capability"] == "attributes"


@pytest.mark.asyncio
async def test_resume_capability_carries_successful_sibling_result_from_history(
    tmp_path: Path,
) -> None:
    """恢复单能力时应保留同一 Session 已成功的兄弟能力结果。"""
    service, repository, _, scheduler, _ = _command_service(tmp_path)
    repository.save(
        AgentSession(session_id="SESSION-SIBLING", active_task_id="TASK-SIBLING")
    )
    repository.save_agent_run(
        AgentRun(
            run_id="RUN-INITIAL",
            session_id="SESSION-SIBLING",
            status=AgentRunStatus.CANCELLED,
            started_at=datetime.now(UTC) - timedelta(minutes=1),
            result={
                "attribute_result": {
                    "execution_status": "COMPLETED",
                    "business_status": "SUCCESS",
                    "publishable": True,
                    "selected_attributes": {"p-364": 29572},
                    "all_candidates": [],
                    "valid_count": 1,
                    "final_schema_stable": True,
                }
            },
        )
    )
    repository.save_agent_run(
        AgentRun(
            run_id="RUN-LATEST",
            session_id="SESSION-SIBLING",
            status=AgentRunStatus.WAITING_EXTERNAL,
            started_at=datetime.now(UTC),
            result={
                "title_result": {
                    "execution_status": "FAILED",
                    "business_status": "FAILED",
                    "publishable": False,
                }
            },
        )
    )

    await service.resume_capability("SESSION-SIBLING", "title")

    resume_input = scheduler.resume_calls[0][1]
    assert resume_input["resume_capability"] == "title"
    assert resume_input["recovered_attribute_result"]["publishable"] is True


def test_stop_task_uses_expected_task_revision(tmp_path: Path) -> None:
    """验证停止任务使用动作中记录的任务 revision。"""
    service, repository, _, _, stop = _command_service(tmp_path)
    repository.save(
        AgentSession(session_id="SESSION-STOP", active_task_id="TASK-STOP")
    )

    result = service.stop_task("SESSION-STOP", expected_task_revision=7)

    assert stop.calls == [("TASK-STOP", 7)]
    assert result.status == "WORKFLOW_STOPPED"
