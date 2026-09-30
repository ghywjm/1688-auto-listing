"""验证内部商品草稿到 1688 新版商品发布参数的映射。"""

from datetime import UTC, datetime
from decimal import Decimal

from auto_listing.domain.draft import (
    DraftAttribute,
    DraftCategory,
    DraftImages,
    DraftPricing,
    DraftPricingMode,
    DraftSaleProperty,
    DraftSaleValue,
    DraftSku,
    ProductDraft,
)
from auto_listing.domain.customization import CustomizationDraft, CustomizationSelection
from auto_listing.domain.marketplace import NormalizedSchema, SchemaOption
from auto_listing.domain.operations import QuantityPriceRange
from auto_listing.domain.payload import (
    ImageRole,
    UploadPlan,
    UploadPlanEntry,
    UploadedImageReference,
)
from auto_listing.services.payload_service import (
    _build_dynamic_components,
    build_publish_payload,
)


def test_build_payload_maps_uploaded_main_detail_and_sku_images() -> None:
    """验证相册主图、详情图和 SKU 图按各自 1688 字段写入发布参数。"""
    now = datetime.now(UTC)
    draft = ProductDraft(
        job_id="JOB-1",
        category=DraftCategory(
            category_id=1001, name="杯子", scene="popular", schema_hash="a" * 64
        ),
        selected_title="不锈钢保温杯",
        attributes={
            "p-1": DraftAttribute(
                name="p-1",
                property_id=1,
                label="材质",
                ui_type="select",
                field_type="string",
                required=True,
                value="steel",
                text="不锈钢",
            )
        },
        sale_properties={
            "p-2": DraftSaleProperty(
                name="p-2",
                property_id=2,
                label="颜色",
                required=True,
                support_img=True,
                values=[
                    DraftSaleValue(value="white", text="白色", image_url="https://source/sku.jpg")
                ],
            )
        },
        skus=[
            DraftSku(
                combination_key='p-2="white"',
                sale_values={"p-2": "white"},
                price="20.00",
                stock=10,
                sku_code="CUP-W",
            )
        ],
        images=DraftImages(
            image_urls_id=["1", "1", "1"],
            main_images=["https://source/main.jpg"],
            detail_images=["https://source/detail.jpg"],
            sku_images=["https://source/sku.jpg"],
        ),
        confirmed=True,
        created_at=now,
        updated_at=now,
    )
    schema = NormalizedSchema(
        category_id=1001,
        scene="popular",
        context_path="/popular",
        active_component_ids=[],
        components=[],
        item_properties=[],
        sale_properties=[],
        schema_hash="a" * 64,
    )
    plan = UploadPlan(
        job_id="JOB-1",
        entries=[
            UploadPlanEntry(
                role=ImageRole.MAIN,
                position=0,
                source_url="https://source/main.jpg",
                sha256="a" * 64,
                size_bytes=1,
                media_type="image/jpeg",
            ),
            UploadPlanEntry(
                role=ImageRole.DETAIL,
                position=0,
                source_url="https://source/detail.jpg",
                sha256="b" * 64,
                size_bytes=1,
                media_type="image/jpeg",
            ),
            UploadPlanEntry(
                role=ImageRole.SKU,
                position=0,
                source_url="https://source/sku.jpg",
                sha256="c" * 64,
                size_bytes=1,
                media_type="image/jpeg",
            ),
        ],
    )
    references = {
        "a" * 64: UploadedImageReference(
            sha256="a" * 64, image_id="1", image_url="img/ibank/main.jpg"
        ),
        "b" * 64: UploadedImageReference(
            sha256="b" * 64, image_id="2", image_url="img/ibank/detail.jpg"
        ),
        "c" * 64: UploadedImageReference(
            sha256="c" * 64, image_id="3", image_url="img/ibank/sku.jpg"
        ),
    }

    payload = build_publish_payload(draft, schema, plan, references)

    form_values = payload.data_body["formValues"]
    assert form_values["primaryPicture"]["imageList"] == [{"url": "img/ibank/main.jpg"}]
    assert form_values["description"]["detailList"][0]["content"] == (
        '<p><img src="https://cbu01.alicdn.com/img/ibank/detail.jpg" /></p>'
    )
    assert form_values["saleProp"]["p-2"][0]["imgUrl"] == "img/ibank/sku.jpg"
    assert form_values["saleProp"]["p-2"][0]["value"] == -1
    assert form_values["saleProp"]["p-2"][0]["custom"] is True
    assert form_values["skuTable"][0]["sku_props"][0]["value"] == -1
    assert "priceRange" not in form_values
    assert payload.data_body["global"]["systemParam"]["catId"] == 1001


