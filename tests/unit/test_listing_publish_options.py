"""验证真实发布组件形状、同规格验真和详情图片顺序，全部使用隔离数据。"""
from html import unescape
import re

import httpx
from auto_listing.domain.draft import DraftImages, MeasurementPhotos
from auto_listing.domain.payload import ImageRole
from auto_listing.services.asset_service import build_upload_plan
from auto_listing.services.attribute_form_resolver import AttributeFormResolver
from auto_listing.services.payload_service import _build_description, _build_logistics_weight_values
from auto_listing.services.payload_validation_service import _validate_album_image_urls
from tests.unit.test_attribute_result_v2_assembler import _assemble


def test_live_component_contract_enables_supply_channel_and_measurement():
    """验证供货、渠道和实测验真组件的取值。"""
    fields = {
        "supplyType": {"uiType": "cbu_supply_type", "dataSource": [
            {"value": 1, "text": "现货"}, {"value": 2, "text": "定制"}], "value": [1]},
        "operateChannel": {"uiType": "cbu_operate_channel", "dataSource": [
            {"channelCode": "instant_retail", "channelName": "闪购"}], "value": {"selectedChannels": []}},
        "officialLogistics": {"uiType": "cbu_official_logistics", "value": {"measuredImageVerify": False}},
    }
    raw = {"data": {k: {"fields": v} for k, v in fields.items()},
           "hierarchy": {"root": "root", "structure": {"root": list(fields)}}}
    values = AttributeFormResolver().component_values(raw)
    assert values["supplyType"] == [1, 2]
    assert values["operateChannel"] == {"selectedChannels": ["cross_border"]}
    assert values["officialLogistics"]["measuredImageVerify"] is True
    fields["operateChannel"]["disabled"] = True
    assert "operateChannel" not in AttributeFormResolver().component_values(raw)


def test_measurement_album_upload_and_same_sku_requirement(tmp_path):
    """验证两张实测图必须属于同一规格。"""
    draft = _assemble()
    draft.measurement = MeasurementPhotos(
        sku_key=draft.skus[1].combination_key,
        weight="a" * 64 + ".jpg", dimensions="b" * 64 + ".png",
    )
    for path in draft.measurement.paths:
        dest = tmp_path / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"fixture image bytes")
    with httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, content=b"image", headers={"content-type": "image/jpeg"}))) as http:
        plan = build_upload_plan("TASK-1", DraftImages(), http, measurement=draft.measurement, local_root=tmp_path)
    evidence = [e for e in plan.entries if e.role is ImageRole.MEASUREMENT]
    assert [e.source_url for e in evidence] == list(draft.measurement.paths)
    urls = {p: "https://cbu01.alicdn.com/" + str(i) + ".jpg" for i, p in enumerate(draft.measurement.paths)}
    sales = {(name, value.text): value.value for name, prop in draft.sale_properties.items() for value in prop.values}
    form = _build_logistics_weight_values(draft, {}, sales, urls)
    rows = form["officialLogistics"]["skuInfo"]
    assert "weightMeasureImageUrl" not in rows[0]
    assert rows[1]["weightMeasureImageUrl"] == urls[draft.measurement.paths[0]]
    assert rows[1]["dimensionMeasureImageUrl"] == urls[draft.measurement.paths[1]]
    assert not _validate_album_image_urls(form)
    rows[0]["dimensionMeasureImageUrl"] = rows[1].pop("dimensionMeasureImageUrl")
    assert _validate_album_image_urls(form)[0].code == "MEASUREMENT_IMAGES_REQUIRED"


def test_new_detail_modules_keep_prefix_and_all_product_images():
    """验证新版详情模块保留店铺前缀图及全部商品图。"""
    draft = _assemble()
    urls = {url: "https://cbu01.alicdn.com/" + str(i) + ".jpg"
            for i, url in enumerate(draft.images.detail_images)}
    prefix = ("https://cbu01.alicdn.com/prefix1.jpg", "https://cbu01.alicdn.com/prefix2.jpg")
    result = _build_description(draft, urls, prefix, "official-id")
    expected = [*prefix, *urls.values()]
    assert re.findall(r'<img src="([^"]+)"', result["detailList"][0]["content"]) == expected
    carrier = result["advancedDetail"]["content"]
    modules = re.findall(r'<iframe srcdoc="([^"]+)"', carrier)
    assert len(modules) == len(expected)
    assert [re.search(r'src="([^"]+)"', unescape(m))[1] for m in modules] == expected
    assert _build_description(draft, urls)["detailList"][0]["content"].count("<img") == len(urls)


