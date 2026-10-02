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
    def __init__(self, repository) -> None:
        self.repository = repository
        self.prepare_calls = 0
        self.commit_calls = 0

    async def prepare_commit_intent(self, session, execution_input, **kwargs):
        self.prepare_calls += 1
        return "intent-1"

    async def commit_to_task(self, session, intent_id):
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
    def __init__(self, repository) -> None:
        self.repository = repository
        self.schedule_calls = []
        self.resume_calls = []

    async def schedule_run(self, session_id, input_data):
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
        self.resume_calls.append((session_id, input_data))
        return "RUN-RESUME"


class StopService:
    def __init__(self) -> None:
        self.calls = []

    def stop(self, task_id, *, expected_revision):
        self.calls.append((task_id, expected_revision))
        return SimpleNamespace(
            task_id=task_id,
            revision=expected_revision + 1,
            state=SimpleNamespace(value="WORKFLOW_STOPPED"),
        )


def _command_service(tmp_path: Path):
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


def test_stop_task_uses_expected_task_revision(tmp_path: Path) -> None:
    service, repository, _, _, stop = _command_service(tmp_path)
    repository.save(
        AgentSession(session_id="SESSION-STOP", active_task_id="TASK-STOP")
    )

    result = service.stop_task("SESSION-STOP", expected_task_revision=7)

    assert stop.calls == [("TASK-STOP", 7)]
    assert result.status == "WORKFLOW_STOPPED"