def test_build_payload_merges_multiple_detail_images_into_single_canvas() -> None:
    """验证多张详情图合并进同一个 detailList 条目，而非各占一个 tab。"""
    now = datetime.now(UTC)
    draft = ProductDraft(
        job_id="JOB-1B",
        category=DraftCategory(
            category_id=1001, name="杯子", scene="popular", schema_hash="a" * 64
        ),
        selected_title="不锈钢保温杯",
        images=DraftImages(
            image_urls_id=["1", "1", "1"],
            main_images=["https://source/main.jpg"],
            detail_images=["https://source/detail1.jpg", "https://source/detail2.jpg"],
            sku_images=[],
        ),
        confirmed=True,
        created_at=now,
        updated_at=now,
    )
    schema = NormalizedSchema(
        category_id=1001,
        scene="popular",
        context_path="/popular",
        active_component_ids=[],
        components=[],
        item_properties=[],
        sale_properties=[],
        schema_hash="a" * 64,
    )
    plan = UploadPlan(
        job_id="JOB-1B",
        entries=[
            UploadPlanEntry(
                role=ImageRole.MAIN,
                position=0,
                source_url="https://source/main.jpg",
                sha256="a" * 64,
                size_bytes=1,
                media_type="image/jpeg",
            ),
            UploadPlanEntry(
                role=ImageRole.DETAIL,
                position=0,
                source_url="https://source/detail1.jpg",
                sha256="b" * 64,
                size_bytes=1,
                media_type="image/jpeg",
            ),
            UploadPlanEntry(
                role=ImageRole.DETAIL,
                position=1,
                source_url="https://source/detail2.jpg",
                sha256="c" * 64,
                size_bytes=1,
                media_type="image/jpeg",
            ),
        ],
    )
    references = {
        "a" * 64: UploadedImageReference(
            sha256="a" * 64, image_id="1", image_url="img/ibank/main.jpg"
        ),
        "b" * 64: UploadedImageReference(
            sha256="b" * 64, image_id="2", image_url="img/ibank/detail1.jpg"
        ),
        "c" * 64: UploadedImageReference(
            sha256="c" * 64, image_id="3", image_url="img/ibank/detail2.jpg"
        ),
    }

    payload = build_publish_payload(draft, schema, plan, references)

    detail_list = payload.data_body["formValues"]["description"]["detailList"]
    assert len(detail_list) == 1
    assert detail_list[0]["content"] == (
        '<p><img src="https://cbu01.alicdn.com/img/ibank/detail1.jpg" /></p>'
        '<p><img src="https://cbu01.alicdn.com/img/ibank/detail2.jpg" /></p>'
    )


def test_build_payload_submits_buyer_protection_service_codes_as_sps_code() -> None:
    """买家保障服务码必须以 spsCode 数组形式写入 formValues.buyerProtection。"""
    now = datetime.now(UTC)
    draft = ProductDraft(
        job_id="JOB-1C",
        category=DraftCategory(
            category_id=1001, name="杯子", scene="popular", schema_hash="a" * 64
        ),
        selected_title="不锈钢保温杯",
        images=DraftImages(
            image_urls_id=["1", "0", "0"],
            main_images=["https://source/main.jpg"],
        ),
        confirmed=True,
        created_at=now,
        updated_at=now,
    )
    schema = NormalizedSchema(
        category_id=1001,
        scene="popular",
        context_path="/popular",
        active_component_ids=[],
        components=[],
        item_properties=[],
        sale_properties=[],
        schema_hash="a" * 64,
    )
    plan = UploadPlan(
        job_id="JOB-1C",
        entries=[
            UploadPlanEntry(
                role=ImageRole.MAIN,
                position=0,
                source_url="https://source/main.jpg",
                sha256="a" * 64,
                size_bytes=1,
                media_type="image/jpeg",
            ),
        ],
    )
    references = {
        "a" * 64: UploadedImageReference(
            sha256="a" * 64, image_id="1", image_url="img/ibank/main.jpg"
        ),
    }

    payload = build_publish_payload(
        draft, schema, plan, references, buyer_protection_service_codes=["czbz", "psbj"]
    )

    assert payload.data_body["formValues"]["buyerProtection"] == {"spsCode": ["czbz", "psbj"]}


