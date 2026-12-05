"""定义提交前 Session 素材的稳定领域模型。"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class SessionAsset(BaseModel):
    """描述一份已校验且可在重启后读取的 Session 素材。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    asset_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    session_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    slot: str  # 已存素材保留原始角色；新增上传在素材入口校验当前槽位。
    original_name: str = Field(min_length=1)
    media_type: str = Field(min_length=1)
    size_bytes: int = Field(gt=0)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    stored_name: str = Field(pattern=r"^[A-Za-z0-9_.-]+$")
    created_at: datetime
