import pytest

from auto_listing.services.jushuitan_fact_service import JushuitanFactService


def schema():
    def prop(name, label, options=None, **rules):
        return {
            "name": name,
            "propertyId": int(name[2:]),
            "label": label,
            "uiType": "select" if options else "input",
            "customizable": not bool(options),
            "dataSource": [{"value": i, "text": t} for i, t in enumerate(options or [], 1)],
            **rules,
        }

    return {
        "global": {"systemParam": {"catIds": "1>2>3"}},
        "hierarchy": {
            "root": "root",
            "structure": {"root": ["catProp", "saleProp", "invReduce", "quotationType"]},
        },
        "data": {
            "catProp": {
                "fields": {
                    "dataSource": [
                        prop("p-2176", "品牌", ["物岛", "同行品牌"]),
                        prop("p-446", "尺寸"),
                        prop("p-3572", "重量"),
                        prop("p-10", "材质", ["棉", "塑料"], required=True),
                        prop("p-11", "功能", ["清洁", "除尘", "保暖"], maxItems=3),
                    ]
                }
            },
            "saleProp": {
                "fields": {
                    "dataSource": [
                        prop("p-3216", "颜色", required=True, maxItems=100),
                        prop("p-450", "尺码", maxItems=100),
                    ]
                }
            },
            "invReduce": {
                "fields": {
                    "label": "库存扣减设置",
                    "dataSource": [{"value": 2, "text": "支付时扣减"}],
                }
            },
            "quotationType": {
                "fields": {
                    "dataSource": [
                        {"value": 1, "text": "按产品规格报价"},
                        {"value": 2, "text": "按产品数量报价"},
                    ]
                }
            },
        },
    }


def facts():
    return JushuitanFactService().parse_product_facts(
        "商品",
        {
            "datas": [
                {
                    "sku_id": "A",
                    "i_id": "P",
                    "properties_value": "红色/M",
                    "cost_price": 1,
                    "sale_price": 2,
                    "l": 2,
                    "w": 3,
                    "h": 4,
                    "weight": 5,
                },
                {
                    "sku_id": "B",
                    "i_id": "P",
                    "properties_value": "蓝色/L",
                    "cost_price": 1,
                    "sale_price": 2,
                    "l": 3,
                    "w": 3,
                    "h": 4,
                    "weight": 6,
                },
            ]
        },
    )


def test_form_resolves_later_legal_peer_and_real_sale_dimensions():
    from auto_listing.services.attribute_form_resolver import AttributeFormResolver
    from auto_listing.services.peer_attribute_normalizer import PeerAttributeNormalizer

    evidence = PeerAttributeNormalizer().normalize(
        {
            "products": [
                {
                    "attributes": [
                        {"name": "材质", "value": "不合法、棉"},
                        {"name": "功能", "value": "清洁、除尘、保暖"},
                        {"name": "尺寸", "value": "999"},
                    ]
                }
            ]
        }
    )
    output = AttributeFormResolver().resolve(schema(), 3, "popular", facts(), evidence.candidates)
    assert output["cat_prop"]["p-10"]["text"] == "棉"
    assert output["cat_prop"]["p-2176"]["text"] == "物岛"
    assert output["cat_prop"]["p-446"]["text"] == ""
    assert output["cat_prop"]["p-3572"]["text"] == "6"
    assert len(output["cat_prop"]["p-11"]["value"]) == 2
    assert [x["text"] for x in output["sale_prop"]["p-3216"]["values"]] == ["红色", "蓝色"]
    assert output["sku_table"] == []


def test_form_maps_peer_synonyms_to_official_schema_fields():
    """同行常用的“产品类型/材质”必须映射到 Schema 的产品类别/面料名称。"""
    from auto_listing.services.attribute_form_resolver import AttributeFormResolver
    from auto_listing.services.peer_attribute_normalizer import PeerAttributeNormalizer

    raw = schema()
    raw["data"]["catProp"]["fields"]["dataSource"].extend(
        [
            {
                "name": "p-364",
                "propertyId": 364,
                "label": "产品类别",
                "uiType": "select",
                "customizable": True,
                "dataSource": [{"value": 99, "text": "贝雷帽"}],
            },
            {
                "name": "p-100031521",
                "propertyId": 100031521,
                "label": "面料名称",
                "uiType": "select",
                "customizable": True,
                "dataSource": [{"value": 100, "text": "星空呢"}],
            },
            {
                "name": "p-7195",
                "propertyId": 7195,
                "label": "处理工艺",
                "uiType": "checkbox",
                "customizable": False,
                "dataSource": [{"value": 101, "text": "针织"}],
            },
        ]
    )
    evidence = PeerAttributeNormalizer().normalize(
        {
            "products": [
                {
                    "attributes": [
                        {"name": "产品类型", "value": "贝雷帽"},
                        {"name": "材质", "value": "星空呢"},
                        {"name": "功能", "value": "保暖"},
                        {"name": "处理工艺", "value": "针织"},
                    ]
                }
            ]
        }
    )

    form = AttributeFormResolver().resolve(raw, 3, "popular", facts(), evidence.candidates)

    assert form["cat_prop"]["p-364"]["text"] == "贝雷帽"
    assert form["cat_prop"]["p-100031521"]["text"] == "星空呢"
    assert form["cat_prop"]["p-11"]["text"] == "保暖"
    assert form["cat_prop"]["p-7195"]["text"] == "针织"


