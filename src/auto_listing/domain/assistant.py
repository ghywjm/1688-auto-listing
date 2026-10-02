"""Session AI 助手的受控意图、动作和回合结果。"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, JsonValue

from auto_listing.domain.agent_session import AgentMessage


AssistantCapability = Literal["title", "attributes", "images"]


class AssistantIntent(StrEnum):
    """助手可识别的白名单意图。"""

    QUERY_INPUT_STATUS = "QUERY_INPUT_STATUS"
    UPDATE_DRAFT = "UPDATE_DRAFT"
    CREATE_TASK = "CREATE_TASK"
    QUERY_TASK_STATUS = "QUERY_TASK_STATUS"
    QUERY_CAPABILITY_RESULT = "QUERY_CAPABILITY_RESULT"
    REFRESH_CAPABILITY = "REFRESH_CAPABILITY"
    RETRY_CAPABILITY = "RETRY_CAPABILITY"
    RESUME_CAPABILITY = "RESUME_CAPABILITY"
    STOP_TASK = "STOP_TASK"
    EXPLAIN_ERROR = "EXPLAIN_ERROR"
    GENERAL_GUIDANCE = "GENERAL_GUIDANCE"


class AssistantActionStatus(StrEnum):
    """有副作用助手动作的持久化状态。"""

    PENDING = "PENDING"
    EXECUTING = "EXECUTING"
    EXECUTED = "EXECUTED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"
    REJECTED = "REJECTED"


class AssistantAction(BaseModel):
    """等待用户确认或已经执行的助手动作。"""

    action_id: str
    session_id: str
    task_id: str | None = None
    intent: AssistantIntent
    capability: AssistantCapability | None = None
    arguments: dict[str, JsonValue] = Field(default_factory=dict)
    session_revision: int = Field(ge=0)
    task_revision: int | None = Field(default=None, ge=0)
    idempotency_key: str
    status: AssistantActionStatus = AssistantActionStatus.PENDING
    expires_at: datetime
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    resolved_at: datetime | None = None
    result: dict[str, JsonValue] | None = None


class AssistantTurnIntent(BaseModel):
    """自然语言解析后的受控意图。"""

    intent: AssistantIntent = AssistantIntent.GENERAL_GUIDANCE
    capability: AssistantCapability | None = None
    arguments: dict[str, JsonValue] = Field(default_factory=dict)


class AssistantTurnResult(BaseModel):
    """单轮助手处理的持久化输出。"""

    intent: AssistantIntent
    assistant_message: AgentMessage
    action: AssistantAction | None = None
    facts: dict[str, JsonValue] = Field(default_factory=dict)

