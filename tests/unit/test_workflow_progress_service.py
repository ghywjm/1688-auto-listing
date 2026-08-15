"""验证三路工作流远程状态汇总和任务终态落库。"""

from pathlib import Path

from auto_listing.domain.ai_workflows import RemoteRunResult, RemoteRunStatus
import auto_listing.domain.errors as domain_errors
from auto_listing.domain.errors import WorkflowExecutionLimitError
from auto_listing.domain.task import TaskState
from auto_listing.services.workflow_progress_service import WorkflowProgressService
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository


def _result(branch: str, status: RemoteRunStatus, error: str | None = None) -> RemoteRunResult:
    """构造指定分支的远程执行结果。"""
    return RemoteRunResult(
        remote_id=f"{branch}-remote",
        status=status,
        raw_response={"branch": branch, "status": status.value},
        error_message=error,
    )


class FakeAiWorkflow:
    """提供标题和图片查询的可控假实现。"""

    def __init__(self, title: RemoteRunResult, images: RemoteRunResult) -> None:
        """保存标题和图片固定结果。"""
        self.title = title
        self.images = images
        self.calls: list[str] = []

    def refresh_title(self, task_id: str) -> RemoteRunResult:
        """记录并返回标题结果。"""
        self.calls.append("title")
        return self.title

    def refresh_images(self, task_id: str) -> RemoteRunResult:
        """记录并返回图片结果。"""
        self.calls.append("images")
        return self.images


class FakeAttributeWorkflow:
    """提供属性查询的可控假实现。"""

    def __init__(self, result: RemoteRunResult | Exception) -> None:
        """保存固定属性结果或异常。"""
        self.result = result
        self.calls = 0

    def refresh(self, task_id: str) -> RemoteRunResult:
        """记录查询并返回结果或抛出异常。"""
        self.calls += 1
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class FakeTitleRetry:
    """记录目录标题重试并返回预置的新执行。"""

    def __init__(self, result: RemoteRunResult) -> None:
        """保存预置标题重试结果并初始化调用记录。"""
        self.result = result
        self.calls: list[tuple[str, str]] = []

    def retry_title(
        self,
        task_id: str,
        failed: RemoteRunResult,
    ) -> RemoteRunResult:
        """记录标题重试请求并返回预置结果。"""
        self.calls.append((task_id, failed.remote_id))
        return self.result


class FakeAttributeRetry:
    """记录目录属性重试并返回预置的新执行。"""

    def __init__(self, result: RemoteRunResult) -> None:
        """保存预置属性重试结果并初始化调用记录。"""
        self.result = result
        self.calls: list[tuple[str, str]] = []

    def retry_attributes(
        self,
        task_id: str,
        failed: RemoteRunResult,
    ) -> RemoteRunResult:
        """记录属性重试请求并返回预置结果。"""
        self.calls.append((task_id, failed.remote_id))
        return self.result


def _repository(tmp_path: Path) -> SQLiteTaskRepository:
    """创建已进入上下文就绪状态的真实任务仓储。"""
    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")
    created = repository.create("TASK-1")
    repository.save(
        created.model_copy(update={"state": TaskState.CONTEXT_READY}),
        expected_revision=created.revision,
    )
    return repository


def test_any_terminal_branch_failure_stops_the_whole_task(tmp_path: Path) -> None:
    """任意一路终态失败后任务必须落为可见的失败终态。"""
    repository = _repository(tmp_path)
    ai = FakeAiWorkflow(
        _result("title", RemoteRunStatus.FAILED, "标题 JSON 不合法"),
        _result("images", RemoteRunStatus.FAILED, "API_KEY_DISABLED"),
    )
    attributes = FakeAttributeWorkflow(
        _result("attributes", RemoteRunStatus.FAILED, "401 Unauthorized")
    )

    report = WorkflowProgressService(repository, ai, attributes).refresh("TASK-1")

    saved = repository.load("TASK-1")
    assert saved.state is TaskState.WORKFLOW_FAILED
    assert "Coze 图片" in (saved.last_error or "")
    assert report.task_state is TaskState.WORKFLOW_FAILED
    assert ai.calls == ["title", "images"]
    assert attributes.calls == 1


def test_stopped_task_never_queries_remote_workflows(tmp_path: Path) -> None:
    """已停止任务必须保持终态，不再请求任何远程分支。"""
    repository = _repository(tmp_path)
    active = repository.load("TASK-1")
    stopped = repository.save(
        active.model_copy(update={"state": TaskState.WORKFLOW_STOPPED}),
        expected_revision=active.revision,
    )
    ai = FakeAiWorkflow(
        _result("title", RemoteRunStatus.RUNNING),
        _result("images", RemoteRunStatus.RUNNING),
    )
    attributes = FakeAttributeWorkflow(_result("attributes", RemoteRunStatus.RUNNING))

    report = WorkflowProgressService(repository, ai, attributes).refresh("TASK-1")

    assert report.task_state is TaskState.WORKFLOW_STOPPED
    assert repository.load("TASK-1").revision == stopped.revision
    assert ai.calls == []
    assert attributes.calls == 0