def test_build_payload_defers_custom_delivery_schedule_until_after_publish() -> None:
    """创建商品时只提交完整服务码，定制发货阶梯由发布后编辑统一。"""
    now = datetime.now(UTC)
    draft = ProductDraft(
        job_id="JOB-CUSTOM-DELIVERY",
        category=DraftCategory(
            category_id=1829, name="成人帽", scene="popular", schema_hash="a" * 64
        ),
        selected_title="贝雷帽",
        images=DraftImages(
            image_urls_id=["1", "0", "0"],
            main_images=["https://source/main.jpg"],
        ),
        customization=CustomizationDraft(
            enabled=True,
            snapshot_id="custom-snapshot",
            selections=[CustomizationSelection(prop_id=1, value_ids=[6257640])],
        ),
        confirmed=True,
        created_at=now,
        updated_at=now,
    )
    schema = NormalizedSchema(
        category_id=1829,
        scene="popular",
        context_path="/popular",
        active_component_ids=[],
        components=[],
        item_properties=[],
        sale_properties=[],
        schema_hash="a" * 64,
    )
    plan = UploadPlan(
        job_id=draft.job_id,
        entries=[
            UploadPlanEntry(
                role=ImageRole.MAIN,
                position=0,
                source_url="https://source/main.jpg",
                sha256="a" * 64,
                size_bytes=1,
                media_type="image/jpeg",
            )
        ],
    )
    references = {
        "a" * 64: UploadedImageReference(
            sha256="a" * 64, image_id="1", image_url="img/ibank/main.jpg"
        )
    }

    payload = build_publish_payload(
        draft,
        schema,
        plan,
        references,
        buyer_protection_service_codes=["ssbxsfh", "qtbh"],
        custom_delivery_service_code="ssbxsfh",
    )

    buyer_protection = payload.data_body["formValues"]["buyerProtection"]
    assert buyer_protection["spsCode"] == ["ssbxsfh", "qtbh"]
    assert "selectedServices" not in buyer_protection


def test_build_payload_omits_buyer_protection_when_no_codes_selected() -> None:
    """未选定任何买家保障服务时，不能提交空 buyerProtection 字段。"""
    now = datetime.now(UTC)
    draft = ProductDraft(
        job_id="JOB-1D",
        category=DraftCategory(
            category_id=1001, name="杯子", scene="popular", schema_hash="a" * 64
        ),
        selected_title="不锈钢保温杯",
        images=DraftImages(
            image_urls_id=["1", "0", "0"],
            main_images=["https://source/main.jpg"],
        ),
        confirmed=True,
        created_at=now,
        updated_at=now,
    )
    schema = NormalizedSchema(
        category_id=1001,
        scene="popular",
        context_path="/popular",
        active_component_ids=[],
        components=[],
        item_properties=[],
        sale_properties=[],
        schema_hash="a" * 64,
    )
    plan = UploadPlan(
        job_id="JOB-1D",
        entries=[
            UploadPlanEntry(
                role=ImageRole.MAIN,
                position=0,
                source_url="https://source/main.jpg",
                sha256="a" * 64,
                size_bytes=1,
                media_type="image/jpeg",
            ),
        ],
    )
    references = {
        "a" * 64: UploadedImageReference(
            sha256="a" * 64, image_id="1", image_url="img/ibank/main.jpg"
        ),
    }

    payload = build_publish_payload(draft, schema, plan, references)

    assert "buyerProtection" not in payload.data_body["formValues"]


def test_build_payload_submits_primary_video_when_main_video_id_provided() -> None:
    """主图视频 ID 就位时必须写入 formValues.primaryVideo。"""
    now = datetime.now(UTC)
    draft = ProductDraft(
        job_id="JOB-1E",
        category=DraftCategory(
            category_id=1001, name="杯子", scene="popular", schema_hash="a" * 64
        ),
        selected_title="不锈钢保温杯",
        images=DraftImages(
            image_urls_id=["1", "0", "0"],
            main_images=["https://source/main.jpg"],
        ),
        confirmed=True,
        created_at=now,
        updated_at=now,
    )
    schema = NormalizedSchema(
        category_id=1001,
        scene="popular",
        context_path="/popular",
        active_component_ids=[],
        components=[],
        item_properties=[],
        sale_properties=[],
        schema_hash="a" * 64,
    )
    plan = UploadPlan(
        job_id="JOB-1E",
        entries=[
            UploadPlanEntry(
                role=ImageRole.MAIN,
                position=0,
                source_url="https://source/main.jpg",
                sha256="a" * 64,
                size_bytes=1,
                media_type="image/jpeg",
            ),
        ],
    )
    references = {
        "a" * 64: UploadedImageReference(
            sha256="a" * 64, image_id="1", image_url="img/ibank/main.jpg"
        ),
    }

    payload = build_publish_payload(draft, schema, plan, references, main_video_id=88888)

    assert payload.data_body["formValues"]["primaryVideo"] == {
        "mainVideoId": "88888",
        "introVideoId": "",
    }


