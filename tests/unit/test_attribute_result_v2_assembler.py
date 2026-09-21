"""验证 V2 属性结果按实时 Schema 和运营配置组装草稿。"""

from __future__ import annotations

import copy
import json
from decimal import Decimal
from pathlib import Path

import pytest

from auto_listing.domain.ai_workflows import ImageGroups
from auto_listing.domain.title_capability import (
    BusinessStatus,
    ExecutionStatus,
    TitleCapabilityResult,
)
from auto_listing.domain.attribute_workflows import AttributeWorkflowOutputV2
from auto_listing.domain.errors import DraftValidationError
from auto_listing.domain.marketplace import (
    NormalizedSchema,
    SchemaComponent,
    SchemaProperty,
)
from auto_listing.domain.operations import (
    EffectiveOperationsProfile,
    LogisticsProfile,
    QuantityPriceRange,
    QuantityPricingRule,
)
from auto_listing.services.attribute_result_v2_assembler import (
    assemble_attribute_result_v2,
    build_preflight_data_body,
)

FIXTURE = Path(__file__).parents[1] / "fixtures/attribute_workflow_output_v2.json"


def _raw_result() -> dict[str, object]:
    """读取用户提供的真实属性工作流结果。"""
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _result(raw: dict[str, object] | None = None) -> AttributeWorkflowOutputV2:
    """把可选原始值校验为 V2 属性结果。"""
    return AttributeWorkflowOutputV2.model_validate(raw or _raw_result())


def _schema(result: AttributeWorkflowOutputV2) -> NormalizedSchema:
    """按真实结果构造名称完全对应的实时 Schema。"""
    item_properties = [
        SchemaProperty(
            name=name,
            property_id=int(name.split("-")[1]),
            label=value.label,
            ui_type=value.ui_type,
            field_type="string",
            prop_type="item",
            required=value.required,
            customizable=value.customizable,
        )
        for name, value in result.cat_prop.items()
    ]
    sale_properties = [
        SchemaProperty(
            name=name,
            property_id=int(name.removeprefix("p-")),
            label=value.label,
            ui_type=value.ui_type,
            field_type="string",
            prop_type="sale",
            required=value.required,
            customizable=value.customizable,
            max_items=value.max_items,
            support_img=value.support_img,
        )
        for name, value in result.sale_prop.items()
    ]
    component_ids = list(result.component_values)
    return NormalizedSchema(
        category_id=result.category_id,
        scene=result.scene,
        context_path="/cbu",
        active_component_ids=component_ids,
        components=[
            SchemaComponent(
                component_id=item,
                component_type="component",
                ui_type="input",
                label=item,
            )
            for item in component_ids
        ],
        item_properties=item_properties,
        sale_properties=sale_properties,
        schema_hash="A" * 64,
    )


def _profile() -> EffectiveOperationsProfile:
    """创建包含数量报价和物流值的有效运营 profile。"""
    return EffectiveOperationsProfile(
        pricing=QuantityPricingRule(
            style_code="按动橡皮擦",
            rule_id="ERASER-01",
            rule_version="2026-07",
            category_id=1033061,
            ranges=[
                QuantityPriceRange(begin_amount=1, unit_price=Decimal("0.9000")),
                QuantityPriceRange(begin_amount=100, unit_price=Decimal("0.8200")),
            ],
        ),
        logistics=LogisticsProfile(
            style_code="按动橡皮擦",
            freight_template_id=11864709,
            freight_template_name="义乌小件模板",
        ),
        source_sha256="a" * 64,
    )


def _images() -> ImageGroups:
    """创建覆盖三类图片的规范化结果。"""
    sku_bindings = {
        f"ADXPC-00{index}": f"https://example.com/sku-{index}.jpg" for index in range(1, 5)
    }
    return ImageGroups(
        image_urls=[
            "https://example.com/main.jpg",
            "https://example.com/detail.jpg",
            *sku_bindings.values(),
        ],
        image_urls_id=[
            "主图1",
            "详情图1",
            *[f"SKU图:{key}" for key in sku_bindings],
        ],
        main_images=["https://example.com/main.jpg"],
        detail_images=["https://example.com/detail.jpg"],
        sku_images=list(sku_bindings.values()),
        sku_image_bindings=sku_bindings,
    )


def _title(*candidates: str) -> TitleCapabilityResult:
    values = list(candidates or ("1688 新标题", "备用标题"))
    return TitleCapabilityResult(
        execution_status=ExecutionStatus.COMPLETED,
        business_status=BusinessStatus.SUCCESS,
        publishable=True,
        selected_title=values[0],
        all_candidates=values,
        valid_count=len(values),
    )


def _assemble(raw: dict[str, object] | None = None):
    """使用默认标题、图片和运营配置组装草稿。"""
    result = _result(raw)
    return assemble_attribute_result_v2(
        result,
        _schema(result),
        _title(),
        _images(),
        _profile(),
        job_id="TASK-1",
    )


