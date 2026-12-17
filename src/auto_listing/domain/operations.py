"""定义运营工作簿解析后的稳定配置契约。"""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class StrictOperationsModel(BaseModel):
    """禁止运营配置混入未声明字段。"""

    model_config = ConfigDict(extra="forbid")


class QuantityPriceRange(StrictOperationsModel):
    """表示一个数量起点和对应单价。"""

    begin_amount: int = Field(gt=0)
    unit_price: Decimal = Field(gt=0, decimal_places=4)


class QuantityPricingRule(StrictOperationsModel):
    """表示数量报价规则，rule_id/rule_version/category_id 由解析器自动生成。"""

    style_code: str = Field(min_length=1)
    ranges: list[QuantityPriceRange] = Field(min_length=1)
    rule_id: str = Field(min_length=1)
    rule_version: str = Field(min_length=1)
    category_id: int = Field(gt=0)
    currency: Literal["CNY"] = "CNY"


class SpecificationPricingRule(StrictOperationsModel):
    """不同商品编码各自的一件起单价，未配置的规格沿用聚水潭基本售价。"""

    sku_prices: dict[str, Decimal]


class LogisticsProfile(StrictOperationsModel):
    """表示已在当前店铺确认的运费模板，名称用于展示，ID 用于发布。"""

    style_code: str = Field(min_length=1)
    freight_template_name: str = Field(min_length=1)
    freight_template_id: int = Field(gt=0)


class EffectiveOperationsProfile(StrictOperationsModel):
    """保存任务匹配成功后可锁定的完整运营配置。"""

    pricing: QuantityPricingRule | SpecificationPricingRule | None = None
    logistics: LogisticsProfile
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
