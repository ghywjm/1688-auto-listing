"""Title Capability 领域模型：定义标题生成能力的结果和状态。

这个模块定义了修复 T-001 标题业务失败漏洞所需的核心模型。
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field, JsonValue


class ExecutionStatus(StrEnum):
    """执行层状态：工作流是否完成执行。

    这是技术层面的状态，不表达业务成功与否。
    """

    COMPLETED = "COMPLETED"  # 执行完成
    WAITING_USER = "WAITING_USER"  # 等待用户输入
    WAITING_EXTERNAL = "WAITING_EXTERNAL"  # 等待外部系统
    FAILED = "FAILED"  # 执行失败（技术错误）


class BusinessStatus(StrEnum):
    """业务层状态：业务目标是否达成。

    这是业务层面的状态，独立于执行状态。
    """

    SUCCESS = "SUCCESS"  # 业务成功
    PARTIAL_SUCCESS = "PARTIAL_SUCCESS"  # 部分成功（有候选但质量不足）
    FAILED = "FAILED"  # 业务失败（无可用结果）
    NOT_APPLICABLE = "NOT_APPLICABLE"  # 不适用（如跳过）


class TitleReviewCandidate(BaseModel):
    """供运营选择的长度合格原文，其他硬校验和语义意见逐条保留。"""

    title: str
    round: int
    char_units: int
    hard_pass: bool
    failure_codes: list[str] = Field(default_factory=list)
    failure_reasons: list[str] = Field(default_factory=list)
    semantic_review: dict[str, JsonValue] | None = None


class TitleCapabilityResult(BaseModel):
    """标题生成能力的结果。

    关键契约：
    - execution_status=COMPLETED 不等于 business_status=SUCCESS
    - 只有 publishable=True 时，selected_title 才能用于发布
    - best_available_title 是给用户看的，不能自动发布
    """

    # 执行状态
    execution_status: ExecutionStatus

    # 业务状态
    business_status: BusinessStatus

    # 关键门禁：是否可发布
    publishable: bool = Field(
        description="THE CRITICAL GATE: 是否可以自动进入发布流程。"
        "只有这个为 true 时，selected_title 才能用于 ProductDraft。"
    )

    # 标题结果
    selected_title: str | None = Field(
        default=None,
        description="可发布的标题。只在 publishable=True 时有值。"
        "这是通过质量门禁的标题，可以自动进入发布流程。",
    )

    best_available_title: str | None = Field(
        default=None,
        description="当前最佳候选标题（即使不可发布）。"
        "仅供展示和人工选择，绝不能自动用于发布。"
        "可能是 '暂无合格标题' 这样的错误提示。",
    )

    all_candidates: list[str] = Field(
        default_factory=list,
        description="所有候选标题（包括不合格的）。",
    )

    review_candidates: list[TitleReviewCandidate] = Field(
        default_factory=list,
        description="所有轮次中长度合格的去重候选，交运营选择，不代表自动审核通过",
    )

    selling_points: list[str] = Field(default_factory=list, description="复用标题流程提取的可用卖点")

    # 质量信息
    valid_count: int = Field(default=0, ge=0, description="通过质量检查的候选数量")
    iterations: int = Field(default=0, ge=0, description="总迭代次数")

    # 失败原因
    failure_reason: str | None = Field(default=None, description="业务失败或执行失败的原因")

    # 证据溯源
    evidence_artifact: str | None = Field(
        default=None, description="证据产物引用（如百炼 workflow run ID）"
    )

    # 元数据
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    def __repr__(self) -> str:
        """易读的表示形式。"""
        return (
            f"TitleCapabilityResult("
            f"execution={self.execution_status.value}, "
            f"business={self.business_status.value}, "
            f"publishable={self.publishable}, "
            f"valid_count={self.valid_count}/{len(self.all_candidates)})"
        )


class TitleQualityCheck(BaseModel):
    """标题质量检查结果。"""

    is_valid: bool
    reason: str | None = None  # 不通过的原因
    title: str


def check_title_quality(title: str) -> TitleQualityCheck:
    """检查单个标题的质量。

    当前规则（可扩展）：
    1. 不能是错误提示文本
    2. 长度在合理范围内
    3. 不包含明显的占位符
    """
    from auto_listing.services.title_validator import validate_title_hard_rules

    hard_check = validate_title_hard_rules(title)
    return TitleQualityCheck(
        is_valid=hard_check.is_valid,
        reason=hard_check.violation_reason,
        title=hard_check.title,
    )


def evaluate_title_result(
    candidates: list[str],
    validated_candidates: list[str] | None = None,
    requested_count: int | None = None,
    execution_completed: bool = True,
    execution_error: str | None = None,
    iterations: int = 0,
    evidence_artifact: str | None = None,
) -> TitleCapabilityResult:
    """评估标题生成结果，设置正确的状态和 publishable 标志。

    这是修复 T-001 漏洞的关键函数。
    """
    if validated_candidates is None:
        quality_checks = [check_title_quality(candidate) for candidate in candidates]
        valid_titles = [check.title for check in quality_checks if check.is_valid]
    else:
        candidate_set = set(candidates)
        valid_titles = list(
            dict.fromkeys(title for title in validated_candidates if title in candidate_set)
        )
    expected_count = requested_count if requested_count is not None else len(candidates)

    # 确定执行状态
    if not execution_completed:
        execution_status = ExecutionStatus.FAILED
    elif execution_error:
        execution_status = ExecutionStatus.FAILED
    else:
        execution_status = ExecutionStatus.COMPLETED

    # 确定业务状态和 publishable
    if execution_status == ExecutionStatus.FAILED:
        # 执行失败 → 业务也失败
        business_status = BusinessStatus.FAILED
        publishable = False
        selected_title = None
        best_available = candidates[0] if candidates else None
        failure_reason = execution_error or "执行失败"

    elif len(valid_titles) == 0:
        # 执行完成，但没有合格标题 → 业务失败
        business_status = BusinessStatus.FAILED
        publishable = False
        selected_title = None
        best_available = candidates[0] if candidates else None
        failure_reason = "所有候选标题均未通过质量检查"

    elif len(valid_titles) < expected_count:
        business_status = BusinessStatus.PARTIAL_SUCCESS
        publishable = True
        selected_title = valid_titles[0]
        best_available = valid_titles[0]
        failure_reason = None

    else:
        # 有足够的合格标题 → 成功
        business_status = BusinessStatus.SUCCESS
        publishable = True
        selected_title = valid_titles[0]
        best_available = valid_titles[0]
        failure_reason = None

    return TitleCapabilityResult(
        execution_status=execution_status,
        business_status=business_status,
        publishable=publishable,
        selected_title=selected_title,
        best_available_title=best_available,
        all_candidates=candidates,
        valid_count=len(valid_titles),
        iterations=iterations,
        failure_reason=failure_reason,
        evidence_artifact=evidence_artifact,
    )
