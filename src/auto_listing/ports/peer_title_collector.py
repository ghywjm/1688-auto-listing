"""同行标题采集的 Port 接口定义。

1688_AItitle 是独立的浏览器自动化服务，主项目通过 HTTP Port 调用。
"""

from __future__ import annotations

from enum import StrEnum
from typing import Protocol

from pydantic import BaseModel, Field


class ExternalTaskStatus(StrEnum):
    """外部任务状态。"""

    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    WAITING_HUMAN = "WAITING_HUMAN"  # 需要人工处理（如验证码）


class ExternalTaskRef(BaseModel):
    """外部任务引用。"""

    task_id: str
    service: str = "peer_title_collector"


class PeerTitle(BaseModel):
    """单个同行标题。"""

    title: str
    shop_name: str | None = None
    price: str | None = None
    sales: str | None = None
    source_url: str | None = None


class PeerTitleCollectionResult(BaseModel):
    """同行标题采集结果。"""

    task_id: str
    status: ExternalTaskStatus
    titles: list[PeerTitle] = Field(default_factory=list)
    error_message: str | None = None
    total_count: int = 0


class PeerTitleCollectorPort(Protocol):
    """同行标题采集的 Port 接口。

    这是一个 Protocol，定义了与外部 1688_AItitle 服务交互的契约。
    具体实现在 Adapter 层。
    """

    def submit(
        self,
        keywords: list[str],
        category_id: str | None = None,
        max_count: int = 50,
    ) -> ExternalTaskRef:
        """提交同行标题采集任务。

        Args:
            keywords: 查询关键词列表（最多 3 个）
            category_id: 类目 ID（可选）
            max_count: 最大采集数量

        Returns:
            ExternalTaskRef: 外部任务引用
        """
        ...

    def poll(self, task_id: str) -> ExternalTaskStatus:
        """轮询任务状态。

        Args:
            task_id: 任务 ID

        Returns:
            ExternalTaskStatus: 任务当前状态
        """
        ...

    def resume(self, task_id: str) -> ExternalTaskStatus:
        """恢复等待人工处理的任务。

        用于用户完成验证码等人工操作后，通知服务继续执行。

        Args:
            task_id: 任务 ID

        Returns:
            ExternalTaskStatus: 恢复后的任务状态
        """
        ...

    def get_result(self, task_id: str) -> PeerTitleCollectionResult:
        """获取任务结果。

        Args:
            task_id: 任务 ID

        Returns:
            PeerTitleCollectionResult: 采集结果

        Raises:
            ValueError: 如果任务不存在或未完成
        """
        ...
