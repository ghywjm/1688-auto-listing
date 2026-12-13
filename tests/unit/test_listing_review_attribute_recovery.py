"""属性候选应回收运营数量报价并保留已经确认的人工资料。"""

from decimal import Decimal
from unittest.mock import Mock

import pytest
from openpyxl import Workbook, load_workbook

from auto_listing.domain.draft import DraftCategory, DraftImages, DraftPricing, DraftSku
from auto_listing.domain.marketplace import CategorySelection
from auto_listing.services.attribute_form_resolver import AttributeFormResolver
from auto_listing.services.jushuitan_fact_service import JushuitanFactService
from auto_listing.services.operations_workbook_service import LOGISTICS_COLUMNS, PRICING_COLUMNS
from tests.unit import test_listing_review_service as review_fixtures
from tests.unit.test_phase3_form_and_graph import schema

service = review_fixtures.service


def attribute_candidate():
    """构造包含真实款式编码和采购事实的属性候选。"""
    raw_schema = schema()
    facts = JushuitanFactService().parse_product_facts(
        "捏捏乐-香蕉",
        {
            "datas": [
                {
                    "sku_id": "NNL-001",
                    "i_id": "捏捏乐",
                    "properties_value": "香蕉",
                    "purchase_price": "3.5",
                    "weight": 58,
                    "l": 15,
                    "w": 6,
                    "h": 6,
                }
            ]
        },
    )
    resolver = AttributeFormResolver()
    form = resolver.resolve(raw_schema, 3, "popular", facts, [])
    output = resolver.assemble_output(form, raw_schema, facts, "测试类目")
    return {
        "output": output.model_dump(mode="json"),
        "partial_artifacts": {
            "current_schema": raw_schema,
            "selected_category": {"category_id": 3, "name": "测试类目", "scene": "popular"},
        },
    }


def operations_workbook(path, style_code, freight_template=None):
    """生成指定款式的物流模板和阶梯报价工作簿。"""
    workbook = Workbook()
    logistics = workbook.active
    logistics.title = "logistics_profiles"
    logistics.append(LOGISTICS_COLUMNS)
    if freight_template:
        logistics.append((style_code, freight_template))
    pricing = workbook.create_sheet("pricing_rules")
    pricing.append(PRICING_COLUMNS)
    for quantity, price in [(1, "4.03"), (500, "3.94"), (2000, "3.86")]:
        pricing.append((style_code, quantity, price))
    workbook.save(path)
    workbook.close()
    return path


@pytest.mark.parametrize("keep_schema,keep_quotation", [(True, True), (False, True), (True, False)])
def test_collect_quantity_prices_by_real_style_without_using_purchase_price(
    service, tmp_path, keep_schema, keep_quotation
):
    """数量报价按真实款式匹配工作簿，且不使用采购价。"""
    service.operations_workbook = operations_workbook(tmp_path / "operations.xlsx", "捏捏乐")
    candidate = attribute_candidate()
    if not keep_schema:
        candidate["partial_artifacts"] = {}
    if not keep_quotation:
        candidate["output"]["pricing_values"]["quotation_type"] = None

    service.capture({"task_id": "recover", "attribute_result": candidate}, force=True)
    review = service.get("recover")

    assert review.product.pricing.mode == "quantity"
    assert [item.begin_amount for item in review.product.pricing.quantity_ranges] == [1, 500, 2000]
    assert [item.unit_price for item in review.product.pricing.quantity_ranges] == [
        Decimal("4.03"),
        Decimal("3.94"),
        Decimal("3.86"),
    ]
    assert review.product.pricing.matched_rule_id.startswith("AUTO-")
    assert review.sources["pricing"] == "operations"
    assert review.product.pricing.total_sales == 57897
    sku = review.product.skus[0]
    assert sku.price is None
    assert sku.style_code == "捏捏乐"
    assert sku.weight_g == Decimal("58")
    assert "operations" not in review.failures
    assert not [issue for issue in review.issues if issue.field == "pricing"]


def test_missing_real_style_keeps_quantity_mode_and_reports_missing_operations(service, tmp_path):
    """缺少真实款式配置时保留数量报价并报告阻塞原因。"""
    service.operations_workbook = operations_workbook(tmp_path / "operations.xlsx", "捏捏乐-香蕉")

    service.capture({"task_id": "recover", "attribute_result": attribute_candidate()}, force=True)
    review = service.get("recover")

    assert review.product.pricing.mode == "quantity"
    assert review.product.pricing.quantity_ranges == []
    assert review.product.skus[0].price is None
    assert review.failures["operations"] == "数量报价缺少款式“捏捏乐”的运营阶梯配置"
    assert any("数量报价必须包含至少一档价格" in issue.message for issue in review.issues)
    assert not any("规格报价" in issue.message for issue in review.issues)


