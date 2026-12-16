"""生意参谋（SYCM）搜索词查询服务的 Port 和 Adapter。

连接到独立的生意参谋查询服务（端口 5090）。
"""

from __future__ import annotations

import math
import re
import time
from typing import Literal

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
    score: float
    level: str  # "P1" / "P2" / "P3"
    metrics: SycmMetrics


class SycmQueryResult(BaseModel):
    """单个查询的结果。"""

    success: bool
    status: str  # "ok" / "failed" / "need_login"
    source: str | None = None
    query_keyword: str
    date_range: Literal["30d"] = "30d"
    shop_id: str | None = None
    shop_identity: dict[str, str] | None = None
    data_date_range: str | None = None
    complete: bool = False
    record_count: int | None = None
    raw_count: int = 0
    page_count: int = 0
    top_k: int = 10
    terms: list[SycmTerm] = Field(default_factory=list)
    from_cache: bool = False
    next_action: str | None = None
    warnings: list[str] = Field(default_factory=list)
    message: str | None = None


class SycmSkippedQuery(BaseModel):
    """记录生意参谋跳过的查询及原因。"""
    source: str = "unknown"
    product_name: str
    reason: str


class SycmBatchResult(BaseModel):
    """批量查询的结果。"""

    success: bool = False
    status: str
    source: str = "sycm"
    job_id: str | None = None
    shop_id: str | None = None
    query_count: int
    finished_count: int
    results: list[SycmQueryResult] = Field(default_factory=list)
    skipped_queries: list[SycmSkippedQuery] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    message: str = ""


