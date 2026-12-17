"""飞书选款、属性重试和运营报价的跨阶段回归。"""

from decimal import Decimal
from unittest.mock import Mock, call

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from openpyxl import load_workbook

from auto_listing.adapters.jushuitan_client import JushuitanClient
from auto_listing.adapters.jushuitan_facts_gateway import JushuitanFactsGatewayAdapter
from auto_listing.agent.attribute_capability_graph import create_attribute_capability_graph
from auto_listing.domain.draft import DraftSku
from auto_listing.domain.errors import WorkflowInputError
from auto_listing.services.operations_workbook_service import OperationsProfileResolver
from auto_listing.web.operations_config_routes import OperationsConfig, _workbook_bytes
from auto_listing.services.attribute_result_v2_assembler import build_preflight_data_body
from auto_listing.services.payload_service import _build_pricing_values, _resolve_sale_values
from tests.unit import test_listing_review_attribute_recovery as recovery
from tests.unit.test_attribute_capability_graph import initial
from tests.unit.test_attribute_capability_graph_real_workflow import dependencies

service = recovery.service
COLORS = ["羊年大吉-红羊", "羊年纳幅-金羊", "恭喜发财-蓝羊", "万事如意-粉羊"]
CODES = [f"CJGJ-{i:03}" for i in range(12, 16)]


def row(number, spec, cost=2):
    return {
        "i_id": "春节挂件", "sku_id": f"CJGJ-{number:03}", "properties_value": spec,
        "purchase_price": cost, "stock": 100, "weight": 58, "l": 15, "w": 6, "h": 6,
    }


def test_style_query_matches_specs_across_pages_in_feishu_order():
    client = Mock(spec=JushuitanClient)
    client.query_skus_by_name.side_effect = [
        {"datas": [row(1, "未选", "非法"), row(13, "金羊")], "has_next": True},
        {"datas": [row(12, "红羊"), {**row(2, "红羊"), "i_id": "其他款"}]},
    ]
    facts = JushuitanFactsGatewayAdapter(client).query_product_facts(
        "春节挂件", sku_colors=["红 羊", "金羊"]
    )
    assert [s.sku_id for s in facts.skus] == ["CJGJ-012", "CJGJ-013"]
    assert facts.uniform_cost == Decimal("2")
    assert client.query_skus_by_name.call_args_list == [
        call("春节挂件", by_style=True),
        call("春节挂件", by_style=True, page_index=2, page_size=100),
    ]


def test_style_query_uses_i_ids_array():
    client = object.__new__(JushuitanClient)
    client._call = Mock(return_value={"data": {"datas": []}})
    client.query_skus_by_name(" 春节挂件 ", by_style=True)
    assert client._call.call_args.args == (
        "/open/sku/query",
        {"i_ids": ["春节挂件"], "page_index": 1, "page_size": 100, "loadSkuBin": True},
    )


def test_sku_query_batches_by_sku_id_and_keeps_barcodes_separate():
    client = object.__new__(JushuitanClient)
    client._call = Mock(return_value={"data": {"datas": []}})
    codes = [str(i) for i in range(21)]
    client.query_skus_by_codes(codes)
    assert [args.args[1]["sku_ids"] for args in client._call.call_args_list] == [
        ",".join(codes[:20]), "20"
    ]


@pytest.mark.parametrize("rows,message", [
    ([], "未找到商品编码"),
    ([row(12, "蓝羊")], "请核对顺序"),
    ([{**row(12, COLORS[0]), "i_id": "其他款"}], "属于款式"),
    ([row(12, COLORS[0])] * 2, "重复商品编码"),
])
def test_wrong_sku_code_never_falls_back_to_style(rows, message):
    client = Mock()
    client.query_skus_by_codes.return_value = {"datas": rows}
    with pytest.raises(ValueError, match=message):
        JushuitanFactsGatewayAdapter(client).query_product_facts(
            "春节挂件", sku_codes=CODES[:1], sku_colors=COLORS[:1]
        )
    client.query_skus_by_name.assert_not_called()


