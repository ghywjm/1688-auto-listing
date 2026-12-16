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
                "products": [{"categoryID": 1829, "name": "成人帽", "isLeaf": True}],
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


def test_align_custom_delivery_service_replaces_45_days_with_48_hours() -> None:
    """商品编辑必须删除45天阶梯并让48小时从1件起覆盖全部数量。"""
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path.endswith("/alibaba.new.product.getSchema/123456"):
            return httpx.Response(
                200,
                json={
                    "result": {
                        "success": True,
                        "bizData": json.dumps(
                            {
                                "global": {"systemParam": {"catId": 1829}},
                                "data": {
                                    "title": {"fields": {"value": "贝雷帽"}},
                                    "buyerProtection": {
                                        "fields": {
                                            "value": {
                                                "spsCode": ["ssbxsfh", "qtbh"],
                                                "selectedServices": {
                                                    "dsc": [
                                                        {
                                                            "logicGroupId": "1",
                                                            "offerMode": "step",
                                                            "steps": [
                                                                {"value": "ssbxsfh"},
                                                                {"value": "sswtfh"},
                                                            ],
                                                        }
                                                    ]
                                                },
                                            }
                                        }
                                    },
                                },
                            }
                        ),
                    }
                },
            )
        if request.url.path.endswith("/alibaba.new.product.getSubSchema/123456"):
            return httpx.Response(
                200,
                json={"result": {"success": True, "bizData": '{"reload":false}'}},
            )
        form = parse_qs(request.content.decode("utf-8"))
        assert request.url.path.endswith("/alibaba.new.product.edit/123456")
        assert form["offerId"] == ["1088016305276"]
        data_body = json.loads(form["dataBody"][0])
        assert data_body["formValues"]["title"] == "贝雷帽"
        assert data_body["formValues"]["buyerProtection"]["selectedServices"]["dsc"][0][
            "steps"
        ] == [{"value": "ssbxsfh", "from": 1}]
        assert data_body["formValues"]["buyerProtection"]["selectedServices"]["dsc"][0][
            "offerRapidProcess"
        ] is False
        return httpx.Response(
            200,
            json={"result": {"success": True, "bizData": "{}"}},
        )

    client = Alibaba1688Client(
        "123456",
        "secret",
        "token",
        httpx.Client(transport=httpx.MockTransport(handler)),
        timestamp_ms=lambda: 1700000000000,
    )

    result = client.align_custom_delivery_service(
        1088016305276,
        category_id=1829,
        scene="popular",
        service_code="ssbxsfh",
    )

    assert result["changed"] is True
    assert result["before"] == ["ssbxsfh", "sswtfh"]
    assert result["after"] == ["ssbxsfh"]
    assert len(requests) == 3


def test_align_custom_delivery_service_restores_description_when_edit_schema_is_empty() -> None:
    """发布后编辑 Schema 的详情未落盘时，不得把已经发布的详情覆盖为空。"""
    requests: list[httpx.Request] = []
    original_description = {
        "detailList": [
            {
                "id": "0",
                "title": "图文详情",
                "content": '<p><img src="https://cbu01.alicdn.com/detail-01.jpg" /></p>',
                "isRequired": True,
            }
        ]
    }

    def handler(request: httpx.Request) -> httpx.Response:
        """说明 handler 的职责。"""
        requests.append(request)
        if request.url.path.endswith("/alibaba.new.product.getSchema/123456"):
            return httpx.Response(
                200,
                json={
                    "result": {
                        "success": True,
                        "bizData": json.dumps(
                            {
                                "global": {"systemParam": {"catId": 1829}},
                                "data": {
                                    "description": {
                                        "fields": {
                                            "value": {
                                                "detailList": [
                                                    {
                                                        "id": "0",
                                                        "content": None,
                                                        "contentUrl": "https://itemcdn.tmall.com/pending",
                                                    }
                                                ]
                                            }
                                        }
                                    },
                                    "buyerProtection": {
                                        "fields": {
                                            "value": {
                                                "spsCode": ["ssbxsfh"],
                                                "selectedServices": {
                                                    "dsc": [
                                                        {
                                                            "offerMode": "step",
                                                            "steps": [
                                                                {"value": "ssbxsfh"},
                                                                {"value": "sswtfh"},
                                                            ],
                                                        }
                                                    ]
                                                },
                                            }
                                        }
                                    },
                                },
                            }
                        ),
                    }
                },
            )
        if request.url.path.endswith("/alibaba.new.product.getSubSchema/123456"):
            return httpx.Response(
                200,
                json={"result": {"success": True, "bizData": '{"reload":false}'}},
            )
        form = parse_qs(request.content.decode("utf-8"))
        data_body = json.loads(form["dataBody"][0])
        assert data_body["formValues"]["description"] == original_description
        return httpx.Response(
            200,
            json={"result": {"success": True, "bizData": "{}"}},
        )

    client = Alibaba1688Client(
        "123456",
        "secret",
        "token",
        httpx.Client(transport=httpx.MockTransport(handler)),
        timestamp_ms=lambda: 1700000000000,
    )

    result = client.align_custom_delivery_service(
        1088215089928,
        category_id=1829,
        scene="popular",
        service_code="ssbxsfh",
        fallback_description=original_description,
    )

    assert result["description_restored"] is True
    assert len(requests) == 3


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


