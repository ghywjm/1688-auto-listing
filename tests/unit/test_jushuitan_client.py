"""验证聚水潭签名、SKU 查询和业务错误解析。"""

import json
from urllib.parse import parse_qs

import httpx
import pytest

from auto_listing.adapters.jushuitan_client import (
    JushuitanClient,
    generate_signature,
)
from auto_listing.domain.errors import JushuitanApiError


def test_generate_signature_matches_official_business_example() -> None:
    """验证 MD5 小写签名与聚水潭文档示例一致。"""
    signature = generate_signature(
        "e9c5ca33fecb404b8e6cdbd0ef4a6d25",
        {
            "app_key": "5b53060f23d84ddf9703056e84fa5a2d",
            "access_token": "d7b01bf0842a4742a9450e21ffd95f60",
            "timestamp": "1639128407",
            "version": "2",
            "charset": "utf-8",
            "biz": '{"page_index":"1","page_size":"100","nicks":["老板"]}',
            "sign": "ignored",
        },
    )

    assert signature == "395f5a78b446be465ac03a02491296c7"


def test_query_skus_sends_signed_form_with_product_name() -> None:
    """验证商品名称被序列化为 biz 且签名不泄露 App Secret。"""

    def handler(request: httpx.Request) -> httpx.Response:
        """检查聚水潭表单请求并返回官方分页结构。"""
        assert request.url.path == "/open/sku/query"
        form = parse_qs(request.content.decode("utf-8"))
        assert form["app_key"] == ["app-key"]
        assert form["timestamp"] == ["1639128407"]
        assert form["version"] == ["2"]
        assert form["charset"] == ["utf-8"]
        assert json.loads(form["biz"][0]) == {
            "name": "厨房盐罐",
            "page_index": 1,
            "page_size": 100,
            "loadSkuBin": True,
        }
        assert len(form["sign"][0]) == 32
        assert form["sign"][0] == form["sign"][0].lower()
        assert b"app-secret" not in request.content
        return httpx.Response(
            200,
            json={
                "code": 0,
                "msg": "执行成功",
                "data": {
                    "page_index": 1,
                    "page_size": 100,
                    "data_count": 1,
                    "page_count": 1,
                    "has_next": False,
                    "datas": [
                        {
                            "sku_id": "SKU-001",
                            "i_id": "STYLE-001",
                            "pack_qty": 400,
                            "pack_volume": 400.0,
                        }
                    ],
                },
            },
        )

    client = JushuitanClient(
        app_key="app-key",
        app_secret="app-secret",
        access_token="access-token",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        timestamp_seconds=lambda: 1639128407,
    )

    data = client.query_skus_by_name(" 厨房盐罐 ")

    assert data["datas"] == [
        {
            "sku_id": "SKU-001",
            "i_id": "STYLE-001",
            "pack_qty": 400,
            "pack_volume": 400.0,
        }
    ]


def test_query_skus_raises_for_jushuitan_business_error() -> None:
    """验证聚水潭非零 code 不会被误当成查询成功。"""
    client = JushuitanClient(
        app_key="app-key",
        app_secret="app-secret",
        access_token="access-token",
        http_client=httpx.Client(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(
                    200,
                    json={"code": 40001, "msg": "access_token 无效"},
                )
            )
        ),
        timestamp_seconds=lambda: 1639128407,
    )

    with pytest.raises(JushuitanApiError, match="40001.*access_token"):
        client.query_skus_by_name("厨房盐罐")


def test_query_skus_uses_exactly_name_for_exact_match() -> None:
    """精确模式必须传官方 exactly_name 而非模糊查询 name。"""

    def handler(request: httpx.Request) -> httpx.Response:
        """验证 biz 仅包含精确商品名称字段。"""
        form = parse_qs(request.content.decode("utf-8"))
        business = json.loads(form["biz"][0])
        assert business["exactly_name"] == "厨房盐罐"
        assert "name" not in business
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "page_index": 1,
                    "page_size": 100,
                    "data_count": 0,
                    "page_count": 0,
                    "has_next": False,
                    "datas": [],
                },
            },
        )

    client = JushuitanClient(
        app_key="app-key",
        app_secret="app-secret",
        access_token="access-token",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        timestamp_seconds=lambda: 1639128407,
    )

    assert client.query_skus_by_name("厨房盐罐", exact_match=True)["datas"] == []
