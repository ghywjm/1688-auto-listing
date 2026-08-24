"""验证后端协调器接管三路工作流轮询调度。"""

import logging
from pathlib import Path
from threading import Event

from auto_listing.domain.task import TaskState
from auto_listing.domain.errors import AssetPendingError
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


class FakeDraftAssembly:
    """记录自动组装调用次数并按配置抛错。"""

    def __init__(self, *, fail: bool = False) -> None:
        """保存是否应抛错。"""
        self.calls: list[str] = []
        self.fail = fail

    def assemble(self, job_id: str, *, operations_profile_id: str | None = None) -> object:
        """记录调用并按配置抛错或返回。"""
        self.calls.append(job_id)
        if self.fail:
            raise RuntimeError("模拟草稿组装失败")
        return {"job_id": job_id}


class FakePayloadWorkflow:
    """记录自动准备发布参数调用次数并按配置抛错。"""

    def __init__(self, *, fail: bool = False, pending: bool = False) -> None:
        """保存是否应抛错。"""
        self.calls: list[str] = []
        self.fail = fail
        self.pending = pending

    def prepare(self, task_id: str) -> object:
        """记录调用并按配置抛错或返回。"""
        self.calls.append(task_id)
        if self.pending:
            raise AssetPendingError("视频正在转码", retry_after_seconds=10)
        if self.fail:
            raise RuntimeError("模拟发布参数准备失败")
        return {"task_id": task_id}


class FakeDirectoryWorkflow:
    """记录后端对三路目录工作流的幂等提交。"""

    def __init__(self, *, failing_branch: str | None = None) -> None:
        """保存需要模拟提交失败的分支。"""
        self.calls: list[tuple[str, str, str]] = []
        self.failing_branch = failing_branch

    def _submit(self, branch: str, task_id: str, value: object) -> object:
        """记录一路提交并按配置模拟失败。"""
        input_ref = str(getattr(value, "input_ref"))
        self.calls.append((branch, task_id, input_ref))
        if branch == self.failing_branch:
            raise RuntimeError(f"模拟 {branch} 提交失败")
        return {"branch": branch}

    def submit_title(self, task_id: str, value: object) -> object:
        """记录标题提交。"""
        return self._submit("title", task_id, value)

    def submit_images(self, task_id: str, value: object) -> object:
        """记录图片提交。"""
        return self._submit("images", task_id, value)

    def submit_attributes(self, task_id: str, value: object) -> object:
        """记录属性提交。"""
        assert getattr(value, "product_code") == task_id
        return self._submit("attributes", task_id, value)


class FakePublishWorkflow:
    """记录协调器的自动发布和重启核对调用。"""

    def __init__(self) -> None:
        """初始化自动发布与恢复调用记录。"""
        self.publish_calls: list[str] = []
        self.reconcile_calls: list[str] = []

    def publish_automatically(self, task_id: str) -> object:
        """记录自动发布。"""
        self.publish_calls.append(task_id)
        return {"item_id": "123"}

    def reconcile(self, task_id: str) -> object:
        """记录发布中状态核对。"""
        self.reconcile_calls.append(task_id)
        return None


class AdvancingProgressService:
    """用真实仓储迁移模拟三路工作流完成。"""

    def __init__(self, repository: SQLiteTaskRepository) -> None:
        """保存待推进的任务仓储。"""
        self.repository = repository

    def refresh(self, task_id: str) -> WorkflowProgressReport:
        """每次刷新推进一个远程工作流阶段。"""
        task = self.repository.load(task_id)
        if task.state is TaskState.CONTEXT_READY:
            task = self.repository.save(
                task.model_copy(update={"state": TaskState.WORKFLOWS_RUNNING}),
                expected_revision=task.revision,
            )
        elif task.state is TaskState.WORKFLOWS_RUNNING:
            task = self.repository.save(
                task.model_copy(update={"state": TaskState.RESULTS_READY}),
                expected_revision=task.revision,
            )
        return WorkflowProgressReport(task_id=task_id, task_state=task.state)


