"""验证关键词规划模型与确定性规范化服务。"""

from auto_listing.domain.keyword_planning import KeywordPlan, KeywordPlanningInput
from auto_listing.services.keyword_plan_normalizer import KeywordPlanNormalizer


def _planning_payload() -> dict:
    """构造覆盖主要关键词分组的规划结果。"""
    return {
        "product_anchor": "手套",
        "keyword_groups": {
            "core_keywords": [
                {"term_text": "手套", "priority": "P0"},
                {"term_text": "保暖手套", "priority": "P1"},
                {"term_text": "冬季手套", "priority": "P1"},
            ],
            "long_tail_words": [
                {"term_text": "骑行手套", "priority": "P2"},
                {"term_text": "触屏手套", "priority": "P2"},
            ],
            "attribute_words": [
                {"term_text": "纯棉", "priority": "P2"},
                {"term_text": "加厚", "priority": "P2"},
            ],
            "selling_point_words": [
                {"term_text": "防滑", "priority": "P2"},
                {"term_text": "保暖", "priority": "P2"},
            ],
            "marketing_words": [
                {"term_text": "热销", "priority": "P3"},
                {"term_text": "爆款", "priority": "P3"},
            ],
        },
        "blocked_terms": ["假货", "高仿"],
    }


def test_normalize_plan() -> None:
    """规划结果应保留分组、优先级、长度和禁用词。"""
    normalized = KeywordPlanNormalizer().normalize(_planning_payload())
    all_keywords = normalized.usable_keywords + normalized.reference_keywords
    by_text = {item.term_text: item for item in all_keywords}

    assert by_text["手套"].rank == "P0"
    assert by_text["手套"].char_unit_count == 4
    assert by_text["保暖手套"].rank == "P1"
    assert by_text["保暖手套"].char_unit_count == 8
    assert len(all_keywords) == 11
    assert normalized.blocked_terms == ["假货", "高仿"]
    assert normalized.validation_summary["by_rank"]["P0"] == 1


def test_generate_keyword_id() -> None:
    """相同词与分组应跨实例生成同一稳定 ID。"""
    first = KeywordPlanNormalizer().normalize(_planning_payload())
    second = KeywordPlanNormalizer().normalize(_planning_payload())
    first_ids = {item.term_text: item.keyword_id for item in first.usable_keywords}
    second_ids = {item.term_text: item.keyword_id for item in second.usable_keywords}

    assert first_ids == second_ids
    assert first_ids["手套"].startswith("kw_")
    assert first_ids["手套"] != first_ids["保暖手套"]


def test_same_text_in_different_groups_has_different_id() -> None:
    """同一文本位于不同语义分组时应使用不同 ID。"""
    normalized = KeywordPlanNormalizer().normalize(
        {
            "keyword_groups": {
                "core_keywords": [{"term_text": "手套", "priority": "P0"}],
                "attribute_words": [{"term_text": "手套", "priority": "P2"}],
            }
        }
    )

    assert len({item.keyword_id for item in normalized.usable_keywords}) == 2


def test_keyword_planning_input() -> None:
    """关键词规划输入应保存商品与候选词上下文。"""
    input_data = KeywordPlanningInput(
        product_name="手套",
        candidate_terms=["手套", "保暖", "冬季", "骑行"],
        category_name="服装配饰",
        brand_name="测试品牌",
        additional_context="适合冬季骑行使用",
    )

    assert input_data.product_name == "手套"
    assert len(input_data.candidate_terms) == 4
    assert input_data.category_name == "服装配饰"


def test_keyword_plan_model() -> None:
    """旧版规划领域模型仍应保持输入兼容。"""
    plan = KeywordPlan(
        product_anchor="手套",
        core_keywords=["保暖手套", "冬季手套"],
        long_tail_words=["骑行手套"],
        attribute_words=["纯棉"],
        selling_point_words=["防滑"],
        marketing_words=["热销"],
        blocked_terms=["假货"],
        reasoning="根据商品主体和候选词规划",
    )

    assert plan.product_anchor == "手套"
    assert len(plan.core_keywords) == 2
    assert plan.blocked_terms == ["假货"]


def test_normalize_plan_with_empty_lists() -> None:
    """空分组应返回空关键词并报告缺少 P0。"""
    normalized = KeywordPlanNormalizer().normalize(
        {"keyword_groups": {}, "blocked_terms": []}
    )

    assert normalized.usable_keywords == []
    assert normalized.reference_keywords == []
    assert normalized.blocked_terms == []
    assert "缺少 P0 核心词" in normalized.validation_summary["issues"]


def test_char_units_calculation_in_keywords() -> None:
    """关键词字符单位应按中文二单位、其他字符一单位计算。"""
    normalized = KeywordPlanNormalizer().normalize(
        {
            "keyword_groups": {
                "core_keywords": [
                    {"term_text": "Gloves 2024", "priority": "P0"},
                    {"term_text": "手套 Gloves", "priority": "P1"},
                ]
            }
        }
    )
    by_text = {item.term_text: item for item in normalized.usable_keywords}

    assert by_text["Gloves 2024"].char_unit_count == 11
    assert by_text["手套 Gloves"].char_unit_count == 11