def test_retryable_title_failure_uses_directory_retry_coordinator(
    tmp_path: Path,
) -> None:
    """标题临时失败必须先回到目录层重建输入，再继续显示运行中。"""
    repository = _repository(tmp_path)
    ai = FakeAiWorkflow(
        _result("title", RemoteRunStatus.FAILED, "模型调度暂时失败"),
        _result("images", RemoteRunStatus.RUNNING),
    )
    attributes = FakeAttributeWorkflow(
        _result("attributes", RemoteRunStatus.RUNNING)
    )
    retry = FakeTitleRetry(_result("title-retry", RemoteRunStatus.QUEUED))

    report = WorkflowProgressService(
        repository,
        ai,
        attributes,
        title_retry=retry,
    ).refresh("TASK-1")

    assert retry.calls == [("TASK-1", "title-remote")]
    assert report.workflows["title"].remote_id == "title-retry-remote"
    assert report.task_state is TaskState.WORKFLOWS_RUNNING
    assert repository.load("TASK-1").last_error is None


def test_deterministic_title_failure_does_not_call_retry_coordinator(
    tmp_path: Path,
) -> None:
    """额度类标题失败需要人工处理，不能进入目录自动重试。"""
    repository = _repository(tmp_path)
    ai = FakeAiWorkflow(
        _result("title", RemoteRunStatus.FAILED, "AllocationQuota.FreeTierOnly"),
        _result("images", RemoteRunStatus.RUNNING),
    )
    attributes = FakeAttributeWorkflow(
        _result("attributes", RemoteRunStatus.RUNNING)
    )
    retry = FakeTitleRetry(_result("title-retry", RemoteRunStatus.QUEUED))

    report = WorkflowProgressService(
        repository,
        ai,
        attributes,
        title_retry=retry,
    ).refresh("TASK-1")

    assert retry.calls == []
    assert report.task_state is TaskState.WORKFLOW_FAILED


def test_retryable_attribute_failure_uses_directory_retry_coordinator(
    tmp_path: Path,
) -> None:
    """属性临时失败必须返回目录层重建真实远程参数。"""
    repository = _repository(tmp_path)
    ai = FakeAiWorkflow(
        _result("title", RemoteRunStatus.RUNNING),
        _result("images", RemoteRunStatus.RUNNING),
    )
    attributes = FakeAttributeWorkflow(
        _result("attributes", RemoteRunStatus.FAILED, "自动化服务暂时不可达")
    )
    retry = FakeAttributeRetry(
        _result("attributes-retry", RemoteRunStatus.QUEUED)
    )

    report = WorkflowProgressService(
        repository,
        ai,
        attributes,
        attribute_retry=retry,
    ).refresh("TASK-1")

    assert retry.calls == [("TASK-1", "attributes-remote")]
    assert report.workflows["attributes"].remote_id == "attributes-retry-remote"
    assert report.task_state is TaskState.WORKFLOWS_RUNNING


def test_invalid_attribute_request_does_not_call_retry_coordinator(
    tmp_path: Path,
) -> None:
    """422 请求参数无效必须直接失败，不能继续浪费第三次执行。"""
    repository = _repository(tmp_path)
    ai = FakeAiWorkflow(
        _result("title", RemoteRunStatus.RUNNING),
        _result("images", RemoteRunStatus.RUNNING),
    )
    attributes = FakeAttributeWorkflow(
        _result("attributes", RemoteRunStatus.FAILED, "Status Code:422 请求参数无效")
    )
    retry = FakeAttributeRetry(
        _result("attributes-retry", RemoteRunStatus.QUEUED)
    )

    report = WorkflowProgressService(
        repository,
        ai,
        attributes,
        attribute_retry=retry,
    ).refresh("TASK-1")

    assert retry.calls == []
    assert report.task_state is TaskState.WORKFLOW_FAILED


def test_explicit_non_retryable_attribute_failure_stops_without_retry(
    tmp_path: Path,
) -> None:
    """业务信封明确不可重试时，错误文本未知也不得创建第二次执行。"""
    repository = _repository(tmp_path)
    ai = FakeAiWorkflow(
        _result("title", RemoteRunStatus.RUNNING),
        _result("images", RemoteRunStatus.RUNNING),
    )
    failure = _result("attributes", RemoteRunStatus.FAILED, "DATA_CLEAN_FAILED")
    failure = failure.model_copy(update={"retryable": False})
    attributes = FakeAttributeWorkflow(failure)
    retry = FakeAttributeRetry(
        _result("attributes-retry", RemoteRunStatus.QUEUED)
    )

    report = WorkflowProgressService(
        repository,
        ai,
        attributes,
        attribute_retry=retry,
    ).refresh("TASK-1")

    assert retry.calls == []
    assert report.task_state is TaskState.WORKFLOW_FAILED


