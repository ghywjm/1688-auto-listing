"""同步三路远程工作流并把汇总终态原子保存到任务。"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

from pydantic import BaseModel, Field

from auto_listing.application.ports import TaskRepository
from auto_listing.domain.ai_workflows import (
    RemoteRunResult,
    RemoteRunStatus,
    is_retryable_remote_failure,
)
from auto_listing.domain.errors import (
    ExternalConfigurationError,
    WorkflowExecutionLimitError,
    WorkflowInputError,
    WorkflowNotSubmittedError,
    WorkflowOutputError,
)
from auto_listing.domain.task import TaskState


class AiWorkflowRefreshProtocol(Protocol):
    """声明标题与图片远程状态查询能力。"""

    def refresh_title(self, job_id: str) -> RemoteRunResult:
        """查询标题工作流状态。"""
        ...

    def refresh_images(self, job_id: str) -> RemoteRunResult:
        """查询图片工作流状态。"""
        ...


class AttributeWorkflowRefreshProtocol(Protocol):
    """声明属性远程状态查询能力。"""

    def refresh(self, job_id: str) -> RemoteRunResult:
        """查询属性工作流状态。"""
        ...


class TitleWorkflowRetryProtocol(Protocol):
    """声明目录标题失败后重建输入并重提的能力。"""

    def retry_title(
        self,
        task_id: str,
        failed: RemoteRunResult,
    ) -> RemoteRunResult:
        """为指定失败标题执行创建一次安全重提。"""
        ...


class AttributeWorkflowRetryProtocol(Protocol):
    """声明目录属性失败后重建输入并重提的能力。"""

    def retry_attributes(
        self,
        task_id: str,
        failed: RemoteRunResult,
    ) -> RemoteRunResult:
        """为指定失败属性执行创建一次安全重提。"""
        ...


class WorkflowProgressReport(BaseModel):
    """返回一次三路同步后的任务状态和查询异常。"""

    task_id: str
    task_state: TaskState
    workflows: dict[str, RemoteRunResult] = Field(default_factory=dict)
    refresh_errors: dict[str, str] = Field(default_factory=dict)


class WorkflowProgressService:
    """通过远程事实推进三路工作流的顶层任务状态。"""

    _REFRESHABLE_STATES = frozenset(
        {
            TaskState.CONTEXT_READY,
            TaskState.WORKFLOWS_RUNNING,
            TaskState.WORKFLOW_FAILED,
        }
    )
    _LABELS = {
        "title": "百炼标题",
        "images": "Coze 图片",
        "attributes": "百炼属性",
    }

    def __init__(
        self,
        task_repository: TaskRepository,
        ai_workflow: AiWorkflowRefreshProtocol,
        attribute_ai_workflow: AttributeWorkflowRefreshProtocol,
        *,
        title_retry: TitleWorkflowRetryProtocol | None = None,
        attribute_retry: AttributeWorkflowRetryProtocol | None = None,
    ) -> None:
        """保存任务仓储与三路查询依赖。"""
        self.task_repository = task_repository
        self.ai_workflow = ai_workflow
        self.attribute_ai_workflow = attribute_ai_workflow
        self.title_retry = title_retry
        self.attribute_retry = attribute_retry

    def refresh(self, task_id: str) -> WorkflowProgressReport:
        """查询每一路，三路完成则就绪，任意一路终态失败则停止任务。"""
        task = self.task_repository.load(task_id)
        if task.state not in self._REFRESHABLE_STATES:
            return WorkflowProgressReport(task_id=task_id, task_state=task.state)
        if task.state is TaskState.WORKFLOW_FAILED and "任务尚未提交" not in (
            task.last_error or ""
        ):
            return WorkflowProgressReport(task_id=task_id, task_state=task.state)

        if task.state is TaskState.CONTEXT_READY:
            task = self.task_repository.save(
                task.model_copy(update={"state": TaskState.WORKFLOWS_RUNNING, "last_error": None}),
                expected_revision=task.revision,
            )

        refreshers: dict[str, Callable[[str], RemoteRunResult]] = {
            "title": self.ai_workflow.refresh_title,
            "images": self.ai_workflow.refresh_images,
            "attributes": self.attribute_ai_workflow.refresh,
        }
        results: dict[str, RemoteRunResult] = {}
        refresh_errors: dict[str, str] = {}
        terminal_errors: dict[str, str] = {}
        pending_submissions: dict[str, str] = {}
        for branch, refresher in refreshers.items():
            try:
                result = refresher(task_id)
                if (
                    branch == "title"
                    and self.title_retry is not None
                    and is_retryable_remote_failure(result)
                ):
                    result = self.title_retry.retry_title(task_id, result)
                elif (
                    branch == "attributes"
                    and self.attribute_retry is not None
                    and is_retryable_remote_failure(result)
                ):
                    result = self.attribute_retry.retry_attributes(task_id, result)
                results[branch] = result
            except WorkflowNotSubmittedError as exc:
                refresh_errors[branch] = str(exc)
                pending_submissions[branch] = str(exc)
            except Exception as exc:  # 单路查询异常不得阻断其他两路同步
                refresh_errors[branch] = str(exc)
                if isinstance(
                    exc,
                    (
                        ExternalConfigurationError,
                        WorkflowExecutionLimitError,
                        WorkflowInputError,
                        WorkflowOutputError,
                    ),
                ):
                    terminal_errors[branch] = str(exc)

        latest_task = self.task_repository.load(task_id)
        if latest_task.state is TaskState.WORKFLOW_STOPPED:
            return WorkflowProgressReport(
                task_id=task_id,
                task_state=latest_task.state,
                workflows=results,
                refresh_errors=refresh_errors,
            )

        failures = {
            branch: result
            for branch, result in results.items()
            if result.status in {RemoteRunStatus.FAILED, RemoteRunStatus.CANCELLED}
        }
        if failures or terminal_errors:
            messages = []
            for branch, result in failures.items():
                reason = result.error_message or result.status.value
                messages.append(f"{self._LABELS[branch]}: {reason}")
            for branch, reason in terminal_errors.items():
                messages.append(f"{self._LABELS[branch]}: {reason}")
            task = self.task_repository.save(
                task.model_copy(
                    update={
                        "state": TaskState.WORKFLOW_FAILED,
                        "last_error": "；".join(messages),
                    }
                ),
                expected_revision=task.revision,
            )
        elif not pending_submissions and not refresh_errors and len(results) == 3:
            if task.state is TaskState.WORKFLOW_FAILED:
                task = self.task_repository.save(
                    task.model_copy(
                        update={"state": TaskState.WORKFLOWS_RUNNING, "last_error": None}
                    ),
                    expected_revision=task.revision,
                )
            if all(result.status is RemoteRunStatus.COMPLETED for result in results.values()):
                task = self.task_repository.save(
                    task.model_copy(update={"state": TaskState.RESULTS_READY, "last_error": None}),
                    expected_revision=task.revision,
                )

        return WorkflowProgressReport(
            task_id=task_id,
            task_state=task.state,
            workflows=results,
            refresh_errors=refresh_errors,
        )
