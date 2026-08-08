"""定义 1688 买家保障服务查询结果的标准领域模型。"""

from __future__ import annotations

from pydantic import BaseModel, Field


class PtsTagModel(BaseModel):
    """表示买家保障查询返回的一项具体服务及账号开通状态。"""

    service_code: str = Field(validation_alias="serviceCode")
    service_name: str = Field(validation_alias="serviceName")
    status: str
    required: bool = False


class PtsTagGroup(BaseModel):
    """表示买家保障查询返回的一个服务分组及其单选/多选/阶梯模式。"""

    group_service_code: str | None = Field(default=None, validation_alias="groupServiceCode")
    group_name: str | None = Field(default=None, validation_alias="groupName")
    required: bool = False
    is_multi: bool = Field(default=False, validation_alias="isMulti")
    tag_mode: str = Field(validation_alias="tagMode")
    tag_models: list[PtsTagModel] = Field(default_factory=list, validation_alias="tagModels")


class PtsTagQueryResult(BaseModel):
    """表示 alibaba.product.ptsTag.query 返回的账号级买家保障服务列表。"""

    pts_tag_models: list[PtsTagModel] = Field(default_factory=list, validation_alias="ptsTagModels")
    pts_tag_groups: list[PtsTagGroup] = Field(default_factory=list, validation_alias="ptsTagGroups")