@pytest.mark.parametrize("mode", ["auto", "one", "tiers", "individual", "partial"])
async def test_selected_sku_prices_through_graph_review_and_payload(service, tmp_path, mode):
    deps = dependencies()
    sale = deps.category_service.get_schema_for_category.return_value[1]["data"]["saleProp"]
    sale["fields"]["dataSource"][1].update(name="p-1234", propertyId=1234, label="规格")
    client = Mock()
    client.query_skus_by_codes.return_value = {"datas": [
        row(2, "来福+来财", 9),
        *[{**row(i, color), "sale_price": 9 if mode == "partial" else None}
          for i, color in reversed(list(enumerate(COLORS, 12)))],
    ]}
    deps.jushuitan_gateway = JushuitanFactsGatewayAdapter(client)
    prices = [{"style_code": "春节挂件", "begin_amount": 1, "unit_price": 88},
              {"sku_code": "CJGJ-002", "begin_amount": 1, "unit_price": 66}]
    for i, code in enumerate(CODES):
        if mode == "auto" or (mode == "partial" and i):
            continue
        steps = [(1, 4 + i if mode == "individual" else 4)]
        if mode == "tiers":
            steps.extend([(500, 3), (2000, 2)])
        prices.extend({"sku_code": code, "begin_amount": n, "unit_price": p} for n, p in steps)
    path = tmp_path / "ops.xlsx"
    path.write_bytes(_workbook_bytes(OperationsConfig(logistics_profiles=[], pricing_rules=prices)))
    deps.operations_workbook = service.operations_workbook = path
    state = await create_attribute_capability_graph(deps).compile().ainvoke(
        {**initial(), "product_name": "春节挂件", "sku_codes": CODES, "sku_colors": COLORS}
    )
    result = state["attribute_result"]
    assert result.publishable, result.failure_reason
    client.query_skus_by_codes.assert_called_once_with(CODES)
    client.query_skus_by_name.assert_not_called()
    assert result.output.selected_sku_codes == CODES
    service.capture({"task_id": "recover", "attribute_result": result}, force=True)
    review = service.get("recover")
    draft = review.product
    assert [s.sku_code for s in draft.skus] == CODES
    assert not any("重复" in i.message or i.field == "pricing" for i in review.issues)
    preflight = build_preflight_data_body(draft)["data"]
    payload = _build_pricing_values(draft, _resolve_sale_values(draft))
    assert [s["sku_cargoNumber"] for s in payload["skuTable"]] == CODES
    for data in (preflight, payload):
        if mode in ("individual", "partial"):
            assert data["quotationType"] == {"value": 1}
            expected = [4, 5, 6, 7] if mode == "individual" else [4, 9, 9, 9]
            assert [Decimal(s["sku_price"]) for s in data["skuTable"]] == expected
        else:
            assert data["quotationType"] == {"value": 2}
            expected = {"auto": [2.76, 2.35, 2.29], "one": [4], "tiers": [4, 3, 2]}[mode]
            assert [float(r["pricerange_price"]) for r in data["priceRange"]] == expected


def test_partial_tiers_are_not_applied_to_other_skus(tmp_path):
    path = tmp_path / "ops.xlsx"
    path.write_bytes(_workbook_bytes(OperationsConfig(logistics_profiles=[], pricing_rules=[
        {"sku_code": CODES[0], "begin_amount": 1, "unit_price": 4},
        {"sku_code": CODES[0], "begin_amount": 500, "unit_price": 3},
    ])))
    with pytest.raises(WorkflowInputError, match="同一组数量阶梯"):
        OperationsProfileResolver().resolve_pricing(
            path, category_id=1, style_code="春节挂件", sku_codes=set(CODES), quantity_cost=Decimal(2)
        )


