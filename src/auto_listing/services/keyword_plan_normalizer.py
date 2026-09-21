"""关键词规划整理服务（KeywordPlanNormalizer）。

原"脚本2/关键词规划整理"迁移为确定性 Service。
功能：
- 生成稳定 keyword_id
- 计算 char/char_unit count
- rank/state mapping
- validation
- 构造精简 title_planning_json 业务对象
"""

from __future__ import annotations

import hashlib
import re
from typing import Any
from pydantic import BaseModel, Field


class NormalizedKeyword(BaseModel):
    """规范化的关键词。"""

    keyword_id: str = Field(description="稳定的关键词ID")
    term_text: str = Field(description="关键词文本")
    char_count: int = Field(description="字符数（汉字）")
    char_unit_count: int = Field(description="字符单位数（中文=2，英数=1）")
    rank: str = Field(description="优先级等级：P0/P1/P2/P3/P4")
    state: str = Field(description="状态：usable/reference/blocked")
    category: str = Field(description="词类：core/attribute/selling_point等")
    sources: list[str] = Field(default_factory=list, description="来源列表")


class NormalizedKeywordPlan(BaseModel):
    """规范化的关键词规划结果。"""

    keyword_groups: dict = Field(description="关键词分组（可用词主结构）")
    usable_keywords: list[NormalizedKeyword] = Field(
        default_factory=list,
        description="可用关键词列表"
    )
    reference_keywords: list[NormalizedKeyword] = Field(
        default_factory=list,
        description="参考关键词列表"
    )
    blocked_keywords: list[NormalizedKeyword] = Field(
        default_factory=list,
        description="禁用关键词列表"
    )
    blocked_terms: list[str] = Field(
        default_factory=list,
        description="标题生成节点必须排除的原始禁用词"
    )
    validation_summary: dict = Field(
        default_factory=dict,
        description="验证总结"
    )


