"""封装聚水潭签名、HTTP 请求和商品 SKU 查询。"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable, Mapping

import httpx

from auto_listing.domain.errors import JushuitanApiError, JushuitanResponseError


def generate_signature(app_secret: str, params: Mapping[str, object]) -> str:
    """按聚水潭规则生成以 app_secret 前缀的 MD5 小写签名。"""
    sorted_text = "".join(
        f"{key}{value}"
        for key, value in sorted(params.items())
        if key.lower() != "sign" and value is not None and value != ""
    )
    return hashlib.md5(f"{app_secret}{sorted_text}".encode("utf-8")).hexdigest()


def _current_timestamp_seconds() -> int:
    """返回聚水潭要求的 Unix 秒级时间戳。"""
    return int(time.time())


class JushuitanClient:
    """统一完成聚水潭签名和普通商品 SKU 查询。"""

    def __init__(
        self,
        app_key: str,
        app_secret: str,
        access_token: str,
        http_client: httpx.Client,
        *,
        base_url: str = "https://openapi.jushuitan.com",
        timestamp_seconds: Callable[[], int] = _current_timestamp_seconds,
        timeout_seconds: float = 30.0,
    ) -> None:
        """保存凭证和可注入的 HTTP、时间依赖，便于无网测试。"""
        self._app_key = app_key
        self._app_secret = app_secret
        self._access_token = access_token
        self._http_client = http_client
        self._base_url = base_url.rstrip("/")
        self._timestamp_seconds = timestamp_seconds
        self._timeout_seconds = timeout_seconds

    def query_skus_by_name(
        self,
        product_name: str,
        *,
        exact_match: bool = False,
        by_style: bool = False,
        page_index: int = 1,
        page_size: int = 100,
    ) -> dict[str, object]:
        """按款式编码或商品名称查询普通商品资料。"""
        normalized_name = product_name.strip()
        if not normalized_name:
            raise ValueError("商品名称不能为空")
        if page_index < 1:
            raise ValueError("page_index 必须从 1 开始")
        if not 1 <= page_size <= 100:
            raise ValueError("page_size 必须在 1 到 100 之间")

        query = {"i_ids": [normalized_name]} if by_style else {
            "exactly_name" if exact_match else "name": normalized_name
        }
        return self._query_skus(query, page_index, page_size)

    def query_skus_by_codes(self, codes: list[str]) -> dict[str, object]:
        """商品编码是聚水潭 sku_id，sku_codes 则是条码列表。"""
        rows = []
        for start in range(0, len(codes), 20):
            batch = self._query_skus({"sku_ids": ",".join(codes[start:start + 20])}, 1, 100)
            rows.extend(batch["datas"])
        return {"datas": rows}

    def _query_skus(self, query: dict, page_index: int, page_size: int) -> dict[str, object]:
        payload = self._call(
            "/open/sku/query",
            {
                **query,
                "page_index": page_index,
                "page_size": page_size,
                "loadSkuBin": True,
            },
        )
        data = payload.get("data")
        if not isinstance(data, Mapping):
            raise JushuitanResponseError("聚水潭 SKU 查询响应缺少 data 对象")
        datas = data.get("datas")
        if not isinstance(datas, list):
            raise JushuitanResponseError("聚水潭 SKU 查询响应缺少 datas 数组")
        # flds 会替换默认返回字段，采购价单独按本页 SKU 补查。
        sku_ids = list(dict.fromkeys(str(row["sku_id"]) for row in datas))
        supplemental = {}
        for start in range(0, len(sku_ids), 20):
            prices = self._call(
                "/open/sku/query",
                {
                    "sku_ids": ",".join(sku_ids[start : start + 20]),
                    "page_index": 1,
                    "page_size": 100,
                    "flds": "sku_id,purchase_price,sku_codes",
                },
            ).get("data")
            if not isinstance(prices, Mapping) or not isinstance(prices.get("datas"), list):
                raise JushuitanResponseError("聚水潭采购价查询响应缺少 datas 数组")
            supplemental.update({str(row["sku_id"]): row for row in prices["datas"]})
        for row in datas:
            extra = supplemental.get(str(row["sku_id"]), {})
            row["purchase_price"] = extra.get("purchase_price")
            row["sku_codes"] = extra.get("sku_codes", row.get("sku_codes", ""))
        return dict(data)

    def _call(
        self,
        path: str,
        business_params: Mapping[str, object],
    ) -> dict[str, object]:
        """组装聚水潭公共参数、biz 和 sign 后发送表单请求。"""
        biz = json.dumps(
            dict(business_params),
            ensure_ascii=False,
            separators=(",", ":"),
        )
        params: dict[str, object] = {
            "app_key": self._app_key,
            "access_token": self._access_token,
            "timestamp": str(self._timestamp_seconds()),
            "version": "2",
            "charset": "utf-8",
            "biz": biz,
        }
        params["sign"] = generate_signature(self._app_secret, params)
        try:
            response = self._http_client.post(
                f"{self._base_url}{path}",
                data=params,
                timeout=self._timeout_seconds,
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise JushuitanApiError(f"聚水潭 HTTP 请求失败：{exc}") from exc
        try:
            payload = response.json()
        except ValueError as exc:
            raise JushuitanResponseError("聚水潭响应不是有效 JSON") from exc
        if not isinstance(payload, dict):
            raise JushuitanResponseError("聚水潭响应根节点必须是对象")
        if payload.get("code") != 0:
            raise JushuitanApiError(
                f"聚水潭业务失败：{payload.get('code')} {payload.get('msg') or '未知错误'}"
            )
        return payload