@pytest.mark.parametrize("same_cost", [False, True])
async def test_reassembly_refreshes_prices_when_operator_changes_or_removes_rules(service, tmp_path, same_cost):
    deps = dependencies()
    sale = deps.category_service.get_schema_for_category.return_value[1]["data"]["saleProp"]
    sale["fields"]["dataSource"][1].update(name="p-1234", propertyId=1234, label="规格")
    client = Mock()
    client.query_skus_by_codes.return_value = {"datas": [
        {**row(12, COLORS[0]), "sale_price": 8},
        {**row(13, COLORS[1], 2 if same_cost else 3), "sale_price": 9},
    ]}
    deps.jushuitan_gateway = JushuitanFactsGatewayAdapter(client)
    path = tmp_path / "ops.xlsx"
    deps.operations_workbook = service.operations_workbook = path
    service.category_service = deps.category_service
    def save_prices(prices):
        rules = [{"sku_code": code, "begin_amount": 1, "unit_price": price}
                 for code, price in zip(CODES, prices)]
        path.write_bytes(_workbook_bytes(OperationsConfig(logistics_profiles=[], pricing_rules=rules)))

    save_prices([4, 4])
    state = await create_attribute_capability_graph(deps).compile().ainvoke(
        {**initial(), "product_name": "春节挂件", "sku_codes": CODES[:2], "sku_colors": COLORS[:2]}
    )
    result = state["attribute_result"]
    assert result.publishable, result.failure_reason
    partial = result.model_dump(mode="json")
    partial["output"] = None
    service.capture({"task_id": "recover", "attribute_result": partial}, force=True)
    review = service.get("recover")
    assert review.input_context["sku_codes"] == CODES[:2]
    assert review.product.pricing.quantity_ranges[0].unit_price == 4
    review.manual_fields = ["logistics"]
    service._write(review)
    save_prices([5, 6])
    review = service.assemble("recover", review.revision)
    assert [sku.price for sku in review.product.skus] == ["5.0000", "6.0000"]
    save_prices([])
    draft = service.assemble("recover", review.revision).product
    if same_cost:
        assert [r.unit_price for r in draft.pricing.quantity_ranges] == [
            Decimal("2.76"), Decimal("2.35"), Decimal("2.29")
        ]
        assert all(sku.price is None for sku in draft.skus)
    else:
        assert [sku.price for sku in draft.skus] == ["8.0000", "9.0000"]


@pytest.mark.parametrize("rows,colors,message", [
    ([row(1, "红")], ["蓝"], "未找到飞书 SKU“蓝”"),
    ([row(1, "红"), row(2, "红")], ["红"], "CJGJ-001、CJGJ-002"),
    ([row(1, "红"), row(1, "蓝")], ["红", "蓝"], "重复匹配聚水潭商品编码"),
])
def test_ambiguous_selection_stops_instead_of_using_whole_style(rows, colors, message):
    client = Mock()
    client.query_skus_by_name.return_value = {"datas": rows}
    with pytest.raises(ValueError, match=message):
        JushuitanFactsGatewayAdapter(client).query_product_facts("春节挂件", sku_colors=colors)


