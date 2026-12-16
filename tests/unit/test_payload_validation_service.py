"""验证最终发布参数在进入可发布状态前的本地安全校验。"""

from auto_listing.domain.payload import PublishPayload
from auto_listing.services.payload_validation_service import validate_payload
from auto_listing.domain.marketplace import NormalizedSchema, SchemaComponent


def test_optional_schema_enum_arrays_and_platform_title_length():
    """验证可选枚举数组和平台标题长度约束。"""
    schema = NormalizedSchema(
        category_id=1001, scene="popular", context_path="/popular",
        active_component_ids=["title", "options"], schema_hash="a" * 64,
        item_properties=[], sale_properties=[], components=[
            SchemaComponent(component_id="title", component_type="title", ui_type="input",
                label="标题", max_length=5),
            SchemaComponent(component_id="options", component_type="options", ui_type="select",
                label="可选项", required=False),
        ],
    )
    raw = {"data": {"options": {"fields": {"dataSource": [
        {"value": {"id": 1}}, {"value": "cotton"}, {"value": "red"},
    ]}}}}
    values = {"primaryPicture": {"imageList": [{"url": "img/ibank/main.jpg"}]},
        "title": "符合长度", "options": ["cotton", "red"]}
    payload = PublishPayload(cat_id=1001, scene="popular", data_body={"formValues": values})
    assert not validate_payload(payload, schema=schema, raw_schema=raw)
    values["title"] = "这个标题超过长度"
    values["options"] = [{"id": 2}]
    payload = PublishPayload(cat_id=1001, scene="popular", data_body={"formValues": values})
    assert {i.code for i in validate_payload(payload, schema=schema, raw_schema=raw)} == {
        "SCHEMA_MAX_LENGTH", "SCHEMA_OPTION_INVALID",
    }


def test_validate_payload_reports_missing_main_image_and_sensitive_value() -> None:
    """验证没有主图或嵌入凭证时会产生可定位的阻断问题。"""
    payload = PublishPayload(
        cat_id=1001,
        scene="popular",
        data_body={
            "formValues": {
                "primaryPicture": {"imageList": []},
                "title": "保温杯",
                "remark": "access_token=should-not-be-here",
            }
        },
    )

    issues = validate_payload(payload)

    assert {issue.code for issue in issues} == {"PRIMARY_IMAGE_REQUIRED", "SENSITIVE_VALUE"}


def test_validate_payload_rejects_mixed_or_invalid_quantity_pricing() -> None:
    """数量报价必须携带非空 skuTable，且价格阶梯必须合法。"""
    payload = PublishPayload(
        cat_id=1001,
        scene="cbu",
        data_body={
            "formValues": {
                "primaryPicture": {"imageList": [{"url": "img/ibank/main.jpg"}]},
                "quotationType": {"value": 2},
                "skuTable": [],
                "priceRange": [
                    {
                        "pricerange_beginAmount": 100,
                        "pricerange_price": "0.8000",
                    },
                    {
                        "pricerange_beginAmount": 1,
                        "pricerange_price": "0.9000",
                    },
                ],
                "totalSales": 10,
            }
        },
    )

    codes = {issue.code for issue in validate_payload(payload)}

    assert "QUANTITY_SKU_TABLE_REQUIRED" in codes
    assert "PRICE_RANGE_INVALID" in codes


def test_validate_payload_rejects_non_1688_image_urls() -> None:
    """最终主图、详情图和销售属性图必须来自 1688 正式相册。"""
    payload = PublishPayload(
        cat_id=1001,
        scene="cbu",
        data_body={
            "formValues": {
                "primaryPicture": {"imageList": [{"url": "https://example.com/main.jpg"}]},
                "description": {
                    "detailList": [
                        {"content": '<p><img src="https://example.com/detail.jpg" /></p>'}
                    ]
                },
                "saleProp": {
                    "p-1": [
                        {
                            "value": 1,
                            "text": "白色",
                            "imgUrl": "https://example.com/sku.jpg",
                        }
                    ]
                },
            }
        },
    )

    assert "IMAGE_URL_INVALID" in {issue.code for issue in validate_payload(payload)}


def test_validate_payload_rejects_uncontracted_scheduled_sale_shape() -> None:
    """安全校验拒绝把本地时间文本或 UI 文本直接写入定时开售字段。"""
    payload = PublishPayload(
        cat_id=1829,
        scene="popular",
        data_body={
            "formValues": {
                "primaryPicture": {"imageList": [{"url": "img/ibank/main.jpg"}]},
                "upshelfTime": {"value": 2, "text": "定时开售", "startTime": "06:00"},
            }
        },
    )
    schema = NormalizedSchema(
        category_id=1829,
        scene="popular",
        context_path="/popular",
        active_component_ids=["upshelfTime"],
        components=[
            SchemaComponent(
                component_id="upshelfTime",
                component_type="cbushelftime",
                ui_type="cbushelftime",
                label="上架时间",
                required=True,
                visible=True,
                readonly=False,
                rules={},
            )
        ],
        item_properties=[],
        sale_properties=[],
        schema_hash="a" * 64,
    )
    raw_schema = {
        "data": {
            "upshelfTime": {
                "fields": {
                    "uiType": "cbushelftime",
                    "value": {"value": 1, "extValue": None, "subText": None},
                    "dataSource": [
                        {"value": 1, "text": "立即上架"},
                        {"value": 2, "text": "定时开售"},
                    ],
                }
            }
        }
    }

    codes = {
        issue.code for issue in validate_payload(payload, schema=schema, raw_schema=raw_schema)
    }

    assert "SCHEDULED_SALE_CONTRACT_INVALID" in codes
