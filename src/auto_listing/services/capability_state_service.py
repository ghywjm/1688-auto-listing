"""聚合工作台、助手与命令层共用的三路能力事实。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from auto_listing.application.ports import AgentSessionRepository, ArtifactRepository
from auto_listing.domain.agent_run import AgentRunStatus
from auto_listing.services.workflow_execution_budget import WorkflowExecutionBudget

CapabilityName = Literal["title", "attributes", "images"]
CapabilityAction = Literal["refresh", "retry", "resume", "view"]

_LABELS: dict[CapabilityName, str] = {
    "title": "标题生成",
    "attributes": "同行属性",
    "images": "图片处理",
}
_RESULT_KEYS: dict[CapabilityName, str] = {
    "title": "title_result",
    "attributes": "attribute_result",
    "images": "image_result",
}
_NORMALIZED_PATHS: dict[CapabilityName, str] = {
    "title": "title/normalized.json",
    "attributes": "attributes/normalized.v2.json",
    "images": "image_agent/delivery.json",
}


class CapabilityState(BaseModel):
    """单个能力的技术状态、业务状态和服务端允许动作。"""

    name: CapabilityName
    label: str
    technical_status: str
    business_status: str
    remote_id: str | None = None
    attempts_used: int = 0
    max_attempts: int = 3
    remaining_attempts: int = 3
    last_error: str | None = None
    detail: str | None = None
    available_actions: list[CapabilityAction] = Field(default_factory=list)


class CapabilityStates(BaseModel):
    """同一 Session 的三路能力事实快照。"""

    session_id: str
    task_id: str | None
    capabilities: list[CapabilityState]
    source_run_id: str | None = None

    @property
    def available_actions(self) -> list[str]:
        """汇总三路能力当前允许的全部操作名称。"""
        return sorted(
            {
                action
                for capability in self.capabilities
                for action in capability.available_actions
            }
        )


class CapabilityStateService:
    """从 Agent Run、执行账本和规范化产物生成唯一能力状态。"""

    def __init__(
        self,
        *,
        session_repo: AgentSessionRepository,
        artifact_store: ArtifactRepository | None = None,
    ) -> None:
        """保存 Session 仓储和可选的任务产物仓储。"""
        self.session_repo = session_repo
        self.artifact_store = artifact_store
        self.execution_budget = (
            WorkflowExecutionBudget(artifact_store) if artifact_store is not None else None
        )

    def get(self, session_id: str, run_id: str | None = None) -> CapabilityStates:
        """聚合指定 Session 和 Run 的三路能力事实。"""
        session = self.session_repo.load(session_id)
        task_id = session.active_task_id
        run = (
            self.session_repo.load_agent_run(run_id)
            if run_id
            else self.session_repo.latest_agent_run(session_id)
        )
        if run is not None and run.session_id != session_id:
            run = None
        result_map = dict(
            (run.result if run and isinstance(run.result, dict) else {}) or {}
        )
        for historical_run in self.session_repo.list_agent_runs(session_id):
            historical = (
                historical_run.result
                if isinstance(historical_run.result, dict)
                else {}
            )
            for result_key in _RESULT_KEYS.values():
                if result_map.get(result_key) is None and historical.get(result_key) is not None:
                    result_map[result_key] = historical[result_key]
        states = [
            self._state(name, task_id=task_id, run=run, result_map=result_map)
            for name in _LABELS
        ]
        return CapabilityStates(
            session_id=session.session_id,
            task_id=task_id,
            capabilities=states,
            source_run_id=run.run_id if run else None,
        )

    def available_actions(
        self,
        session_id: str,
        capability: CapabilityName,
    ) -> set[str]:
        """返回指定能力当前允许执行的操作集合。"""
        states = self.get(session_id)
        state = next(item for item in states.capabilities if item.name == capability)
        return set(state.available_actions)

    def _state(
        self,
        name: CapabilityName,
        *,
        task_id: str | None,
        run,
        result_map: dict[str, object],
    ) -> CapabilityState:
        """合并单能力的运行结果、账本和规范化产物。"""
        if name == "images":
            result = result_map.get("image_result") or self._read(task_id, "image_agent/delivery.json")
            pending = result_map.get("image_review")
            if result:
                complete = result.get("complete", True) and bool(result.get("main_images"))
                technical, business = "COMPLETED", "SUCCESS" if complete else "INVALID"
            else:
                technical = "WAITING_USER" if pending else "RUNNING" if run and run.status.value in {"PENDING", "RUNNING"} else "FAILED" if run and run.status.value in {"FAILED", "COMPLETED"} else "NOT_STARTED"
                business = "PENDING" if technical != "FAILED" else "FAILED"
            return CapabilityState(name=name, label=_LABELS[name], technical_status=technical,
                business_status=business, max_attempts=0, remaining_attempts=0,
                detail="请完成图片终审" if pending else None,
                available_actions=["view"] if result or pending else [])
        ledger = (
            self.execution_budget.load(task_id, name)
            if self.execution_budget is not None and task_id
            else None
        )
        latest = ledger.attempts[-1] if ledger and ledger.attempts else None
        technical = latest.status if latest else "NOT_STARTED"
        business = (
            "PENDING"
            if technical
            in {"NOT_STARTED", "SUBMISSION_STARTED", "QUEUED", "RUNNING", "WAITING_USER"}
            else "UNKNOWN"
        )
        remote_id = latest.remote_id if latest else None
        last_error = latest.error_message if latest else None
        detail = None

        result = result_map.get(_RESULT_KEYS[name])
        if (
            name in {"title", "attributes"}
            and latest is None
            and not isinstance(result, dict)
            and run is not None
            and run.status
            in {
                AgentRunStatus.PENDING,
                AgentRunStatus.RUNNING,
                AgentRunStatus.WAITING_EXTERNAL,
                AgentRunStatus.WAITING_USER,
            }
        ):
            technical = (
                "WAITING_EXTERNAL"
                if run.status is AgentRunStatus.WAITING_EXTERNAL
                else "WAITING_USER"
                if run.status is AgentRunStatus.WAITING_USER
                else "RUNNING"
            )
        if isinstance(result, dict):
            execution = str(result.get("execution_status") or "")
            if execution:
                technical = execution
            last_error = (
                result.get("failure_reason") or result.get("error_message") or last_error
            )
            if result.get("publishable") is True:
                business = "SUCCESS"
            elif execution in {"FAILED", "WAITING_EXTERNAL", "WAITING_USER"}:
                business = "FAILED" if execution == "FAILED" else "PENDING"

        status_artifact = self._read(task_id, f"{name}/status.json")
        normalized = self._read(task_id, _NORMALIZED_PATHS[name])
        if isinstance(status_artifact, dict):
            technical = str(status_artifact.get("status") or technical)
            remote_id = status_artifact.get("remote_id") or remote_id
            last_error = status_artifact.get("error_message") or last_error
        if (
            technical == "COMPLETED"
            and normalized is None
            and not (isinstance(result, dict) and result.get("publishable") is True)
        ):
            business = "INVALID"
            detail = "远端执行完成，但没有可用的规范化结果"
            last_error = last_error or detail
        elif normalized is not None:
            business = "SUCCESS"

        remaining = ledger.remaining_attempts if ledger else 3
        actions: list[CapabilityAction] = []
        if name in {"title", "attributes"} and technical == "FAILED" and remaining > 0:
            actions.append("resume")
        if technical in {"WAITING_USER", "WAITING_EXTERNAL"}:
            actions.append("resume")
        if normalized is not None or status_artifact is not None:
            actions.append("view")
        return CapabilityState(
            name=name,
            label=_LABELS[name],
            technical_status=technical,
            business_status=business,
            remote_id=str(remote_id) if remote_id is not None else None,
            attempts_used=ledger.attempts_used if ledger else 0,
            max_attempts=ledger.max_attempts if ledger else 3,
            remaining_attempts=remaining,
            last_error=str(last_error) if last_error else None,
            detail=detail,
            available_actions=actions,
        )

    def _read(self, task_id: str | None, path: str) -> object | None:
        """容错读取任务产物，缺失或损坏时返回空值。"""
        if (
            self.artifact_store is None
            or not task_id
            or not self.artifact_store.exists(task_id, path)
        ):
            return None
        try:
            return self.artifact_store.read_json(task_id, path)
        except (OSError, ValueError, TypeError):
            return None