class AdvancingDraftAssembly:
    """模拟草稿组装并推进真实任务状态。"""

    def __init__(self, repository: SQLiteTaskRepository) -> None:
        """保存待推进的任务仓储。"""
        self.repository = repository

    def assemble(self, job_id: str, *, operations_profile_id: str | None = None) -> object:
        """将结果就绪任务推进为草稿就绪。"""
        assert operations_profile_id is None
        task = self.repository.load(job_id)
        self.repository.save(
            task.model_copy(update={"state": TaskState.DRAFT_READY}),
            expected_revision=task.revision,
        )
        return {"task_id": job_id}


class AdvancingPayloadWorkflow:
    """模拟首轮等待转码、次轮完成发布参数。"""

    def __init__(self, repository: SQLiteTaskRepository) -> None:
        """保存待推进的任务仓储。"""
        self.repository = repository

    def prepare(self, task_id: str) -> object:
        """在草稿阶段进入转码等待，之后推进到待发布。"""
        task = self.repository.load(task_id)
        if task.state is TaskState.DRAFT_READY:
            self.repository.save(
                task.model_copy(update={"state": TaskState.ASSET_PREPARING}),
                expected_revision=task.revision,
            )
            raise AssetPendingError("视频正在转码", retry_after_seconds=10)
        self.repository.save(
            task.model_copy(update={"state": TaskState.READY_FOR_PUBLISH}),
            expected_revision=task.revision,
        )
        return {"task_id": task_id}


class AdvancingPublishWorkflow:
    """模拟带真实状态迁移的一次自动发布。"""

    def __init__(self, repository: SQLiteTaskRepository) -> None:
        """保存待推进的任务仓储。"""
        self.repository = repository
        self.calls = 0

    def publish_automatically(self, task_id: str) -> object:
        """推进发布中和已发布状态，并保存商品 ID。"""
        self.calls += 1
        task = self.repository.load(task_id)
        publishing = self.repository.save(
            task.model_copy(update={"state": TaskState.PUBLISHING}),
            expected_revision=task.revision,
        )
        self.repository.save(
            publishing.model_copy(
                update={"state": TaskState.PUBLISHED, "published_item_id": "123456"}
            ),
            expected_revision=publishing.revision,
        )
        return {"item_id": "123456"}

    def reconcile(self, task_id: str) -> object:
        """端到端正常路径不应进入重启核对。"""
        raise AssertionError(f"任务 {task_id} 不应进入核对")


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
    if state is TaskState.RESULTS_READY:
        repository.save(
            running.model_copy(update={"state": TaskState.RESULTS_READY, "last_error": last_error}),
            expected_revision=running.revision,
        )
        return
    if state is TaskState.DRAFT_READY:
        results = repository.save(
            running.model_copy(update={"state": TaskState.RESULTS_READY}),
            expected_revision=running.revision,
        )
        repository.save(
            results.model_copy(update={"state": TaskState.DRAFT_READY, "last_error": last_error}),
            expected_revision=results.revision,
        )
        return
    if state is TaskState.ASSET_PREPARING:
        results = repository.save(
            running.model_copy(update={"state": TaskState.RESULTS_READY}),
            expected_revision=running.revision,
        )
        draft = repository.save(
            results.model_copy(update={"state": TaskState.DRAFT_READY}),
            expected_revision=results.revision,
        )
        repository.save(
            draft.model_copy(update={"state": TaskState.ASSET_PREPARING, "last_error": last_error}),
            expected_revision=draft.revision,
        )
        return
    if state in {TaskState.READY_FOR_PUBLISH, TaskState.PUBLISHING}:
        results = repository.save(
            running.model_copy(update={"state": TaskState.RESULTS_READY}),
            expected_revision=running.revision,
        )
        draft = repository.save(
            results.model_copy(update={"state": TaskState.DRAFT_READY}),
            expected_revision=results.revision,
        )
        preparing = repository.save(
            draft.model_copy(update={"state": TaskState.ASSET_PREPARING}),
            expected_revision=draft.revision,
        )
        ready = repository.save(
            preparing.model_copy(
                update={"state": TaskState.READY_FOR_PUBLISH, "last_error": last_error}
            ),
            expected_revision=preparing.revision,
        )
        if state is TaskState.PUBLISHING:
            repository.save(
                ready.model_copy(update={"state": TaskState.PUBLISHING}),
                expected_revision=ready.revision,
            )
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
    _task_in_state(repository, "TRANSCODING", TaskState.ASSET_PREPARING)
    progress = FakeProgressService()

    WorkflowProgressCoordinator(repository, progress, interval_seconds=10).run_once()

    assert set(progress.calls) == {"CONTEXT", "RUNNING", "PENDING", "TRANSCODING"}