def test_ip_authorization_is_fixed_to_no_from_live_schema_option():
    """店铺策略必须把是否 IP 授权固定为“否”，并映射到实时官方值。"""
    from auto_listing.services.attribute_form_resolver import AttributeFormResolver

    raw = schema()
    raw["data"]["catProp"]["fields"]["dataSource"].append(
        {
            "name": "p-246192626",
            "propertyId": 246192626,
            "label": "是否IP授权",
            "uiType": "select",
            "fieldType": "enum",
            "dataSource": [
                {"value": 21958, "text": "是"},
                {"value": 21959, "text": "否"},
            ],
        }
    )

    form = AttributeFormResolver().resolve(raw, 3, "popular", facts(), [])

    assert form["cat_prop"]["p-246192626"]["text"] == "否"
    assert form["cat_prop"]["p-246192626"]["value"] == 21959


def test_style_keeps_all_unique_peer_values_allowed_by_live_schema():
    """风格应保留同行清洗后的全部去重值，不再人为截断为一个。"""
    from auto_listing.services.attribute_form_resolver import AttributeFormResolver
    from auto_listing.services.peer_attribute_normalizer import PeerAttributeNormalizer

    raw = schema()
    raw["data"]["catProp"]["fields"]["dataSource"].append(
        {
            "name": "p-18066441-401",
            "propertyId": 18066441,
            "label": "风格",
            "uiType": "checkbox",
            "fieldType": "enum",
            "dataSource": [
                {"value": 1, "text": "极简风"},
                {"value": 2, "text": "简约风"},
                {"value": 3, "text": "复古风"},
            ],
        }
    )
    peers = PeerAttributeNormalizer().normalize(
        {
            "products": [
                {"attributes": [{"name": "风格", "value": "极简风、简约风、复古风、极简风"}]}
            ]
        }
    )

    form = AttributeFormResolver().resolve(raw, 3, "popular", facts(), peers.candidates)

    result = form["cat_prop"]["p-18066441-401"]
    assert set(result["text"].split(",")) == {"极简风", "简约风", "复古风"}
    assert set(result["value"]) == {1, 2, 3}


def test_output_uses_only_real_skus_and_blocks_bad_cost():
    from auto_listing.services.attribute_form_resolver import AttributeFormResolver

    resolver = AttributeFormResolver()
    real = facts()
    form = resolver.resolve(schema(), 3, "popular", real, [])
    output = resolver.assemble_output(form, schema(), real, "测试类目")
    assert len(output.sku_table) == 2
    assert output.pricing_values.mode == "quantity"
    assert output.pricing_values.quantity_quotation.status == "pending_backend"
    assert all(s.stock == 57897 for s in output.sku_table)
    real.skus[0].cost_price = None
    with pytest.raises(ValueError, match="成本"):
        resolver.assemble_output(form, schema(), real, "测试类目")


def test_complete_purchase_prices_are_used_for_the_whole_sku_group():
    """采购价齐全时整组使用采购价判定报价，与成本价和基本售价无关。"""
    from decimal import Decimal
    from auto_listing.services.attribute_form_resolver import AttributeFormResolver

    resolver = AttributeFormResolver()
    real = facts()
    real.skus[0].purchase_price = Decimal("3.5")
    real.skus[0].cost_price = Decimal("8")
    real.skus[1].purchase_price = Decimal("3.5")
    real.skus[1].cost_price = Decimal("9")
    real.skus[0].sale_price = None
    real.skus[1].sale_price = None
    form = resolver.resolve(schema(), 3, "popular", real, [])
    output = resolver.assemble_output(form, schema(), real, "测试类目")
    assert output.pricing_values.mode == "quantity"
    assert [sku.cost_price for sku in output.sku_table] == [Decimal("3.5"), Decimal("3.5")]

    real.skus[1].purchase_price = Decimal("4.5")
    real.skus[0].sale_price = Decimal("2")
    real.skus[1].sale_price = Decimal("2")
    specification = resolver.assemble_output(form, schema(), real, "测试类目")
    assert specification.pricing_values.mode == "specification"
    assert [sku.cost_price for sku in specification.sku_table] == [
        Decimal("3.5"),
        Decimal("4.5"),
    ]


