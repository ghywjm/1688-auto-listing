"""验证 1688 客户端签名、表单请求和官方响应解析。"""

import json
from urllib.parse import parse_qs

import httpx
import pytest

from auto_listing.adapters.alibaba1688_client import (
    Alibaba1688Client,
    generate_signature,
)
from auto_listing.domain.errors import AlibabaApiError, AlibabaResponseError


def test_generate_signature_matches_verified_vector() -> None:
    """验证新客户端与已跑通脚本使用相同的 HMAC-SHA1 大写签名。"""
    signature = generate_signature(
        "param2/1/com.alibaba.product/alibaba.category.searchByKeyword/123456",
        {
            "access_token": "token",
            "keyword": "hat",
            "_aop_timestamp": "1700000000000",
        },
        "secret",
    )

    assert signature == "76B648BB47909BDBA643E07320200FFD7949B533"


def test_search_categories_signs_form_without_exposing_secret() -> None:
    """验证类目搜索发送正确表单且不会把 App Secret 传到网络。"""

    def handler(request: httpx.Request) -> httpx.Response:
        """检查测试请求并返回官方类目搜索结构。"""
        assert request.url.path.endswith(
            "/param2/1/com.alibaba.product/alibaba.category.searchByKeyword/123456"
        )
        form = parse_qs(request.content.decode("utf-8"))
        assert form["keyword"] == ["帽子"]
        assert form["access_token"] == ["token"]
        assert form["_aop_timestamp"] == ["1700000000000"]
        assert len(form["_aop_signature"][0]) == 40
        assert b"secret" not in request.content
        return httpx.Response(
            200,
            json={
                "success": "true",
                "products": [
                    {"categoryID": 1829, "name": "成人帽", "isLeaf": True}
                ],
            },
        )

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = Alibaba1688Client(
        app_key="123456",
        app_secret="secret",
        access_token="token",
        http_client=http_client,
        timestamp_ms=lambda: 1700000000000,
    )

    categories = client.search_categories("帽子")

    assert categories[0].category_id == 1829


def test_get_category_accepts_official_list_response() -> None:
    """验证 category.get 的数组结果可以转换为完整类目信息。"""

    def handler(request: httpx.Request) -> httpx.Response:
        """返回包含 categoryType 的官方类目信息数组。"""
        form = parse_qs(request.content.decode("utf-8"))
        assert form["categoryID"] == ["125748004"]
        return httpx.Response(
            200,
            json={
                "categoryInfo": [
                    {
                        "categoryID": 125748004,
                        "name": "烘焙用纸",
                        "isLeaf": True,
                        "categoryType": 3,
                    }
                ]
            },
        )

    client = Alibaba1688Client(
        "123456",
        "secret",
        "token",
        httpx.Client(transport=httpx.MockTransport(handler)),
        timestamp_ms=lambda: 1700000000000,
    )

    category = client.get_category(125748004)

    assert category.category_type == 3


def test_get_schema_decodes_nested_biz_data() -> None:
    """验证 getSchema 成功响应中的 bizData 字符串会被再次解码。"""

    def handler(request: httpx.Request) -> httpx.Response:
        """返回带字符串 bizData 的新版 Schema 成功响应。"""
        return httpx.Response(
            200,
            json={
                "result": {
                    "success": True,
                    "bizData": json.dumps(
                        {"global": {"systemParam": {"catId": 125748004}}, "data": {}}
                    ),
                }
            },
        )

    client = Alibaba1688Client(
        "123456",
        "secret",
        "token",
        httpx.Client(transport=httpx.MockTransport(handler)),
        timestamp_ms=lambda: 1700000000000,
    )

    schema = client.get_schema(125748004, "popular")

    assert schema["global"]["systemParam"]["catId"] == 125748004


def test_get_schema_preserves_business_error_code() -> None:
    """验证 1688 业务失败时异常包含官方错误码和错误信息。"""

    def handler(request: httpx.Request) -> httpx.Response:
        """返回官方业务失败结构。"""
        return httpx.Response(
            200,
            json={
                "result": {
                    "success": False,
                    "bizCode": "PUB_BIZCHECK_CAT_ID_NOTEXIST",
                    "bizMsg": "类目不能为空。",
                }
            },
        )

    client = Alibaba1688Client(
        "123456",
        "secret",
        "token",
        httpx.Client(transport=httpx.MockTransport(handler)),
        timestamp_ms=lambda: 1700000000000,
    )

    with pytest.raises(AlibabaApiError, match="PUB_BIZCHECK_CAT_ID_NOTEXIST.*类目不能为空"):
        client.get_schema(125748004, "popular")


def test_get_schema_rejects_invalid_biz_data_json() -> None:
    """验证无法解码的 bizData 不会被误当成合法 Schema。"""

    def handler(request: httpx.Request) -> httpx.Response:
        """返回无法进行第二次 JSON 解码的业务数据。"""
        return httpx.Response(
            200,
            json={"result": {"success": True, "bizData": "not-json"}},
        )

    client = Alibaba1688Client(
        "123456",
        "secret",
        "token",
        httpx.Client(transport=httpx.MockTransport(handler)),
        timestamp_ms=lambda: 1700000000000,
    )

    with pytest.raises(AlibabaResponseError, match="bizData"):
        client.get_schema(125748004, "popular")


def test_upload_photo_creates_named_album_and_returns_image_reference() -> None:
    """验证相册不存在时先创建，再用 multipart 上传图片并返回官方图片引用。"""
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        """按接口路径返回相册查询、创建和图片上传的官方结构。"""
        calls.append(request.url.path)
        if request.url.path.endswith("alibaba.photobank.album.getList/123456"):
            return httpx.Response(200, json={"albumInfos": []})
        if request.url.path.endswith("alibaba.photobank.album.add/123456"):
            form = parse_qs(request.content.decode("utf-8"))
            assert form["name"] == ["自动上架"]
            assert form["webSite"] == ["1688"]
            return httpx.Response(200, json={"albumID": 99})
        assert request.url.path.endswith("alibaba.photobank.photo.add/123456")
        assert b'name="imageBytes"' in request.content
        assert b"image-bytes" in request.content
        return httpx.Response(
            200,
            json={"image": {"id": 101, "url": "img/ibank/main.jpg"}},
        )

    client = Alibaba1688Client(
        "123456",
        "secret",
        "token",
        httpx.Client(transport=httpx.MockTransport(handler)),
        timestamp_ms=lambda: 1700000000000,
    )

    image_id, image_url = client.upload_photo("自动上架", "main.jpg", b"image-bytes")

    assert (image_id, image_url) == ("101", "img/ibank/main.jpg")
    assert len(calls) == 3