@pytest.mark.parametrize("mode", ["quantity", "specification"])
def test_manual_valid_pricing_clears_only_obsolete_operations_failure(service, tmp_path, mode):
    """有效的人工报价只清除过期运营错误，不影响其他失败项。"""
    service.operations_workbook = operations_workbook(tmp_path / "operations.xlsx", "不匹配款式")
    service.capture({"task_id": "recover", "attribute_result": attribute_candidate()}, force=True)
    review = service.get("recover")
    review.product.skus[0].price = "8.8"
    review.failures["images"] = "图片待处理"
    service._write(review)

    review = service.save("recover", review.revision, {"selected_title": "人工标题"})
    assert "operations" in review.failures
    review = service.save(
        "recover",
        review.revision,
        {
            "pricing": {
                "mode": "quantity",
                "quantity_ranges": [
                    {"begin_amount": 1, "unit_price": "4.03"},
                    {"begin_amount": 500, "unit_price": "4.50"},
                ],
            }
        },
    )
    assert "operations" in review.failures
    assert any(issue.field == "pricing" for issue in review.issues)

    pricing = {"mode": mode, "quantity_ranges": []}
    if mode == "quantity":
        pricing["quantity_ranges"] = [{"begin_amount": 1, "unit_price": "4.03"}]
    review = service.save("recover", review.revision, {"pricing": pricing})

    assert "operations" not in review.failures
    assert review.failures["images"] == "图片待处理"
    assert not any(issue.field == "pricing" for issue in review.issues)


@pytest.mark.parametrize(
    "manual_pricing,manual_logistics", [(False, False), (True, False), (False, True), (True, True)]
)
def test_assemble_reads_operations_and_preserves_manual_blocks(
    service, tmp_path, manual_pricing, manual_logistics
):
    """组装时加载运营配置，同时保留人工锁定的报价与物流。"""
    service.operations_workbook = operations_workbook(
        tmp_path / "operations.xlsx",
        "捏捏乐",
        "不存在的模板" if manual_logistics else "3.8运费模板",
    )
    if manual_pricing:
        workbook = load_workbook(service.operations_workbook)
        workbook["pricing_rules"]["C3"] = "99"
        workbook.save(service.operations_workbook)
        workbook.close()
    raw = {
        "data": {
            "title": {"type": "title", "fields": {"label": "标题", "uiType": "input"}},
            "freight": {"fields": {"value": {"freightType": "T", "fromAreaCode": "330782"}}},
        },
        "hierarchy": {"root": "title", "structure": {"title": []}},
    }
    category = Mock()
    category.get_schema_for_category.return_value = (
        CategorySelection(category_id=3, name="测试类目", scene="popular"),
        raw,
    )
    category.get_sub_schema.return_value = {"data": {}}
    category.gateway.get_freight_templates.return_value = [{"id": 404235286, "name": "3.8运费模板"}]
    service.category_service = category
    review = service._load("recover")
    review.collection_complete = True
    review.product.category = DraftCategory(
        category_id=3, name="测试类目", scene="popular", schema_hash="old"
    )
    review.product.selected_title = "人工标题"
    review.product.images = DraftImages(main_images=["https://example.test/main.png"])
    review.product.skus = [
        DraftSku(
            combination_key="NNL-001",
            sale_values={},
            sku_id="NNL-001",
            style_code="捏捏乐",
            stock=100,
        )
    ]
    review.product.pricing = DraftPricing(mode="quantity", total_sales=100)
    review.product.trade = {"cbuSendAddress": {"value": 34061084}}
    review.failures["operations"] = "旧的数量报价缺少配置"
    if manual_pricing:
        review.manual_fields.append("pricing")
        review.product.pricing = DraftPricing(
            mode="quantity",
            total_sales=100,
            quantity_ranges=[{"begin_amount": 10, "unit_price": "8.8"}],
        )
    if manual_logistics:
        review.manual_fields.append("logistics")
        review.product.logistics = {"freight": {"freightType": "T", "freightId": 777}}
    service._write(review)

    assembled = service.assemble("recover", review.revision)

    assert assembled.assembled_revision == assembled.revision, assembled.model_dump_json()
    assert assembled.product.pricing.quantity_ranges[0].begin_amount == (
        10 if manual_pricing else 1
    )
    assert assembled.product.pricing.quantity_ranges[0].unit_price == Decimal(
        "8.8" if manual_pricing else "4.03"
    )
    assert assembled.product.logistics["freight"]["freightId"] == (
        777 if manual_logistics else 404235286
    )
    if manual_logistics:
        assert assembled.product.logistics == {"freight": {"freightType": "T", "freightId": 777}}
        category.gateway.get_freight_templates.assert_not_called()
    else:
        assert assembled.product.logistics["freight"]["freightType"] == "T"
        assert assembled.product.logistics["freight"]["fromAreaCode"] == "330782"
        category.gateway.get_freight_templates.assert_called_once_with(3, 34061084)
    if not (manual_pricing and manual_logistics):
        assert "operations" not in assembled.failures


