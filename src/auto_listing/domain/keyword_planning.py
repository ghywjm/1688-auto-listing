"""关键词规划器的领域模型。

使用 LangChain Structured Output 实现关键词规划。
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


class KeywordPriority(StrEnum):
    """关键词优先级。"""

    P0 = "P0"  # 商品主体（唯一）
    P1 = "P1"  # 核心关键词
    P2 = "P2"  # 重要修饰词
    P3 = "P3"  # 次要修饰词


class KeywordGroup(StrEnum):
    """关键词分组。"""

    CORE_KEYWORDS = "core_keywords"  # 核心关键词
    LONG_TAIL_WORDS = "long_tail_words"  # 长尾词
    ATTRIBUTE_WORDS = "attribute_words"  # 属性词
    DESCRIPTION_WORDS = "description_words"  # 描述词
    SELLING_POINT_WORDS = "selling_point_words"  # 卖点词
    MARKETING_WORDS = "marketing_words"  # 营销词
    POSITIONING_WORDS = "positioning_words"  # 定位词
    CONTEXT_WORDS = "context_words"  # 场景词


class Keyword(BaseModel):
    """单个关键词。"""

    keyword_id: str = Field(description="关键词唯一 ID")
    text: str = Field(description="关键词文本")
    priority: KeywordPriority = Field(description="优先级（P0/P1/P2/P3）")
    group: KeywordGroup = Field(description="所属分组")
    char_count: int = Field(description="字符数")
    char_units: int = Field(description="字符单位（中文 2，英文 1）")
    source: str | None = Field(default=None, description="来源（peer/user/system）")


class ContextWords(BaseModel):
    """场景上下文词。"""

    audience: list[str] = Field(default_factory=list, description="目标受众")
    season: list[str] = Field(default_factory=list, description="季节")
    scenario: list[str] = Field(default_factory=list, description="使用场景")


class KeywordPlan(BaseModel):
    """关键词规划结果。

    这是 LLM 通过 Structured Output 生成的结果。
    """

    product_anchor: str = Field(
        description="商品主体（P0，唯一）。必须从 candidate_terms 中选择。"
    )

    core_keywords: list[str] = Field(
        default_factory=list,
        description="核心关键词（P1）。必须从 candidate_terms 中选择。",
    )

    long_tail_words: list[str] = Field(
        default_factory=list,
        description="长尾词（P2/P3）。必须从 candidate_terms 中选择或合法拆分。",
    )

    attribute_words: list[str] = Field(
        default_factory=list,
        description="属性词（如颜色、材质、尺寸）。",
    )

    description_words: list[str] = Field(
        default_factory=list,
        description="描述词（如优质、精美、耐用）。",
    )

    selling_point_words: list[str] = Field(
        default_factory=list,
        description="卖点词（如防滑、保暖、透气）。",
    )

    marketing_words: list[str] = Field(
        default_factory=list,
        description="营销词（如热销、新款、爆款）。",
    )

    positioning_words: list[str] = Field(
        default_factory=list,
        description="定位词（如高端、性价比、入门）。",
    )

    context_words: ContextWords = Field(
        default_factory=ContextWords,
        description="场景上下文词。",
    )

    blocked_terms: list[str] = Field(
        default_factory=list,
        description="不应使用的词（违禁词、竞品词等）。",
    )

    reasoning: str | None = Field(
        default=None,
        description="规划理由（可选）。",
    )


class KeywordPlanningInput(BaseModel):
    """关键词规划的输入。"""

    product_name: str = Field(description="商品名称")
    candidate_terms: list[str] = Field(
        description="候选词列表（来自同行标题、SYCM、用户输入等）"
    )
    category_name: str | None = Field(default=None, description="类目名称")
    brand_name: str | None = Field(default=None, description="品牌名称")
    additional_context: str | None = Field(
        default=None, description="额外上下文信息"
    )


class NormalizedKeywordPlan(BaseModel):
    """标准化后的关键词规划。

    从 LLM 输出转换为带 ID、字符单位的结构化对象。
    """

    product_anchor: Keyword
    keywords: list[Keyword] = Field(default_factory=list)
    blocked_terms: list[str] = Field(default_factory=list)
    planning_json: dict = Field(
        default_factory=dict, description="精简的规划 JSON（用于传递给标题生成）"
    )