def test_one_task_failure_does_not_block_other_active_tasks(tmp_path: Path) -> None:
    """单个任务查询异常不能终止后续任务的轮询。"""
    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")
    _task_in_state(repository, "FIRST", TaskState.WORKFLOWS_RUNNING)
    _task_in_state(repository, "SECOND", TaskState.WORKFLOWS_RUNNING)
    progress = FakeProgressService(failing_task_id="FIRST")

    WorkflowProgressCoordinator(repository, progress, interval_seconds=10).run_once()

    assert set(progress.calls) == {"FIRST", "SECOND"}


def test_context_ready_task_submits_all_workflows_before_refresh(tmp_path: Path) -> None:
    """后端必须在刷新远程状态前提交三路工作流。"""
    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")
    _task_in_state(repository, "AUTO-1", TaskState.CONTEXT_READY)
    progress = FakeProgressService()
    directory = FakeDirectoryWorkflow()
    coordinator = WorkflowProgressCoordinator(
        repository,
        progress,
        directory_workflow=directory,
        interval_seconds=10,
    )

    coordinator.refresh_task("AUTO-1")

    assert directory.calls == [
        ("title", "AUTO-1", "AUTO-1"),
        ("images", "AUTO-1", "AUTO-1"),
        ("attributes", "AUTO-1", "AUTO-1"),
    ]
    assert progress.calls == ["AUTO-1"]


def test_context_submission_attempts_other_branches_and_defers_refresh_on_failure(
    tmp_path: Path,
) -> None:
    """单路提交失败不得阻止另外两路，也不得提前进入轮询。"""
    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")
    _task_in_state(repository, "AUTO-1", TaskState.CONTEXT_READY)
    progress = FakeProgressService()
    directory = FakeDirectoryWorkflow(failing_branch="images")
    coordinator = WorkflowProgressCoordinator(
        repository,
        progress,
        directory_workflow=directory,
        interval_seconds=10,
    )

    coordinator.refresh_task("AUTO-1")

    assert [call[0] for call in directory.calls] == ["title", "images", "attributes"]
    assert progress.calls == []
    assert repository.load("AUTO-1").automation_failure_count == 1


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


def test_auto_advance_draft_stops_after_max_failures(
    tmp_path: Path, caplog: object
) -> None:
    """RESULTS_READY 自动组装连续失败 3 次后停止重试。"""
    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")
    _task_in_state(repository, "STUCK", TaskState.RESULTS_READY)
    draft = FakeDraftAssembly(fail=True)
    coordinator = WorkflowProgressCoordinator(
        repository,
        FakeProgressService(),
        draft_assembly=draft,
        interval_seconds=10,
    )

    max_attempts = WorkflowProgressCoordinator.AUTO_ADVANCE_MAX_FAILURES
    with caplog.at_level(logging.INFO, logger="auto_listing.services.workflow_progress_coordinator"):
        for _ in range(max_attempts + 3):
            coordinator.refresh_task("STUCK")

    assert len(draft.calls) == max_attempts
    messages = [
        record.getMessage()
        for record in caplog.records
        if "已达重试上限" in record.getMessage()
    ]
    assert len(messages) == 1
    task = repository.load("STUCK")
    assert task.automation_failure_count == max_attempts
    assert task.automation_halted is True


