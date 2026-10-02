"""构造 Session AI 助手使用的裁剪事实快照。"""

from __future__ import annotations

from collections import Counter

from auto_listing.application.ports import AgentSessionRepository, SessionAssetRepository
from auto_listing.domain.assistant import AssistantContextSnapshot
from auto_listing.services.capability_state_service import CapabilityStateService

_ASSET_SLOTS = (
    "main",
    "sku",
    "detail_image",
    "moban",
    "main_video",
    "intro_video",
)
_CAPABILITY_RESULT_KEYS = {
    "title": "title_result",
    "attributes": "attribute_result",
    "images": "image_result",
}


class AssistantContextService:
    """只读取当前 Session 事实，不执行任何任务动作。"""

    def __init__(
        self,
        *,
        session_repo: AgentSessionRepository,
        asset_store: SessionAssetRepository,
        capability_state_service: CapabilityStateService | None = None,
    ) -> None:
        """保存 Session、素材和共享能力状态读取器。"""
        self.session_repo = session_repo
        self.asset_store = asset_store
        self.capability_state_service = capability_state_service

    def build(self, session_id: str) -> AssistantContextSnapshot:
        """构造长度受控、可序列化的事实快照。"""
        session = self.session_repo.load(session_id)
        assets = self.asset_store.list(session_id)
        counter = Counter(str(asset.slot) for asset in assets)
        asset_counts = {slot: int(counter.get(slot, 0)) for slot in _ASSET_SLOTS}
        context = session.product_context

        missing_inputs: list[str] = []
        if not context.product_name:
            missing_inputs.append("商品名称")
        if not context.category_intent:
            missing_inputs.append("目标类目")
        if not context.sku_colors:
            missing_inputs.append("SKU 颜色")
        if asset_counts["main"] < 1:
            missing_inputs.append("主图")
        if asset_counts["sku"] < 1:
            missing_inputs.append("SKU 图")

        run = self.session_repo.latest_agent_run(session_id)
        recent_errors = [
            item for item in (session.last_error, run.error if run else None) if item
        ]
        if self.capability_state_service is not None:
            shared_states = self.capability_state_service.get(session_id)
            capabilities = [
                item.model_dump(mode="json") for item in shared_states.capabilities
            ]
            recent_errors.extend(
                item.last_error
                for item in shared_states.capabilities
                if item.last_error
            )
            available_actions = shared_states.available_actions
        else:
            capabilities = []
            result = run.result if run and isinstance(run.result, dict) else {}
            for name, result_key in _CAPABILITY_RESULT_KEYS.items():
                raw = result.get(result_key)
                item: dict[str, object] = {
                    "name": name,
                    "technical_status": "NOT_STARTED",
                    "business_status": "PENDING",
                    "last_error": None,
                    "available_actions": [],
                }
                if isinstance(raw, dict):
                    item["technical_status"] = str(
                        raw.get("execution_status")
                        or raw.get("status")
                        or "UNKNOWN"
                    )
                    item["business_status"] = str(
                        raw.get("business_status")
                        or (
                            "SUCCESS"
                            if raw.get("publishable") is True
                            else "UNKNOWN"
                        )
                    )
                    error = raw.get("failure_reason") or raw.get("error_message")
                    item["last_error"] = str(error) if error else None
                    if error:
                        recent_errors.append(str(error))
                elif run is not None and run.status.value in {
                    "PENDING",
                    "RUNNING",
                    "WAITING_USER",
                    "WAITING_EXTERNAL",
                }:
                    item["technical_status"] = run.status.value
                capabilities.append(item)
            available_actions = sorted(
                {
                    str(action)
                    for item in capabilities
                    for action in item.get("available_actions", [])
                }
            )

        events = self.session_repo.list_events(session_id, limit=20)
        interactions = self.session_repo.get_pending_interactions(session_id)
        return AssistantContextSnapshot(
            session_id=session.session_id,
            session_status=session.status.value,
            session_revision=session.revision,
            active_task_id=session.active_task_id,
            input_fields={
                "product_name": context.product_name,
                "product_code": context.product_code,
                "category_intent": context.category_intent,
                "category_id": context.category_id,
                "sku_colors": context.sku_colors,
                "publish_policy": (
                    session.goal.publish_policy.value if session.goal else None
                ),
                "album_name": session.metadata.get("album_name"),
            },
            missing_inputs=missing_inputs,
            asset_counts=asset_counts,
            run_id=run.run_id if run else None,
            run_status=run.status.value if run else None,
            run_error=run.error if run else None,
            capabilities=capabilities,
            recent_errors=list(dict.fromkeys(recent_errors))[-5:],
            recent_events=[
                {
                    "event_id": event.event_id,
                    "event_type": event.event_type,
                    "payload": event.payload,
                    "created_at": event.created_at.isoformat(),
                }
                for event in events[-10:]
            ],
            pending_interactions=[
                interaction.model_dump(mode="json") for interaction in interactions[-5:]
            ],
            available_actions=available_actions,
        )
