"""Attribute Capability 领域模型：定义属性生成能力的结果和状态。

这个模块定义了属性生成的核心模型，确保属性质量检查和发布门禁。
"""

from __future__ import annotations

from datetime import UTC, datetime

from pydantic import BaseModel, Field
from auto_listing.domain.attribute_workflows import AttributeWorkflowOutputV2

# 重用 Title Capability 的 ExecutionStatus 和 BusinessStatus
from auto_listing.domain.title_capability import BusinessStatus, ExecutionStatus


class AttributeCapabilityResult(BaseModel):
    """属性生成能力的结果。

    关键契约：
    - execution_status=COMPLETED 不等于 business_status=SUCCESS
    - 只有 publishable=True 时，selected_attributes 才能用于发布
    - 属性生成可能需要多轮动态 Schema 收敛
    """

    # 执行状态
    execution_status: ExecutionStatus
    output: AttributeWorkflowOutputV2 | None = None
    partial_artifacts: dict = Field(default_factory=dict)
    node_failures: dict[str, str] = Field(default_factory=dict)
    unresolved_fields: list[str] = Field(default_factory=list)
    stop_reason: str = ""

    # 业务状态
    business_status: BusinessStatus

    # 关键门禁：是否可发布
    publishable: bool = Field(
        description="THE CRITICAL GATE: 是否可以自动进入发布流程。"
        "只有这个为 true 时，selected_attributes 才能用于 ProductDraft。"
    )

    # 属性结果
    selected_attributes: dict[str, str | int | list | None] | None = Field(
        default=None,
        description="可发布的属性映射。只在 publishable=True 时有值。"
        "这是通过质量门禁的属性，可以自动进入发布流程。",
    )

    best_available_attributes: dict[str, str | int | list | None] | None = Field(
        default=None,
        description="当前最佳候选属性（即使不可发布）。"
        "仅供展示和人工选择，绝不能自动用于发布。",
    )

    all_candidates: list[dict[str, str | int | list | None]] = Field(
        default_factory=list,
        description="所有候选属性集（包括不合格的）。",
    )

    # 质量信息
    valid_count: int = Field(default=0, ge=0, description="通过质量检查的候选数量")
    schema_iterations: int = Field(default=0, ge=0, description="Schema 动态收敛迭代次数")
    peer_iterations: int = Field(default=0, ge=0, description="同行数据查询迭代次数")
    peer_task_id: str | None = Field(default=None, description="等待中的同行异步任务 ID")

    # Schema 相关
    final_schema_stable: bool = Field(
        default=False, description="最终 Schema 是否收敛稳定"
    )
    schema_hash: str | None = Field(default=None, description="最终 Schema 的哈希值")

    # 失败原因
    failure_reason: str | None = Field(
        default=None, description="业务失败或执行失败的原因"
    )

    # 证据溯源
    evidence_artifact: str | None = Field(
        default=None, description="证据产物引用（如百炼 workflow run ID）"
    )

    # 元数据
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    def __repr__(self) -> str:
        """易读的表示形式。"""
        return (
            f"AttributeCapabilityResult("
            f"execution={self.execution_status.value}, "
            f"business={self.business_status.value}, "
            f"publishable={self.publishable}, "
            f"valid_count={self.valid_count}/{len(self.all_candidates)}, "
            f"schema_iterations={self.schema_iterations})"
        )


class AttributeQualityCheck(BaseModel):
    """属性质量检查结果。"""

    is_valid: bool
    reason: str | None = None  # 不通过的原因
    attributes: dict[str, str | int | list | None]


