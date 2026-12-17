"""属性候选应回收运营数量报价并保留已经确认的人工资料。"""

from decimal import Decimal
from unittest.mock import Mock

import pytest
from openpyxl import Workbook, load_workbook

from auto_listing.domain.draft import DraftAttribute, DraftCategory, DraftImages, DraftPricing, DraftSku
from auto_listing.domain.marketplace import CategorySelection
from auto_listing.services.attribute_form_resolver import AttributeFormResolver
from auto_listing.services.jushuitan_fact_service import JushuitanFactService
from auto_listing.services.operations_workbook_service import LOGISTICS_COLUMNS, PRICING_COLUMNS
from tests.unit import test_listing_review_service as review_fixtures
from tests.unit.test_phase3_form_and_graph import schema

service = review_fixtures.service


async def test_review_captures_required_property_added_by_dynamic_schema(service):
    """审核页的字段、候选值和表单指纹必须来自同一轮联动。"""
    from auto_listing.agent.attribute_capability_graph import create_attribute_capability_graph
    from tests.unit.test_attribute_capability_graph import initial
    from tests.unit.test_attribute_capability_graph_real_workflow import dependencies

    deps = dependencies()
    expanded = schema()["data"]["catProp"]
    expanded["fields"]["dataSource"].append({
        "name": "p-10-20", "propertyId": 20, "label": "主面料成分",
        "uiType": "select", "required": True, "dataSource": [{"value": 1, "text": "棉"}],
    })
    deps.peer_collector.poll.return_value["result"]["products"][0]["attributes"]["主面料成分"] = "棉"
    deps.category_service.get_sub_schema.side_effect = [{"data": {"catProp": expanded}}, {"data": {}}]
    state = await create_attribute_capability_graph(deps).compile().ainvoke(initial())
    result = state["attribute_result"]
    assert result.publishable, result.failure_reason
    assert result.output.cat_prop["p-10-20"].text == "棉"

    service.capture({"task_id": "recover", **state}, force=True)
    review = service.get("recover")
    assert review.product.attributes["p-10-20"].text == "棉"
    assert review.product.category.schema_hash == result.schema_hash
    assert result.partial_artifacts["normalized_schema"]["schema_hash"] == result.schema_hash
    assert result.partial_artifacts["attributes_form"]["schema_hash"] == result.schema_hash
    initial_schema = result.partial_artifacts["schema_bundle"]["raw_schema"]
    assert initial_schema == schema()


@pytest.mark.parametrize("child_returned", [True, False])
def test_assembly_preserves_saved_child_values_only_when_returned_by_schema(service, child_returned):
    """基础表单暂不含联动子属性时，不丢失已保存的人工填写。"""
    from copy import deepcopy

    base = {
        "hierarchy": {"root": "catProp", "structure": {"catProp": []}},
        "data": {"catProp": {"fields": {"dataSource": [
            {"name": "p-10", "propertyId": 10, "label": "面料名称", "uiType": "select",
             "dataSource": [{"value": 1, "text": "毛绒"}]},
        ]}}},
    }
    expanded = deepcopy(base)
    children = [
        {"name": "p-10-11", "propertyId": 11, "label": "主面料成分", "uiType": "select",
         "required": True, "dataSource": [{"value": 2, "text": "腈纶"}]},
        {"name": "p-12-13", "propertyId": 13, "label": "风格", "uiType": "checkbox",
         "required": True, "dataSource": [{"value": 3, "text": "复古风"}]},
    ]
    expanded["data"]["catProp"]["fields"]["dataSource"].extend(children)
    category = Mock()
    category.get_schema_for_category.return_value = (
        CategorySelection(category_id=3, name="帽子", scene="popular"), base,
    )
    category.get_sub_schema.return_value = expanded if child_returned else {"data": {}}
    service.category_service = category
    review = service._load("recover")
    review.collection_complete = True
    review.product.category = DraftCategory(category_id=3, name="帽子", scene="popular", schema_hash="old")
    for prop, value, text in [
        (base["data"]["catProp"]["fields"]["dataSource"][0], 1, "毛绒"),
        (children[0], 2, "腈纶"), (children[1], [3], "复古风"),
    ]:
        review.product.attributes[prop["name"]] = DraftAttribute(
            name=prop["name"], property_id=prop["propertyId"], label=prop["label"],
            ui_type=prop["uiType"], field_type="", required=prop.get("required", False),
            value=value, text=text,
        )
    review.manual_fields = ["attributes"]
    service._write(review)

    result = service.assemble("recover", review.revision)

    if child_returned:
        assert result.product.attributes["p-10-11"].value == 2
        assert result.product.attributes["p-12-13"].value == [3]
        assert not any(issue.code == "ATTRIBUTE_REQUIRED" for issue in result.issues)
    else:
        assert set(result.product.attributes) == {"p-10"}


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


