"""属性本地化初始解析阶段的可持久化中间结果。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from auto_listing.domain.attribute_facts import (
    JushuitanProductFacts,
    NormalizedPeerEvidence,
    ResolvedAttributeValue,
)
from auto_listing.domain.marketplace import CategorySelection, NormalizedSchema


class AttributeResolution(BaseModel):
    """保存类目、实时 Schema、JST 事实和初始普通属性解析结果。"""

    model_config = ConfigDict(extra="forbid")

    product_name: str = Field(min_length=1)
    category: CategorySelection
    normalized_schema: NormalizedSchema
    jushuitan_facts: JushuitanProductFacts | None = None
    peer_evidence: NormalizedPeerEvidence | None = None
    item_values: dict[str, ResolvedAttributeValue] = Field(default_factory=dict)