def check_attribute_quality(
    attributes: dict[str, str | int | list | None],
    required_keys: set[str] | None = None,
) -> AttributeQualityCheck:
    """检查单个属性集的质量。

    当前规则（可扩展）：
    1. 必填字段必须存在
    2. 值不能为空字符串或空列表
    3. 不包含明显的错误提示或占位符
    """
    # 规则 1: 检查必填字段
    if required_keys:
        missing_keys = required_keys - set(attributes.keys())
        if missing_keys:
            return AttributeQualityCheck(
                is_valid=False,
                reason=f"缺少必填字段: {', '.join(missing_keys)}",
                attributes=attributes,
            )

    # 规则 2: 值不能为空
    for key, value in attributes.items():
        if value is None:
            return AttributeQualityCheck(
                is_valid=False, reason=f"字段 {key} 的值为 None", attributes=attributes
            )
        if isinstance(value, str) and value.strip() == "":
            return AttributeQualityCheck(
                is_valid=False, reason=f"字段 {key} 的值为空字符串", attributes=attributes
            )
        if isinstance(value, list) and len(value) == 0:
            return AttributeQualityCheck(
                is_valid=False, reason=f"字段 {key} 的值为空列表", attributes=attributes
            )

    # 规则 3: 不包含错误提示或占位符
    ERROR_PATTERNS = [
        "未知",
        "暂无",
        "无",
        "错误",
        "失败",
        "待定",
        "xxx",
        "TODO",
        "error",
        "unknown",
        "null",
        "undefined",
    ]

    for key, value in attributes.items():
        if isinstance(value, str):
            value_lower = value.lower()
            for pattern in ERROR_PATTERNS:
                if pattern in value_lower:
                    return AttributeQualityCheck(
                        is_valid=False,
                        reason=f"字段 {key} 包含错误提示或占位符: {pattern}",
                        attributes=attributes,
                    )

    # 通过检查
    return AttributeQualityCheck(is_valid=True, attributes=attributes)


def evaluate_attribute_result(
    candidates: list[dict[str, str | int | list | None]],
    execution_completed: bool = True,
    execution_error: str | None = None,
    schema_iterations: int = 0,
    peer_iterations: int = 0,
    schema_stable: bool = False,
    schema_hash: str | None = None,
    required_keys: set[str] | None = None,
    evidence_artifact: str | None = None,
) -> AttributeCapabilityResult:
    """评估属性生成结果，设置正确的状态和 publishable 标志。

    这是属性生成能力的关键评估函数。
    """
    # 检查所有候选的质量
    quality_checks = [
        check_attribute_quality(c, required_keys) for c in candidates
    ]
    valid_attributes = [check.attributes for check in quality_checks if check.is_valid]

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
        selected_attributes = None
        best_available = candidates[0] if candidates else None
        failure_reason = execution_error or "执行失败"

    elif len(valid_attributes) == 0:
        # 执行完成，但没有合格属性 → 业务失败
        business_status = BusinessStatus.FAILED
        publishable = False
        selected_attributes = None
        best_available = candidates[0] if candidates else None
        failure_reason = "所有候选属性均未通过质量检查"

    elif not schema_stable and schema_iterations > 0:
        # 兼容旧百炼结果评估器；新属性图使用 dynamic_resolution 的严格门禁。
        business_status = BusinessStatus.PARTIAL_SUCCESS
        publishable = True
        selected_attributes = valid_attributes[0]
        best_available = valid_attributes[0]
        failure_reason = None

    else:
        # 有合格属性且 Schema 稳定 → 成功
        business_status = BusinessStatus.SUCCESS
        publishable = True
        selected_attributes = valid_attributes[0]
        best_available = valid_attributes[0]
        failure_reason = None

    return AttributeCapabilityResult(
        execution_status=execution_status,
        business_status=business_status,
        publishable=publishable,
        selected_attributes=selected_attributes,
        best_available_attributes=best_available,
        all_candidates=candidates,
        valid_count=len(valid_attributes),
        schema_iterations=schema_iterations,
        peer_iterations=peer_iterations,
        final_schema_stable=schema_stable,
        schema_hash=schema_hash,
        failure_reason=failure_reason,
        evidence_artifact=evidence_artifact,
    )
