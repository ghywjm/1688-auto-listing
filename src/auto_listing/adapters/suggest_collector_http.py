"""1688 搜索下拉词 OCR 采集服务的 Port 和 Adapter。

连接到独立的搜索下拉词 OCR 服务（端口未知，需要配置）。
"""

from __future__ import annotations

from typing import Protocol

import httpx
from pydantic import BaseModel, Field


class SuggestResult(BaseModel):
    """搜索下拉词采集结果。"""

    success: bool
    product_name: str
    source: str  # "ocr"
    suggestions: list[str] = Field(default_factory=list)
    queries: list[str] = Field(default_factory=list)
    query_count: int = 0
    count: int = 0
    error: str = ""


class SuggestCollectorPort(Protocol):
    """搜索下拉词采集的 Port 接口。"""

    def collect(self, product_name: str) -> SuggestResult:
        """采集搜索下拉词。"""
        ...


class SuggestCollectorHttpAdapter:
    """搜索下拉词采集的 HTTP Adapter。"""

    def __init__(self, base_url: str, api_key: str = "123456"):
        """初始化当前对象所需的依赖和状态。"""
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.client = httpx.Client(timeout=120.0, trust_env=False)

    def collect(self, product_name: str) -> SuggestResult:
        """采集搜索下拉词。"""
        url = f"{self.base_url}/api/1688/suggest"

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        payload = {"product_name": product_name}

        response = self.client.post(url, json=payload, headers=headers)
        response.raise_for_status()

        data = response.json()

        return SuggestResult(
            success=data["success"],
            product_name=data["product_name"],
            source=data["source"],
            suggestions=data.get("suggestions", []),
            queries=data.get("queries", []),
            query_count=data.get("query_count", 0),
            count=data.get("count", 0),
            error=data.get("error", ""),
        )

    def close(self):
        """执行 close 对应的处理逻辑。"""
        self.client.close()

    def __enter__(self):
        """管理当前对象的上下文生命周期。"""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """管理当前对象的上下文生命周期。"""
        self.close()