class SycmCollectorHttpAdapter:
    """生意参谋查询的 HTTP Adapter。

    连接到 http://localhost:5090
    """

    def __init__(
        self,
        base_url: str = "http://localhost:5090",
        api_token: str = "123456",
        *,
        shop_id: str | None = None,
        client: httpx.Client | None = None,
    ):
        """初始化当前对象所需的依赖和状态。"""
        self.base_url = base_url.rstrip("/")
        self.api_token = api_token
        self.shop_id = shop_id
        self.client = client if client is not None else httpx.Client(timeout=30, trust_env=False)
        self.owns_client = client is None

    def query_batch_async(
        self,
        product_name: str,
        core_keywords: list[str] | None = None,
        date_range: Literal["30d"] = "30d",
        top_k: int = 10,
        max_wait_seconds: int = 120,
    ) -> SycmBatchResult:
        """异步批量查询（提交任务 + 长轮询）。"""
        if date_range != "30d":
            raise ValueError("SYCM 时间范围固定为 30d")
        if not 1 <= top_k <= 100 or not math.isfinite(max_wait_seconds) or max_wait_seconds <= 0:
            raise ValueError("SYCM top_k 必须为 1 至 100，等待时间必须为正数")
        words = list(
            dict.fromkeys(w.strip() for w in [product_name, *(core_keywords or [])] if w.strip())
        )
        if not product_name.strip() or len(words) > 3 or any(len(w) > 100 for w in words):
            raise ValueError("SYCM 需要有效商品词，最多查询 3 个不超过 100 字的唯一词")
        if self.shop_id is not None and not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", self.shop_id):
            raise ValueError("SYCM shop_id 格式无效")

        deadline = time.monotonic() + max_wait_seconds
        job_id, bound_shop = self._submit_job(
            words[0], words[1:], date_range, top_k, timeout=self._remaining(deadline)
        )
        while True:
            remaining = self._remaining(deadline, job_id)
            try:
                result = self._poll_job_wait(
                    job_id, timeout_seconds=min(10, math.ceil(remaining)), timeout=remaining
                )
            except httpx.TimeoutException:
                raise TimeoutError(
                    f"SYCM 等待超时，远端任务可能仍在运行，job_id={job_id}"
                ) from None
            self._remaining(deadline, job_id)
            terminal = {
                "succeeded",
                "partial_ok",
                "partial_timeout",
                "failed",
                "expired",
                "not_found",
            }
            status = result.get("status")
            if (
                status not in terminal | {"queued", "running"}
                or type(result.get("done")) is not bool
                or result["done"] != (status in terminal)
            ):
                raise ValueError("SYCM 任务状态或 done 字段无效")
            if result.get("job_id") != job_id:
                raise ValueError("SYCM 轮询返回了其他任务")
            if status != "not_found" and result.get("shop_id") != bound_shop:
                raise ValueError("SYCM 轮询店铺与提交时绑定的店铺不一致")
            if result["done"]:
                parsed = self._parse_batch_result(result)
                if any(r.shop_id != bound_shop for r in parsed.results):
                    raise ValueError("SYCM 子结果属于其他店铺")
                if status != "not_found":
                    returned = [r.query_keyword for r in parsed.results]
                    if (
                        parsed.query_count != len(words)
                        or parsed.finished_count != len(returned)
                        or len(set(returned)) != len(returned)
                        or not set(returned).issubset(words)
                        or (status == "succeeded" and parsed.finished_count != len(words))
                    ):
                        raise ValueError("SYCM 任务进度或返回查询词与请求不一致")
                return parsed

    @staticmethod
    def _remaining(deadline: float, job_id: str | None = None) -> float:
        """计算轮询可用的剩余秒数。"""
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(
                f"SYCM 等待超时，远端任务可能仍在运行，job_id={job_id or '尚未取得'}"
            )
        return remaining

    @staticmethod
    def _json(response: httpx.Response) -> dict:
        """校验采集响应并解析 JSON。"""
        response.raise_for_status()
        try:
            data = response.json()
        except ValueError:
            raise ValueError("SYCM 接口返回非 JSON 内容，请检查服务状态") from None
        if not isinstance(data, dict):
            raise ValueError("SYCM 接口响应必须是 JSON 对象")
        return data

    def _submit_job(
        self,
        product_name: str,
        core_keywords: list[str] | None,
        date_range: str,
        top_k: int,
        *,
        timeout: float,
    ) -> tuple[str, str]:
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
        if self.shop_id is not None:
            payload["shop_id"] = self.shop_id

        response = self.client.post(url, json=payload, headers=headers, timeout=timeout)
        data = self._json(response)
        if data.get("success") is not True or data.get("status") != "queued":
            raise RuntimeError(f"SYCM 提交任务失败，status={data.get('status', 'unknown')}")
        job_id = data.get("job_id")
        shop_id = data.get("shop_id")
        if not isinstance(job_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+", job_id):
            raise ValueError("SYCM 提交响应缺少有效 job_id；请核对任务，避免重复提交")
        if (
            not isinstance(shop_id, str)
            or not shop_id
            or (self.shop_id and self.shop_id != shop_id)
        ):
            raise ValueError("SYCM 提交响应未绑定预期店铺")
        return job_id, shop_id

    def _poll_job_wait(
        self, job_id: str, timeout_seconds: int = 10, *, timeout: float = 30
    ) -> dict:
        """长轮询查询任务状态。"""
        url = f"{self.base_url}/api/sycm/search-terms/jobs/{job_id}/wait"

        headers = {"Authorization": f"Bearer {self.api_token}"}

        params = {"timeout_seconds": timeout_seconds}

        response = self.client.get(url, headers=headers, params=params, timeout=timeout)
        return self._json(response)

    def _parse_batch_result(self, data: dict) -> SycmBatchResult:
        """解析批量查询结果。"""
        progress = data.get("progress") or {}
        return SycmBatchResult.model_validate(
            {
                **data,
                "query_count": progress.get("total", 0),
                "finished_count": progress.get("finished", 0),
            }
        )

    def close(self):
        """执行 close 对应的处理逻辑。"""
        if self.owns_client:
            self.client.close()

    def __enter__(self):
        """管理当前对象的上下文生命周期。"""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """管理当前对象的上下文生命周期。"""
        self.close()
