"""定义运营工作簿解析后的稳定配置契约。"""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue


class StrictOperationsModel(BaseModel):
    """禁止运营配置混入未声明字段。"""

    model_config = ConfigDict(extra="forbid")


class QuantityPriceRange(StrictOperationsModel):
    """表示一个数量起点和对应单价。"""

    begin_amount: int = Field(gt=0)
    unit_price: Decimal = Field(gt=0, decimal_places=4)


class QuantityPricingRule(StrictOperationsModel):
    """表示一个版本化数量报价规则。"""

    rule_id: str = Field(min_length=1)
    priority: int
    category_id: int = Field(gt=0)
    style_code: str = Field(min_length=1)
    currency: Literal["CNY"]
    rule_version: str = Field(min_length=1)
    ranges: list[QuantityPriceRange] = Field(min_length=1)


class LogisticsProfile(StrictOperationsModel):
    """表示发货地和运费模板选择。"""

    profile_id: str = Field(min_length=1)
    category_id: int = Field(gt=0)
    style_code: str = Field(min_length=1)
    send_address_id: int = Field(gt=0)
    freight_type: str = Field(min_length=1)
    freight_template_id: int = Field(gt=0)
    freight_template_name: str = Field(min_length=1)


class CommonDefaults(StrictOperationsModel):
    """表示与物流 profile 关联的通用交易默认值。"""

    profile_id: str = Field(min_length=1)
    cbu_unit: JsonValue
    minimum_order: int = Field(gt=0)
    online_trade: JsonValue
    inventory_reduce: JsonValue
    supply_type: JsonValue
    upshelf_time: JsonValue


class EffectiveOperationsProfile(StrictOperationsModel):
    """保存任务匹配成功后可锁定的完整运营配置。"""

    profile_id: str = Field(min_length=1)
    pricing: QuantityPricingRule
    logistics: LogisticsProfile
    common: CommonDefaults
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
