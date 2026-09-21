"""定义百炼标题和 Coze 图片工作流的输入、输出与远程状态模型。"""

from __future__ import annotations

import json
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class RemoteRunStatus(StrEnum):
    """统一表示两个外部平台的异步任务运行状态。"""

    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    WAITING_USER = "WAITING_USER"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class RemoteRunResult(BaseModel):
    """保存一次远程任务提交或查询后的标准状态和原始响应。"""

    remote_id: str
    status: RemoteRunStatus
    raw_response: dict[str, object]
    error_message: str | None = None
    retryable: bool | None = None


_DETERMINISTIC_FAILURE_MARKERS = (
    "api_key_disabled",
    "api key is disabled",
    "unauthorized",
    "401",
    "invalid json",
    "json格式数据不合法",
    "json decode",
    "authentication",
    "permission denied",
    "forbidden",
    "allocationquota.freetieronly",
    "free quota exhausted",
    "quota exceeded",
    "billing",
    "status code:422",
    "请求参数无效",
)


def is_retryable_remote_failure(result: RemoteRunResult) -> bool:
    """判断远程终态失败是否值得创建新的远程执行。

    取消和授权、密钥、稳定输出格式错误需要人工修复，重试只会
    重复产生相同副作用。未识别的平台失败保留原有三次执行预算。
    """
    if result.status is RemoteRunStatus.CANCELLED:
        return False
    if result.status is not RemoteRunStatus.FAILED:
        return False
    if result.retryable is not None:
        return result.retryable
    evidence = " ".join(
        (
            result.error_message or "",
            json.dumps(result.raw_response, ensure_ascii=False, default=str),
        )
    ).casefold()
    return not any(marker in evidence for marker in _DETERMINISTIC_FAILURE_MARKERS)


class TitleWorkflowInput(BaseModel):
    """表示百炼标题工作流开始节点的八个正式输入字段。"""

    model_config = ConfigDict(extra="forbid")

    image_url: list[str] = Field(min_length=1)
    product_info: str = Field(min_length=1)
    current_title: str = ""
    task_type: str = ""
    max_results: int = Field(default=10, ge=1)
    top_k: int = Field(default=10, ge=1)
    candidate_count: int = Field(default=5, ge=1)
    brand_name: str = ""


class TitleResult(BaseModel):
    """保存百炼原始文本及从中稳定提取出的标题候选。"""

    raw_text: str
    candidates: list[str] = Field(default_factory=list)


class ImageWorkflowInput(BaseModel):
    """表示 Coze 图片工作流开始节点的全部正式输入字段。"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    main_image: list[str] = Field(default_factory=list)
    moban: str = Field(min_length=1)
    detail_image: list[str] = Field(default_factory=list)
    platform: str = "1688"
    parameters: str = ""
    product_name: str = Field(default="", alias="Product_Name")
    filename: str = ""


class ImageGroups(BaseModel):
    """保存 Coze 返回的标签以及切分后的三类图片 URL。"""

    image_urls: list[str]
    image_urls_id: list[str]
    main_images: list[str] = Field(min_length=1)
    detail_images: list[str]
    sku_images: list[str]
    sku_image_bindings: dict[str, str] = Field(default_factory=dict)
