"""验证后端协调器接管三路工作流轮询调度。"""

from pathlib import Path

from auto_listing.domain.task import TaskState
from auto_listing.services.workflow_progress_coordinator import WorkflowProgressCoordinator
from auto_listing.services.workflow_progress_service import WorkflowProgressReport
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository


class FakeProgressService:
    """记录后端调度到的任务。"""

    def __init__(self, failing_task_id: str | None = None) -> None:
        self.calls: list[str] = []
        self.failing_task_id = failing_task_id

    def refresh(self, task_id: str) -> WorkflowProgressReport:
        self.calls.append(task_id)
        if task_id == self.failing_task_id:
            raise RuntimeError("模拟单任务查询失败")
        return WorkflowProgressReport(
            task_id=task_id,
            task_state=TaskState.WORKFLOWS_RUNNING,
        )


def _task_in_state(
    repository: SQLiteTaskRepository,
    task_id: str,
    state: TaskState,
    *,
    last_error: str | None = None,
) -> None:
    created = repository.create(task_id)
    if state is TaskState.CREATED:
        return
    context = repository.save(
        created.model_copy(update={"state": TaskState.CONTEXT_READY}),
        expected_revision=created.revision,
    )
    if state is TaskState.CONTEXT_READY:
        return
    running = repository.save(
        context.model_copy(update={"state": TaskState.WORKFLOWS_RUNNING}),
        expected_revision=context.revision,
    )
    if state is TaskState.WORKFLOWS_RUNNING:
        return
    repository.save(
        running.model_copy(update={"state": state, "last_error": last_error}),
        expected_revision=running.revision,
    )


def test_run_once_refreshes_only_active_and_pending_submission_tasks(tmp_path: Path) -> None:
    """后端只调度活动任务，不触碰已停止或确定失败终态。"""
    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")
    _task_in_state(repository, "CONTEXT", TaskState.CONTEXT_READY)
    _task_in_state(repository, "RUNNING", TaskState.WORKFLOWS_RUNNING)
    _task_in_state(
        repository,
        "PENDING",
        TaskState.WORKFLOW_FAILED,
        last_error="百炼标题: 任务尚未提交",
    )
    _task_in_state(
        repository,
        "FAILED",
        TaskState.WORKFLOW_FAILED,
        last_error="百炼属性: 请求参数无效",
    )
    _task_in_state(repository, "STOPPED", TaskState.WORKFLOW_STOPPED)
    _task_in_state(repository, "CREATED", TaskState.CREATED)
    progress = FakeProgressService()

    WorkflowProgressCoordinator(repository, progress, interval_seconds=10).run_once()

    assert set(progress.calls) == {"CONTEXT", "RUNNING", "PENDING"}


def test_one_task_failure_does_not_block_other_active_tasks(tmp_path: Path) -> None:
    """单个任务查询异常不能终止后续任务的轮询。"""
    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")
    _task_in_state(repository, "FIRST", TaskState.WORKFLOWS_RUNNING)
    _task_in_state(repository, "SECOND", TaskState.WORKFLOWS_RUNNING)
    progress = FakeProgressService(failing_task_id="FIRST")

    WorkflowProgressCoordinator(repository, progress, interval_seconds=10).run_once()

    assert set(progress.calls) == {"FIRST", "SECOND"}