async def test_retry_reselects_skus_without_resubmitting_peers(service, tmp_path):
    deps = dependencies()
    sale = deps.category_service.get_schema_for_category.return_value[1]["data"]["saleProp"]
    sale["fields"]["dataSource"][1].update(name="p-1234", propertyId=1234, label="规格")
    client = Mock()
    client.query_skus_by_name.return_value = {
        "datas": [row(1, "小花福字/40cm", 8)] +
                 [row(i, color) for i, color in reversed(list(enumerate(COLORS, 12)))]
    }
    deps.jushuitan_gateway = JushuitanFactsGatewayAdapter(client)
    app = create_attribute_capability_graph(deps).compile(checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": "retry-selected"}}
    start = {**initial(), "product_name": "春节挂件"}
    old = await app.ainvoke(start, config)
    assert not old["attribute_result"].publishable
    selected = {**start, "sku_colors": COLORS, "attribute_retry_count": 1}
    state = await app.ainvoke(selected, config)
    result = state["attribute_result"]
    assert result.publishable, result.failure_reason
    assert result.output.quantity_cost == Decimal("2")
    assert [s.sku_code for s in result.output.sku_table] == [f"CJGJ-0{i}" for i in range(12, 16)]
    await app.ainvoke({**selected, "attribute_retry_count": 2}, config)
    assert client.query_skus_by_name.call_count == 2
    client.query_skus_by_codes.return_value = {
        "datas": [row(i, color) for i, color in enumerate(COLORS, 12)]
    }
    coded = await app.ainvoke({**selected, "sku_codes": CODES, "attribute_retry_count": 3}, config)
    assert coded["attribute_result"].output.selected_sku_codes == CODES
    client.query_skus_by_codes.assert_called_once_with(CODES)
    deps.peer_collector.submit.assert_called_once()

    # 即使后续节点未产出完整结果，审核页也要显示已匹配的规格和自动三档价。
    service.operations_workbook = recovery.operations_workbook(tmp_path / "ops.xlsx", "其他款")
    partial = result.model_dump(mode="json")
    partial["output"] = None
    service.capture({"task_id": "recover", "attribute_result": partial}, force=True)
    review = service.get("recover")
    assert [s.sale_values for s in review.product.skus] == [{"p-3216": c} for c in COLORS]
    assert [s.image_binding_key for s in review.product.skus] == COLORS
    assert len(review.product.pricing.quantity_ranges) == 3
    assert not any("重复" in i.message or i.field == "pricing" for i in review.issues)


@pytest.mark.parametrize("tiers", [1, 3])
@pytest.mark.parametrize("legacy", [False, True])
async def test_operations_prices_reach_preflight_and_payload(service, tmp_path, tiers, legacy):
    deps = dependencies()
    if legacy:
        candidate = recovery.attribute_candidate()
        output = candidate["output"]
        output["pricing_values"].update(mode="specification", quotation_type=None)
        output["sku_table"][0]["reference_price"] = "9.99"
        style = "捏捏乐"
    else:
        facts = deps.jushuitan_gateway.query_product_facts.return_value
        facts.skus[0].cost_price = Decimal("8")
        for sku in facts.skus:
            sku.sale_price = None
        style = facts.product_code
    path = recovery.operations_workbook(tmp_path / "ops.xlsx", style)
    if tiers == 1:
        book = load_workbook(path)
        book["pricing_rules"].delete_rows(3, 2)
        book.save(path)
        book.close()
    deps.operations_workbook = service.operations_workbook = path
    if not legacy:
        state = await create_attribute_capability_graph(deps).compile().ainvoke(initial())
        candidate = state["attribute_result"]
        assert candidate.publishable, candidate.failure_reason
    service.capture({"task_id": "recover", "attribute_result": candidate}, force=True)
    draft = service.get("recover").product
    expected = [
        {"pricerange_beginAmount": n, "pricerange_price": p}
        for n, p in [(1, "4.0300"), (500, "3.9400"), (2000, "3.8600")][:tiers]
    ]
    assert all(s.price is None for s in draft.skus)
    data = build_preflight_data_body(draft)["data"]
    assert data["quotationType"] == {"value": 2}
    assert data["priceRange"] == expected
    assert _build_pricing_values(draft, _resolve_sale_values(draft))["priceRange"] == expected


def test_adoption_keeps_bound_photo_without_restoring_extra_skus_and_prices(service, tmp_path):
    service.operations_workbook = recovery.operations_workbook(tmp_path / "ops.xlsx", "捏捏乐")
    review = service._load("recover")
    review.input_context["sku_colors"] = ["香蕉"]
    review.product.skus = [
        DraftSku(combination_key=code, sku_code=code, sale_values={}, price="9.99")
        for code in ("NNL-001", "NNL-002")
    ]
    photo = "https://example.test/photo.jpg"
    review.product.skus[0].image_url = photo
    review.product.images.sku_images = [photo]
    review.manual_fields = ["skus"]
    review.sources["skus"] = "manual_image_binding"
    review.pending_candidates = ["attributes"]
    review.candidates["attributes"] = recovery.attribute_candidate()
    service._write(review)
    adopted = service.adopt_capability("recover", review.revision, "attributes")
    assert [(s.sku_code, s.price, s.image_url) for s in adopted.product.skus] == [
        ("NNL-001", None, photo)
    ]
    assert adopted.product.pricing.quantity_ranges[0].unit_price == Decimal("4.03")


def test_missing_sale_values_are_distinct_from_duplicate_combinations(service):
    draft = service._load("recover").product
    draft.skus = [
        DraftSku(combination_key=code, sku_code=code, sale_values={})
        for code in ("A", "B")
    ]
    issues = service._validate(draft)
    assert sum("选择销售规格" in issue.message for issue in issues) == 2
    assert not any("规格组合重复" in issue.message for issue in issues)
    for sku in draft.skus:
        sku.sale_values = {"p-3216": "红羊"}
    assert sum("规格组合重复" in issue.message for issue in service._validate(draft)) == 1


def test_old_specification_draft_picks_up_later_operations_price_without_facts(service, tmp_path):
    candidate = recovery.attribute_candidate()
    output = candidate["output"]
    output["pricing_values"].update(mode="specification", quotation_type=None)
    output["sku_table"][0]["reference_price"] = "9.99"
    service.capture({"task_id": "recover", "attribute_result": candidate}, force=True)
    review = service.get("recover")
    assert review.product.pricing.mode == "specification"
    review.collection_complete = True
    review.manual_fields = ["logistics"]
    service._write(review)
    service.category_service = dependencies().category_service
    service.operations_workbook = recovery.operations_workbook(tmp_path / "ops.xlsx", "捏捏乐")
    draft = service.assemble("recover", review.revision).product
    assert draft.pricing.mode == "quantity"
    assert draft.pricing.quantity_ranges[0].unit_price == Decimal("4.03")
    assert draft.skus[0].price is None