@pytest.mark.parametrize("cost", [None, Decimal("2")])
async def test_manual_tiers_take_priority_before_sku_price_validation(service, tmp_path, cost):
    """本款手填三档价允许缺成本或不同成本，其他款式的定价不可借用。"""
    from auto_listing.agent.attribute_capability_graph import create_attribute_capability_graph
    from tests.unit.test_attribute_capability_graph import initial
    from tests.unit.test_attribute_capability_graph_real_workflow import dependencies

    deps = dependencies()
    real = deps.jushuitan_gateway.query_product_facts.return_value
    real.skus[0].cost_price = cost
    for sku in real.skus:
        sku.sale_price = None
    deps.operations_workbook = operations_workbook(tmp_path / "other.xlsx", "其他款式")
    other = await create_attribute_capability_graph(deps).compile().ainvoke(initial())
    assert not other["attribute_result"].publishable
    service.operations_workbook = operations_workbook(tmp_path / "operations.xlsx", real.product_code)
    deps.operations_workbook = service.operations_workbook
    state = await create_attribute_capability_graph(deps).compile().ainvoke(initial())
    result = state["attribute_result"]
    assert result.publishable, result.failure_reason
    assert result.output.pricing_values.decision_source == "operations"
    assert result.output.quantity_cost is None
    service.capture({"task_id": "recover", **state}, force=True)
    pricing = service.get("recover").product.pricing
    assert [str(step.unit_price) for step in pricing.quantity_ranges] == ["4.03", "3.94", "3.86"]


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


def test_unpriced_style_uses_cost_without_borrowing_another_styles_prices(service, tmp_path):
    """相似款式的手动报价不影响自动三档价。"""
    service.operations_workbook = operations_workbook(tmp_path / "operations.xlsx", "捏捏乐-香蕉")

    service.capture({"task_id": "recover", "attribute_result": attribute_candidate()}, force=True)
    review = service.get("recover")

    assert review.product.pricing.quantity_cost == Decimal("3.5")
    assert review.product.pricing.matched_rule_id == "AUTO-COST-1"
    assert [(r.begin_amount, str(r.unit_price)) for r in review.product.pricing.quantity_ranges] == [
        (1, "4.83"), (500, "4.12"), (2000, "4.00"),
    ]
    assert review.product.skus[0].price is None
    assert "operations" not in review.failures


@pytest.mark.parametrize("manual", [True, False])
def test_unfinished_peer_collection_still_recovers_pricing(service, tmp_path, manual):
    """验证同行采集未结束时仍能恢复报价。"""
    service.operations_workbook = tmp_path / "operations.xlsx"
    sku = {"sku_id": "NNL-001", "i_id": "捏捏乐", "qty": 12, "sale_price": "9.90"}
    if manual:
        operations_workbook(service.operations_workbook, "捏捏乐")
    else:
        sku["purchase_price"] = "3.5"
    facts = JushuitanFactService().parse_product_facts("捏捏乐-香蕉", {"datas": [sku]})
    partial = attribute_candidate()["partial_artifacts"]
    partial["jushuitan_facts"] = facts.model_dump(mode="json")
    candidate = {"partial_artifacts": partial, "failure_reason": "同行采集失败"}
    service.capture({"task_id": "recover", "attribute_result": candidate}, force=True)
    review = service.get("recover")
    assert review.failures["attributes"] == "同行采集失败"
    assert review.product.pricing.total_sales == 12
    assert review.product.skus[0].price is None
    assert [str(s.unit_price) for s in review.product.pricing.quantity_ranges] == (
        ["4.03", "3.94", "3.86"] if manual else ["4.83", "4.12", "4.00"]
    )