def test_build_payload_omits_primary_video_when_main_video_id_absent() -> None:
    """未提供视频 ID 时不能提交空的 primaryVideo 字段。"""
    now = datetime.now(UTC)
    draft = ProductDraft(
        job_id="JOB-1F",
        category=DraftCategory(
            category_id=1001, name="杯子", scene="popular", schema_hash="a" * 64
        ),
        selected_title="不锈钢保温杯",
        images=DraftImages(
            image_urls_id=["1", "0", "0"],
            main_images=["https://source/main.jpg"],
        ),
        confirmed=True,
        created_at=now,
        updated_at=now,
    )
    schema = NormalizedSchema(
        category_id=1001,
        scene="popular",
        context_path="/popular",
        active_component_ids=[],
        components=[],
        item_properties=[],
        sale_properties=[],
        schema_hash="a" * 64,
    )
    plan = UploadPlan(
        job_id="JOB-1F",
        entries=[
            UploadPlanEntry(
                role=ImageRole.MAIN,
                position=0,
                source_url="https://source/main.jpg",
                sha256="a" * 64,
                size_bytes=1,
                media_type="image/jpeg",
            ),
        ],
    )
    references = {
        "a" * 64: UploadedImageReference(
            sha256="a" * 64, image_id="1", image_url="img/ibank/main.jpg"
        ),
    }

    payload = build_publish_payload(draft, schema, plan, references)

    assert "primaryVideo" not in payload.data_body["formValues"]


def test_build_payload_submits_intro_video_when_intro_video_id_provided() -> None:
    """介绍视频 ID 就位时必须写入 formValues.primaryVideo.introVideoId。"""
    now = datetime.now(UTC)
    draft = ProductDraft(
        job_id="JOB-1G",
        category=DraftCategory(
            category_id=1001, name="杯子", scene="popular", schema_hash="a" * 64
        ),
        selected_title="不锈钢保温杯",
        images=DraftImages(
            image_urls_id=["1", "0", "0"],
            main_images=["https://source/main.jpg"],
        ),
        confirmed=True,
        created_at=now,
        updated_at=now,
    )
    schema = NormalizedSchema(
        category_id=1001,
        scene="popular",
        context_path="/popular",
        active_component_ids=[],
        components=[],
        item_properties=[],
        sale_properties=[],
        schema_hash="a" * 64,
    )
    plan = UploadPlan(
        job_id="JOB-1G",
        entries=[
            UploadPlanEntry(
                role=ImageRole.MAIN,
                position=0,
                source_url="https://source/main.jpg",
                sha256="a" * 64,
                size_bytes=1,
                media_type="image/jpeg",
            ),
        ],
    )
    references = {
        "a" * 64: UploadedImageReference(
            sha256="a" * 64, image_id="1", image_url="img/ibank/main.jpg"
        ),
    }

    payload = build_publish_payload(draft, schema, plan, references, intro_video_id=99999)

    assert payload.data_body["formValues"]["primaryVideo"] == {
        "mainVideoId": "",
        "introVideoId": "99999",
    }


