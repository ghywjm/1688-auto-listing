"""聚合工作台、助手与命令层共用的标题与属性能力事实。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from auto_listing.application.ports import AgentSessionRepository, ArtifactRepository
from auto_listing.domain.agent_run import AgentRunStatus
from auto_listing.domain.agent_session import AgentSessionStatus

CapabilityName = Literal["title", "attributes"]
CapabilityAction = Literal["refresh", "retry", "resume", "view"]

_LABELS: dict[CapabilityName, str] = {
    "title": "标题生成",
    "attributes": "同行属性",
}
_RESULT_KEYS: dict[CapabilityName, str] = {
    "title": "title_result",
    "attributes": "attribute_result",
}


class CapabilityState(BaseModel):
    """单个能力的技术状态、业务状态和服务端允许动作。"""

    name: CapabilityName
    label: str
    technical_status: str
    business_status: str
    remote_id: str | None = None
    attempts_used: int = 0
    max_attempts: int = 1
    remaining_attempts: int = 1
    last_error: str | None = None
    detail: str | None = None
    available_actions: list[CapabilityAction] = Field(default_factory=list)


class CapabilityStates(BaseModel):
    """同一 Session 的标题与属性能力事实快照。"""

    session_id: str
    task_id: str | None
    capabilities: list[CapabilityState]
    source_run_id: str | None = None

    @property
    def available_actions(self) -> list[str]:
        """汇总标题与属性能力当前允许的全部操作名称。"""
        return sorted(
            {action for capability in self.capabilities for action in capability.available_actions}
        )


class CapabilityStateService:
    """从父图结果和商品资料记录生成能力状态及一次人工重试权限。"""

    def __init__(
        self,
        *,
        session_repo: AgentSessionRepository,
        artifact_store: ArtifactRepository | None = None,
    ) -> None:
        """保存 Session 仓储和可选的任务产物仓储。"""
        self.session_repo = session_repo
        self.artifact_store = artifact_store

    def get(self, session_id: str, run_id: str | None = None) -> CapabilityStates:
        """聚合指定 Session 和 Run 的标题与属性能力事实。"""
        session = self.session_repo.load(session_id)
        task_id = session.active_task_id
        run = (
            self.session_repo.load_agent_run(run_id)
            if run_id
            else self.session_repo.latest_agent_run(session_id)
        )
        if run is not None and run.session_id != session_id:
            run = None
        result_map = dict((run.result if run and isinstance(run.result, dict) else {}) or {})
        review = self._read(task_id, "listing_review.json") or {}
        states = [
            self._state(
                name, run=run, result_map=result_map, review=review, session_status=session.status
            )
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

    def _state(self, name, *, run, result_map, review, session_status) -> CapabilityState:
        """当前父图是执行事实来源，资料记录提供重试预算与尚未采用的候选。"""
        result = review.get("candidates", {}).get(name) or result_map.get(_RESULT_KEYS[name])
        if hasattr(result, "model_dump"):
            result = result.model_dump(mode="json")
        active = run is not None and run.status in {
            AgentRunStatus.PENDING,
            AgentRunStatus.RUNNING,
            AgentRunStatus.WAITING_EXTERNAL,
            AgentRunStatus.WAITING_USER,
        }
        retrying = name in review.get("retrying_capabilities", [])
        technical = "RUNNING" if active else "NOT_STARTED"
        business, last_error, remote_id = "PENDING", None, None
        if isinstance(result, dict):
            technical = result.get("execution_status") or technical
            business = (
                "SUCCESS" if result.get("publishable") else result.get("business_status", "FAILED")
            )
            last_error = result.get("failure_reason") or result.get("error_message")
            remote_id = result.get("peer_task_id")
        if retrying:
            technical, business = "RUNNING", "PENDING"
        attempts = review.get("capability_retries", {}).get(
            name, result_map.get("capability_retries", {}).get(name, 0)
        )
        actions: list[CapabilityAction] = ["view"] if result is not None else []
        at_review = (
            review.get("collection_complete")
            or result_map.get("session_status") == "REVIEW_REQUIRED"
        )
        if (
            at_review
            and session_status not in {AgentSessionStatus.COMPLETED, AgentSessionStatus.CANCELLED}
            and not active
            and not review.get("retrying_capabilities")
            and isinstance(result, dict)
            and not result.get("publishable")
            and attempts < 1
        ):
            actions.append("resume")
        return CapabilityState(
            name=name,
            label=_LABELS[name],
            technical_status=technical,
            business_status=business,
            remote_id=remote_id,
            attempts_used=attempts,
            max_attempts=1,
            remaining_attempts=max(0, 1 - attempts),
            last_error=last_error,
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