@pytest.mark.parametrize("manual_sku_price", [None, "8.88"])
@pytest.mark.parametrize("has_output", [False, True])
def test_assemble_old_draft_after_adding_manual_tiers(
    service, tmp_path, manual_sku_price, has_output
):
    """验证补齐手动阶梯价后可组装旧草稿。"""
    service.operations_workbook = operations_workbook(tmp_path / "operations.xlsx", "捏捏乐")
    service.category_service = Mock()
    service.category_service.get_schema_for_category.return_value = (
        CategorySelection(category_id=3, name="测试类目", scene="popular"), schema()
    )
    service.category_service.get_sub_schema.return_value = {"data": {}}
    review = service._load("recover")
    review.collection_complete = True
    review.product.category = DraftCategory(
        category_id=3, name="测试类目", scene="popular", schema_hash="old"
    )
    review.manual_fields = ["skus", "logistics"]
    review.product.skus = [
        DraftSku(
            combination_key="香蕉", sale_values={}, sku_code="NNL-001", stock=12,
            price=manual_sku_price,
        )
    ]
    review.candidates["attributes"] = {"partial_artifacts": {"jushuitan_facts": {
        "product_name": "捏捏乐-香蕉", "product_code": "捏捏乐",
        "skus": [{"sku_id": "NNL-001", "sku_code": "NNL-001"}],
    }}}
    if has_output:
        review.candidates["attributes"]["output"] = attribute_candidate()["output"]
    service._write(review)
    result = service.assemble("recover", review.revision)
    assert result.product.skus[0].price == manual_sku_price
    if manual_sku_price:
        assert result.product.pricing.mode == "specification"
    else:
        assert result.product.skus[0].style_code == "捏捏乐"
        assert result.product.pricing.quantity_ranges[0].unit_price == Decimal("4.03")


def test_missing_cost_and_no_manual_price_keeps_quantity_mode_and_blocks(service, tmp_path):
    """验证缺成本和手动报价时保留按量报价并阻止提交。"""
    service.operations_workbook = operations_workbook(tmp_path / "operations.xlsx", "捏捏乐-香蕉")
    candidate = attribute_candidate()
    candidate["output"]["sku_table"][0]["cost_price"] = None
    service.capture({"task_id": "recover", "attribute_result": candidate}, force=True)
    review = service.get("recover")

    assert review.product.pricing.mode == "quantity"
    assert review.product.pricing.quantity_ranges == []
    assert review.product.skus[0].price is None
    assert "没有可用的统一成本或手动报价" in review.failures["operations"]
    assert any("数量报价必须包含至少一档价格" in issue.message for issue in review.issues)
    assert not any("规格报价" in issue.message for issue in review.issues)


@pytest.mark.parametrize("mode", ["quantity", "specification"])
def test_manual_valid_pricing_clears_only_obsolete_operations_failure(service, tmp_path, mode):
    """有效的人工报价只清除过期运营错误，不影响其他失败项。"""
    service.operations_workbook = operations_workbook(tmp_path / "operations.xlsx", "不匹配款式")
    candidate = attribute_candidate()
    candidate["output"]["sku_table"][0]["cost_price"] = None
    service.capture({"task_id": "recover", "attribute_result": candidate}, force=True)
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
        ("捏捏乐-香蕉", "3.8运费模板", "运营物流配置无款式“捏捏乐”的匹配行"),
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


@pytest.mark.parametrize("replacement", [False, True])
def test_failed_retry_without_form_keeps_manual_editing_available(service, replacement):
    service.begin_retry("recover", "attributes", category_id=3 if replacement else None)
    service.capture({
        "task_id": "recover", "retry_target": "attributes", "attribute_retry_count": 1,
        "attribute_result": {"failure_reason": "表单读取失败"},
        "review_category": {"category_id": 3, "scene": "popular"} if replacement else None,
    }, force=True)
    review = service.get("recover")
    assert review.pending_candidates == review.retrying_capabilities == []
    assert review.capability_retries["attributes"] == 1
    assert review.failures["attributes"] == "表单读取失败"
    saved = service.save("recover", review.revision, {"trade": {"cbuUnit": {"unit": "件"}}})
    assert saved.product.trade["cbuUnit"]["unit"] == "件"


def test_keep_current_category_releases_confirmation_without_overwriting_product(service):
    from auto_listing.domain.errors import PublishPreconditionError

    before = service._load("recover")
    before.product.selected_title = "旧标题"
    service._write(before)
    service.begin_retry("recover", "attributes", category_id=3)
    service.capture({
        "task_id": "recover", "retry_target": "attributes", "attribute_retry_count": 1,
        "attribute_result": attribute_candidate(),
        "review_category": {"previous_id": None, "category_id": 3, "category_name": "测试类目", "scene": "popular"},
    }, force=True)
    pending = service.get("recover")
    with pytest.raises(PublishPreconditionError, match="保留原资料"):
        service.confirm("recover", pending.revision)
    kept = service.keep_current_attributes("recover", pending.revision)
    assert kept.product == before.product
    assert kept.pending_candidates == []
    assert kept.candidates == pending.candidates
    assert service.confirm("recover", kept.revision).confirmed_revision == kept.revision


