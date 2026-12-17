"""Agent Session 领域模型：表示用户的持续工作会话。

AgentSession 是可变状态，表示用户通过 Chat/Form/API 与 Agent 的交互过程。
它不是 ListingTask - Task 在 Session commit 后才创建。
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
import re

from pydantic import BaseModel, Field, JsonValue, field_validator, model_serializer
from auto_listing.domain.image_generation import ImageGenerationInput


def normalize_sku_colors(value: object) -> list[str]:
    """规范化用户确认的 SKU 颜色，保留输入顺序并去重。"""
    if value is None:
        return []
    if isinstance(value, str):
        values = re.split(r"[,，;；\n]+", value)
    elif isinstance(value, (list, tuple, set)):
        values = value
    else:
        raise ValueError("SKU 颜色必须是字符串数组")

    result: list[str] = []
    seen: set[str] = set()
    for raw in values:
        color = str(raw).strip()
        key = color.casefold()
        if not color or key in seen:
            continue
        seen.add(key)
        result.append(color)
    return result


class AgentSessionStatus(StrEnum):
    """Agent Session 的顶层状态。

    这些状态表达用户/业务层粗粒度状态，不复制 Graph 内部状态。
    """

    ACTIVE = "ACTIVE"  # 活跃交互中
    WAITING_FOR_USER = "WAITING_FOR_USER"  # 等待用户输入/确认
    WAITING_EXTERNAL = "WAITING_EXTERNAL"  # 等待外部系统（浏览器验证码等）
    EXECUTING = "EXECUTING"  # 正在执行能力（Title/Attribute/Image）
    REVIEW_REQUIRED = "REVIEW_REQUIRED"  # 需要用户审查结果
    COMPLETED = "COMPLETED"  # 会话完成（任务已提交或完成）
    CANCELLED = "CANCELLED"  # 用户取消
    ERROR = "ERROR"  # 发生错误


class ListingAction(StrEnum):
    """用户想要执行的上架动作。"""

    CREATE_LISTING = "CREATE_LISTING"  # 创建新上架
    CHECK_STATUS = "CHECK_STATUS"  # 查询状态
    REGENERATE_TITLE = "REGENERATE_TITLE"  # 重新生成标题
    REGENERATE_ATTRIBUTES = "REGENERATE_ATTRIBUTES"  # 重新生成属性
    MODIFY_DRAFT = "MODIFY_DRAFT"  # 修改草稿
    REVIEW_DRAFT = "REVIEW_DRAFT"  # 审查草稿
    PUBLISH = "PUBLISH"  # 发布
    RESUME = "RESUME"  # 恢复之前的会话
    CANCEL = "CANCEL"  # 取消


class PublishPolicy(StrEnum):
    """发布策略：定义何时发布。"""

    AUTO = "AUTO"  # 自动发布（Draft 准备好后直接发布）
    CONFIRM_BEFORE_PUBLISH = "CONFIRM_BEFORE_PUBLISH"  # 发布前需要确认
    DRAFT_ONLY = "DRAFT_ONLY"  # 仅生成草稿，不发布


class ListingGoal(BaseModel):
    """用户的上架目标：描述用户要做什么。

    只描述意图，不承载商品事实。
    """

    action: ListingAction
    scope: str = ""  # 动作范围描述，如 "商品 SKU-001"
    publish_policy: PublishPolicy = PublishPolicy.CONFIRM_BEFORE_PUBLISH
    target_task_id: str | None = None  # 如果是修改/审查已有任务
    instruction: str = ""  # 用户的具体指令


class EvidenceSource(StrEnum):
    """证据来源类型：用于 ProductContext 的 provenance。"""

    USER_CONFIRMED = "USER_CONFIRMED"  # 用户明确确认
    SYSTEM_OF_RECORD = "SYSTEM_OF_RECORD"  # 系统记录（如 Jushuitan）
    DETERMINISTIC_DERIVATION = "DETERMINISTIC_DERIVATION"  # 确定性推导
    LLM_INFERENCE = "LLM_INFERENCE"  # LLM 推断
    PEER_EVIDENCE = "PEER_EVIDENCE"  # 同行证据


class EvidenceRef(BaseModel):
    """证据引用：记录某个字段的值来源。"""

    source: EvidenceSource
    confidence: float = Field(ge=0.0, le=1.0, default=1.0)  # 置信度
    artifact_ref: str | None = None  # 证据产物引用
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ProductContext(BaseModel):
    """商品上下文：我们已经确认知道什么，以及用户想怎么做。

    不是最终发布表单，而是收集和确认阶段的信息。
    """

    # 基本信息
    product_name: str | None = None
    product_code: str | None = None
    image_generation: ImageGenerationInput | None = None
    sku_colors: list[str] = Field(default_factory=list)
    sku_codes: list[str] = Field(default_factory=list)

    _normalize_sku_colors = field_validator("sku_colors", mode="before")(
        normalize_sku_colors
    )

    # 类目意图
    category_intent: str | None = None  # 用户描述的类目
    category_id: int | None = None  # 解析后的类目 ID

    # 标题
    current_title: str | None = None

    # 品牌
    brand_name: str | None = None

    # 报价意图
    pricing_intent: str | None = None  # "按数量报价" / "按规格报价"

    # 媒体引用
    media_refs: dict[str, str] = Field(default_factory=dict)  # 图片/视频临时引用

    # 用户偏好
    listing_preferences: dict[str, JsonValue] = Field(default_factory=dict)

    # 证据溯源
    provenance: dict[str, EvidenceRef] = Field(default_factory=dict)

    # 元数据
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class PendingInteractionType(StrEnum):
    """等待用户交互的类型。"""

    MISSING_INFORMATION = "MISSING_INFORMATION"  # 缺少信息
    SELECTION = "SELECTION"  # 需要选择
    CONFIRMATION = "CONFIRMATION"  # 需要确认
    HUMAN_ACTION = "HUMAN_ACTION"  # 需要人工操作（如验证码）
    RISK_REVIEW = "RISK_REVIEW"  # 风险审查


class PendingInteractionStatus(StrEnum):
    """交互的状态。"""

    PENDING = "PENDING"  # 等待中
    RESOLVED = "RESOLVED"  # 已解决
    CANCELLED = "CANCELLED"  # 已取消
    EXPIRED = "EXPIRED"  # 已过期


class PendingInteraction(BaseModel):
    """等待用户的交互：可能是信息、选择、确认或人工操作。"""

    interaction_id: str
    session_id: str
    type: PendingInteractionType
    status: PendingInteractionStatus = PendingInteractionStatus.PENDING

    reason_code: str  # 为什么需要这个交互
    message: str  # 给用户的提示消息

    options: list[dict[str, JsonValue]] = Field(default_factory=list)  # 可选项
    answer: dict[str, JsonValue] | None = None  # 用户的回答

    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    resolved_at: datetime | None = None


class AgentSession(BaseModel):
    """Agent 会话：表示用户的持续工作会话。

    这是可变状态，在用户聊天/补资料阶段可以反复修改。
    与 ListingTask 分开：Task 在 Commit 后才创建，是不可变的执行快照。
    """

    session_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    shop_id: str = Field(default="jumiao", frozen=True)
    status: AgentSessionStatus = AgentSessionStatus.ACTIVE
    revision: int = Field(default=0, ge=0)  # CAS 版本控制

    goal: ListingGoal | None = None
    product_context: ProductContext = Field(default_factory=ProductContext)

    active_task_id: str | None = None  # 当前关联的 ListingTask ID
    last_error: str | None = None

    # 元数据
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    # 扩展字段（用于存储额外信息）
    metadata: dict[str, JsonValue] = Field(default_factory=dict)


class AgentMessage(BaseModel):
    """Agent 会话中的消息。"""

    message_id: str
    session_id: str
    role: str  # "user" / "assistant" / "system"
    content: str

    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    # 可选的结构化数据
    metadata: dict[str, JsonValue] = Field(default_factory=dict)


class AgentEvent(BaseModel):
    """Session 中可按顺序回放的持久化事件。"""

    event_id: int = Field(ge=1)
    session_id: str
    event_type: str
    payload: dict[str, JsonValue] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ListingExecutionInput(BaseModel):
    """Agent 收集完必要信息后，准备 Commit 时的稳定业务输入。

    这是商品执行事实，不包含 Runtime/Settings（如 API key、model id 等）。
    """

    # 商品基本信息
    product_name: str
    product_code: str
    image_generation: ImageGenerationInput | None = None
    sku_colors: list[str] = Field(default_factory=list)
    sku_codes: list[str] = Field(default_factory=list)

    _normalize_sku_colors = field_validator("sku_colors", mode="before")(
        normalize_sku_colors
    )

    # 类目
    category_intent: str
    category_id: int | None = None  # 可能还未解析

    # 报价意图
    pricing_intent: str  # "quantity" / "specification"

    # 发布策略
    publish_policy: PublishPolicy

    # 可选信息
    current_title: str | None = None
    brand_name: str | None = None

    # 用户确认的业务偏好
    preferences: dict[str, JsonValue] = Field(default_factory=dict)

    @model_serializer(mode="wrap")
    def stable_snapshot(self, handler):
        """未启用生图时保持既有执行快照，避免旧提交恢复出现摘要冲突。"""
        value = handler(self)
        if self.image_generation is None:
            value.pop("image_generation", None)
        return value


class TaskCommitIntent(BaseModel):
    """任务提交意图：从 AgentSession 到 ListingTask 的可恢复 Commit。

    用于跨 Session DB / Task DB 的可恢复提交。
    """

    intent_id: str
    session_id: str
    task_id: str

    execution_input_sha256: str  # ListingExecutionInput 的 SHA256
    execution_input_json: str
    album_name: str | None = None

    status: str  # "PENDING" / "COMPLETED" / "FAILED"

    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    completed_at: datetime | None = None
    last_error: str | None = None