def test_save_custom_services_sends_json_arrays_matching_signature() -> None:
    """定制服务数组必须以同一 JSON 文本参与签名并写入表单。"""

    def handler(request: httpx.Request) -> httpx.Response:
        """说明 handler 的职责。"""
        form = parse_qs(request.content.decode("utf-8"))
        assert form["offerIds"] == ["[1084305610578]"]
        assert form["valueIds"] == ["[5769363]"]
        assert len(form["_aop_signature"][0]) == 40
        return httpx.Response(
            200,
            json={
                "headers": {},
                "success": True,
                "model": True,
                "httpStatusCode": 200,
            },
        )

    client = Alibaba1688Client(
        "123456",
        "secret",
        "token",
        httpx.Client(transport=httpx.MockTransport(handler)),
        timestamp_ms=lambda: 1700000000000,
    )

    assert client.save_custom_services([1084305610578], [5769363]) is True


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


def test_get_freight_templates_uses_logistics_namespace_and_filters() -> None:
    """运费模板必须调物流命名空间并传官方筛选参数。"""

    def handler(request: httpx.Request) -> httpx.Response:
        """校验物流接口路径与表单参数后返回一个模板。"""
        assert request.url.path.endswith(
            "/param2/1/com.alibaba.logistics/alibaba.logistics.freightTemplate.getList/123456"
        )
        form = parse_qs(request.content.decode("utf-8"))
        assert form["webSite"] == ["1688"]
        assert form["categoryId"] == ["1829"]
        assert form["addressId"] == ["32358509"]
        return httpx.Response(200, json={"freightTemplates": [{"id": 9, "name": "义乌模板"}]})

    client = Alibaba1688Client(
        "123456",
        "secret",
        "token",
        httpx.Client(transport=httpx.MockTransport(handler)),
        timestamp_ms=lambda: 1700000000000,
    )

    assert client.get_freight_templates(1829, 32358509) == [{"id": 9, "name": "义乌模板"}]


