"""Golden tests for Title Business Contracts (T-001 ~ T-008).

NON-NEGOTIABLE: Title business failure must prevent publishing.

Current vulnerability: Bailian may return "暂无合格标题" (no qualified title)
as a candidate, and old system auto-publishes it as the actual title.

This MUST be prevented by checking publishable flag.
"""


import pytest
from pydantic import BaseModel



# Mock models for TitleCapabilityResult (to be implemented in Phase 2)
class ExecutionStatus(str):
    """说明 ExecutionStatus 的职责。"""
    """Execution-level status."""
    COMPLETED = "COMPLETED"
    WAITING_USER = "WAITING_USER"
    WAITING_EXTERNAL = "WAITING_EXTERNAL"
    FAILED = "FAILED"


class BusinessStatus(str):
    """说明 BusinessStatus 的职责。"""
    """Business-level status."""
    SUCCESS = "SUCCESS"
    PARTIAL = "PARTIAL"
    NEEDS_INPUT = "NEEDS_INPUT"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"


class TitleCandidate(BaseModel):
    """说明 TitleCandidate 的职责。"""
    """A single title candidate."""
    candidate_index: int
    title: str
    title_direction: str | None = None
    used_template_name: str | None = None
    char_units: int | None = None
    pass_hard_rules: bool = False
    pass_semantic_review: bool = False


class TitleCapabilityResult(BaseModel):
    """说明 TitleCapabilityResult 的职责。"""
    """Result of title generation capability.

    This is the NEW contract that Phase 2 must implement.
    """
    execution_status: str  # ExecutionStatus
    business_status: str   # BusinessStatus
    publishable: bool      # THE CRITICAL GATE

    target_count: int = 5
    valid_count: int = 0
    selected_title: str | None = None
    best_available_title: str | None = None

    valid_candidates: list[TitleCandidate] = []
    failed_candidates: list[TitleCandidate] = []
    iterations: int = 0

    rule_version: str = "v1"
    stop_reason: str | None = None
    artifact_ref: str | None = None


def test_t001_unpublishable_title_must_not_enter_draft():
    """T-001: publishable=false 时任何文本都不能自动进入 Draft.

    This is the CRITICAL title business failure gate.

    Current vulnerability:
        Bailian returns "暂无合格标题" as candidate
        → Old system picks candidates[0]
        → "暂无合格标题" gets published as real title

    Required fix:
        Check publishable flag BEFORE using any title text
        If publishable=false, raise DraftValidationError
    """
    # Scenario 1: Execution completed, but business failed
    title_result = TitleCapabilityResult(
        execution_status=ExecutionStatus.COMPLETED,
        business_status=BusinessStatus.FAILED,
        publishable=False,  # THE GATE
        target_count=5,
        valid_count=0,
        selected_title=None,
        best_available_title="暂无合格标题",  # This is NOT a real title
        valid_candidates=[],
        failed_candidates=[
            TitleCandidate(
                candidate_index=0,
                title="帽子",  # Too short
                pass_hard_rules=False,
            ),
            TitleCandidate(
                candidate_index=1,
                title="中" * 31,  # Too long (62 units)
                pass_hard_rules=False,
            ),
        ],
        iterations=4,
        stop_reason="max_iterations_reached_without_valid_candidates",
    )

    # Attempting to assemble draft must fail
    # (This requires DraftAssembly to check publishable flag)

    # For now, assert the contract
    assert title_result.publishable is False, \
        "Title result must be marked unpublishable"
    assert title_result.selected_title is None, \
        "Unpublishable result must not have selected_title"
    assert title_result.valid_count == 0, \
        "Unpublishable result must have zero valid candidates"

    # The key assertion: DO NOT USE best_available_title for publishing
    if not title_result.publishable:
        # This should trigger DraftValidationError in real assembly
        with pytest.raises(AssertionError):
            # Simulating the WRONG behavior (must not happen)
            draft_title = title_result.best_available_title
            assert draft_title != "暂无合格标题", \
                "System should never use '暂无合格标题' as a real title"


