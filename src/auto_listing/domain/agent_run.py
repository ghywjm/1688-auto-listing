"""Agent 后台运行记录。"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class AgentRunStatus(StrEnum):
    """说明 AgentRunStatus 的职责。"""
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    WAITING_USER = "WAITING_USER"
    WAITING_EXTERNAL = "WAITING_EXTERNAL"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class AgentRun(BaseModel):
    """可跨进程恢复的一次主 Graph 执行。"""

    run_id: str
    session_id: str
    status: AgentRunStatus
    started_at: datetime
    completed_at: datetime | None = None
    error: str | None = None
    result: dict[str, Any] | None = None
    input_data: dict[str, Any] = Field(default_factory=dict)