def test_build_payload_submits_both_main_and_intro_video_ids() -> None:
    """主图视频和介绍视频 ID 都提供时必须同时写入 primaryVideo。"""
    now = datetime.now(UTC)
    draft = ProductDraft(
        job_id="JOB-1H",
        category=DraftCategory(
            category_id=1001, name="杯子", scene="popular", schema_hash="a" * 64
        ),
        selected_title="不锈钢保温杯",
        images=DraftImages(
            image_urls_id=["1", "0", "0"],
            main_images=["https://source/main.jpg"],
        ),
        confirmed=True,
        created_at=now,
        updated_at=now,
    )
    schema = NormalizedSchema(
        category_id=1001,
        scene="popular",
        context_path="/popular",
        active_component_ids=[],
        components=[],
        item_properties=[],
        sale_properties=[],
        schema_hash="a" * 64,
    )
    plan = UploadPlan(
        job_id="JOB-1H",
        entries=[
            UploadPlanEntry(
                role=ImageRole.MAIN,
                position=0,
                source_url="https://source/main.jpg",
                sha256="a" * 64,
                size_bytes=1,
                media_type="image/jpeg",
            ),
        ],
    )
    references = {
        "a" * 64: UploadedImageReference(
            sha256="a" * 64, image_id="1", image_url="img/ibank/main.jpg"
        ),
    }

    payload = build_publish_payload(
        draft, schema, plan, references, main_video_id=88888, intro_video_id=99999
    )

    assert payload.data_body["formValues"]["primaryVideo"] == {
        "mainVideoId": "88888",
        "introVideoId": "99999",
    }


def test_build_payload_maps_live_schema_terms_and_checkbox_values() -> None:
    """验证交易/物流中文填写项按实时 Schema 转成发布接口字段。"""
    now = datetime.now(UTC)
    draft = ProductDraft(
        job_id="JOB-2",
        category=DraftCategory(
            category_id=1829,
            name="成人帽",
            scene="popular",
            schema_hash="b" * 64,
        ),
        selected_title="遮阳帽",
        attributes={
            "p-1141": DraftAttribute(
                name="p-1141",
                property_id=1141,
                label="功能",
                ui_type="checkbox",
                field_type="enum",
                required=True,
                options=[
                    SchemaOption(value=9206874, text="遮阳"),
                    SchemaOption(value=137928, text="透气"),
                ],
                value="9206874,137928",
                text="遮阳,透气",
            )
        },
        sale_properties={},
        skus=[],
        images=DraftImages(
            image_urls_id=["1", "1", "1"],
            main_images=["https://source/main.jpg"],
            detail_images=["https://source/detail.jpg"],
            sku_images=[],
        ),
        trade={
            "网上订购": "支持",
            "计量单位": "顶",
            "报价方式": "按产品数量报价",
            "库存扣减设置": "支付时扣减",
            "最小起订量": "1",
            "上架时间": "立即上架",
        },
        logistics={
            "发货地址": "浙江省 金华市 义乌市",
            "运费": "普通产品代发包邮",
        },
        pricing=DraftPricing(
            mode=DraftPricingMode.QUANTITY,
            quantity_ranges=[
                QuantityPriceRange(
                    begin_amount=1,
                    unit_price=Decimal("10.0000"),
                )
            ],
            total_sales=0,
        ),
        confirmed=True,
        created_at=now,
        updated_at=now,
    )
    schema = NormalizedSchema(
        category_id=1829,
        scene="popular",
        context_path="/popular",
        active_component_ids=[
            "title",
            "catProp",
            "onlineTrade",
            "cbuUnit",
            "quotationType",
            "invReduce",
            "beginAmount",
            "upshelfTime",
            "cbuSendAddress",
            "freight",
            "supplyType",
            "officialLogistics",
        ],
        components=[],
        item_properties=[],
        sale_properties=[],
        schema_hash="b" * 64,
    )
    raw_schema = {
        "data": {
            "onlineTrade": {
                "fields": {
                    "label": "网上订购",
                    "dataSource": [{"value": 17410, "text": "支持"}],
                }
            },
            "cbuUnit": {
                "fields": {
                    "uiType": "cbu_unit",
                    "label": "计量单位",
                    "value": {"unit": "顶"},
                }
            },
            "quotationType": {
                "fields": {
                    "label": "报价方式",
                    "dataSource": [{"value": 2, "text": "按产品数量报价"}],
                }
            },
            "invReduce": {
                "fields": {
                    "label": "库存扣减设置",
                    "dataSource": [{"value": "2", "text": "支付时扣减"}],
                }
            },
            "beginAmount": {"fields": {"uiType": "cbu_begin_amount", "label": "最小起订量"}},
            "upshelfTime": {
                "fields": {
                    "label": "上架时间",
                    "value": {"value": 1, "extValue": None, "subText": None},
                    "dataSource": [{"value": 1, "text": "立即上架"}],
                }
            },
            "cbuSendAddress": {
                "fields": {
                    "label": "发货地址",
                    "value": {"value": 32358509},
                    "dataSource": [
                        {
                            "value": 32358509,
                            "text": "浙江省 金华市 义乌市 廿三里街道 春潮路5号2栋2楼",
                        }
                    ],
                }
            },
            "freight": {
                "fields": {
                    "uiType": "cbu_freight",
                    "label": "运费",
                    "value": {"freightType": "T", "freightId": None},
                    "dataSource": [{"value": 9988, "text": "普通产品代发包邮"}],
                }
            },
            "supplyType": {
                "fields": {
                    "label": "供货方式",
                    "dataSource": [{"value": 1, "text": "现货"}],
                }
            },
            "officialLogistics": {
                "fields": {
                    "label": "件重尺",
                    "value": {"showLogisticsCategory": "item"},
                }
            },
        }
    }
    plan = UploadPlan(
        job_id="JOB-2",
        entries=[
            UploadPlanEntry(
                role=ImageRole.MAIN,
                position=0,
                source_url="https://source/main.jpg",
                sha256="a" * 64,
                size_bytes=1,
                media_type="image/jpeg",
            ),
            UploadPlanEntry(
                role=ImageRole.DETAIL,
                position=0,
                source_url="https://source/detail.jpg",
                sha256="b" * 64,
                size_bytes=1,
                media_type="image/jpeg",
            ),
        ],
    )
    references = {
        "a" * 64: UploadedImageReference(
            sha256="a" * 64,
            image_id="1",
            image_url="img/ibank/main.jpg",
        ),
        "b" * 64: UploadedImageReference(
            sha256="b" * 64,
            image_id="2",
            image_url="img/ibank/detail.jpg",
        ),
    }

    payload = build_publish_payload(draft, schema, plan, references, raw_schema)

    form_values = payload.data_body["formValues"]
    assert form_values["catProp"]["p-1141"] == [
        {"value": 9206874, "text": "遮阳"},
        {"value": 137928, "text": "透气"},
    ]
    assert form_values["catProp"]["custom"] == []
    assert form_values["catProp"]["spuId"] is None
    assert form_values["onlineTrade"] == {"value": 17410}
    assert form_values["cbuUnit"] == {"unit": "顶"}
    assert form_values["quotationType"] == {"value": 2}
    assert form_values["invReduce"] == {"value": "2"}
    assert form_values["beginAmount"] == 1
    assert form_values["upshelfTime"] == {"value": 1, "extValue": None, "subText": None}
    assert form_values["cbuSendAddress"] == {"value": 32358509}
    assert form_values["freight"] == {"freightType": "T", "freightId": 9988}
    assert "supplyType" not in form_values
    assert "officialLogistics" not in form_values
    assert "weight" not in form_values
    assert "网上订购" not in form_values
    assert "发货地址" not in form_values


