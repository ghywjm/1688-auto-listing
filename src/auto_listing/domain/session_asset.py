"""定义提交前 Session 素材的稳定领域模型。"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from auto_listing.domain.task_input import InputSlot


class SessionAsset(BaseModel):
    """描述一份已校验且可在重启后读取的 Session 素材。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    asset_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    session_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    slot: InputSlot
    original_name: str = Field(min_length=1)
    media_type: str = Field(min_length=1)
    size_bytes: int = Field(gt=0)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    stored_name: str = Field(pattern=r"^[A-Za-z0-9_.-]+$")
    created_at: datetime