@pytest.mark.parametrize(
    "configured_style,template,error",
    [
        ("捏捏乐-香蕉", "3.8运费模板", "数量报价缺少款式“捏捏乐”的运营阶梯配置"),
        ("捏捏乐", "不存在的模板", '运费模板"不存在的模板"未在账号中找到'),
    ],
)
def test_assemble_reports_exact_missing_operations_without_guessing(
    service, tmp_path, configured_style, template, error
):
    """组装遇到配置缺失时返回明确错误，不猜测相似条目。"""
    service.operations_workbook = operations_workbook(
        tmp_path / "operations.xlsx", configured_style, template
    )
    category = Mock()
    category.get_schema_for_category.return_value = (
        CategorySelection(category_id=3, name="测试类目", scene="popular"),
        schema(),
    )
    category.gateway.get_freight_templates.return_value = [{"id": 404235286, "name": "3.8运费模板"}]
    service.category_service = category
    service.capture({"task_id": "recover", "attribute_result": attribute_candidate()}, force=True)
    review = service.get("recover")

    result = service.assemble("recover", review.revision)

    assert error in result.failures["preparation"]
    assert result.assembled_revision is None
    assert result.product.skus[0].style_code == "捏捏乐"


def test_adopting_attributes_keeps_sku_image_binding_and_manual_fields(service, tmp_path):
    """采纳属性候选后保留人工 SKU 图片绑定和其他锁定字段。"""
    service.operations_workbook = operations_workbook(tmp_path / "operations.xlsx", "捏捏乐")
    review = service._load("recover")
    review.product.skus = [
        DraftSku(
            combination_key="NNL-001",
            sale_values={"p-3216": "香蕉"},
            sku_id="NNL-001",
            sku_code="NNL-001",
            stock=57897,
            image_url="https://example.test/banana.png",
        )
    ]
    review.product.images.sku_images = ["https://example.test/banana.png"]
    review.product.images.sku_image_bindings = {"NNL-001": "https://example.test/banana.png"}
    review.product.trade = {"cbuUnit": "个"}
    review.manual_fields = ["skus", "images", "trade"]
    review.sources = {"skus": "manual_image_binding", "trade": "manual"}
    review.pending_candidates = ["attributes"]
    review.candidates["attributes"] = attribute_candidate()
    service._write(review)

    adopted = service.adopt_capability("recover", review.revision, "attributes")

    sku = adopted.product.skus[0]
    assert sku.combination_key == "NNL-001"
    assert sku.image_url == "https://example.test/banana.png"
    assert sku.style_code == "捏捏乐"
    assert sku.weight_g == Decimal("58")
    assert sku.sale_values == {"p-3216": "香蕉", "p-450": "均码"}
    assert adopted.product.images.sku_image_bindings == {"NNL-001": sku.image_url}
    assert adopted.product.trade == {"cbuUnit": "个"}
    assert adopted.product.pricing.mode == "quantity"
    assert adopted.product.pricing.quantity_ranges
    assert "pricing" not in adopted.manual_fields
    assert adopted.sources["pricing"] == "operations"


