"""定义三路远端工作流可恢复的执行次数账本。"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from auto_listing.domain.ai_workflows import RemoteRunStatus

WorkflowBranch = Literal["title", "images", "attributes"]
WorkflowAttemptStatus = Literal[
    "SUBMISSION_STARTED",
    "QUEUED",
    "RUNNING",
    "WAITING_USER",
    "COMPLETED",
    "FAILED",
    "CANCELLED",
]


class WorkflowExecutionAttempt(BaseModel):
    """记录一次可能已经创建远端执行的提交。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    number: int = Field(ge=1, le=3)
    status: WorkflowAttemptStatus
    started_at: datetime
    remote_id: str | None = None
    retry_of_remote_id: str | None = None
    error_message: str | None = None


class WorkflowExecutionLedger(BaseModel):
    """保存一路工作流固定三次的完整执行历史。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    version: Literal[1] = 1
    branch: WorkflowBranch
    max_attempts: Literal[3] = 3
    attempts: list[WorkflowExecutionAttempt] = Field(default_factory=list, max_length=3)

    @property
    def attempts_used(self) -> int:
        """返回已经保守消费的远端执行次数。"""
        return len(self.attempts)

    @property
    def remaining_attempts(self) -> int:
        """返回仍可创建的远端执行次数。"""
        return self.max_attempts - self.attempts_used


def status_from_remote(value: RemoteRunStatus) -> WorkflowAttemptStatus:
    """把统一远端状态收窄为账本允许的状态。"""
    return value.value
