"""定义 1688 视频中心上传与转码查询的最小领域模型。"""

from __future__ import annotations

from datetime import UTC, datetime

from pydantic import BaseModel, Field


class VideoCenterGetResult(BaseModel):
    """保存视频中心查询接口返回的转码状态与播放信息。"""

    video_id: int = Field(validation_alias="videoId")
    address: str = ""
    name: str = ""
    time_length: int = Field(default=0, validation_alias="timeLength")
    video_type: str = Field(default="", validation_alias="videoType")

    @property
    def is_ready(self) -> bool:
        """转码地址非空即视为可供发布提交的就绪视频。"""
        return bool(self.address)


class UploadedVideoReference(BaseModel):
    """按视频内容哈希保存已验证可用的 1688 视频中心引用。"""

    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    video_id: int = Field(gt=0)
    source_task_id: str = Field(min_length=1)
    video_name: str = ""
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
