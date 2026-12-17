"""定义百炼属性工作流 V2 的稳定输入与真实输出契约。"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator
from auto_listing.domain.customization import CustomizationDraft


class StrictAttributeModel(BaseModel):
    """为属性工作流契约提供禁止未知字段和别名兼容。"""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class AttributeWorkflowTaskInputV2(StrictAttributeModel):
    """保存提交给百炼属性应用的版本化商品事实。"""

    contract_version: Literal["2.0"] = "2.0"
    job_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    product_code: str = Field(min_length=1)
    product_name: str = Field(min_length=1)
    input_ref: str = ""
    facts: dict[str, JsonValue] = Field(default_factory=dict)


class CategoryPropertyResultV2(StrictAttributeModel):
    """表示工作流填写的一个普通属性。"""

    ui_type: str
    readonly: bool
    customizable: bool
    label: str = Field(min_length=1)
    text: str = ""
    value: JsonValue | None = None
    required: bool
    max_items: int = Field(ge=0)


class SalePropertyValueResultV2(StrictAttributeModel):
    """表示一个销售属性文本和值。"""

    text: str = Field(min_length=1)
    value: JsonValue


class SalePropertyResultV2(StrictAttributeModel):
    """表示工作流生成的销售属性及全部取值。"""

    ui_type: str
    readonly: bool
    values: list[SalePropertyValueResultV2] = Field(default_factory=list)
    customizable: bool
    label: str = Field(min_length=1)
    required: bool
    max_items: int = Field(ge=0)
    support_img: bool


class SaleAttributeResultV2(StrictAttributeModel):
    """表示一个 SKU 引用的销售属性。"""

    name: str = Field(min_length=1)
    label: str = Field(min_length=1)
    text: str = Field(min_length=1)
    value: JsonValue
    property_id: int = Field(gt=0)


class AttributeSkuResultV2(StrictAttributeModel):
    """保存工作流返回的真实 SKU、商业字段和最终打包件重尺。"""

    source_pic: str = ""
    barcode: str = ""
    image_url: str = ""
    length_cm: Decimal | None = Field(default=None, validation_alias="length", ge=0)
    image_binding_key: str = Field(min_length=1)
    style_code: str = Field(min_length=1)
    weight_g: Decimal | None = Field(default=None, validation_alias="weight", ge=0)
    sku_id: str = Field(min_length=1)
    reference_price: Decimal | None = Field(default=None, ge=0)
    price_usage: str = ""
    source: str = ""
    sale_attributes: list[SaleAttributeResultV2] = Field(min_length=1)
    price_source: str = ""
    volume: Decimal | None = Field(default=None, ge=0)
    properties_value: str = ""
    width_cm: Decimal | None = Field(default=None, validation_alias="width", ge=0)
    stock: int = Field(ge=0)
    sku_code: str = Field(min_length=1)
    cost_price: Decimal | None = Field(default=None, ge=0)
    height_cm: Decimal | None = Field(default=None, validation_alias="height", ge=0)
    publish_price: Decimal | None = Field(default=None, ge=0)
    price: Decimal | None = Field(default=None, ge=0)


class WorkflowImagesResultV2(StrictAttributeModel):
    """保留工作流的空图片占位并拒绝未知图片结构。"""

    detail_images: list[str] = Field(default_factory=list)
    sku_images: list[str] = Field(default_factory=list)
    main_images: list[str] = Field(default_factory=list)


class InventorySkuResultV2(StrictAttributeModel):
    """表示库存视图中的一个真实 SKU。"""

    sku_id: str = Field(min_length=1)
    stock: int = Field(ge=0)


class InventoryResultV2(StrictAttributeModel):
    """保存属性工作流生成的库存策略和逐 SKU 库存。"""

    mode: str = Field(min_length=1)
    sku_inventory: list[InventorySkuResultV2] = Field(default_factory=list)
    stock_per_sku: int = Field(ge=0)
    inventory_reduce: dict[str, JsonValue]


class QuotationTypeResultV2(StrictAttributeModel):
    """保存工作流作出的报价方式决定。"""

    mode: str = Field(min_length=1)
    reason_code: str = ""
    component_id: str = Field(min_length=1)
    decision_source: str = Field(min_length=1)
    text: str = Field(min_length=1)
    value: Literal[1, 2]


class QuantityQuotationResultV2(StrictAttributeModel):
    """保存等待后端运营配置补齐的数量报价状态。"""

    matched_rule_id: str = ""
    rule_version: str = ""
    ranges: list[dict[str, JsonValue]] = Field(default_factory=list)
    blocking_in_base_workflow: bool
    source: str = Field(min_length=1)
    status: str = Field(min_length=1)


class PricingResultV2(StrictAttributeModel):
    """保存报价模式、工作流依据和可选的规格价格。"""

    mode: str = Field(min_length=1)
    cost_price_analysis: dict[str, JsonValue]
    quantity_quotation: QuantityQuotationResultV2
    sku_prices: list[dict[str, JsonValue]] = Field(default_factory=list)
    sku_price_source: str = ""
    quotation_type: QuotationTypeResultV2 | None = None
    decision_source: str = Field(min_length=1)
    decision_reason_code: str = ""

    @property
    def by_quantity(self) -> bool:
        """有 1688 报价选项时以选项值为准，兼容仅返回模式的属性结果。"""
        return self.quotation_type.value == 2 if self.quotation_type else self.mode == "quantity"


class AttributeWorkflowOutputV2(StrictAttributeModel):
    """定义百炼属性工作流真实结果的 V2 根契约。"""

    selected_sku_codes: list[str] = Field(default_factory=list, exclude_if=lambda v: not v)
    sale_prop: dict[str, SalePropertyResultV2]
    images: WorkflowImagesResultV2
    category_name: str = Field(min_length=1)
    logistics_values: dict[str, JsonValue] = Field(default_factory=dict)
    title: str = ""
    sku_table: list[AttributeSkuResultV2] = Field(min_length=1)
    scene: Literal["cbu", "industry", "popular"]
    trade_values: dict[str, JsonValue] = Field(default_factory=dict)
    product_values: dict[str, JsonValue] = Field(default_factory=dict)
    workflow_schema_fingerprint: str = Field(alias="schema_hash", min_length=1)
    category_id: int = Field(gt=0)
    inventory_values: InventoryResultV2
    component_values: dict[str, JsonValue]
    cat_prop: dict[str, CategoryPropertyResultV2]
    pricing_values: PricingResultV2
    customization: CustomizationDraft | None = None

    @property
    def quantity_cost(self) -> Decimal | None:
        """只使用数量报价选定的同一组真实成本，旧结果可能没有成本。"""
        if not self.pricing_values.by_quantity:
            return None
        costs = {
            sku.cost_price.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
            if sku.cost_price is not None else None
            for sku in self.sku_table
        }
        return next(iter(costs)) if len(costs) == 1 else None

    @model_validator(mode="after")
    def validate_unique_skus(self) -> Self:
        """拒绝重复货号、远程 SKU 或销售属性组合。"""
        sku_codes = [sku.sku_code for sku in self.sku_table]
        if len(set(sku_codes)) != len(sku_codes):
            raise ValueError("sku_code 不能重复")
        sku_ids = [sku.sku_id for sku in self.sku_table]
        if len(set(sku_ids)) != len(sku_ids):
            raise ValueError("sku_id 不能重复")
        combinations = [
            tuple(sorted((item.name, str(item.value)) for item in sku.sale_attributes))
            for sku in self.sku_table
        ]
        if len(set(combinations)) != len(combinations):
            raise ValueError("SKU 销售属性组合不能重复")
        return self
