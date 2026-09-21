"""标题生成领域模型。

标题候选、修复请求等核心模型。
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


SlotType = Literal["主体词", "核心属性", "卖点", "长尾词", "营销词"]


class TitleCandidate(BaseModel):
    """单个标题候选。"""

    candidate_index: int = Field(description="候选序号（从 1 开始）")
    title: str = Field(description="生成的标题")
    title_direction: str | None = Field(
        default=None, description="标题方向（如 '卖点突出'、'属性丰富'）"
    )
    used_template_name: str | None = Field(default=None, description="使用的模板名称")
    difference_tags: list[str] = Field(
        default_factory=list, description="差异化标签"
    )
    risk_notes: str | None = Field(default=None, description="潜在风险提示")


class SlotIssue(BaseModel):
    """槽位问题。"""

    slot_type: SlotType = Field(description="问题槽位类型")
    issue_description: str = Field(description="问题描述")
    affected_candidates: list[int] = Field(description="受影响的候选索引列表")
    repair_strategy: str = Field(description="修复策略建议")