def test_list_send_goods_addresses_uses_logistics_namespace() -> None:
    """发货地址列表必须调用物流命名空间且不发送不存在的应用级参数。"""

    def handler(request: httpx.Request) -> httpx.Response:
        """校验官方接口路径，并返回包含隐私字段的原始地址。"""
        assert request.url.path.endswith(
            "/param2/1/com.alibaba.logistics/alibaba.logistics.mySendGoodsAddress.list.get/123456"
        )
        form = parse_qs(request.content.decode("utf-8"))
        assert set(form) == {
            "access_token",
            "_aop_timestamp",
            "_aop_signature",
        }
        return httpx.Response(
            200,
            json={
                "result": [
                    {
                        "id": 5523650,
                        "fullAddress": "浙江省^^^金华市^^^义乌市^^^义乌市",
                        "isDefault": False,
                        "mobile": "18657278398",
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

    assert client.list_send_goods_addresses() == [
        {
            "id": 5523650,
            "fullAddress": "浙江省^^^金华市^^^义乌市^^^义乌市",
            "isDefault": False,
            "mobile": "18657278398",
        }
    ]


def test_list_my_freight_templates_sends_official_optional_flags() -> None:
    """模板详情查询必须传模板 ID、子模板和费率开关。"""

    def handler(request: httpx.Request) -> httpx.Response:
        """校验官方接口路径和三个应用级参数。"""
        assert request.url.path.endswith(
            "/param2/1/com.alibaba.logistics/alibaba.logistics.myFreightTemplate.list.get/123456"
        )
        form = parse_qs(request.content.decode("utf-8"))
        assert form["templateId"] == ["11864709"]
        assert form["querySubTemplate"] == ["true"]
        assert form["queryRate"] == ["false"]
        assert form["_aop_signature"] == [
            generate_signature(
                request.url.path.removeprefix("/openapi/"),
                {key: values[0] for key, values in form.items()},
                "secret",
            )
        ]
        return httpx.Response(
            200,
            json={
                "result": [
                    {
                        "id": 11864709,
                        "name": "test168",
                        "status": 1,
                        "fromAreaCode": "420802",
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

    assert client.list_my_freight_templates(
        11864709,
        query_sub_template=True,
        query_rate=False,
    ) == [
        {
            "id": 11864709,
            "name": "test168",
            "status": 1,
            "fromAreaCode": "420802",
        }
    ]


def test_query_async_info_signs_form_and_decodes_object_result() -> None:
    """验证异步子属性查询发送 optType 与 JSON 编码的 dataJson，并解码对象 result。"""

    def handler(request: httpx.Request) -> httpx.Response:
        """检查异步查询表单并返回对象形式的 result。"""
        assert request.url.path.endswith(
            "/param2/1/com.alibaba.product/product.asyncQueryInfo.getInfo/123456"
        )
        form = parse_qs(request.content.decode("utf-8"))
        assert form["optType"] == ["cbuRender"]
        assert json.loads(form["dataJson"][0]) == {
            "data": {"catProp": {"p-2176": {"value": 4363356}}}
        }
        return httpx.Response(
            200,
            json={"result": {"data": {"catProp": {"fields": {"dataSource": []}}}}},
        )

    client = Alibaba1688Client(
        "123456",
        "secret",
        "token",
        httpx.Client(transport=httpx.MockTransport(handler)),
        timestamp_ms=lambda: 1700000000000,
    )

    result = client.query_async_info(
        "cbuRender",
        {"data": {"catProp": {"p-2176": {"value": 4363356}}}},
    )

    assert result == {"data": {"catProp": {"fields": {"dataSource": []}}}}


def test_query_async_info_decodes_string_result_json() -> None:
    """验证异步查询返回字符串 result 时会被再次解析为对象。"""

    def handler(request: httpx.Request) -> httpx.Response:
        """返回字符串编码的 result 负载。"""
        return httpx.Response(
            200,
            json={"result": json.dumps({"data": {"catProp": {"fields": {"dataSource": []}}}})},
        )

    client = Alibaba1688Client(
        "123456",
        "secret",
        "token",
        httpx.Client(transport=httpx.MockTransport(handler)),
        timestamp_ms=lambda: 1700000000000,
    )

    result = client.query_async_info("cbuRender", {"data": {}})

    assert result == {"data": {"catProp": {"fields": {"dataSource": []}}}}


def test_query_async_info_exposes_top_level_business_code() -> None:
    """异步查询失败时保留平台 bizCode，避免退化为未知错误。"""

    client = Alibaba1688Client(
        "123456",
        "secret",
        "token",
        httpx.Client(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(
                    200,
                    json={"bizCode": "ASY_QUERY_OPTTYPE_NOT_VALID", "success": False},
                )
            )
        ),
        timestamp_ms=lambda: 1700000000000,
    )

    with pytest.raises(AlibabaApiError, match="ASY_QUERY_OPTTYPE_NOT_VALID"):
        client.query_async_info("cbuRender", {"data": {}})


def test_query_pts_tags_parses_groups_and_independent_services() -> None:
    """买家保障查询必须解码分组与独立服务，并保留 subCategoryId/offerId 参数。"""

    def handler(request: httpx.Request) -> httpx.Response:
        """校验产品命名空间路径与业务参数后返回一份完整响应。"""
        assert request.url.path.endswith(
            "/param2/1/com.alibaba.product/alibaba.product.ptsTag.query/123456"
        )
        form = parse_qs(request.content.decode("utf-8"))
        assert form["subCategoryId"] == ["1829"]
        assert form["offerId"] == ["592445920122"]
        return httpx.Response(
            200,
            json={
                "success": True,
                "result": {
                    "ptsTagModels": [
                        {
                            "serviceCode": "whbp",
                            "serviceName": "无货必赔",
                            "status": "CLOSE",
                            "required": False,
                        }
                    ],
                    "ptsTagGroups": [
                        {
                            "groupServiceCode": "FHBZ",
                            "groupName": "发货服务",
                            "required": True,
                            "isMulti": False,
                            "tagMode": "step",
                            "tagModels": [
                                {
                                    "serviceCode": "ssbxsfh",
                                    "serviceName": "48小时发货",
                                    "status": "OPEN",
                                }
                            ],
                        }
                    ],
                },
            },
        )

    client = Alibaba1688Client(
        "123456",
        "secret",
        "token",
        httpx.Client(transport=httpx.MockTransport(handler)),
        timestamp_ms=lambda: 1700000000000,
    )

    result = client.query_pts_tags(1829, 592445920122)

    assert result.pts_tag_models[0].service_code == "whbp"
    assert result.pts_tag_models[0].status == "CLOSE"
    assert result.pts_tag_groups[0].group_service_code == "FHBZ"
    assert result.pts_tag_groups[0].required is True
    assert result.pts_tag_groups[0].tag_models[0].service_code == "ssbxsfh"


def test_query_pts_tags_raises_on_business_failure() -> None:
    """买家保障查询业务失败必须转换为领域异常，不能静默返回空结果。"""

    def handler(request: httpx.Request) -> httpx.Response:
        """返回官方文档描述的业务失败信封。"""
        return httpx.Response(
            200,
            json={"success": False, "code": "PARAM_INVALID", "message": "invalid aliId"},
        )

    client = Alibaba1688Client(
        "123456",
        "secret",
        "token",
        httpx.Client(transport=httpx.MockTransport(handler)),
        timestamp_ms=lambda: 1700000000000,
    )

    with pytest.raises(AlibabaApiError):
        client.query_pts_tags(1829)


def test_upload_video_by_url_uses_multimedia_namespace() -> None:
    """按 URL 上传视频必须调用视频中心命名空间并回传 videoId。"""

    def handler(request: httpx.Request) -> httpx.Response:
        """校验视频中心上传接口路径与 fileUrl 参数。"""
        assert request.url.path.endswith(
            "/param2/1/com.alibaba.multimedia/alibaba.video.videocenter.upload/123456"
        )
        form = parse_qs(request.content.decode("utf-8"))
        assert form["fileUrl"] == ["https://example.com/main.mp4"]
        assert form["fileName"] == ["main.mp4"]
        return httpx.Response(200, json={"result": {"videoId": 88888}})

    client = Alibaba1688Client(
        "123456",
        "secret",
        "token",
        httpx.Client(transport=httpx.MockTransport(handler)),
        timestamp_ms=lambda: 1700000000000,
    )

    video_id = client.upload_video("main.mp4", file_url="https://example.com/main.mp4")

    assert video_id == 88888


def test_upload_video_by_file_data_sends_multipart() -> None:
    """按本地字节上传视频必须走 multipart 且不能同时提供 fileUrl。"""

    def handler(request: httpx.Request) -> httpx.Response:
        """校验请求内容是 multipart 且包含视频字节。"""
        assert b'name="fileData"' in request.content
        assert b"video-bytes" in request.content
        return httpx.Response(200, json={"result": {"videoId": 77}})

    client = Alibaba1688Client(
        "123456",
        "secret",
        "token",
        httpx.Client(transport=httpx.MockTransport(handler)),
        timestamp_ms=lambda: 1700000000000,
    )

    video_id = client.upload_video("main.mp4", file_data=b"video-bytes")

    assert video_id == 77


def test_upload_video_rejects_both_sources() -> None:
    """同时提供 file_url 和 file_data 必须明确拒绝，避免歧义请求。"""
    client = Alibaba1688Client(
        "123456",
        "secret",
        "token",
        httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={}))),
    )

    with pytest.raises(AlibabaResponseError):
        client.upload_video("main.mp4", file_url="https://example.com/a.mp4", file_data=b"x")


def test_upload_video_http_error_preserves_safe_response_detail() -> None:
    """视频接口 5xx 必须保留安全响应正文，且错误中不能泄露 access_token。"""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            500,
            text='{"errorCode":"VIDEO_BUSY","errorMsg":"transcoder busy"}',
            headers={"x-log-id": "log-123"},
        )

    client = Alibaba1688Client(
        "123456",
        "secret",
        "sensitive-token",
        httpx.Client(transport=httpx.MockTransport(handler)),
        timestamp_ms=lambda: 1700000000000,
    )

    with pytest.raises(AlibabaApiError) as exc_info:
        client.upload_video("main.mp4", file_data=b"video-bytes")

    message = str(exc_info.value)
    assert "VIDEO_BUSY" in message
    assert "transcoder busy" in message
    assert "log-123" in message
    assert "sensitive-token" not in message


def test_get_video_parses_transcoding_result() -> None:
    """视频查询必须解析地址、时长等字段，供就绪判断使用。"""

    def handler(request: httpx.Request) -> httpx.Response:
        """校验请求路径并返回一个已转码完成的视频。"""
        assert request.url.path.endswith(
            "/param2/1/com.alibaba.multimedia/alibaba.video.videocenter.get/123456"
        )
        return httpx.Response(
            200,
            json={
                "result": {
                    "videoId": 88888,
                    "address": "https://cdn.example.com/88888.mp4",
                    "name": "main",
                    "timeLength": 12,
                    "videoType": "mp4",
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

    result = client.get_video(88888)

    assert result.is_ready is True
    assert result.address == "https://cdn.example.com/88888.mp4"


def test_attach_video_sends_correct_params_and_returns_true() -> None:
    """attach_video 必须携带 productId/location/videoId 并在 result=true 时返回 True。"""

    def handler(request: httpx.Request) -> httpx.Response:
        """校验视频中心 attach 接口路径与表单参数。"""
        assert request.url.path.endswith(
            "/param2/1/com.alibaba.multimedia/alibaba.video.videocenter.attach/123456"
        )
        form = parse_qs(request.content.decode("utf-8"))
        assert form["productId"] == ["123456"]
        assert form["location"] == ["detailVideo"]
        assert form["videoId"] == ["987654"]
        return httpx.Response(200, json={"success": True, "result": True})

    client = Alibaba1688Client(
        "123456",
        "secret",
        "token",
        httpx.Client(transport=httpx.MockTransport(handler)),
        timestamp_ms=lambda: 1700000000000,
    )

    result = client.attach_video("123456", 987654, "detailVideo")

    assert result is True


def test_attach_video_returns_false_on_business_failure() -> None:
    """1688 返回 result=false 时必须返回 False 而不是抛异常。"""

    def handler(request: httpx.Request) -> httpx.Response:
        """返回官方文档示例的业务失败响应。"""
        return httpx.Response(200, json={"success": True, "result": False})

    client = Alibaba1688Client(
        "123456",
        "secret",
        "token",
        httpx.Client(transport=httpx.MockTransport(handler)),
        timestamp_ms=lambda: 1700000000000,
    )

    result = client.attach_video("123456", 987654, "detailVideo")

    assert result is False
