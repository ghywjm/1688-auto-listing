"""生意参谋（SYCM）搜索词查询服务的 Port 和 Adapter。

连接到独立的生意参谋查询服务（端口 5090）。
"""

from __future__ import annotations

import time
from typing import Protocol

import httpx
from pydantic import BaseModel, Field


class SycmMetrics(BaseModel):
    """搜索词的指标数据。"""

    search_index: float | None = None  # 搜索指数（可能是浮点数）
    click_rate: float | None = None  # 点击率
    product_index: float | None = None  # 商品指数（可能是浮点数）
    supply_demand_index: float | None = None  # 供需指数（可能是浮点数）
    pay_conversion_rate: float | None = None  # 支付转化率
    monthly_promotion_price: float | None = None  # 月均推广价（可能是浮点数）


class SycmTerm(BaseModel):
    """单个搜索词及其指标。"""

    keyword: str
    rank: int
    level: str  # "P1" / "P2" / "P3"
    metrics: SycmMetrics


class SycmQueryResult(BaseModel):
    """单个查询的结果。"""

    success: bool
    status: str  # "ok" / "failed" / "need_login"
    source: str | None = None
    query_keyword: str
    date_range: str = "7d"
    top_k: int = 10
    terms: list[SycmTerm] = Field(default_factory=list)
    from_cache: bool = False
    fallback: bool = False
    message: str | None = None


class SycmBatchResult(BaseModel):
    """批量查询的结果。"""

    status: str  # "succeeded" / "partial_ok" / "failed"
    source: str
    query_count: int
    finished_count: int
    results: list[SycmQueryResult] = Field(default_factory=list)
    skipped_queries: list[str] = Field(default_factory=list)


class SycmCollectorPort(Protocol):
    """生意参谋搜索词查询的 Port 接口。"""

    def query_batch_async(
        self,
        product_name: str,
        core_keywords: list[str] | None = None,
        date_range: str = "7d",
        top_k: int = 10,
        max_wait_seconds: int = 120,
    ) -> SycmBatchResult:
        """异步批量查询（推荐）。"""
        ...


class SycmCollectorHttpAdapter:
    """生意参谋查询的 HTTP Adapter。

    连接到 http://localhost:5090
    """

    def __init__(
        self,
        base_url: str = "http://localhost:5090",
        api_token: str = "123456",
    ):
        """初始化当前对象所需的依赖和状态。"""
        self.base_url = base_url.rstrip("/")
        self.api_token = api_token
        self.client = httpx.Client(timeout=600.0, trust_env=False)

    def query_batch_async(
        self,
        product_name: str,
        core_keywords: list[str] | None = None,
        date_range: str = "7d",
        top_k: int = 10,
        max_wait_seconds: int = 120,
    ) -> SycmBatchResult:
        """异步批量查询（提交任务 + 长轮询）。"""
        # 1. 提交任务
        job_id = self._submit_job(product_name, core_keywords, date_range, top_k)

        # 2. 长轮询直到完成
        start_time = time.time()
        while True:
            elapsed = time.time() - start_time
            if elapsed > max_wait_seconds:
                raise TimeoutError(f"SYCM 查询超时（{max_wait_seconds}秒）")

            # 使用长轮询接口（等待 10 秒）
            result = self._poll_job_wait(job_id, timeout_seconds=10)

            if result["done"]:
                # 任务完成
                return self._parse_batch_result(result)

            # 继续等待

    def _submit_job(
        self,
        product_name: str,
        core_keywords: list[str] | None,
        date_range: str,
        top_k: int,
    ) -> str:
        """提交异步任务。"""
        url = f"{self.base_url}/api/sycm/search-terms/jobs"

        headers = {
            "Authorization": f"Bearer {self.api_token}",
            "Content-Type": "application/json",
        }

        payload = {
            "product_name": product_name,
            "date_range": date_range,
            "top_k": top_k,
        }

        if core_keywords:
            payload["core_keywords"] = core_keywords

        response = self.client.post(url, json=payload, headers=headers)
        response.raise_for_status()

        data = response.json()
        return data["job_id"]

    def _poll_job_wait(self, job_id: str, timeout_seconds: int = 10) -> dict:
        """长轮询查询任务状态。"""
        url = f"{self.base_url}/api/sycm/search-terms/jobs/{job_id}/wait"

        headers = {"Authorization": f"Bearer {self.api_token}"}

        params = {"timeout_seconds": timeout_seconds}

        response = self.client.get(url, headers=headers, params=params)
        response.raise_for_status()

        return response.json()

    def _parse_batch_result(self, data: dict) -> SycmBatchResult:
        """解析批量查询结果。"""
        results = []

        for result in data.get("results", []):
            terms = [
                SycmTerm(
                    keyword=term["keyword"],
                    rank=term["rank"],
                    level=term["level"],
                    metrics=SycmMetrics(**term.get("metrics", {})),
                )
                for term in result.get("terms", [])
            ]

            results.append(
                SycmQueryResult(
                    success=result["success"],
                    status=result["status"],
                    source=result.get("source"),
                    query_keyword=result["query_keyword"],
                    date_range=result.get("date_range", "7d"),
                    top_k=result.get("top_k", 10),
                    terms=terms,
                    from_cache=result.get("from_cache", False),
                    fallback=result.get("fallback", False),
                    message=result.get("message"),
                )
            )

        return SycmBatchResult(
            status=data["status"],
            source=data.get("source", "sycm"),
            query_count=data.get("query_count", 0),
            finished_count=data.get("finished_count", 0),
            results=results,
            skipped_queries=data.get("skipped_queries", []),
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