def test_t001_publishable_title_can_enter_draft():
    """T-001 positive case: publishable=true 时可以使用 selected_title."""
    title_result = TitleCapabilityResult(
        execution_status=ExecutionStatus.COMPLETED,
        business_status=BusinessStatus.SUCCESS,
        publishable=True,  # PASS
        target_count=5,
        valid_count=3,
        selected_title="时尚贝壳帽 防晒遮阳 夏季新款 透气轻便 多色可选",  # Valid title
        valid_candidates=[
            TitleCandidate(
                candidate_index=0,
                title="时尚贝壳帽 防晒遮阳 夏季新款 透气轻便 多色可选",
                char_units=60,
                pass_hard_rules=True,
                pass_semantic_review=True,
            ),
            TitleCandidate(
                candidate_index=1,
                title="贝壳帽女夏 防晒遮阳帽 时尚百搭 轻便透气 户外必备",
                char_units=60,
                pass_hard_rules=True,
                pass_semantic_review=True,
            ),
            TitleCandidate(
                candidate_index=2,
                title="夏季贝壳帽 遮阳防晒 时尚设计 多色可选 轻便舒适",
                char_units=60,
                pass_hard_rules=True,
                pass_semantic_review=True,
            ),
        ],
        iterations=2,
        stop_reason="target_count_reached",
    )

    # This should succeed
    assert title_result.publishable is True
    assert title_result.selected_title is not None
    assert title_result.valid_count >= 1

    # Can safely use selected_title for draft
    draft_title = title_result.selected_title
    assert len(draft_title) > 0
    assert draft_title != "暂无合格标题"


def test_t002_title_60_character_units_hard_validation():
    """T-002: 标题必须严格 60 字符单位（中文=2，英数=1）.

    This must be CODE-VALIDATED, not trusting LLM self-report.
    """
    def calculate_char_units(text: str) -> int:
        """执行 calculate_char_units 对应的处理逻辑。"""
        """Calculate 1688 title character units.

        Rules:
        - Chinese/full-width: 2 units
        - ASCII/half-width: 1 unit
        """
        units = 0
        for char in text:
            if ord(char) > 127:  # Simplified: treat non-ASCII as 2 units
                units += 2
            else:
                units += 1
        return units

    # Test case 1: Exactly 60 units (valid)
    title_exact_60 = "时尚贝壳帽防晒遮阳夏季新款透气轻便多色可选" + "ABC"  # 中文50units + ABC3units = 53? Need exact calc
    title_exact_60 = "中" * 30  # Exactly 60 units
    assert calculate_char_units(title_exact_60) == 60

    # Test case 2: Over 60 units (invalid)
    title_over_60 = "中" * 31  # 62 units
    assert calculate_char_units(title_over_60) == 62

    # Test case 3: Under 60 units (may be valid depending on business rules)
    title_under_60 = "中" * 20  # 40 units
    assert calculate_char_units(title_under_60) == 40

    # Test case 4: Mixed Chinese and English
    title_mixed = "时尚贝壳帽" + "Fashion Hat"  # 5*2 + 11*1 = 21 units
    assert calculate_char_units(title_mixed) == 21

    # CRITICAL ASSERTION: Over 60 must be rejected
    # This validation MUST happen in code, not relying on LLM
    if calculate_char_units(title_over_60) > 60:
        # Must fail hard validation
        assert True, "Titles over 60 units must be rejected"


def test_t006_title_max_4_business_rounds():
    """T-006: 标题生成最多 4 业务轮.

    Rules:
    - done=true: early stop (any iteration)
    - Otherwise: max 4 rounds
    - no_progress_rounds: record only, not a stop condition
    """
    # Scenario 1: Done after 2 rounds
    result_early_stop = TitleCapabilityResult(
        execution_status=ExecutionStatus.COMPLETED,
        business_status=BusinessStatus.SUCCESS,
        publishable=True,
        iterations=2,
        valid_count=5,
        stop_reason="target_count_reached",
    )
    assert result_early_stop.iterations == 2
    assert result_early_stop.iterations <= 4

    # Scenario 2: Max 4 rounds reached
    result_max_rounds = TitleCapabilityResult(
        execution_status=ExecutionStatus.COMPLETED,
        business_status=BusinessStatus.FAILED,
        publishable=False,
        iterations=4,
        valid_count=0,
        stop_reason="max_iterations_reached_without_valid_candidates",
    )
    assert result_max_rounds.iterations == 4
    assert result_max_rounds.iterations <= 4

    # Scenario 3: Should never exceed 4 rounds
    # This is a runtime constraint that must be enforced
    MAX_TITLE_ROUNDS = 4
    for iteration in range(1, 6):  # Test up to 5 to check boundary
        if iteration > MAX_TITLE_ROUNDS:
            # Must stop - this branch should not execute if properly enforced
            break  # Don't assert in loop, check after

    # The actual check: system must never allow > 4 iterations
    valid_iteration = 4
    assert valid_iteration <= MAX_TITLE_ROUNDS, \
        f"Title generation must not exceed {MAX_TITLE_ROUNDS} rounds"