def test_dynamic_components_skip_ui_only_and_empty_components() -> None:
    """getSubSchema 只能收到有值的真实业务组件，不能混入页面 UI 状态。"""
    now = datetime.now(UTC)
    draft = ProductDraft(
        job_id="JOB-UI",
        category=DraftCategory(
            category_id=1829, name="成人帽", scene="popular", schema_hash="c" * 64
        ),
        selected_title="遮阳帽",
        trade={"供货方式": "现货", "错误提示": "", "您选择的类目": {"id": 1829}},
        confirmed=True,
        created_at=now,
        updated_at=now,
    )
    schema = NormalizedSchema(
        category_id=1829,
        scene="popular",
        context_path="/popular",
        active_component_ids=[
            "supplyType",
            "globalMessage",
            "catNamer",
            "buyerProtection",
        ],
        components=[],
        item_properties=[],
        sale_properties=[],
        schema_hash="c" * 64,
    )
    raw_schema = {
        "data": {
            "supplyType": {
                "fields": {
                    "label": "供货方式",
                    "dataSource": [{"value": 1, "text": "现货"}],
                }
            },
            "globalMessage": {"fields": {"label": "错误提示", "uiType": "cbu_message"}},
            "catNamer": {"fields": {"label": "您选择的类目", "uiType": "cbu_cat_namer"}},
            "buyerProtection": {"fields": {"label": "买家保障", "uiType": "cbu_buyer_protection"}},
        }
    }

    assert _build_dynamic_components(draft, schema, raw_schema) == {"supplyType": {"value": 1}}


