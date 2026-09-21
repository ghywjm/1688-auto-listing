"""Title Capability 集成测试。

测试 Phase 2 完整流程的集成（不调用真实 LLM）。
"""


from auto_listing.domain.keyword_planning import (
    Keyword,
    KeywordGroup,
    KeywordPriority,
    NormalizedKeywordPlan,
)
from auto_listing.domain.title_models import SlotIssue, TitleCandidate
from auto_listing.services.title_validator import (
    calculate_char_units,
    validate_title_hard_rules,
)


def test_calculate_char_units_integration():
    """测试字符单位计算（集成验证）。"""
    # 30 个中文字符 = 60 单位（边界值）
    title = "优质防滑保暖手套冬季骑行手套加厚触屏手套防风防滑骑行手套四季"
    units = calculate_char_units(title)
    assert units == 60

    # 混合中英文
    title_mixed = "iPhone15 手机壳 透明防摔"
    units_mixed = calculate_char_units(title_mixed)
    # iPhone15 = 8 单位，空格 = 1，手机壳 = 6，空格 = 1，透明防摔 = 8
    # 总计：8 + 1 + 6 + 1 + 8 = 24
    assert units_mixed == 24


def test_validate_title_hard_rules_integration():
    """测试硬规则验证（集成验证）。"""
    # 合格标题
    valid_title = "手套" + "保" * 28
    result = validate_title_hard_rules(valid_title)
    assert result.is_valid
    assert result.char_units == 60
    assert result.violation_reason is None

    # 字符超限
    long_title = "优质防滑保暖手套冬季骑行手套加厚触屏手套防风防滑骑行手套四季通用"
    result_long = validate_title_hard_rules(long_title)
    assert not result_long.is_valid
    assert result_long.char_units > 60


def test_normalized_keyword_plan_structure():
    """测试标准化关键词规划结构。"""
    plan = NormalizedKeywordPlan(
        product_anchor=Keyword(
            keyword_id="anchor_001",
            text="手套",
            priority=KeywordPriority.P0,
            group=KeywordGroup.CORE_KEYWORDS,
            char_units=4,
            char_count=2,
        ),
        keywords=[
            Keyword(
                keyword_id="kw_001",
                text="防滑",
                priority=KeywordPriority.P1,
                group=KeywordGroup.ATTRIBUTE_WORDS,
                char_units=4,
                char_count=2,
            ),
            Keyword(
                keyword_id="kw_002",
                text="保暖",
                priority=KeywordPriority.P1,
                group=KeywordGroup.ATTRIBUTE_WORDS,
                char_units=4,
                char_count=2,
            ),
        ],
        blocked_terms=["假冒", "高仿"],
    )

    assert plan.product_anchor.text == "手套"
    assert len(plan.keywords) == 2
    assert plan.keywords[0].priority == KeywordPriority.P1
    assert len(plan.blocked_terms) == 2


def test_title_candidate_structure():
    """测试标题候选结构。"""
    candidate = TitleCandidate(
        candidate_index=1,
        title="优质防滑保暖手套 冬季骑行手套",
        title_direction="卖点突出",
        used_template_name="template_1",
        difference_tags=["强调防滑", "包含季节"],
        risk_notes=None,
    )

    assert candidate.candidate_index == 1
    assert "防滑" in candidate.title
    assert candidate.title_direction == "卖点突出"
    assert len(candidate.difference_tags) == 2


def test_slot_issue_structure():
    """测试槽位问题结构。"""
    issue = SlotIssue(
        slot_type="营销词",
        issue_description="字符超限（62 > 60）",
        affected_candidates=[1, 3, 5],
        repair_strategy="删除或缩短营销词",
    )

    assert issue.slot_type == "营销词"
    assert len(issue.affected_candidates) == 3
    assert "删除" in issue.repair_strategy


def test_phase2_data_flow():
    """测试 Phase 2 数据流转。"""
    # 1. 关键词规划
    plan = NormalizedKeywordPlan(
        product_anchor=Keyword(
            keyword_id="anchor_001",
            text="手套",
            priority=KeywordPriority.P0,
            group=KeywordGroup.CORE_KEYWORDS,
            char_units=4,
            char_count=2,
        ),
        keywords=[
            Keyword(
                keyword_id="kw_001",
                text="防滑",
                priority=KeywordPriority.P1,
                group=KeywordGroup.ATTRIBUTE_WORDS,
                char_units=4,
                char_count=2,
            ),
        ],
        blocked_terms=[],
    )

    # 2. 标题候选
    candidate = TitleCandidate(
        candidate_index=1,
        title="手套" + "防" * 28,
        title_direction="属性突出",
        used_template_name="template_1",
        difference_tags=["核心属性在前"],
        risk_notes=None,
    )

    # 3. 硬规则验证
    validation_result = validate_title_hard_rules(candidate.title)
    assert validation_result.is_valid

    # 4. 槽位问题识别（假设发现问题）
    issue = SlotIssue(
        slot_type="卖点",
        issue_description="缺少卖点词",
        affected_candidates=[1],
        repair_strategy="添加卖点关键词",
    )

    # 验证数据流完整性
    assert plan.product_anchor.text == "手套"
    assert candidate.title == "手套" + "防" * 28
    assert issue.slot_type == "卖点"