class KeywordPlanNormalizer:
    """关键词规划整理服务。

    确定性处理 LLM 输出的关键词规划结果。
    """

    def __init__(self):
        """初始化整理器。"""

    def normalize(self, llm_keyword_plan: dict) -> NormalizedKeywordPlan:
        """整理关键词规划结果。

        Args:
            llm_keyword_plan: LLM 输出的原始关键词规划

        Returns:
            NormalizedKeywordPlan: 规范化的关键词规划
        """
        # 提取 keyword_groups
        keyword_groups = llm_keyword_plan.get("keyword_groups", {})

        usable_keywords = []
        reference_keywords = []
        blocked_keywords = []

        # 处理普通分组和 context_words 下的人群、季节、场景分组。
        for group_name, keywords in self._iter_keyword_groups(keyword_groups):
            for kw_data in keywords:
                if isinstance(kw_data, str):
                    # 简单字符串格式
                    kw_data = {"term_text": kw_data, "rank": "P2"}

                if not isinstance(kw_data, dict):
                    continue

                # 生成规范化关键词
                normalized = self._normalize_keyword(kw_data, group_name)

                # 分类
                if normalized.state == "usable":
                    usable_keywords.append(normalized)
                elif normalized.state == "reference":
                    reference_keywords.append(normalized)
                elif normalized.state == "blocked":
                    blocked_keywords.append(normalized)

        blocked_terms = list(dict.fromkeys(
            str(term).strip()
            for term in llm_keyword_plan.get("blocked_terms", [])
            if str(term).strip()
        ))
        existing_blocked = {item.term_text for item in blocked_keywords}
        for term in blocked_terms:
            if term not in existing_blocked:
                blocked_keywords.append(self._normalize_keyword(
                    {"term_text": term, "priority": "P4"},
                    "blocked_terms",
                ))

        # 验证
        validation_summary = self._validate(usable_keywords)

        return NormalizedKeywordPlan(
            keyword_groups=keyword_groups,
            usable_keywords=usable_keywords,
            reference_keywords=reference_keywords,
            blocked_keywords=blocked_keywords,
            blocked_terms=blocked_terms,
            validation_summary=validation_summary
        )

    def _normalize_keyword(self, kw_data: dict, group_name: str) -> NormalizedKeyword:
        """规范化单个关键词。"""
        term_text = kw_data.get("term_text", "")

        # 生成稳定 ID
        keyword_id = self._generate_keyword_id(term_text, group_name)

        # 计算字符数
        char_count = self._count_chars(term_text)
        char_unit_count = self._count_char_units(term_text)

        # 提取 rank 和 state
        rank = kw_data.get("priority", kw_data.get("rank", "P2"))
        state = self._map_state(kw_data)

        # 提取类别
        category = kw_data.get("category", group_name)

        # 提取来源
        sources = kw_data.get("sources", [])
        if not sources and "source" in kw_data:
            sources = [kw_data["source"]]

        return NormalizedKeyword(
            keyword_id=keyword_id,
            term_text=term_text,
            char_count=char_count,
            char_unit_count=char_unit_count,
            rank=rank,
            state=state,
            category=category,
            sources=sources
        )

    def _iter_keyword_groups(self, keyword_groups: dict):
        """执行 _iter_keyword_groups 对应的处理逻辑。"""
        context_name_map = {
            "audience": "audience_words",
            "season": "season_words",
            "scenario": "scenario_words",
        }
        for group_name, keywords in keyword_groups.items():
            if group_name == "context_words" and isinstance(keywords, dict):
                for context_name, context_keywords in keywords.items():
                    if isinstance(context_keywords, list):
                        yield context_name_map.get(context_name, context_name), context_keywords
            elif isinstance(keywords, list):
                yield group_name, keywords

    def _generate_keyword_id(self, term_text: str, group_name: str) -> str:
        """生成稳定的关键词 ID。"""
        prefix = group_name[:3].lower()
        digest = hashlib.sha256(
            f"{group_name}\0{term_text}".encode("utf-8")
        ).hexdigest()[:12]
        return f"kw_{prefix}_{digest}"

    def _count_chars(self, text: str) -> int:
        """计算字符数（只计算汉字）。"""
        # 匹配中文字符
        chinese_pattern = re.compile(r'[一-鿿]')
        return len(chinese_pattern.findall(text))

    def _count_char_units(self, text: str) -> int:
        """计算字符单位数（中文=2，英数=1）。"""
        units = 0
        for char in text:
            if '一' <= char <= '鿿':  # 中文
                units += 2
            else:  # 英文、数字、符号
                units += 1
        return units

    def _map_state(self, kw_data: dict) -> str:
        """映射状态。"""
        # 从 rank 推断 state
        rank = kw_data.get("priority", kw_data.get("rank", "P2"))

        if rank in ["P0", "P1", "P2"]:
            return "usable"
        elif rank == "P3":
            return "reference"
        elif rank == "P4":
            return "blocked"
        else:
            # 从 planning_status 判断
            status = kw_data.get("planning_status", "")
            if "excluded" in status or "blocked" in status:
                return "blocked"
            elif "review" in status or "reference" in status:
                return "reference"
            else:
                return "usable"

    def _validate(self, usable_keywords: list[NormalizedKeyword]) -> dict:
        """验证关键词。"""
        validation_summary: dict[str, Any] = {
            "total_usable": len(usable_keywords),
            "by_rank": {},
            "by_category": {},
            "issues": []
        }

        # 按 rank 统计
        for kw in usable_keywords:
            validation_summary["by_rank"][kw.rank] = validation_summary["by_rank"].get(kw.rank, 0) + 1
            validation_summary["by_category"][kw.category] = validation_summary["by_category"].get(kw.category, 0) + 1

        # 检查 P0 数量
        p0_count = validation_summary["by_rank"].get("P0", 0)
        if p0_count == 0:
            validation_summary["issues"].append("缺少 P0 核心词")
        elif p0_count > 1:
            validation_summary["issues"].append(f"P0 核心词过多（{p0_count}个）")

        return validation_summary