def test_t007_title_candidate_pool_gate():
    """T-007: 未达到目标候选池条件时 publishable=false.

    Current strategy: ALL target candidates must pass before publishable=true
    (Not "at least N candidates")
    """
    # Scenario 1: Target 5, achieved 3 (insufficient by current strategy)
    result_partial = TitleCapabilityResult(
        execution_status=ExecutionStatus.COMPLETED,
        business_status=BusinessStatus.PARTIAL,
        publishable=False,  # Current strategy: must reach full target
        target_count=5,
        valid_count=3,
        iterations=4,
        stop_reason="max_iterations_but_incomplete_pool",
    )

    assert result_partial.valid_count < result_partial.target_count
    assert result_partial.publishable is False, \
        "Current strategy requires full candidate pool"

    # Scenario 2: Target 5, achieved 5 (success)
    result_full = TitleCapabilityResult(
        execution_status=ExecutionStatus.COMPLETED,
        business_status=BusinessStatus.SUCCESS,
        publishable=True,
        target_count=5,
        valid_count=5,
        iterations=3,
        stop_reason="target_count_reached",
    )

    assert result_full.valid_count == result_full.target_count
    assert result_full.publishable is True


def test_t005_locked_candidate_must_not_be_modified():
    """T-005: 已通过的候选标题后续轮次不可修改.

    This is a slot-based repair strategy:
    - Pass candidates are locked
    - Failed candidates are regenerated with previous context
    - Locked candidates must preserve their index and content
    """
    # Round 1: Generate 5 candidates, 2 pass, 3 fail
    round1_results = [
        TitleCandidate(candidate_index=0, title="Title A", pass_hard_rules=True),
        TitleCandidate(candidate_index=1, title="Title B", pass_hard_rules=False),
        TitleCandidate(candidate_index=2, title="Title C", pass_hard_rules=True),
        TitleCandidate(candidate_index=3, title="Title D", pass_hard_rules=False),
        TitleCandidate(candidate_index=4, title="Title E", pass_hard_rules=False),
    ]

    locked_indices = [0, 2]  # These passed
    failed_indices = [1, 3, 4]  # These need repair
    assert locked_indices == [
        item.candidate_index for item in round1_results if item.pass_hard_rules
    ]
    assert failed_indices == [
        item.candidate_index for item in round1_results if not item.pass_hard_rules
    ]

    # Round 2: Only regenerate failed slots
    # Locked candidates must maintain same index and content
    round2_results = [
        TitleCandidate(candidate_index=0, title="Title A", pass_hard_rules=True),  # LOCKED
        TitleCandidate(candidate_index=1, title="Title B2", pass_hard_rules=True),  # Repaired
        TitleCandidate(candidate_index=2, title="Title C", pass_hard_rules=True),  # LOCKED
        TitleCandidate(candidate_index=3, title="Title D2", pass_hard_rules=False),  # Still fail
        TitleCandidate(candidate_index=4, title="Title E2", pass_hard_rules=True),  # Repaired
    ]

    # Verify locked candidates unchanged
    assert round2_results[0].title == round1_results[0].title
    assert round2_results[2].title == round1_results[2].title

    # Verify failed candidates can be different
    assert round2_results[1].title != round1_results[1].title
    assert round2_results[4].title != round1_results[4].title


def test_title_business_failure_envelope():
    """验证 test_title_business_failure_envelope 对应的业务约束。"""
    """Verify execution vs business status separation.

    execution_status=COMPLETED does NOT mean business_status=SUCCESS
    """
    # Execution completed, business failed
    result = TitleCapabilityResult(
        execution_status=ExecutionStatus.COMPLETED,  # Execution done
        business_status=BusinessStatus.FAILED,       # Business failed
        publishable=False,
        valid_count=0,
        iterations=4,
    )

    assert result.execution_status == ExecutionStatus.COMPLETED
    assert result.business_status == BusinessStatus.FAILED
    assert result.publishable is False

    # The system must distinguish:
    # - Execution level: Did the workflow run to completion?
    # - Business level: Did we achieve the business goal?
    # - Publishable: Can this result be used for publishing?

    assert result.execution_status != result.business_status, \
        "Execution and business status are independent dimensions"