def test_incomplete_purchase_prices_fall_back_to_cost_as_a_whole_group():
    """采购价缺一项时整组使用一致成本价，可用数量价而不要求基本售价。"""
    from decimal import Decimal
    from auto_listing.services.attribute_form_resolver import AttributeFormResolver

    resolver = AttributeFormResolver()
    real = facts()
    real.skus[0].purchase_price = Decimal("6")
    real.skus[1].purchase_price = None
    real.skus[0].cost_price = Decimal("5.7")
    real.skus[1].cost_price = Decimal("5.7")
    real.skus[0].sale_price = None
    real.skus[1].sale_price = None
    form = resolver.resolve(schema(), 3, "popular", real, [])

    output = resolver.assemble_output(form, schema(), real, "测试类目")

    assert output.pricing_values.mode == "quantity"
    assert [sku.cost_price for sku in output.sku_table] == [Decimal("5.7"), Decimal("5.7")]
    assert all(sku.price is None and sku.publish_price is None for sku in output.sku_table)


def test_incomplete_purchase_prices_with_different_costs_use_specification_prices():
    """采购价不齐且成本价不同，按 SKU 基本售价走规格报价。"""
    from decimal import Decimal
    from auto_listing.services.attribute_form_resolver import AttributeFormResolver

    resolver = AttributeFormResolver()
    real = facts()
    real.skus[0].purchase_price = Decimal("6")
    real.skus[1].purchase_price = None
    real.skus[0].cost_price = Decimal("5.7")
    real.skus[1].cost_price = Decimal("5.8")
    form = resolver.resolve(schema(), 3, "popular", real, [])

    output = resolver.assemble_output(form, schema(), real, "测试类目")

    assert output.pricing_values.mode == "specification"
    assert [sku.cost_price for sku in output.sku_table] == [Decimal("5.7"), Decimal("5.8")]
    assert [sku.price for sku in output.sku_table] == [Decimal("2"), Decimal("2")]


def test_hidden_and_readonly_fields_and_disabled_options_never_filled():
    from auto_listing.services.attribute_form_resolver import AttributeFormResolver

    raw = schema()
    raw["data"]["catProp"]["fields"]["dataSource"][0]["readonly"] = True
    form = AttributeFormResolver().resolve(raw, 3, "popular", facts(), [])
    assert form["cat_prop"]["p-2176"]["value"] is None


def test_schema_default_send_address_is_preserved_for_payload():
    """实时 Schema 的默认发货地址应进入属性结果，供发布前 Payload 使用。"""
    from auto_listing.services.attribute_form_resolver import AttributeFormResolver

    raw = schema()
    raw["hierarchy"]["structure"]["root"].append("cbuSendAddress")
    raw["data"]["cbuSendAddress"] = {
        "type": "cbu_send_address",
        "fields": {
            "uiType": "cbu_send_address",
            "label": "发货地址",
            "required": True,
            "dataSource": [{"value": 34061084, "text": "浙江省 金华市 义乌市"}],
            "value": {"value": 34061084},
        },
    }

    resolver = AttributeFormResolver()
    form = resolver.resolve(raw, 3, "popular", facts(), [])
    output = resolver.assemble_output(form, raw, facts(), "测试类目")

    assert output.component_values["cbuSendAddress"] == {"value": 34061084}


def test_sales_unit_uses_product_fact_or_task_policy_without_global_default():
    """销售单位来自真实资料或本任务确认，缺失时继续报告待补。"""
    from auto_listing.services.attribute_form_resolver import AttributeFormResolver
    from auto_listing.services.listing_policy import load_listing_policy

    raw = schema()
    raw["hierarchy"]["structure"]["root"].append("cbuUnit")
    raw["data"]["cbuUnit"] = {"fields": {"label": "计量单位", "required": True}}
    real = facts()
    resolver = AttributeFormResolver()
    form = resolver.resolve(raw, 3, "popular", real, [])
    assert "cbuUnit" not in resolver.assemble_output(form, raw, real, "测试类目").component_values

    parsed = JushuitanFactService().parse_product_facts(
        "商品", {"datas": [{"sku_id": "A", "unit": "套"}]}
    )
    assert parsed.attributes["计量单位"] == "套"
    real.attributes["计量单位"] = parsed.attributes["计量单位"]
    assert resolver.assemble_output(form, raw, real, "测试类目").component_values["cbuUnit"] == {
        "unit": "套"
    }

    policy = load_listing_policy()
    policy["component_values"]["cbuUnit"] = {"label": "计量单位", "unit": "个"}
    manual = AttributeFormResolver(policy)
    assert manual.assemble_output(form, raw, real, "测试类目").component_values["cbuUnit"] == {
        "unit": "个"
    }
    assert "cbuUnit" not in load_listing_policy()["component_values"]
