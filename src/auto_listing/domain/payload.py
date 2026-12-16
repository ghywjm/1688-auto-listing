"""定义 1688 相册上传、图片引用和商品发布参数的安全领域模型。"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class ImageRole(StrEnum):
    """表示图片在 1688 商品内容中的固定业务角色。"""

    MAIN = "main"
    DETAIL = "detail"
    SKU = "sku"
    MEASUREMENT = "measurement"


class UploadPlanEntry(BaseModel):
    """表示一张已下载校验、等待上传或可复用的图片计划条目。"""

    role: ImageRole
    position: int = Field(ge=0)
    source_url: str
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    size_bytes: int = Field(gt=0, le=2 * 1024 * 1024)
    media_type: str = Field(pattern=r"^image/")
    file_name: str = ""
    local_path: str | None = None


class UploadPlan(BaseModel):
    """表示一个任务全部图片的稳定上传计划和版本化条目。"""

    job_id: str
    detail_prefix_urls: tuple[str, ...] = ()
    entries: list[UploadPlanEntry] = Field(default_factory=list)


class UploadedImageReference(BaseModel):
    """保存一张图片在 1688 相册中的可复用 ID 与地址。"""

    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    image_id: str
    image_url: str


class PublishPayload(BaseModel):
    """表示仅含业务数据、可供未来发布接口使用的 1688 参数文件。"""

    model_config = ConfigDict(extra="forbid")

    cat_id: int = Field(gt=0)
    scene: str = Field(min_length=1)
    data_body: dict[str, object]


def compute_payload_sha256(payload: PublishPayload) -> str:
    """对规范化发布参数计算与字段顺序无关的稳定 SHA-256。"""
    canonical = json.dumps(
        payload.model_dump(mode="json"),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class PreparedPayloadManifest(BaseModel):
    """将最终 Payload 绑定到生成它的草稿版本和实时 Schema。"""

    model_config = ConfigDict(extra="forbid")

    job_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    draft_revision: int = Field(ge=0)
    schema_hash: str = Field(pattern=r"^[A-Fa-f0-9]{64}$")
    operations_sha256: str = Field(default="", pattern=r"^$|^[a-f0-9]{64}$")
    payload_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    prepared_at: datetime


class PayloadValidationIssue(BaseModel):
    """表示最终资产或 Payload 校验中可展示和定位的问题。"""

    code: str
    field: str
    message: str
    severity: str = "error"
