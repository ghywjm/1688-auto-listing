"""定义百炼标题和 Coze 图片工作流的输入、输出与远程状态模型。"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class RemoteRunStatus(StrEnum):
    """统一表示两个外部平台的异步任务运行状态。"""

    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class RemoteRunResult(BaseModel):
    """保存一次远程任务提交或查询后的标准状态和原始响应。"""

    remote_id: str
    status: RemoteRunStatus
    raw_response: dict[str, object]
    error_message: str | None = None


class TitleWorkflowInput(BaseModel):
    """表示百炼标题工作流开始节点的八个正式输入字段。"""

    model_config = ConfigDict(extra="forbid")

    image_url: list[str] = Field(min_length=1)
    product_info: str = Field(min_length=1)
    current_title: str = ""
    task_type: str = Field(min_length=1)
    max_results: int = Field(default=10, ge=1)
    top_k: int = Field(default=8, ge=1)
    candidate_count: int = Field(default=8, ge=1)
    brand_name: str = ""


class TitleResult(BaseModel):
    """保存百炼原始文本及从中稳定提取出的标题候选。"""

    raw_text: str
    candidates: list[str] = Field(min_length=1)


class ImageWorkflowInput(BaseModel):
    """表示 Coze 图片工作流开始节点的全部正式输入字段。"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    category: str = Field(min_length=1)
    main_image: list[str] = Field(default_factory=list)
    detail_image: list[str] = Field(default_factory=list)
    parameters: str = ""
    comimage: list[str] = Field(default_factory=list)
    sku_info: list[str] = Field(default_factory=list)
    platform: str = "1688"
    product_name: str = Field(alias="Product_Name", min_length=1)
    filename: str = Field(min_length=1)
    moban: str = Field(min_length=1)


class ImageGroups(BaseModel):
    """保存 Coze 返回的标签以及切分后的三类图片 URL。"""

    image_urls: list[str]
    image_urls_id: list[str]
    main_images: list[str] = Field(min_length=1)
    detail_images: list[str]
    sku_images: list[str]
    sku_image_bindings: dict[str, str] = Field(default_factory=dict)