def test_manual_category_change_allows_rebuilding_only_sku_specifications(service):
    raw = schema()
    raw["data"]["saleProp"]["fields"]["dataSource"][0].update(
        customizable=False, uiType="select", dataSource=[{"value": 11, "text": "红色"}],
    )
    service.category_service = Mock()
    service.category_service.get_schema_for_category.return_value = (
        CategorySelection(category_id=3, name="测试类目", scene="popular"), raw,
    )
    review = service._load("recover")
    review.product.skus = [
        DraftSku(combination_key=key, sku_code=key, stock=12, price="8.8",
                 image_url="https://example.test/red.png", sale_values={"old": key})
        for key in ("A01", "A02")
    ]
    service._write(review)
    loaded = service.select_category("recover", review.revision, 3)
    assert all(not sku.sale_values for sku in loaded.product.skus)
    with pytest.raises(ValueError, match="官方选项"):
        service.save("recover", loaded.revision, {"sku_specifications": {"p-3216": [10, 11]}})
    saved = service.save("recover", loaded.revision, {"sku_specifications": {
        "p-3216": [11, 11], "p-450": ["小", "大"],
    }})
    assert [v.text for v in saved.product.sale_properties["p-3216"].values] == ["红色"]
    for sku, old, size in zip(saved.product.skus, review.product.skus, ["小", "大"], strict=True):
        assert sku.sale_values == {"p-3216": 11, "p-450": size}
        assert sku.model_dump(exclude={"sale_values"}) == old.model_dump(exclude={"sale_values"})
    assert not any("规格" in issue.message for issue in saved.issues)


def test_replacement_preserves_current_data_until_adoption(service):
    from auto_listing.domain.errors import PublishPreconditionError, RevisionConflictError

    review = service._load("recover")
    review.product.category = DraftCategory(category_id=9, name="旧类目", scene="popular", schema_hash="old")
    review.product.selected_title = "人工标题"
    review.product.videos.main_video_url = "https://example.test/movie.mp4"
    review.product.trade = {"cbuSendAddress": {"value": 123}}
    service.input_dir = service.artifacts.root
    service.artifacts.write_json("recover", "input_snapshot.v2.json", {
        "files": [{"slot": "main_video", "relative_path": "old.mp4"}],
    })
    review.product.pricing = DraftPricing(mode="quantity", quantity_ranges=[{"begin_amount": 1, "unit_price": "8.8"}])
    review.product.skus = [DraftSku(
        combination_key="retained", sku_code="NNL-001", stock=12, sale_values={"p-old": "旧值"},
        image_url="https://example.test/banana.png",
    )]
    review.manual_fields = ["pricing", "category", "selected_title"]
    service._write(review)
    with pytest.raises(RevisionConflictError):
        service.begin_retry("recover", "attributes", expected_revision=review.revision + 1, category_id=3)
    with pytest.raises(PublishPreconditionError):
        service.begin_retry("recover", "attributes", expected_revision=review.revision, category_id=9)
    service.begin_retry("recover", "attributes", expected_revision=review.revision, category_id=3)
    service.capture({
        "task_id": "recover", "attribute_result": attribute_candidate(), "attribute_retry_count": 1,
        "retry_target": "attributes", "draft": {"videos": {}, "trade": {}},
        "review_category": {"previous_id": 9, "category_id": 3, "category_name": "测试类目", "scene": "popular"},
    }, force=True)
    pending = service.get("recover")
    assert pending.product == review.product
    assert pending.pending_candidates == ["attributes"]
    adopted = service.adopt_capability("recover", pending.revision, "attributes")
    assert adopted.product.category.category_id == 3
    assert adopted.product.selected_title == "人工标题"
    assert adopted.product.videos == review.product.videos
    assert adopted.product.trade["cbuSendAddress"] == {"value": 123}
    assert adopted.product.pricing == review.product.pricing
    assert adopted.product.skus[0].image_url == review.product.skus[0].image_url
    assert adopted.product.skus[0].combination_key == "retained"
    assert adopted.product.skus[0].sale_values == {"p-3216": "香蕉", "p-450": "均码"}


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