def test_dynamic_components_use_verified_scheduled_sale_shape() -> None:
    """最终发布参数的定时开售字段只提交实时 Schema 已证实的 value。"""
    now = datetime.now(UTC)
    draft = ProductDraft(
        job_id="JOB-SCHEDULE",
        category=DraftCategory(
            category_id=1829, name="成人帽", scene="popular", schema_hash="d" * 64
        ),
        selected_title="贝雷帽",
        trade={"upshelfTime": {"value": 2, "text": "定时开售"}},
        images=DraftImages(main_images=["https://source/main.jpg"]),
        confirmed=True,
        created_at=now,
        updated_at=now,
    )
    schema = NormalizedSchema(
        category_id=1829,
        scene="popular",
        context_path="/popular",
        active_component_ids=["upshelfTime"],
        components=[],
        item_properties=[],
        sale_properties=[],
        schema_hash="d" * 64,
    )
    raw_schema = {
        "data": {
            "upshelfTime": {
                "fields": {
                    "uiType": "cbushelftime",
                    "label": "上架时间",
                    "value": {"value": 1, "extValue": None, "subText": None},
                    "dataSource": [
                        {"value": 1, "text": "立即上架"},
                        {"value": 2, "text": "定时开售"},
                    ],
                }
            }
        }
    }

    assert _build_dynamic_components(draft, schema, raw_schema) == {
        "upshelfTime": {"value": 2}
    }


def test_build_dynamic_components_formats_cbucheckbox_as_array_for_multiple() -> None:
    """cbucheckbox multiple=true 应提交数组，不是 {value:...} 对象。"""
    from datetime import UTC, datetime

    now = datetime.now(UTC)
    from auto_listing.domain.draft import DraftCategory, DraftImages, ProductDraft
    from auto_listing.domain.marketplace import NormalizedSchema

    draft = ProductDraft(
        job_id="JOB-CB",
        category=DraftCategory(
            category_id=1001, name="帽子", scene="popular", schema_hash="a" * 64
        ),
        selected_title="帽",
        trade={"mixBatch": {"value": 17026}},
        images=DraftImages(
            image_urls_id=["1", "0", "0"],
            main_images=["https://source/main.jpg"],
        ),
        confirmed=True,
        created_at=now,
        updated_at=now,
    )
    schema = NormalizedSchema(
        category_id=1001,
        scene="popular",
        context_path="/popular",
        active_component_ids=["mixBatch"],
        components=[],
        item_properties=[],
        sale_properties=[],
        schema_hash="a" * 64,
    )
    raw_schema = {
        "data": {
            "mixBatch": {
                "fields": {
                    "uiType": "cbucheckbox",
                    "label": "混批",
                    "multiple": True,
                    "dataSource": [{"value": 17026, "text": "支持混批"}],
                }
            }
        }
    }

    result = _build_dynamic_components(draft, schema, raw_schema)
    assert result["mixBatch"] == [{"value": 17026, "text": "支持混批"}]


def test_build_dynamic_components_formats_cbucheckbox_scalar_for_single() -> None:
    """cbucheckbox multiple=false 应提交单值，不是数组。"""
    from datetime import UTC, datetime

    now = datetime.now(UTC)
    from auto_listing.domain.draft import DraftCategory, DraftImages, ProductDraft
    from auto_listing.domain.marketplace import NormalizedSchema

    draft = ProductDraft(
        job_id="JOB-CB2",
        category=DraftCategory(
            category_id=1001, name="帽子", scene="popular", schema_hash="a" * 64
        ),
        selected_title="帽",
        trade={"privacy": {"value": 18626}},
        images=DraftImages(
            image_urls_id=["1", "0", "0"],
            main_images=["https://source/main.jpg"],
        ),
        confirmed=True,
        created_at=now,
        updated_at=now,
    )
    schema = NormalizedSchema(
        category_id=1001,
        scene="popular",
        context_path="/popular",
        active_component_ids=["privacy"],
        components=[],
        item_properties=[],
        sale_properties=[],
        schema_hash="a" * 64,
    )
    raw_schema = {
        "data": {
            "privacy": {
                "fields": {
                    "uiType": "cbucheckbox",
                    "label": "私密商品",
                    "multiple": False,
                    "dataSource": [
                        {"value": 18626, "text": "图片私密"},
                        {"value": 18690, "text": "价格私密"},
                    ],
                }
            }
        }
    }

    result = _build_dynamic_components(draft, schema, raw_schema)
    assert result["privacy"] == {"value": 18626, "text": "图片私密"}


