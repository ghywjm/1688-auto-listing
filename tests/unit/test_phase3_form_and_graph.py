import pytest

from auto_listing.services.jushuitan_fact_service import JushuitanFactService


def schema():
    def prop(name, label, options=None, **rules):
        return {"name": name, "propertyId": int(name[2:]), "label": label,
                "uiType": "select" if options else "input", "customizable": not bool(options),
                "dataSource": [{"value": i, "text": t} for i, t in enumerate(options or [], 1)], **rules}
    return {"global": {"systemParam": {"catIds": "1>2>3"}},
            "hierarchy": {"root": "root", "structure": {"root": ["catProp", "saleProp", "invReduce", "quotationType"]}},
            "data": {
                "catProp": {"fields": {"dataSource": [
                    prop("p-2176", "品牌", ["物岛", "同行品牌"]),
                    prop("p-446", "尺寸"), prop("p-3572", "重量"),
                    prop("p-10", "材质", ["棉", "塑料"], required=True),
                    prop("p-11", "功能", ["清洁", "除尘", "保暖"], maxItems=3),
                ]}},
                "saleProp": {"fields": {"dataSource": [prop("p-3216", "颜色", required=True, maxItems=100), prop("p-450", "尺码", maxItems=100)]}},
                "invReduce": {"fields": {"label": "库存扣减设置", "dataSource": [{"value": 2, "text": "支付时扣减"}]}},
                "quotationType": {"fields": {"dataSource": [{"value": 1, "text": "按产品规格报价"}, {"value": 2, "text": "按产品数量报价"}]}},
            }}


def facts():
    return JushuitanFactService().parse_product_facts("商品", {"datas": [
        {"sku_id": "A", "i_id": "P", "properties_value": "红色/M", "cost_price": 1, "sale_price": 2, "l": 2, "w": 3, "h": 4, "weight": 5},
        {"sku_id": "B", "i_id": "P", "properties_value": "蓝色/L", "cost_price": 1, "sale_price": 2, "l": 3, "w": 3, "h": 4, "weight": 6},
    ]})


def test_form_resolves_later_legal_peer_and_real_sale_dimensions():
    from auto_listing.services.attribute_form_resolver import AttributeFormResolver
    from auto_listing.services.peer_attribute_normalizer import PeerAttributeNormalizer
    evidence = PeerAttributeNormalizer().normalize({"products": [{"attributes": [
        {"name": "材质", "value": "不合法、棉"}, {"name": "功能", "value": "清洁、除尘、保暖"}, {"name": "尺寸", "value": "999"},
    ]}]})
    output = AttributeFormResolver().resolve(schema(), 3, "popular", facts(), evidence.candidates)
    assert output["cat_prop"]["p-10"]["text"] == "棉"
    assert output["cat_prop"]["p-2176"]["text"] == "物岛"
    assert output["cat_prop"]["p-446"]["text"] == ""
    assert output["cat_prop"]["p-3572"]["text"] == "6"
    assert len(output["cat_prop"]["p-11"]["value"]) == 2
    assert [x["text"] for x in output["sale_prop"]["p-3216"]["values"]] == ["红色", "蓝色"]
    assert output["sku_table"] == []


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
