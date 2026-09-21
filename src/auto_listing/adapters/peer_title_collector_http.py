"""同行标题采集的 HTTP Adapter 实现。

连接到独立的 1688_AItitle 浏览器自动化服务。
"""

from __future__ import annotations

import httpx

from auto_listing.ports.peer_title_collector import (
    ExternalTaskRef,
    ExternalTaskStatus,
    PeerTitle,
    PeerTitleCollectionResult,
)


class PeerTitleCollectorHttpAdapter:
    """同行标题采集的 HTTP Adapter。

    通过 HTTP 调用外部 1688_AItitle 服务。
    """

    def __init__(self, base_url: str, timeout: int = 30):
        """初始化 Adapter。

        Args:
            base_url: 外部服务的基础 URL（如 http://localhost:8001）
            timeout: 请求超时时间（秒）
        """
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.client = httpx.Client(timeout=timeout, trust_env=False)

    def submit(
        self,
        keywords: list[str],
        category_id: str | None = None,
        max_count: int = 50,
    ) -> ExternalTaskRef:
        """提交同行标题采集任务。"""
        url = f"{self.base_url}/api/v1/peer_titles/submit"
        payload = {
            "keywords": keywords,
            "category_id": category_id,
            "max_count": max_count,
        }

        response = self.client.post(url, json=payload)
        response.raise_for_status()

        data = response.json()
        return ExternalTaskRef(
            task_id=data["task_id"],
            service="peer_title_collector",
        )

    def poll(self, task_id: str) -> ExternalTaskStatus:
        """轮询任务状态。"""
        url = f"{self.base_url}/api/v1/peer_titles/{task_id}/status"

        response = self.client.get(url)
        response.raise_for_status()

        data = response.json()
        return ExternalTaskStatus(data["status"])

    def resume(self, task_id: str) -> ExternalTaskStatus:
        """恢复等待人工处理的任务。"""
        url = f"{self.base_url}/api/v1/peer_titles/{task_id}/resume"

        response = self.client.post(url)
        response.raise_for_status()

        data = response.json()
        return ExternalTaskStatus(data["status"])

    def get_result(self, task_id: str) -> PeerTitleCollectionResult:
        """获取任务结果。"""
        url = f"{self.base_url}/api/v1/peer_titles/{task_id}/result"

        response = self.client.get(url)
        response.raise_for_status()

        data = response.json()

        # 解析标题列表
        titles = [
            PeerTitle(
                title=item["title"],
                shop_name=item.get("shop_name"),
                price=item.get("price"),
                sales=item.get("sales"),
                source_url=item.get("source_url"),
            )
            for item in data.get("titles", [])
        ]

        return PeerTitleCollectionResult(
            task_id=task_id,
            status=ExternalTaskStatus(data["status"]),
            titles=titles,
            error_message=data.get("error_message"),
            total_count=data.get("total_count", len(titles)),
        )

    def close(self):
        """关闭 HTTP 客户端。"""
        self.client.close()

    def __enter__(self):
        """管理当前对象的上下文生命周期。"""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """管理当前对象的上下文生命周期。"""
        self.close()