def test_all_completed_branches_advance_to_results_ready(tmp_path: Path) -> None:
    """三路均完成时自动进入结果汇合阶段。"""
    repository = _repository(tmp_path)
    ai = FakeAiWorkflow(
        _result("title", RemoteRunStatus.COMPLETED),
        _result("images", RemoteRunStatus.COMPLETED),
    )
    attributes = FakeAttributeWorkflow(_result("attributes", RemoteRunStatus.COMPLETED))

    report = WorkflowProgressService(repository, ai, attributes).refresh("TASK-1")

    assert report.task_state is TaskState.RESULTS_READY
    assert repository.load("TASK-1").state is TaskState.RESULTS_READY


def test_unknown_refresh_exception_keeps_task_recoverable(tmp_path: Path) -> None:
    """网络查询异常无法证明远程失败，任务应保持运行并下次再查。"""
    repository = _repository(tmp_path)
    ai = FakeAiWorkflow(
        _result("title", RemoteRunStatus.RUNNING),
        _result("images", RemoteRunStatus.QUEUED),
    )
    attributes = FakeAttributeWorkflow(ConnectionError("查询超时"))

    report = WorkflowProgressService(repository, ai, attributes).refresh("TASK-1")

    assert report.task_state is TaskState.WORKFLOWS_RUNNING
    assert report.refresh_errors == {"attributes": "查询超时"}
    assert repository.load("TASK-1").state is TaskState.WORKFLOWS_RUNNING


def test_branch_waiting_for_submission_does_not_fail_task(tmp_path: Path) -> None:
    """共享单 worker 排队期间尚未产生远程 ID 时必须继续等待。"""
    not_submitted_error = getattr(domain_errors, "WorkflowNotSubmittedError")
    repository = _repository(tmp_path)
    ai = FakeAiWorkflow(
        _result("title", RemoteRunStatus.RUNNING),
        _result("images", RemoteRunStatus.RUNNING),
    )
    attributes = FakeAttributeWorkflow(not_submitted_error("百炼属性任务尚未提交"))

    report = WorkflowProgressService(repository, ai, attributes).refresh("TASK-1")

    assert report.task_state is TaskState.WORKFLOWS_RUNNING
    assert repository.load("TASK-1").last_error is None


def test_false_failure_recovers_when_all_remote_runs_are_active(tmp_path: Path) -> None:
    """误判失败后三路远程均已运行时必须恢复执行态。"""
    repository = _repository(tmp_path)
    running = repository.load("TASK-1")
    running = repository.save(
        running.model_copy(update={"state": TaskState.WORKFLOWS_RUNNING}),
        expected_revision=running.revision,
    )
    repository.save(
        running.model_copy(
            update={
                "state": TaskState.WORKFLOW_FAILED,
                "last_error": "百炼标题: 百炼标题任务尚未提交",
            }
        ),
        expected_revision=running.revision,
    )
    ai = FakeAiWorkflow(
        _result("title", RemoteRunStatus.RUNNING),
        _result("images", RemoteRunStatus.QUEUED),
    )
    attributes = FakeAttributeWorkflow(_result("attributes", RemoteRunStatus.RUNNING))

    report = WorkflowProgressService(repository, ai, attributes).refresh("TASK-1")

    assert report.task_state is TaskState.WORKFLOWS_RUNNING
    assert repository.load("TASK-1").last_error is None
    assert ai.calls == ["title", "images"]
    assert attributes.calls == 1


def test_exhausted_execution_budget_stops_the_whole_task(tmp_path: Path) -> None:
    """三次执行预算耗尽是确定终态，不得继续显示运行中。"""
    repository = _repository(tmp_path)
    ai = FakeAiWorkflow(
        _result("title", RemoteRunStatus.RUNNING),
        _result("images", RemoteRunStatus.RUNNING),
    )
    attributes = FakeAttributeWorkflow(WorkflowExecutionLimitError("属性工作流已达 3/3"))

    report = WorkflowProgressService(repository, ai, attributes).refresh("TASK-1")

    assert report.task_state is TaskState.WORKFLOW_FAILED
    assert "3/3" in (repository.load("TASK-1").last_error or "")


def test_terminal_task_is_not_queried_again(tmp_path: Path) -> None:
    """已失败任务的后续刷新只读本地终态，不产生远程请求。"""
    repository = _repository(tmp_path)
    running = repository.load("TASK-1")
    running = repository.save(
        running.model_copy(update={"state": TaskState.WORKFLOWS_RUNNING}),
        expected_revision=running.revision,
    )
    repository.save(
        running.model_copy(update={"state": TaskState.WORKFLOW_FAILED, "last_error": "确定性失败"}),
        expected_revision=running.revision,
    )
    ai = FakeAiWorkflow(
        _result("title", RemoteRunStatus.RUNNING),
        _result("images", RemoteRunStatus.RUNNING),
    )
    attributes = FakeAttributeWorkflow(_result("attributes", RemoteRunStatus.RUNNING))

    report = WorkflowProgressService(repository, ai, attributes).refresh("TASK-1")

    assert report.task_state is TaskState.WORKFLOW_FAILED
    assert ai.calls == []
    assert attributes.calls == 0
