"""1688 以图搜款采集服务的 Port 和 Adapter。

连接到独立的以图搜款浏览器自动化服务（端口 3000）。
"""

from __future__ import annotations

from typing import Protocol

import httpx
from pydantic import BaseModel, Field


class ImageSearchItem(BaseModel):
    """以图搜款的单个商品结果。"""

    offer_id: str
    title: str
    price: str | None = None
    sales_count: str | None = None
    review_count: int | None = None
    shop_name: str | None = None
    detail_url: str
    raw_text: str = ''
    sales_num: float | None = None
    image_url: str = ''
    rank: int | None = None


class ImageSearchResult(BaseModel):
    """以图搜款采集结果。"""

    success: bool
    collection_success: bool
    items: list[ImageSearchItem] = Field(default_factory=list)
    total: int = 0
    cache_hit: bool = False
    failure_reason: str | None = None
    fallback_required: bool = False


class ImageSearchCollectorPort(Protocol):
    """以图搜款采集的 Port 接口。"""

    def collect_sync(
        self,
        image_url: str | None = None,
        local_image_path: str | None = None,
        max_results: int = 10,
    ) -> ImageSearchResult:
        """同步采集（阻塞式）。"""
        ...


class ImageSearchCollectorHttpAdapter:
    """以图搜款采集的 HTTP Adapter。

    连接到 http://127.0.0.1:3000
    """

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:3000",
        api_token: str = "123456",
    ):
        """初始化当前对象所需的依赖和状态。"""
        self.base_url = base_url.rstrip("/")
        self.api_token = api_token
        self.client = httpx.Client(timeout=600.0, trust_env=False)  # 本地服务不走系统代理

    def collect_sync(
        self,
        image_url: str | None = None,
        local_image_path: str | None = None,
        max_results: int = 10,
    ) -> ImageSearchResult:
        """同步采集以图搜款结果（兼容旧调用者）。"""
        return self.parse_result(self.collect_raw(image_url, local_image_path, max_results))

    def collect_raw(self, image_url=None, local_image_path=None, max_results=10) -> dict:
        """保留服务完整响应，供独立解析和清洗节点使用。"""
        url = f"{self.base_url}/api/collect"

        payload = {
            "maxResults": max_results,
            "keepTempImage": False,
        }

        if image_url:
            payload["imageUrl"] = image_url
        elif local_image_path:
            payload["localImagePath"] = local_image_path
        else:
            raise ValueError("必须提供 image_url 或 local_image_path")

        headers = {
            "X-API-Token": self.api_token,
            "Content-Type": "application/json",
        }

        response = self.client.post(url, json=payload, headers=headers)
        response.raise_for_status()

        return response.json()

    @staticmethod
    def parse_result(data: dict) -> ImageSearchResult:

        # 解析结果
        """执行 parse_result 对应的处理逻辑。"""
        items = [
            ImageSearchItem(
                offer_id=item["offer_id"],
                title=item["title"],
                price=item.get("price"),
                sales_count=item.get("sales"),
                review_count=item.get("review_count"),
                shop_name=item.get("shop_name"),
                detail_url=item.get("url", item.get("detail_url", "")),
                raw_text=item.get('raw_text', ''),
                sales_num=item.get('sales_num', item.get('salesNum')),
                image_url=item.get('image_url', item.get('imageUrl', '')),
                rank=item.get('rank'),
            )
            for item in data.get("items", [])
        ]

        return ImageSearchResult(
            success=data["success"],
            collection_success=data.get("collection_success", True),
            items=items,
            total=data.get("total", len(items)),
            cache_hit=data.get("cache_hit", False),
            failure_reason=data.get("failure_reason"),
            fallback_required=data.get("fallback_required", False),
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