def test_cross_border_services_preserve_other_fields_during_async_visibility():
    """验证跨境服务异步显示时保留原有字段。"""
    fields = {
        "operateChannel": {"uiType": "cbu_operate_channel", "value": {"selectedChannels": []}},
        "crossBorderInfo": {"uiType": "cbu_cross_border_Info", "visible": False, "value": {
            "properties": [{"propertyId": 1}], "qualifications": [],
            "valueAddedService": {"isForeignLanguageInstructionAvailable": False},
        }},
    }
    raw = {"data": {k: {"fields": v} for k, v in fields.items()},
           "hierarchy": {"root": "root", "structure": {"root": list(fields)}}}
    value = AttributeFormResolver().component_values(raw)["crossBorderInfo"]
    assert value["properties"] == [{"propertyId": 1}]
    assert value["valueAddedService"] == {
        "isForeignLanguageInstructionAvailable": True,
        "isForeignLanguagePackageAvailable": True,
        "isFbaLabelAvailable": True, "isBoxMarkAvailable": True,
    }


def test_barcode_survives_facts_result_draft_preflight_and_final_mapping():
    """验证条码从商品事实保留到最终发布参数。"""
    from auto_listing.services.jushuitan_fact_service import JushuitanFactService
    from auto_listing.services.attribute_result_v2_assembler import _build_sku, build_preflight_data_body
    from auto_listing.services.payload_service import _build_sku_table, _resolve_sale_values
    from tests.unit.test_attribute_result_v2_assembler import _result
    facts = JushuitanFactService().parse_product_facts("测试商品", {"datas": [
        {"sku_id": "SKU-A", "sku_codes": "6901234567890,6901234567891"},
        {"sku_id": "SKU-B"},
    ]})
    assert [s.barcode for s in facts.skus] == ["6901234567890", ""]
    result = _result()
    result.sku_table[0].barcode = facts.skus[0].barcode
    draft = _assemble()
    draft.skus[0] = _build_sku(result.sku_table[0], draft.sale_properties, draft.pricing, result)
    assert build_preflight_data_body(draft, force_specification=True)["data"]["skuTable"][0]["sku_barcode"] == "6901234567890"
    rows = _build_sku_table(draft, _resolve_sale_values(draft))
    assert rows[0]["sku_barcode"] == "6901234567890"
    assert "sku_barcode" not in rows[1]


def test_custom_attribute_structure_preserved_in_preflight_and_final():
    """验证预检和最终参数保留自定义属性结构。"""
    from auto_listing.domain.draft import CustomProductAttribute
    from auto_listing.services.attribute_result_v2_assembler import build_preflight_data_body
    from auto_listing.services.payload_service import _build_category_properties
    from tests.unit.test_attribute_result_v2_assembler import _schema, _result
    draft = _assemble()
    assert draft.custom_attributes == []
    draft.custom_attributes = [CustomProductAttribute(propName="测试属性", text="人工测试值")]
    expected = [{"propName": "测试属性", "text": "人工测试值"}]
    assert build_preflight_data_body(draft)["data"]["catProp"]["custom"] == expected
    assert _build_category_properties(draft, _schema(_result()))["custom"] == expected


def test_customization_selects_available_service_and_leaves_empty_unconfigured():
    """验证候选可选及空列表跳过定制项。"""
    from tests.unit.test_attribute_capability_graph_real_workflow import dependencies
    from auto_listing.agent.attribute_capability_graph import query_customization_node
    from tests.unit.test_draft_assembly_workflow import _raw_schema
    deps = dependencies()
    state = {"current_schema": _raw_schema(), "category_id": 1031796}
    # Use a known three-level path matching this isolated category.
    state["current_schema"]["global"] = {"systemParam": {"catIds": "15>1556>1031796"}}
    result = query_customization_node(state, deps)
    assert result["customization"]["selections"] == [{"prop_id": 1, "value_ids": [2]}]
    deps.customization_gateway.query_custom_services.return_value = {
        "result": {"model": {"sellerCustomService": {"customServiceProps": []}}}}
    assert query_customization_node(state, deps)["customization"]["enabled"] is False


def test_core_selling_point_fits_platform_limit_without_cutting_words():
    """验证核心卖点按完整词组满足平台长度限制。"""
    from auto_listing.domain.draft import CustomProductAttribute
    from auto_listing.services.core_selling_point_service import with_core_selling_point
    attrs = with_core_selling_point([], ["柔软回弹", "趣味互动", "柔软回弹", "长" * 51])
    assert [(a.propName, a.text) for a in attrs] == [("核心卖点", "柔软回弹、趣味互动")]
    assert with_core_selling_point([], []) == []
    assert with_core_selling_point(attrs, ["更新内容"]) == attrs
    full = [CustomProductAttribute(propName=str(i), text="内容") for i in range(3)]
    assert with_core_selling_point(full, ["柔软回弹"]) == full