def test_assembles_quantity_draft_and_preserves_packaged_measurements() -> None:
    """数量草稿应使用运营阶梯并逐 SKU 保留最终打包重尺。"""
    draft = _assemble()

    assert draft.selected_title == "1688 新标题"
    assert draft.pricing.mode == "quantity"
    assert draft.pricing.quantity_ranges[0].begin_amount == 1
    assert draft.pricing.total_sales == 4000
    assert draft.skus[0].weight_g == Decimal("27")
    assert draft.skus[0].length_cm == Decimal("10.7")
    assert draft.skus[0].width_cm == Decimal("1.8")
    assert draft.skus[0].height_cm == Decimal("1.5")
    assert draft.operations_sha256 == "a" * 64
    assert draft.logistics["freight"]["freightId"] == 11864709


def test_matches_properties_by_schema_name_and_keeps_custom_sale_values() -> None:
    """普通和销售属性必须按 name 匹配并保留合法自定义值。"""
    draft = _assemble()

    assert draft.attributes["p-446"].text == "10.7×1.8×1.5"
    assert draft.sale_properties["p-1234"].values[0].value == "超萌Puppy 3159（1支装）"
    assert draft.skus[0].sale_values["p-1234"] == "超萌Puppy 3159（1支装）"


def test_assembly_uses_manual_values_from_partial_draft() -> None:
    """重新组装时应优先使用运营在部分草稿中修改的标题和属性。"""
    original = _assemble()
    manual = original.model_copy(
        update={
            "selected_title": "人工修正标题",
            "attributes": {
                **original.attributes,
                "p-446": original.attributes["p-446"].model_copy(
                    update={"text": "人工尺寸", "value": None}
                ),
            },
        }
    )

    rebuilt = assemble_attribute_result_v2(
        _result(),
        _schema(_result()),
        _title("自动标题"),
        _images(),
        _profile(),
        job_id="TASK-1",
        existing_draft=manual,
    )

    assert rebuilt.selected_title == "人工修正标题"
    assert rebuilt.attributes["p-446"].text == "人工尺寸"


def test_ignores_attribute_name_missing_from_live_schema() -> None:
    """属性结果包含最新 Schema 未定义的 name 时应静默跳过，不阻断组装。"""
    result = _result()
    schema = _schema(result)
    schema = schema.model_copy(update={"item_properties": schema.item_properties[1:]})

    draft = assemble_attribute_result_v2(
        result,
        schema,
        _title("标题"),
        _images(),
        _profile(),
        job_id="TASK-1",
    )
    assert len(draft.attributes) == len(schema.item_properties)


def test_rejects_inventory_total_mismatch() -> None:
    """totalSales 与逐 SKU 库存合计不一致时必须阻断。"""
    raw = copy.deepcopy(_raw_result())
    raw["component_values"]["totalSales"] = 3999

    with pytest.raises(DraftValidationError, match="库存合计"):
        _assemble(raw)


def test_preflight_quantity_body_uses_price_range_without_sku_table() -> None:
    """数量报价预检只能提交 priceRange，不能提交 skuTable。"""
    body = build_preflight_data_body(_assemble())
    values = body["data"]

    assert "skuTable" not in values
    assert values["priceRange"][0] == {
        "pricerange_beginAmount": 1,
        "pricerange_price": "0.9000",
    }
    assert values["totalSales"] == 4000


def test_preflight_quantity_body_force_specification_uses_sku_table_with_placeholder() -> None:
    """数量报价下被强制以规格报价形态预检时，必须用 skuTable 且价格取第一档占位。"""
    body = build_preflight_data_body(_assemble(), force_specification=True)
    values = body["data"]

    assert "priceRange" not in values
    assert "skuTable" in values
    # 数量报价草稿 SKU 价格应为 None，预检时被第一档占位
    sku_rows = values["skuTable"]
    assert all(row["sku_price"] == "0.9000" for row in sku_rows)
    assert all(row["sku_amountOnSale"] == 1000 for row in sku_rows)


def test_binds_sku_images_by_code_and_sale_value() -> None:
    """每个 SKU 及其支持图片的销售属性值应绑定同一精确图片。"""
    draft = _assemble()

    assert draft.skus[0].image_url == "https://example.com/sku-1.jpg"
    assert draft.sale_properties["p-1234"].values[0].image_url == "https://example.com/sku-1.jpg"


def test_rejects_generic_sku_labels_for_multiple_skus() -> None:
    """多 SKU 只有普通序号标签时禁止按数组顺序猜测。"""
    result = _result()
    generic = ImageGroups(
        image_urls=[
            "https://example.com/main.jpg",
            "https://example.com/sku-1.jpg",
        ],
        image_urls_id=["主图1", "SKU图1"],
        main_images=["https://example.com/main.jpg"],
        detail_images=[],
        sku_images=["https://example.com/sku-1.jpg"],
    )

    with pytest.raises(DraftValidationError, match="精确绑定"):
        assemble_attribute_result_v2(
            result,
            _schema(result),
            _title("标题"),
            generic,
            _profile(),
            job_id="TASK-1",
        )