@pytest.mark.parametrize("legacy_candidate_source", [False, True])
def test_adopted_operations_pricing_refreshes_at_assembly(
    service, tmp_path, legacy_candidate_source
):
    """采纳的运营报价在组装时按当前工作簿版本刷新。"""
    service.operations_workbook = operations_workbook(
        tmp_path / "operations.xlsx", "捏捏乐", "3.8运费模板"
    )
    candidate = attribute_candidate()
    candidate["output"]["cat_prop"]["p-10"].update(value=2, text="塑料")
    raw = candidate["partial_artifacts"]["current_schema"]
    category = Mock()
    category.get_schema_for_category.return_value = (
        CategorySelection(category_id=3, name="测试类目", scene="popular"),
        raw,
    )
    category.get_sub_schema.return_value = {"data": {}}
    category.gateway.get_freight_templates.return_value = [{"id": 404235286, "name": "3.8运费模板"}]
    service.category_service = category
    review = service._load("recover")
    review.collection_complete = True
    review.product.selected_title = "人工标题"
    review.product.images = DraftImages(main_images=["https://example.test/main.png"])
    review.pending_candidates = ["attributes"]
    review.candidates["attributes"] = candidate
    service._write(review)

    adopted = service.adopt_capability("recover", review.revision, "attributes")
    old_version = adopted.product.pricing.rule_version
    if legacy_candidate_source:
        adopted.manual_fields.append("pricing")
        adopted.sources["pricing"] = "manual_candidate"
        service._write(adopted)
    workbook = load_workbook(service.operations_workbook)
    workbook["pricing_rules"]["C2"] = "4.13"
    workbook.save(service.operations_workbook)
    workbook.close()

    assembled = service.assemble("recover", adopted.revision)

    assert assembled.assembled_revision == assembled.revision, assembled.model_dump_json()
    assert assembled.product.pricing.quantity_ranges[0].unit_price == Decimal("4.13")
    assert assembled.product.pricing.rule_version != old_version
    assert "pricing" not in assembled.manual_fields
    assert assembled.sources["pricing"] == "operations"


def test_manual_price_edit_keeps_automatic_rule_id_without_becoming_automatic(service, tmp_path):
    """人工改价保留规则标识，但来源仍标记为人工。"""
    service.operations_workbook = operations_workbook(tmp_path / "operations.xlsx", "捏捏乐")
    service.capture({"task_id": "recover", "attribute_result": attribute_candidate()}, force=True)
    review = service.get("recover")
    pricing = review.product.pricing.model_dump(mode="json")
    pricing["quantity_ranges"][0]["unit_price"] = "8.8"

    saved = service.save("recover", review.revision, {"pricing": pricing})
    saved.pending_candidates = ["attributes"]
    saved.candidates["attributes"] = attribute_candidate()
    service._write(saved)
    adopted = service.adopt_capability("recover", saved.revision, "attributes")
    restored = service.get("recover")

    assert adopted.product.pricing.quantity_ranges[0].unit_price == Decimal("8.8")
    assert restored.product.pricing.matched_rule_id.startswith("AUTO-")
    assert restored.product.pricing.quantity_ranges[0].unit_price == Decimal("8.8")
    assert "pricing" in restored.manual_fields
    assert restored.sources["pricing"] == "manual"


def test_adopting_attributes_preserves_manually_edited_prices_and_sku_values(service):
    """采纳属性候选不覆盖人工修改的价格、库存和 SKU 值。"""
    review = service._load("recover")
    review.product.pricing = DraftPricing(
        mode="quantity", quantity_ranges=[{"begin_amount": 10, "unit_price": "8.8"}]
    )
    review.product.skus = [
        DraftSku(
            combination_key="manual",
            sale_values={"p-3216": "香蕉"},
            sku_id="NNL-001",
            sku_code="NNL-001",
            stock=999,
            weight_g=100,
        ),
        DraftSku(
            combination_key="added",
            sale_values={"p-3216": "人工规格"},
            sku_id="MANUAL",
            sku_code="MANUAL",
            stock=1,
        ),
    ]
    review.manual_fields = ["pricing", "skus"]
    review.sources = {"pricing": "manual", "skus": "manual"}
    review.pending_candidates = ["attributes"]
    review.candidates["attributes"] = attribute_candidate()
    service._write(review)

    adopted = service.adopt_capability("recover", review.revision, "attributes")

    assert adopted.product.pricing.quantity_ranges[0].unit_price == Decimal("8.8")
    assert adopted.product.skus[0].stock == 999
    assert adopted.product.skus[0].weight_g == Decimal("100")
    assert adopted.product.skus[0].style_code == "捏捏乐"
    assert adopted.product.skus[0].combination_key == "manual"
    assert adopted.product.skus[0].sale_values == {"p-3216": "香蕉"}
    assert adopted.product.skus[1].sku_id == "MANUAL"
