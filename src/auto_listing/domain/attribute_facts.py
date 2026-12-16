"""属性本地化使用的聚水潭商品事实和同行候选模型。"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from pydantic import BaseModel, ConfigDict, Field


class AttributeFactModel(BaseModel):
    """为属性事实提供禁止未知字段的严格模型基类。"""

    model_config = ConfigDict(extra="forbid")


class JushuitanSkuFact(AttributeFactModel):
    """保存一个来自聚水潭的真实 SKU 及其商业事实。"""

    sku_id: str = Field(min_length=1)
    sku_code: str = Field(min_length=1)
    properties_value: str = ""
    barcode: str = ""
    cost_price: Decimal | None = Field(default=None, ge=0)
    purchase_price: Decimal | None = Field(default=None, ge=0)
    sale_price: Decimal | None = Field(default=None, ge=0)
    stock: int = Field(default=0, ge=0)
    weight_g: Decimal | None = Field(default=None, ge=0)
    length_cm: Decimal | None = Field(default=None, ge=0)
    width_cm: Decimal | None = Field(default=None, ge=0)
    height_cm: Decimal | None = Field(default=None, ge=0)
    source_pic: str = ""
    volume: Decimal | None = Field(default=None, ge=0)
    product_code: str = ""
    attributes: dict[str, str] = Field(default_factory=dict)


class JushuitanProductFacts(AttributeFactModel):
    """保存聚水潭一次商品查询的稳定事实集合。"""

    product_name: str = Field(min_length=1)
    product_code: str = ""
    category_id: int | None = Field(default=None, gt=0)
    skus: list[JushuitanSkuFact] = Field(min_length=1)
    attributes: dict[str, str] = Field(default_factory=dict)

    @property
    def pricing_costs(self) -> list[Decimal | None]:
        """同款 SKU 整组使用采购价，采购价不齐时整组使用成本价。"""
        if all(sku.purchase_price is not None for sku in self.skus):
            return [sku.purchase_price for sku in self.skus]
        return [sku.cost_price for sku in self.skus]

    @property
    def uniform_cost(self) -> Decimal | None:
        """返回全部规格一致的成本价。"""
        costs = {
            price.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
            if price is not None else None
            for price in self.pricing_costs
        }
        return next(iter(costs)) if len(costs) == 1 else None


class PeerAttributeCandidate(AttributeFactModel):
    """保存一个同行真实属性候选及其来源统计。"""

    property_name: str = Field(min_length=1)
    value_text: str = Field(min_length=1)
    occurrence_count: int = Field(default=1, ge=1)
    attribute_row_count: int = Field(default=1, ge=1)
    frequency_within_attribute: float = Field(default=0, ge=0, le=1)
    overall_frequency: float = Field(default=0, ge=0, le=1)
    source_peer_ids: list[str] = Field(default_factory=list)


class PeerAttributeStat(AttributeFactModel):
    """保存一个同行属性在同行集合中的统计摘要。"""

    property_name: str = Field(min_length=1)
    coverage: float = Field(ge=0, le=1)
    occurrence_count: int = Field(default=0, ge=0)
    attribute_row_count: int = Field(default=0, ge=0)
    missing_count: int = Field(default=0, ge=0)
    distinct_count: int = Field(default=0, ge=0)
    top_value: str = ""
    value_counts: dict[str, int] = Field(default_factory=dict)
    source_peer_ids: list[str] = Field(default_factory=list)


class NormalizedPeerEvidence(AttributeFactModel):
    """同行属性清洗后的规范化证据集合。"""

    peer_count: int = Field(default=0, ge=0)
    candidates: list[PeerAttributeCandidate] = Field(default_factory=list)
    statistics: list[PeerAttributeStat] = Field(default_factory=list)
    products: list[dict[str, object]] = Field(default_factory=list)
    cleaning_summary: dict[str, int] = Field(default_factory=dict)


class ResolvedAttributeValue(AttributeFactModel):
    """保存确定性 Resolver 为 Schema 属性选择的最终展示值。"""

    property_name: str = Field(min_length=1)
    value_text: str = ""
    value: object | None = None
    source: str = Field(min_length=1)
    confidence: str = Field(default="high", min_length=1)