def test_quantity_payload_uses_price_range_and_per_sku_packaged_measurements() -> None:
    """数量报价模式下同时生成 skuTable 和 priceRange，模拟 1688 后台操作流程。"""
    from tests.unit.test_attribute_result_v2_assembler import (
        _assemble,
        _result,
        _schema,
    )

    draft = _assemble()
    second = draft.skus[1].model_copy(
        update={
            "weight_g": 35,
            "length_cm": 12,
            "width_cm": 2,
            "height_cm": 1.8,
        }
    )
    draft = draft.model_copy(update={"skus": [draft.skus[0], second, *draft.skus[2:]]})
    urls = [
        *draft.images.main_images,
        *draft.images.detail_images,
        *draft.images.sku_images,
    ]
    roles = [
        *([ImageRole.MAIN] * len(draft.images.main_images)),
        *([ImageRole.DETAIL] * len(draft.images.detail_images)),
        *([ImageRole.SKU] * len(draft.images.sku_images)),
    ]
    entries = [
        UploadPlanEntry(
            role=role,
            position=index,
            source_url=url,
            sha256=f"{index + 1:064x}",
            size_bytes=1,
            media_type="image/jpeg",
        )
        for index, (url, role) in enumerate(zip(urls, roles, strict=True))
    ]
    references = {
        entry.sha256: UploadedImageReference(
            sha256=entry.sha256,
            image_id=str(index),
            image_url=f"img/ibank/{index}.jpg",
        )
        for index, entry in enumerate(entries, start=1)
    }

    payload = build_publish_payload(
        draft,
        _schema(_result()),
        UploadPlan(job_id=draft.job_id, entries=entries),
        references,
    )

    form = payload.data_body["formValues"]
    assert "skuTable" in form
    assert form["quotationType"] == {"value": 2}
    assert form["priceRange"] == [
        {"pricerange_beginAmount": 1, "pricerange_price": "0.9000"},
        {"pricerange_beginAmount": 100, "pricerange_price": "0.8200"},
    ]
    assert form["totalSales"] == 4000
    sku_info = form["officialLogistics"]["skuInfo"]
    assert sku_info[0]["weight"] == 27
    assert sku_info[0]["length"] == 10.7
    assert sku_info[1]["weight"] == 35
    assert sku_info[1]["length"] == 12
    assert form["weight"] == 0.035
    assert form["volume"] == {"length": 12, "width": 2, "height": 1.8}


def test_build_payload_formats_style_multi_select_as_object_array() -> None:
    """风格这类普通 checkbox 多选必须提交对象数组，而不是数组值对象。"""
    now = datetime.now(UTC)
    draft = ProductDraft(
        job_id="JOB-STYLE",
        category=DraftCategory(
            category_id=1829,
            name="成人帽",
            scene="popular",
            schema_hash="c" * 64,
        ),
        selected_title="贝雷帽",
        attributes={
            "p-18066441-401": DraftAttribute(
                name="p-18066441-401",
                property_id=18066441,
                label="风格",
                ui_type="checkbox",
                field_type="enum",
                required=False,
                options=[
                    SchemaOption(value=30835905, text="极简风"),
                    SchemaOption(value=14806733, text="简约风"),
                ],
                value="30835905,14806733",
                text="极简风,简约风",
            )
        },
        images=DraftImages(
            image_urls_id=["1"],
            main_images=["https://source/main.jpg"],
            detail_images=[],
            sku_images=[],
        ),
        confirmed=True,
        created_at=now,
        updated_at=now,
    )
    schema = NormalizedSchema(
        category_id=1829,
        scene="popular",
        context_path="/popular",
        active_component_ids=[],
        components=[],
        item_properties=[],
        sale_properties=[],
        schema_hash="c" * 64,
    )
    plan = UploadPlan(
        job_id="JOB-STYLE",
        entries=[
            UploadPlanEntry(
                role=ImageRole.MAIN,
                position=0,
                source_url="https://source/main.jpg",
                sha256="d" * 64,
                size_bytes=1,
                media_type="image/jpeg",
            )
        ],
    )
    references = {
        "d" * 64: UploadedImageReference(
            sha256="d" * 64, image_id="1", image_url="img/ibank/main.jpg"
        )
    }

    payload = build_publish_payload(draft, schema, plan, references)

    assert payload.data_body["formValues"]["catProp"]["p-18066441-401"] == [
        {"value": 30835905, "text": "极简风"},
        {"value": 14806733, "text": "简约风"},
    ]