def test_auto_advance_payload_stops_after_max_failures(
    tmp_path: Path, caplog: object
) -> None:
    """DRAFT_READY 自动准备发布参数连续失败 3 次后停止重试。"""
    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")
    _task_in_state(repository, "STUCK", TaskState.DRAFT_READY)
    payload = FakePayloadWorkflow(fail=True)
    coordinator = WorkflowProgressCoordinator(
        repository,
        FakeProgressService(),
        payload_workflow=payload,
        interval_seconds=10,
    )

    max_attempts = WorkflowProgressCoordinator.AUTO_ADVANCE_MAX_FAILURES
    with caplog.at_level(logging.INFO, logger="auto_listing.services.workflow_progress_coordinator"):
        for _ in range(max_attempts + 3):
            coordinator.refresh_task("STUCK")

    assert len(payload.calls) == max_attempts
    messages = [
        record.getMessage()
        for record in caplog.records
        if "已达重试上限" in record.getMessage()
    ]
    assert len(messages) == 1
    task = repository.load("STUCK")
    assert task.automation_failure_count == max_attempts
    assert task.automation_halted is True


def test_halted_task_is_removed_from_background_candidates_and_logs_once(
    tmp_path: Path,
    caplog: object,
) -> None:
    """熔断任务不得再进入后台扫描，上限警告只记录一次。"""
    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")
    _task_in_state(repository, "HALTED", TaskState.DRAFT_READY)
    payload = FakePayloadWorkflow(fail=True)
    coordinator = WorkflowProgressCoordinator(
        repository,
        FakeProgressService(),
        payload_workflow=payload,
        interval_seconds=10,
    )

    with caplog.at_level(
        logging.INFO,
        logger="auto_listing.services.workflow_progress_coordinator",
    ):
        for _ in range(coordinator.AUTO_ADVANCE_MAX_FAILURES):
            coordinator.run_once()
        for _ in range(5):
            coordinator.run_once()

    assert payload.calls == ["HALTED"] * coordinator.AUTO_ADVANCE_MAX_FAILURES
    assert "HALTED" not in coordinator._candidate_task_ids()
    assert sum(
        "已达重试上限" in record.getMessage()
        for record in caplog.records
    ) == 1


def test_asset_pending_keeps_retrying_without_consuming_failure_budget(tmp_path: Path) -> None:
    """视频正常转码不属于失败，超过三轮仍要继续检查。"""
    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")
    _task_in_state(repository, "VIDEO", TaskState.ASSET_PREPARING)
    payload = FakePayloadWorkflow(pending=True)
    coordinator = WorkflowProgressCoordinator(
        repository,
        FakeProgressService(),
        payload_workflow=payload,
        interval_seconds=10,
    )

    for _ in range(WorkflowProgressCoordinator.AUTO_ADVANCE_MAX_FAILURES + 2):
        coordinator.refresh_task("VIDEO")

    task = repository.load("VIDEO")
    assert len(payload.calls) == WorkflowProgressCoordinator.AUTO_ADVANCE_MAX_FAILURES + 2
    assert task.state is TaskState.ASSET_PREPARING
    assert task.automation_failure_count == 0
    assert task.automation_halted is False


def test_ready_automatic_task_is_published_by_coordinator(tmp_path: Path) -> None:
    """READY_FOR_PUBLISH 的自动任务必须由后端触发发布。"""
    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")
    _task_in_state(repository, "AUTO", TaskState.READY_FOR_PUBLISH)
    publisher = FakePublishWorkflow()
    coordinator = WorkflowProgressCoordinator(
        repository,
        FakeProgressService(),
        publish_workflow=publisher,
        interval_seconds=10,
    )

    coordinator.run_once()

    assert publisher.publish_calls == ["AUTO"]


