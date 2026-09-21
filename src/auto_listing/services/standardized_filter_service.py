"""标准化过滤服务。

根据多模态审核结果过滤不相关关键词。
对应工作流中的"标准化过滤节点"。
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class VisualFilterResult(BaseModel):
    """视觉过滤结果。"""

    success: bool = True
    filter_applied: bool = True
    remove_term_ids: list[str] = Field(default_factory=list)
    remove_keywords: list[str] = Field(default_factory=list)
    removed_items_count: int = 0
    removed_items: list[dict] = Field(default_factory=list)
    original_filter_summary: dict = Field(default_factory=dict)
    visual_product_anchor: dict = Field(default_factory=dict)


class StandardizedFilterService:
    """标准化过滤服务。

    功能：
    根据多模态审核结果（ImageKeywordFilterService 的输出）
    从标准化的候选词表中移除不相关的关键词。
    """

    def filter_by_visual_audit(
        self,
        standardized_result: dict,
        visual_audit_result: dict,
    ) -> dict:
        """根据多模态审核结果过滤候选词。

        Args:
            standardized_result: 关键词标准化结果（CandidateTermsStandardizer 的输出）
            visual_audit_result: 多模态审核结果（ImageKeywordFilterService 的输出）

        Returns:
            dict: 过滤后的标准化结果
        """
        # 提取要移除的词
        remove_term_ids = visual_audit_result.get("remove_term_ids", [])
        remove_keywords = visual_audit_result.get("remove_keywords", [])

        # 构建移除映射
        remove_id_set = set(str(tid).strip() for tid in remove_term_ids)
        remove_keyword_set = set(str(kw).strip() for kw in remove_keywords)

        # 过滤 candidate_terms
        candidate_terms = standardized_result.get("candidate_terms", [])
        filtered_terms = []
        removed_items = []

        for term in candidate_terms:
            should_remove = False

            # 检查 term_id
            if term.get("term_id") and str(term["term_id"]).strip() in remove_id_set:
                should_remove = True

            # 检查 keyword
            keyword = term.get("term_text") or term.get("keyword") or ""
            if str(keyword).strip() in remove_keyword_set:
                should_remove = True

            if should_remove:
                removed_items.append({
                    "term_id": term.get("term_id"),
                    "keyword": keyword
                })
            else:
                filtered_terms.append(term)

        # 递归过滤其他字段中的词
        recursive_result = self._filter_dict_recursive(
            standardized_result,
            remove_id_set,
            remove_keyword_set,
            removed_items
        )
        if not isinstance(recursive_result, dict):
            raise TypeError("标准化过滤的顶层结果必须是字典")
        result: dict[str, Any] = recursive_result

        # 更新 candidate_terms
        result["candidate_terms"] = filtered_terms
        source_stats = dict(result.get("source_stats", {}))
        source_stats["candidate_term_count"] = len(filtered_terms)
        source_stats["active_candidate_count"] = sum(
            1 for term in filtered_terms
            if term.get("planning_status", "candidate") not in {"excluded", "blocked"}
        )
        result["source_stats"] = source_stats

        # 添加过滤结果信息
        result["visual_filter_result"] = {
            "success": visual_audit_result.get("success", True),
            "filter_applied": True,
            "remove_term_ids": remove_term_ids,
            "remove_keywords": remove_keywords,
            "removed_items_count": len(removed_items),
            "removed_items": removed_items,
            "original_filter_summary": visual_audit_result.get("filter_summary", {}),
            "visual_product_anchor": visual_audit_result.get("visual_product_anchor", {})
        }

        # 添加警告
        if "warnings" not in result:
            result["warnings"] = []
        result["warnings"].append(
            "已根据多模态相关性审核结果移除明显不相关关键词，仅按 remove_term_ids/remove_keywords 执行过滤"
        )

        return result

    def _filter_dict_recursive(
        self,
        data: dict | list | str,
        remove_id_set: set,
        remove_keyword_set: set,
        removed_items: list
    ) -> dict | list | str:
        """递归过滤字典中的词。

        Args:
            data: 要过滤的数据
            remove_id_set: 要移除的 term_id 集合
            remove_keyword_set: 要移除的 keyword 集合
            removed_items: 已移除项的记录

        Returns:
            过滤后的数据
        """
        # 跳过的键（不递归过滤）
        skip_keys = {
            "metrics", "raw_records", "source_detail",
            "sources", "raw_sources", "source_cn", "origin_types"
        }

        if isinstance(data, dict):
            dict_result: dict = {}
            for key, value in data.items():
                if key in skip_keys:
                    dict_result[key] = value
                else:
                    dict_result[key] = self._filter_dict_recursive(
                        value, remove_id_set, remove_keyword_set, removed_items
                    )
            return dict_result

        elif isinstance(data, list):
            list_result: list = []
            for item in data:
                # 检查是否是词对象
                if isinstance(item, dict) and self._is_term_like(item):
                    if not self._should_remove_term(item, remove_id_set, remove_keyword_set):
                        list_result.append(item)
                    else:
                        removed_items.append({
                            "term_id": item.get("term_id"),
                            "keyword": self._get_keyword(item)
                        })
                elif isinstance(item, str):
                    if str(item).strip() not in remove_keyword_set:
                        list_result.append(item)
                    else:
                        removed_items.append({
                            "term_id": None,
                            "keyword": item
                        })
                else:
                    list_result.append(self._filter_dict_recursive(
                        item, remove_id_set, remove_keyword_set, removed_items
                    ))
            return list_result

        else:
            return data

    def _is_term_like(self, item: dict) -> bool:
        """判断是否是词对象。"""
        return any(key in item for key in [
            "term_id", "keyword", "term_text",
            "word", "term", "normalized_text"
        ])

    def _get_keyword(self, item: dict) -> str | None:
        """获取词对象的关键词。"""
        for key in ["keyword", "term_text", "normalized_text", "word", "term"]:
            if key in item and item[key]:
                return str(item[key])
        return None

    def _should_remove_term(
        self,
        item: dict,
        remove_id_set: set,
        remove_keyword_set: set
    ) -> bool:
        """判断词对象是否应该被移除。"""
        # 检查 term_id
        if "term_id" in item and str(item["term_id"]).strip() in remove_id_set:
            return True

        # 检查 keyword
        keyword = self._get_keyword(item)
        if keyword and str(keyword).strip() in remove_keyword_set:
            return True

        return False
