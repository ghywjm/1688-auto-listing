"""定义可由属性工作流选择的商品定制服务模型。"""
from __future__ import annotations
from pydantic import BaseModel, Field

class CustomServiceValue(BaseModel):
    """表示一个定制服务的可选 V 值。"""
    value_id: int = Field(gt=0)
    name: str
    is_default: bool = False
    image_url: str | None = None

class CustomServiceProp(BaseModel):
    """表示一个定制服务属性及其候选值。"""
    prop_id: int = Field(gt=0)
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
    prop_id: int = Field(gt=0)
    value_ids: list[int] = Field(min_length=1)

class CustomizationDraft(BaseModel):
    """保存草稿中的定制服务选择。"""
    enabled: bool = False
    snapshot_id: str = ""
    selections: list[CustomizationSelection] = Field(default_factory=list)

    @property
    def value_ids(self) -> list[int]:
        """返回去重后的定制服务 V 值 ID。"""
        result: list[int] = []
        for selection in self.selections:
            for value_id in selection.value_ids:
                if value_id not in result:
                    result.append(value_id)
        return result