def test_ready_manual_task_is_not_scanned_for_automatic_publish(tmp_path: Path) -> None:
    """关闭自动发布的任务必须稳定停在待发布状态。"""
    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")
    repository.create("MANUAL", auto_publish=False)
    _task_in_state(repository, "MANUAL-READY", TaskState.READY_FOR_PUBLISH)
    current = repository.load("MANUAL-READY")
    repository.save(
        current.model_copy(update={"auto_publish": False}),
        expected_revision=current.revision,
    )
    publisher = FakePublishWorkflow()
    coordinator = WorkflowProgressCoordinator(
        repository,
        FakeProgressService(),
        publish_workflow=publisher,
        interval_seconds=10,
    )

    coordinator.run_once()

    assert publisher.publish_calls == []


def test_publishing_task_is_reconciled_after_restart(tmp_path: Path) -> None:
    """PUBLISHING 任务重启后只能核对本地意图，不得再次发布。"""
    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")
    _task_in_state(repository, "RECOVER-PUBLISH", TaskState.PUBLISHING)
    publisher = FakePublishWorkflow()
    coordinator = WorkflowProgressCoordinator(
        repository,
        FakeProgressService(),
        publish_workflow=publisher,
        interval_seconds=10,
    )

    coordinator.run_once()

    assert publisher.reconcile_calls == ["RECOVER-PUBLISH"]
    assert publisher.publish_calls == []


def test_backend_coordinator_runs_automatic_task_through_publish(tmp_path: Path) -> None:
    """从上下文就绪到发布成功的正常路径不需要任何人工动作。"""
    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")
    created = repository.create("FULL-AUTO")
    repository.save(
        created.model_copy(update={"state": TaskState.CONTEXT_READY}),
        expected_revision=created.revision,
    )
    publisher = AdvancingPublishWorkflow(repository)
    coordinator = WorkflowProgressCoordinator(
        repository,
        AdvancingProgressService(repository),
        directory_workflow=FakeDirectoryWorkflow(),
        draft_assembly=AdvancingDraftAssembly(repository),
        payload_workflow=AdvancingPayloadWorkflow(repository),
        publish_workflow=publisher,
        interval_seconds=10,
    )

    for _ in range(5):
        coordinator.run_once()

    task = repository.load("FULL-AUTO")
    assert task.state is TaskState.PUBLISHED
    assert task.published_item_id == "123456"
    assert publisher.calls == 1


def test_auto_advance_failures_reset_after_state_transition(tmp_path: Path) -> None:
    """任务离开 RESULTS_READY 时计数清零，回到该状态重新计数。"""
    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")
    _task_in_state(repository, "STUCK", TaskState.RESULTS_READY)
    draft = FakeDraftAssembly(fail=True)
    coordinator = WorkflowProgressCoordinator(
        repository,
        FakeProgressService(),
        draft_assembly=draft,
        interval_seconds=10,
    )

    coordinator.refresh_task("STUCK")
    assert coordinator._auto_advance_failures["STUCK"] == 1

    current = repository.load("STUCK")
    repository.save(
        current.model_copy(update={"state": TaskState.DRAFT_READY}),
        expected_revision=current.revision,
    )

    coordinator.refresh_task("STUCK")
    assert "STUCK" not in coordinator._auto_advance_failures


def test_auto_advance_success_clears_failure_counter(tmp_path: Path) -> None:
    """自动推进成功后清零计数，后续失败可重新完整计 3 次。"""
    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")
    _task_in_state(repository, "STUCK", TaskState.RESULTS_READY)
    draft = FakeDraftAssembly(fail=True)
    coordinator = WorkflowProgressCoordinator(
        repository,
        FakeProgressService(),
        draft_assembly=draft,
        interval_seconds=10,
    )

    for _ in range(2):
        coordinator.refresh_task("STUCK")
    assert coordinator._auto_advance_failures["STUCK"] == 2

    draft.fail = False
    coordinator.refresh_task("STUCK")
    assert "STUCK" not in coordinator._auto_advance_failures

    draft.fail = True
    max_attempts = WorkflowProgressCoordinator.AUTO_ADVANCE_MAX_FAILURES
    for _ in range(max_attempts):
        coordinator.refresh_task("STUCK")
    assert len(draft.calls) == 2 + 1 + max_attempts
