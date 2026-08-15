"""持久化三路工作流严格三次的远端执行预算。"""

from __future__ import annotations

import fcntl
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from auto_listing.application.ports import ArtifactRepository
from auto_listing.domain.ai_workflows import RemoteRunResult
from auto_listing.domain.errors import (
    ExternalWorkflowError,
    WorkflowExecutionLimitError,
    WorkflowOutputError,
)
from auto_listing.domain.identifiers import validate_task_id
from auto_listing.domain.workflow_attempts import (
    WorkflowBranch,
    WorkflowExecutionAttempt,
    WorkflowExecutionLedger,
    status_from_remote,
)


class WorkflowExecutionBudget:
    """用任务 JSON 账本在服务重启后继续执行次数约束。"""

    def __init__(
        self,
        artifacts: ArtifactRepository,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        """保存产物仓储和可测试时钟。"""
        self.artifacts = artifacts
        self.clock = clock or (lambda: datetime.now(UTC))

    def load(self, job_id: str, branch: WorkflowBranch) -> WorkflowExecutionLedger:
        """读取既有账本；首次访问返回尚未消费的固定三次预算。"""
        path = self._path(branch)
        if not self.artifacts.exists(job_id, path):
            return WorkflowExecutionLedger(branch=branch)
        return WorkflowExecutionLedger.model_validate(
            self.artifacts.read_json(job_id, path)
        )

    def reserve(
        self,
        job_id: str,
        branch: WorkflowBranch,
    ) -> WorkflowExecutionAttempt:
        """在远端调用前保守消费一次，结果未知时也不自动归还。"""
        with self._locked(job_id, branch):
            ledger = self._ensure_available_unlocked(job_id, branch)
            return self._reserve_unlocked(job_id, ledger)

    def reserve_retry(
        self,
        job_id: str,
        branch: WorkflowBranch,
        failed_remote_id: str,
    ) -> WorkflowExecutionAttempt:
        """仅为指定失败执行预留一次重提，重复刷新不得重复消费。"""
        with self._locked(job_id, branch):
            ledger = self._ensure_available_unlocked(job_id, branch)
            if not ledger.attempts:
                raise WorkflowOutputError(f"{branch} 工作流缺少待重试执行")
            latest = ledger.attempts[-1]
            if (
                latest.status == "SUBMISSION_STARTED"
                and latest.retry_of_remote_id == failed_remote_id
            ):
                raise ExternalWorkflowError(
                    f"{branch} 工作流已经预留该失败执行的重提，提交结果不确定"
                )
            if (
                latest.remote_id != failed_remote_id
                or latest.status not in {"FAILED", "CANCELLED"}
            ):
                raise WorkflowOutputError(
                    f"{branch} 工作流最新执行与待重试远程 ID 或状态不一致"
                )
            return self._reserve_unlocked(
                job_id,
                ledger,
                retry_of_remote_id=failed_remote_id,
            )

    def _reserve_unlocked(
        self,
        job_id: str,
        ledger: WorkflowExecutionLedger,
        *,
        retry_of_remote_id: str | None = None,
    ) -> WorkflowExecutionAttempt:
        """在调用方持有文件锁时追加一次提交开始记录。"""
        attempt = WorkflowExecutionAttempt(
            number=ledger.attempts_used + 1,
            status="SUBMISSION_STARTED",
            started_at=self.clock(),
            retry_of_remote_id=retry_of_remote_id,
        )
        self._save(
            job_id,
            ledger.model_copy(update={"attempts": [*ledger.attempts, attempt]}),
        )
        return attempt

    def ensure_available(
        self,
        job_id: str,
        branch: WorkflowBranch,
    ) -> WorkflowExecutionLedger:
        """确认至少还可创建一次执行，耗尽时保留现状并明确失败。"""
        with self._locked(job_id, branch):
            return self._ensure_available_unlocked(job_id, branch)

    def _ensure_available_unlocked(
        self,
        job_id: str,
        branch: WorkflowBranch,
    ) -> WorkflowExecutionLedger:
        """在调用方持有文件锁时读取并校验剩余执行预算。"""
        ledger = self.load(job_id, branch)
        if ledger.remaining_attempts == 0:
            raise WorkflowExecutionLimitError(
                f"{branch} 工作流远端执行次数已耗尽（3/3）"
            )
        return ledger

    def mark_result(
        self,
        job_id: str,
        branch: WorkflowBranch,
        result: RemoteRunResult,
    ) -> WorkflowExecutionLedger:
        """把远程 ID、状态和错误回填到最后一次已预留执行。"""
        with self._locked(job_id, branch):
            ledger = self.load(job_id, branch)
            if not ledger.attempts:
                raise WorkflowOutputError(f"{branch} 工作流尚未预留远端执行次数")
            latest = ledger.attempts[-1]
            if latest.remote_id is not None and latest.remote_id != result.remote_id:
                raise WorkflowOutputError(f"{branch} 工作流远程任务 ID 与执行账本不一致")
            updated = latest.model_copy(
                update={
                    "remote_id": result.remote_id,
                    "status": status_from_remote(result.status),
                    "error_message": result.error_message,
                }
            )
            saved = ledger.model_copy(
                update={"attempts": [*ledger.attempts[:-1], updated]}
            )
            self._save(job_id, saved)
            return saved

    def mark_status(
        self,
        job_id: str,
        branch: WorkflowBranch,
        result: RemoteRunResult,
    ) -> WorkflowExecutionLedger:
        """按远程 ID 更新既有执行，避免并发旧查询污染新预留次数。"""
        with self._locked(job_id, branch):
            ledger = self.load(job_id, branch)
            matching_indexes = [
                index
                for index, attempt in enumerate(ledger.attempts)
                if attempt.remote_id == result.remote_id
            ]
            if not matching_indexes:
                raise WorkflowOutputError(
                    f"{branch} 工作流查询结果的远程 ID 不在执行账本中"
                )
            index = matching_indexes[-1]
            current = ledger.attempts[index]
            updated = current.model_copy(
                update={
                    "status": status_from_remote(result.status),
                    "error_message": result.error_message,
                }
            )
            attempts = list(ledger.attempts)
            attempts[index] = updated
            saved = ledger.model_copy(update={"attempts": attempts})
            self._save(job_id, saved)
            return saved

    def _save(self, job_id: str, ledger: WorkflowExecutionLedger) -> None:
        """以原子 JSON 写入保存完整账本。"""
        self.artifacts.write_json(
            job_id,
            self._path(ledger.branch),
            ledger.model_dump(mode="json"),
        )

    @staticmethod
    def _path(branch: WorkflowBranch) -> str:
        """返回与分支现有产物目录一致的账本位置。"""
        return f"{branch}/execution_attempts.v1.json"

    @contextmanager
    def _locked(
        self,
        job_id: str,
        branch: WorkflowBranch,
    ) -> Iterator[None]:
        """通过进程共享文件锁串行化同一任务同一路预算更新。"""
        validate_task_id(job_id)
        lock_directory = Path(self.artifacts.root) / job_id / branch
        lock_directory.mkdir(parents=True, exist_ok=True)
        lock_path = lock_directory / ".execution_attempts.lock"
        with lock_path.open("a+b") as lock_file:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
