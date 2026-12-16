"""定义可由属性工作流选择的商品定制服务模型。"""

from __future__ import annotations
from pydantic import BaseModel, Field, PositiveInt, model_validator

MAX_CUSTOM_VALUES = 4


class CustomServiceValue(BaseModel):
    """表示一个定制服务的可选 V 值。"""

    value_id: int = Field(gt=0)
    name: str
    is_default: bool = False
    image_url: str | None = None


class CustomServiceProp(BaseModel):
    """表示一个定制服务属性及其候选值。"""

    prop_id: int
    name: str
    type: str = ""
    values: list[CustomServiceValue] = Field(default_factory=list)


class CustomServiceQueryResult(BaseModel):
    """表示供工作流使用的定制服务查询结果。"""

    category_id: int = Field(gt=0)
    category_path: list[int] = Field(min_length=3, max_length=3)
    snapshot_id: str
    services: list[CustomServiceProp] = Field(default_factory=list)


class CustomizationSelection(BaseModel):
    """表示工作流对一个定制服务属性的选择。"""

    prop_id: int
    value_ids: list[PositiveInt] = Field(min_length=1)


class CustomizationDraft(BaseModel):
    """保存草稿中的定制服务选择。"""

    enabled: bool = False
    snapshot_id: str = ""
    selections: list[CustomizationSelection] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_selections(self) -> CustomizationDraft:
        """校验启用状态、分组唯一性和总选择数。"""
        if self.enabled != bool(self.selections):
            raise ValueError("定制服务启用状态和所选项不一致")
        ids = self.value_ids
        if len(ids) > MAX_CUSTOM_VALUES:
            raise ValueError(f"最多选择 {MAX_CUSTOM_VALUES} 个定制项")
        if len(ids) != len(set(ids)):
            raise ValueError("定制服务不能重复选择")
        if len({s.prop_id for s in self.selections}) != len(self.selections):
            raise ValueError("同一属性的定制项请合并选择")
        return self

    @property
    def value_ids(self) -> list[int]:
        """按属性分组顺序返回已校验的定制服务值。"""
        return [value for selection in self.selections for value in selection.value_ids]
