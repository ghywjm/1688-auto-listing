"""验证后端协调器接管三路工作流轮询调度。"""

from pathlib import Path
from threading import Event

from auto_listing.domain.task import TaskState
from auto_listing.services.workflow_progress_coordinator import WorkflowProgressCoordinator
from auto_listing.services.workflow_progress_service import WorkflowProgressReport
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository


class FakeProgressService:
    """记录后端调度到的任务。"""

    def __init__(self, failing_task_id: str | None = None) -> None:
        """保存需要模拟失败的任务标识。"""
        self.calls: list[str] = []
        self.failing_task_id = failing_task_id

    def refresh(self, task_id: str) -> WorkflowProgressReport:
        """记录刷新并按配置返回成功或异常。"""
        self.calls.append(task_id)
        if task_id == self.failing_task_id:
            raise RuntimeError("模拟单任务查询失败")
        return WorkflowProgressReport(
            task_id=task_id,
            task_state=TaskState.WORKFLOWS_RUNNING,
        )


class SignalingProgressService(FakeProgressService):
    """用于确认后台线程启动后立即执行首轮恢复。"""

    def __init__(self) -> None:
        """初始化调用记录和可等待的刷新事件。"""
        super().__init__()
        self.refreshed = Event()

    def refresh(self, task_id: str) -> WorkflowProgressReport:
        """记录刷新并通知测试线程首轮已执行。"""
        report = super().refresh(task_id)
        self.refreshed.set()
        return report


def _task_in_state(
    repository: SQLiteTaskRepository,
    task_id: str,
    state: TaskState,
    *,
    last_error: str | None = None,
) -> None:
    """通过合法迁移把测试任务推进到指定状态。"""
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


def test_start_immediately_recovers_existing_active_tasks(tmp_path: Path) -> None:
    """服务重启后协调器应立即扫描持久化的活动任务。"""
    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")
    _task_in_state(repository, "RECOVER", TaskState.WORKFLOWS_RUNNING)
    progress = SignalingProgressService()
    coordinator = WorkflowProgressCoordinator(repository, progress, interval_seconds=10)

    coordinator.start()
    try:
        assert progress.refreshed.wait(timeout=1.0) is True
    finally:
        coordinator.stop()

    assert progress.calls == ["RECOVER"]
