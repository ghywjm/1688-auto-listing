"""Listing Agent Graph: 主 Agent 工作流，协调 Title/Attribute/Image 能力。

这是整个 Agent 系统的核心编排层，使用 LangGraph 1.x StateGraph。
"""

from __future__ import annotations

import inspect
import asyncio
import time
from collections.abc import Callable
from typing import Annotated, NotRequired, TypedDict, cast

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import Command, interrupt

from auto_listing.domain.agent_session import (
    AgentSession,
    AgentSessionStatus,
    ListingGoal,
    ProductContext,
    PublishPolicy,
)
from auto_listing.domain.attribute_capability import AttributeCapabilityResult
from auto_listing.domain.ai_workflows import ImageGroups
from auto_listing.domain.errors import AssetPendingError
from auto_listing.domain.title_capability import TitleCapabilityResult
from auto_listing.agent.checkpoint_config import (
    CheckpointConfig,
    create_checkpointed_graph,
)


def _merge_errors(left: str | None, right: str | None) -> str | None:
    """合并并行能力分支的错误，去重后保留稳定顺序。"""
    if right == "":
        return None
    values = [value for value in (left, right) if value]
    if not values:
        return None
    return "; ".join(dict.fromkeys(values))


class ListingGraphState(TypedDict):
    """Listing Agent Graph 的状态定义。

    这是主 Graph 的状态，包含 Session、Goal、各能力结果等。
    """

    # Session 上下文
    session_id: str
    session_status: str  # AgentSessionStatus

    # 用户目标
    task_id: str | None
    goal: ListingGoal | None
    user_instruction: str | None

    # 产品上下文
    product_name: str | None
    product_code: str | None
    sku_colors: list[str]
    category_id: str | None
    category_intent: str | None
    brand_name: str | None
    image_urls: list[str]
    product_info: str
    image_instruction: str

    # 消息历史（使用 add_messages reducer）
    messages: Annotated[list, add_messages]

    # Capability 执行结果
    title_result: TitleCapabilityResult | None
    attribute_result: AttributeCapabilityResult | None
    image_result: ImageGroups | object | None
    draft: object | None
    payload: object | None
    payload_ready: bool
    publish_result: dict | None
    publish_decision: str | None

    # Draft 组装
    draft_ready: bool
    draft_issues: list[str]

    # 发布策略
    publish_policy: str  # PublishPolicy

    # 错误和等待
    error: Annotated[str | None, _merge_errors]
    waiting_for: str | None  # "USER" | "EXTERNAL" | None
    pending_interaction: NotRequired[dict[str, object] | None]
    manual_review_required: NotRequired[bool]
    started_at: NotRequired[float]
    deadline_at: NotRequired[float]


def create_listing_agent_graph(
    *,
    attribute_dependencies=None,
    checkpoint_config=None,
    title_executor: Callable | None = None,
    attribute_executor: Callable | None = None,
    image_executor: Callable | None = None,
    draft_assembler: Callable | None = None,
    payload_preparer: Callable | None = None,
    publisher: Callable | None = None,
    resume_human: bool = False,
    confirm_publish: bool = False,
    review_handler: Callable | None = None,
    capability_timeout_seconds: float = 1800,
) -> StateGraph:
    """创建 Listing Agent Graph (LangGraph 1.x)。

    主工作流：
    1. interpret_goal: 解释用户目标
    2. load_context: 加载产品上下文
    3. plan_capabilities: 规划需要执行的能力
    4. execute_title: 执行标题生成（并行）
    5. execute_attributes: 执行属性生成（并行）
    6. execute_images: 执行图片处理（并行）
    7. join_capabilities: 汇总能力结果
    8. check_publishable: 检查是否可发布
    9. assemble_draft: 组装 ProductDraft
    10. finalize: 完成会话
    """
    # 创建 StateGraph (LangGraph 1.x API)
    graph = StateGraph(ListingGraphState)

    # 添加节点
    graph.add_node("interpret_goal", interpret_goal_node)
    graph.add_node("load_context", load_context_node)
    graph.add_node("plan_capabilities", plan_capabilities_node)
    async def persist(state, result):
        if review_handler is not None:
            await asyncio.to_thread(review_handler, {**state, **result})
        return result

    def expired(state):
        if state.get("deadline_at") is not None:
            return time.time() > state["deadline_at"]
        if state.get("started_at") is not None:
            return time.time() - state["started_at"] > capability_timeout_seconds
        # 旧断点没有持久化计时依据，直接转人工，避免每次刷新重新计时。
        return True

    def failed_title(message):
        from auto_listing.domain.title_capability import BusinessStatus, ExecutionStatus
        return {"title_result": TitleCapabilityResult(execution_status=ExecutionStatus.FAILED,
            business_status=BusinessStatus.FAILED, publishable=False, failure_reason=message)}

    async def title(state):
        """执行标题分支并等待同步或异步的正式结果读取器。"""
        if expired(state):
            return await persist(state, failed_title("标题链路已超时，请人工补全最终标题"))
        try:
            result = await asyncio.wait_for(execute_title_node(state, title_executor), capability_timeout_seconds)
        except TimeoutError:
            return await persist(state, failed_title("标题链路执行超时，请人工补全最终标题"))
        await persist(state, result)
        capability = result.get("title_result")
        if capability and capability.execution_status in {"WAITING_EXTERNAL", "WAITING_USER"}:
            interrupt(
                {
                    "type": str(capability.execution_status),
                    "message": capability.failure_reason,
                }
            )
            return await persist(state, failed_title("标题等待已超时") if expired(state) else await execute_title_node(state, title_executor))
        return result

    graph.add_node("execute_title", title)
    async def attributes(state):
        """执行属性分支并处理外部等待恢复。"""
        async def execute():
            return await execute_attributes_node(
            state,
            attribute_dependencies,
            checkpoint_config,
            executor=attribute_executor,
            resume_human=resume_human,
            )
        if expired(state):
            return await persist(state, {"error": "属性链路等待已超时，请补全缺失资料"})
        try:
            result = await asyncio.wait_for(execute(), capability_timeout_seconds)
        except TimeoutError:
            return await persist(state, {"error": "属性链路执行超时，请补全缺失资料"})
        await persist(state, result)
        capability = result.get("attribute_result")
        if capability and capability.execution_status in {"WAITING_EXTERNAL", "WAITING_USER"}:
            interrupt({"type": "WAITING_FOR_HUMAN" if capability.stop_reason == "WAITING_FOR_HUMAN" else str(capability.execution_status),
                       "message": capability.failure_reason, "peer_task_id": capability.peer_task_id})
            return await persist(state, {"error": "属性等待已超时"} if expired(state) else await execute_attributes_node(
                state,
                attribute_dependencies,
                checkpoint_config,
                executor=attribute_executor,
                resume_human=resume_human,
            ))
        return result
    graph.add_node("execute_attributes", attributes)
    async def images(state):
        """执行图片分支并兼容同步或异步图片适配器。"""
        try:
            if expired(state):
                return await persist(state, {"error": "图片链路等待已超时，请人工补图"})
            result = await asyncio.wait_for(asyncio.to_thread(execute_images_node, state, image_executor), capability_timeout_seconds)
            if inspect.isawaitable(result):
                result = await asyncio.wait_for(result, capability_timeout_seconds)
        except AssetPendingError as exc:
            interrupt({"type": "WAITING_EXTERNAL", "message": str(exc)})
            if expired(state):
                return await persist(state, {"error": "图片链路等待已超时，请人工补图"})
            result = await asyncio.to_thread(execute_images_node, state, image_executor)
            if inspect.isawaitable(result):
                result = await result
        except TimeoutError:
            result = {"error": "图片链路执行超时，请人工补图"}
        return await persist(state, result)
    graph.add_node("execute_images", images)
    graph.add_node("join_capabilities", join_capabilities_node)
    def check(state):
        result = check_publishable_node(state)
        if review_handler is not None:
            manual = review_handler({**state, **result}, force=not result["draft_ready"])
            result["manual_review_required"] = manual
        return result
    graph.add_node("check_publishable", check)
    async def assemble(state):
        """调用正式草稿汇合器并兼容同步或异步实现。"""
        result = await asyncio.to_thread(assemble_draft_node, state, draft_assembler)
        if inspect.isawaitable(result):
            result = await result
        if review_handler is not None and not result.get("draft_ready"):
            await asyncio.to_thread(review_handler, {**state, **result}, force=True)
            result["manual_review_required"] = True
        return result
    graph.add_node("assemble_draft", assemble)
    async def payload(state):
        """准备 Payload，并把仍在处理的资产转换为可恢复外部等待。"""
        try:
            return await asyncio.to_thread(prepare_payload_node, state, payload_preparer)
        except AssetPendingError as exc:
            interrupt({"type": "WAITING_EXTERNAL", "message": str(exc)})
            return await asyncio.to_thread(prepare_payload_node, state, payload_preparer)

    graph.add_node("prepare_payload", payload)

    def publish(state):
        """默认策略在远端发布前建立可持久恢复的明确确认点。"""
        policy = state.get("publish_policy", PublishPolicy.DRAFT_ONLY.value)
        if review_handler is not None:
            if state.get("error") or not state.get("payload_ready"):
                review_handler(state, force=True)
                return {"publish_decision": "REVIEW", "manual_review_required": True}
            review_handler(state)
        if policy == PublishPolicy.CONFIRM_BEFORE_PUBLISH.value and not confirm_publish:
            interrupt({"type": "CONFIRMATION", "message": "确认发布当前商品？"})
        return publish_decision_node(
            state,
            publisher,
            confirmed=confirm_publish,
        )

    graph.add_node("publish_decision", publish)
    graph.add_node("finalize", finalize_node)

    # 定义边
    graph.add_edge(START, "interpret_goal")
    graph.add_edge("interpret_goal", "load_context")
    graph.add_edge("load_context", "plan_capabilities")

    # 三路能力从同一个规划节点分叉，LangGraph 会等待全部入边后才运行 join。
    graph.add_edge("plan_capabilities", "execute_title")
    graph.add_edge("plan_capabilities", "execute_attributes")
    graph.add_edge("plan_capabilities", "execute_images")
    graph.add_edge("execute_title", "join_capabilities")
    graph.add_edge("execute_attributes", "join_capabilities")
    graph.add_edge("execute_images", "join_capabilities")

    # 汇总后检查可发布性
    graph.add_edge("join_capabilities", "check_publishable")

    # 条件边：根据可发布性决定下一步
    graph.add_conditional_edges(
        "check_publishable",
        decide_after_publishable_check,
        {
            "assemble": "assemble_draft",
            "retry": "plan_capabilities",
            "finalize": "finalize",
            "review": "manual_review",
        },
    )

    graph.add_conditional_edges(
        "assemble_draft",
        decide_after_draft_assembly,
        {"prepare": "prepare_payload", "finalize": "finalize", "review": "manual_review"},
    )
    graph.add_edge("prepare_payload", "publish_decision")
    graph.add_edge("publish_decision", "finalize")
    graph.add_edge("finalize", END)
    def manual_review(state):
        if review_handler is not None:
            review_handler(state, force=True)
        return {"manual_review_required": True, "publish_decision": "REVIEW", "waiting_for": None}
    graph.add_node("manual_review", manual_review)
    graph.add_edge("manual_review", "finalize")

    return graph


def interpret_goal_node(state: ListingGraphState) -> dict:
    """解释用户目标。

    从用户输入中提取：
    - ListingAction（CREATE_LISTING/REGENERATE_TITLE 等）
    - PublishPolicy（AUTO/CONFIRM_BEFORE_PUBLISH/DRAFT_ONLY）
    - 产品基本信息
    """
    user_instruction = state.get("user_instruction", "")

    # 简单解析（实际应该用 LLM）
    # TODO: 使用 GoalInterpreter 服务
    from auto_listing.domain.agent_session import ListingAction

    goal = state.get("goal") or ListingGoal(
        action=ListingAction.CREATE_LISTING,
        scope="full",
        publish_policy=PublishPolicy.CONFIRM_BEFORE_PUBLISH,
        instruction=user_instruction or "",
    )

    messages = state.get("messages", [])
    messages.append(HumanMessage(content=user_instruction))
    messages.append(AIMessage(content=f"理解目标: {goal.action.value}"))

    return {
        "goal": goal,
        "publish_policy": goal.publish_policy.value,
        "messages": messages,
    }


def load_context_node(state: ListingGraphState) -> dict:
    """加载产品上下文。

    从 AgentSession 和外部数据源加载：
    - 产品名称、代码
    - 类目信息
    - 现有标题、品牌
    - 图片 URLs
    """
    # TODO: 实际从 Session Repository 加载
    # session = session_repository.load(state["session_id"])

    # 模拟加载
    product_name = state.get("product_name", "未知商品")
    product_info = state.get("product_info", "")

    return {
        "product_name": product_name,
        "product_info": product_info,
        "session_status": AgentSessionStatus.EXECUTING.value,
    }


def plan_capabilities_node(state: ListingGraphState) -> dict:
    """规划需要执行的能力。

    根据 Goal 和现有上下文，决定需要执行哪些能力：
    - Title: 需要生成或重新生成标题
    - Attribute: 需要生成属性
    - Image: 需要处理图片
    """
    # 简单规划（实际应该更复杂）
    messages = state.get("messages", [])
    messages.append(
        AIMessage(content="规划执行: Title → Attribute → Image")
    )

    return {
        "messages": messages,
    }


def decide_capabilities(state: ListingGraphState) -> str:
    """决定是否执行能力。"""
    goal = state.get("goal")
    if goal is None:
        return "skip"

    # 总是执行（实际应该根据 goal.action 判断）
    return "execute"


async def execute_title_node(
    state: ListingGraphState,
    executor: Callable | None = None,
    *,
    retry_failed: bool = False,
) -> dict:
    """把与属性相同的主图交给现有真实标题能力。"""
    from auto_listing.agent.title_capability_graph import run_title_capability
    from auto_listing.domain.title_capability import BusinessStatus, ExecutionStatus
    try:
        if executor is not None:
            result = executor(state)
            if inspect.isawaitable(result):
                result = await result
            if not isinstance(result, TitleCapabilityResult):
                raise TypeError("标题能力执行器必须返回 TitleCapabilityResult")
        else:
            if not state.get("image_urls"):
                raise ValueError("标题输入缺少主图")
            result = await run_title_capability(
                AgentSession(session_id=str(state.get("task_id") or state["session_id"])),
                state.get("product_name"),
                state["image_urls"],
                state.get("product_info", ""),
                retry_failed=retry_failed,
            )
    except Exception as exc:
        result = getattr(exc, "title_capability_result", None) or TitleCapabilityResult(execution_status=ExecutionStatus.FAILED,
            business_status=BusinessStatus.FAILED, publishable=False, failure_reason=str(exc))
    return {"title_result": result, "messages": [AIMessage(content="标题能力状态：" + result.execution_status.value)]}


async def execute_attributes_node(
    state: ListingGraphState,
    dependencies=None,
    checkpoint_config=None,
    *,
    executor: Callable | None = None,
    resume_human: bool = False,
    retry_failed: bool = False,
) -> dict:
    """执行属性生成能力。

    调用 AttributeCapabilityGraph。
    """
    from auto_listing.agent.attribute_capability_graph import run_attribute_capability

    if executor is None and dependencies is None:
        return {"error": "属性能力真实依赖未注入，拒绝使用模拟结果"}
    try:
        if executor is not None:
            attribute_result = executor(state)
            if inspect.isawaitable(attribute_result):
                attribute_result = await attribute_result
            if not isinstance(attribute_result, AttributeCapabilityResult):
                raise TypeError("属性能力执行器必须返回 AttributeCapabilityResult")
        else:
            attribute_result = await run_attribute_capability(
                AgentSession(
                    session_id=str(state.get("task_id") or state["session_id"]),
                    product_context=ProductContext(product_name=state.get("product_name")),
                ),
                state.get("product_name"),
                state.get("category_id"),
                state.get("image_urls", []),
                state.get("product_info", ""),
                category_name=state.get("category_intent"),
                dependencies=dependencies,
                checkpoint_config=checkpoint_config,
                resume_human=resume_human,
                retry_failed=retry_failed,
            )
    except Exception as exc:
        return {"error": str(exc)}

    return {
        "attribute_result": attribute_result,
        "messages": [
            AIMessage(content="属性能力状态：" + attribute_result.execution_status.value)
        ],
    }


def execute_images_node(state: ListingGraphState, executor: Callable | None = None) -> dict:
    """执行图片能力；没有真实执行器时明确失败，不返回占位图片。"""
    if executor is None:
        return {"error": "图片能力真实依赖未注入，拒绝使用模拟结果"}
    try:
        result = executor(state)
        if inspect.isawaitable(result):
            async def resolve_async():
                """等待异步图片执行器并转换为图状态更新。"""
                try:
                    return {"image_result": await result, "messages": [AIMessage(content="图片能力完成")]}
                except AssetPendingError:
                    raise
                except Exception as exc:
                    return {"error": f"图片能力执行失败: {exc}"}
            return resolve_async()
    except AssetPendingError:
        raise
    except Exception as exc:
        return {"error": f"图片能力执行失败: {exc}"}
    if result is None:
        return {"error": "图片能力返回空结果"}
    return {"image_result": result, "messages": [AIMessage(content="图片能力完成")]}


def join_capabilities_node(state: ListingGraphState) -> dict:
    """汇总能力结果。

    检查所有能力是否完成，是否有等待状态。
    """
    title_result = state.get("title_result")
    attribute_result = state.get("attribute_result")

    # 检查是否有等待
    waiting_for = None
    if title_result and title_result.execution_status == "WAITING_USER":
        waiting_for = "USER"
    if attribute_result and attribute_result.execution_status == "WAITING_USER":
        waiting_for = "USER"

    messages = state.get("messages", [])
    messages.append(AIMessage(content="能力结果汇总完成"))

    return {
        "waiting_for": waiting_for,
        "messages": messages,
    }


def check_publishable_node(state: ListingGraphState) -> dict:
    """检查是否可发布。

    验证所有必要能力的 publishable 标志。
    """
    title_result = state.get("title_result")
    attribute_result = state.get("attribute_result")

    # 检查 publishable 门禁
    draft_ready = False
    draft_issues = []

    if not title_result or not title_result.publishable:
        draft_issues.append("标题不可发布")
    if not attribute_result or not attribute_result.publishable:
        draft_issues.append("属性不可发布")
    if not state.get("image_result"):
        draft_issues.append("图片结果尚未完成")

    if state.get("error"):
        draft_issues.append(state["error"])

    if len(draft_issues) == 0:
        draft_ready = True

    messages = state.get("messages", [])
    if draft_ready:
        messages.append(AIMessage(content="可发布性检查通过"))
    else:
        messages.append(
            AIMessage(content=f"可发布性检查失败: {', '.join(draft_issues)}")
        )

    return {
        "draft_ready": draft_ready,
        "draft_issues": draft_issues,
        "messages": messages,
    }


def decide_after_publishable_check(state: ListingGraphState) -> str:
    """决定可发布性检查后的下一步。"""
    draft_ready = state.get("draft_ready", False)
    waiting_for = state.get("waiting_for")
    if state.get("manual_review_required"):
        return "review"

    if waiting_for:
        # 需要等待用户或外部系统
        return "finalize"

    if draft_ready:
        # 可以组装 Draft
        return "assemble"

    # 否则重试（实际应该有重试次数限制）
    return "finalize"


def assemble_draft_node(
    state: ListingGraphState,
    assembler: Callable | None = None,
) -> dict:
    """组装 ProductDraft。

    从 Title/Attribute/Image 结果组装最终 Draft。
    """
    messages = state.get("messages", [])
    if assembler is None:
        return {
            "messages": messages + [AIMessage(content="正式草稿汇合依赖未注入")],
            "draft_ready": False,
            "draft_issues": ["正式草稿汇合依赖未注入，拒绝使用模拟结果"],
            "error": "正式草稿汇合依赖未注入",
        }
    try:
        draft = assembler(state)
    except Exception as exc:
        return {
            "messages": messages + [AIMessage(content=f"正式草稿汇合失败: {exc}")],
            "draft_ready": False,
            "draft_issues": [str(exc)],
            "error": str(exc),
        }
    if draft is None:
        return {
            "messages": messages + [AIMessage(content="正式草稿汇合返回空结果")],
            "draft_ready": False,
            "draft_issues": ["正式草稿汇合返回空结果"],
            "error": "正式草稿汇合返回空结果",
        }
    return {
        "messages": messages + [AIMessage(content="正式 ProductDraft 汇合完成")],
        "draft": draft,
        "draft_ready": True,
        "draft_issues": [],
    }


def decide_after_draft_assembly(state: ListingGraphState) -> str:
    """Draft 汇合失败时在结构上阻止 Payload 和发布节点。"""
    if state.get("manual_review_required"):
        return "review"
    if state.get("draft_ready") and state.get("draft") is not None:
        return "prepare"
    return "finalize"


def prepare_payload_node(state: ListingGraphState, preparer: Callable | None = None) -> dict:
    """调用正式 PayloadWorkflow，验证草稿到可发布参数的确定性转换。"""
    task_id = str(state.get("task_id") or "").strip()
    if not state.get("draft_ready"):
        return {
            "payload_ready": False,
            "draft_issues": ["ProductDraft 尚未通过汇合门禁"],
            "error": "ProductDraft 尚未通过汇合门禁",
        }
    if preparer is None:
        return {
            "payload_ready": False,
            "draft_issues": ["PayloadWorkflow 依赖未注入"],
            "error": "PayloadWorkflow 依赖未注入",
        }
    if not task_id:
        return {
            "payload_ready": False,
            "draft_issues": ["Session 尚未绑定 ListingTask"],
            "error": "Session 尚未绑定 ListingTask",
        }
    try:
        payload = preparer(task_id) if callable(preparer) else preparer.prepare(task_id)
    except AssetPendingError:
        raise
    except Exception as exc:
        return {"payload_ready": False, "draft_issues": [str(exc)], "error": str(exc)}
    if payload is None:
        return {"payload_ready": False, "draft_issues": ["PayloadWorkflow 返回空结果"], "error": "PayloadWorkflow 返回空结果"}
    return {"payload": payload, "payload_ready": True, "messages": [AIMessage(content="正式 Payload 已准备")]}


def publish_decision_node(
    state: ListingGraphState,
    publisher: Callable | None = None,
    *,
    confirmed: bool = False,
) -> dict:
    """按 Session 发布策略决定草稿停留、等待确认或调用安全发布工作流。"""
    if not state.get("payload_ready"):
        return {"publish_decision": "BLOCKED"}
    policy = state.get("publish_policy", PublishPolicy.DRAFT_ONLY.value)
    if policy == PublishPolicy.DRAFT_ONLY.value:
        return {"publish_decision": "DRAFT_ONLY"}
    if policy == PublishPolicy.CONFIRM_BEFORE_PUBLISH.value and not confirmed:
        return {"publish_decision": "CONFIRM", "waiting_for": "USER"}
    if publisher is None:
        return {"publish_decision": "BLOCKED", "error": "PublishWorkflow 依赖未注入"}
    try:
        result = publisher(str(state.get("task_id")))
    except Exception as exc:
        return {"publish_decision": "FAILED", "error": str(exc)}
    return {"publish_decision": "PUBLISHED", "publish_result": result}


def finalize_node(state: ListingGraphState) -> dict:
    """完成会话。

    更新 AgentSession 状态，保存结果。
    """
    draft_ready = state.get("draft_ready", False)
    waiting_for = state.get("waiting_for")

    publish_decision = state.get("publish_decision")
    if state.get("manual_review_required"):
        session_status = AgentSessionStatus.REVIEW_REQUIRED.value
    elif waiting_for == "USER":
        session_status = AgentSessionStatus.WAITING_FOR_USER.value
    elif waiting_for == "EXTERNAL":
        session_status = AgentSessionStatus.WAITING_EXTERNAL.value
    elif publish_decision == "PUBLISHED":
        session_status = AgentSessionStatus.COMPLETED.value
    elif state.get("error") or not draft_ready:
        session_status = AgentSessionStatus.ERROR.value
    elif draft_ready:
        session_status = AgentSessionStatus.REVIEW_REQUIRED.value
    else:
        session_status = AgentSessionStatus.ERROR.value

    messages = state.get("messages", [])
    messages.append(AIMessage(content="会话完成"))

    return {
        "session_status": session_status,
        "messages": messages,
    }


async def _ready_external_interrupts(
    snapshot,
    *,
    title_executor: Callable | None,
    attribute_dependencies,
    checkpoint_config,
    attribute_executor: Callable | None,
    image_executor: Callable | None,
    capability_timeout_seconds: float = 1800,
) -> dict[str, bool]:
    """只读刷新外部能力，仅返回已经可以恢复的 interrupt。"""
    ready: dict[str, bool] = {}
    state = snapshot.values
    for task in snapshot.tasks:
        for item in task.interrupts:
            if item.value.get("type") != "WAITING_EXTERNAL":
                continue
            deadline = state.get("deadline_at", state.get("started_at", 0) + capability_timeout_seconds)
            remaining = deadline - time.time()
            if remaining <= 0:
                ready[item.id] = True
                continue

            async def probe():
                if task.name == "execute_title":
                    result = await execute_title_node(state, title_executor)
                    capability = result.get("title_result")
                elif task.name == "execute_attributes":
                    result = await execute_attributes_node(
                        state, attribute_dependencies, checkpoint_config,
                        executor=attribute_executor,
                    )
                    capability = result.get("attribute_result")
                elif task.name == "execute_images":
                    result = await asyncio.to_thread(execute_images_node, state, image_executor)
                    if inspect.isawaitable(result):
                        await result
                    return True
                else:
                    return True
                return not capability or capability.execution_status not in {
                    "WAITING_EXTERNAL", "WAITING_USER"
                }

            try:
                if not await asyncio.wait_for(probe(), timeout=remaining):
                    continue
            except AssetPendingError:
                continue
            except TimeoutError:
                # 恢复分支后由持久期限转换为人工接管。
                pass
            ready[item.id] = True
    return ready


async def run_listing_agent(
    session: AgentSession,
    user_instruction: str,
    *,
    checkpoint_config: CheckpointConfig | None = None,
    attribute_dependencies: object | None = None,
    asset_store=None,
    image_urls: list[str] | None = None,
    title_executor: Callable | None = None,
    attribute_executor: Callable | None = None,
    image_executor: Callable | None = None,
    draft_assembler: Callable | None = None,
    payload_preparer: Callable | None = None,
    publisher: Callable | None = None,
    resume_human: bool = False,
    # 直接调用主图时沿用历史“再次调用即继续”语义；服务调度器首次执行
    # 显式传 False，进入等待后再按轮询周期设置 True 恢复同一 checkpoint。
    resume_external: bool = True,
    resume_capability: str | None = None,
    recovered_title_result: TitleCapabilityResult | dict | None = None,
    recovered_attribute_result: AttributeCapabilityResult | dict | None = None,
    recovered_image_result: ImageGroups | dict | None = None,
    confirm_publish: bool = False,
    review_handler: Callable | None = None,
    capability_timeout_seconds: float = 1800,
) -> ListingGraphState:
    """运行 Listing Agent。

    这是对外的主入口函数。
    """
    # 创建 graph
    graph = create_listing_agent_graph(
        attribute_dependencies=attribute_dependencies,
        checkpoint_config=checkpoint_config,
        title_executor=title_executor,
        attribute_executor=attribute_executor,
        image_executor=image_executor,
        draft_assembler=draft_assembler,
        payload_preparer=payload_preparer,
        publisher=publisher,
        resume_human=resume_human,
        confirm_publish=confirm_publish,
        review_handler=review_handler,
        capability_timeout_seconds=capability_timeout_seconds,
    )
    shared_images = list(image_urls or [])
    if not shared_images and asset_store is not None:
        for asset in asset_store.list(session.session_id):
            if asset.slot == "main":
                asset_store.read(asset)  # 在使用路径前校验内容摘要。
                shared_images.append(str(asset_store.root / session.session_id / asset.stored_name))
                break

    # 初始状态
    initial_state: ListingGraphState = {
        "session_id": session.session_id,
        "session_status": session.status.value,
        "task_id": session.active_task_id,
        "goal": session.goal,
        "user_instruction": user_instruction,
        "product_name": session.product_context.product_name,
        "product_code": session.product_context.product_code,
        "sku_colors": session.product_context.sku_colors,
        "category_id": (
            str(session.product_context.category_id)
            if session.product_context.category_id is not None
            else None
        ),
        "category_intent": session.product_context.category_intent,
        "brand_name": None,
        "image_urls": shared_images,
        "product_info": "",
        "image_instruction": ",".join(session.product_context.sku_colors),
        "messages": [],
        "title_result": None,
        "attribute_result": None,
        "image_result": None,
        "draft": None,
        "payload": None,
        "payload_ready": False,
        "publish_result": None,
        "publish_decision": None,
        "draft_ready": False,
        "draft_issues": [],
        "publish_policy": (
            session.goal.publish_policy.value
            if session.goal is not None
            else PublishPolicy.CONFIRM_BEFORE_PUBLISH.value
        ),
        "error": None,
        "waiting_for": None,
        "started_at": time.time(),
        "deadline_at": time.time() + capability_timeout_seconds,
    }

    async with create_checkpointed_graph(
        graph,
        session.session_id,
        checkpoint_config=checkpoint_config,
    ) as (app, runtime_config):
        snapshot = await app.aget_state(runtime_config)
        recovered_title = (
            TitleCapabilityResult.model_validate(recovered_title_result)
            if recovered_title_result is not None
            else None
        )
        recovered_attribute = (
            AttributeCapabilityResult.model_validate(recovered_attribute_result)
            if recovered_attribute_result is not None
            else None
        )
        recovered_image = (
            ImageGroups.model_validate(recovered_image_result)
            if recovered_image_result is not None
            else None
        )
        if resume_capability is not None:
            if resume_capability not in {"title", "attributes", "images"}:
                raise ValueError(f"{resume_capability} 尚未接入代码化能力断点恢复")
            if resume_capability == "title":
                current_title = snapshot.values.get("title_result") if snapshot.values else None
                if current_title is None:
                    raise ValueError("当前主任务没有可恢复的标题结果")
                current_title = TitleCapabilityResult.model_validate(current_title)
                if current_title.execution_status.value != "FAILED":
                    raise ValueError("标题能力当前不是失败状态，无需断点恢复")
                retry_update = await execute_title_node(
                    snapshot.values,
                    title_executor,
                    retry_failed=True,
                )
                recovered_title = TitleCapabilityResult.model_validate(
                    retry_update["title_result"]
                )
            elif resume_capability == "attributes":
                current_attribute = snapshot.values.get("attribute_result") if snapshot.values else None
                if current_attribute is None:
                    raise ValueError("当前主任务没有可恢复的属性结果")
                current_attribute = AttributeCapabilityResult.model_validate(current_attribute)
                if current_attribute.execution_status.value != "FAILED":
                    raise ValueError("属性能力当前不是失败状态，无需断点恢复")
                retry_update = await execute_attributes_node(
                    snapshot.values,
                    attribute_dependencies,
                    checkpoint_config,
                    executor=attribute_executor,
                    retry_failed=True,
                )
                recovered_attribute = AttributeCapabilityResult.model_validate(
                    retry_update["attribute_result"]
                )
            else:
                image_update = execute_images_node(snapshot.values, image_executor)
                if inspect.isawaitable(image_update):
                    image_update = await image_update
                if not isinstance(image_update, dict) or image_update.get("image_result") is None:
                    raise ValueError(
                        "图片能力当前没有可恢复的结果，请先刷新图片外部任务"
                    )
                recovered_image = ImageGroups.model_validate(image_update["image_result"])

        if recovered_image is not None:
            if recovered_title is not None:
                await app.aupdate_state(
                    runtime_config,
                    {
                        "title_result": recovered_title,
                        "error": "",
                        "draft_issues": [],
                    },
                    as_node="execute_title",
                )
            if recovered_attribute is not None:
                await app.aupdate_state(
                    runtime_config,
                    {
                        "attribute_result": recovered_attribute,
                        "error": "",
                        "draft_issues": [],
                    },
                    as_node="execute_attributes",
                )
            await app.aupdate_state(
                runtime_config,
                {
                    "image_result": recovered_image,
                    "error": "",
                    "draft_issues": [],
                },
                as_node="execute_images",
            )
            snapshot = await app.aget_state(runtime_config)
        if snapshot.next:
            pending_interrupts = [
                item
                for task in snapshot.tasks
                for item in task.interrupts
            ]
            pending_human = any(item.value.get("type") == "WAITING_FOR_HUMAN"
                                for item in pending_interrupts)
            pending_confirmation = any(
                item.value.get("type") == "CONFIRMATION"
                for item in pending_interrupts
            )
            pending_external = any(
                item.value.get("type") == "WAITING_EXTERNAL"
                for item in pending_interrupts
            )
            blocked = (
                (pending_human and not resume_human and not (review_handler and pending_external and resume_external))
                or (pending_confirmation and not confirm_publish)
                # 能力分支的外部任务必须由刷新/恢复动作明确推进；Payload
                # 转码等已完成三路能力的等待仍保留原有自动续跑行为。
                or (
                    pending_external
                    and not resume_external
                    and not snapshot.values.get("draft_ready")
                )
            )
            if blocked:
                final_state = snapshot.values
            elif (
                pending_external
                and resume_external
                and not snapshot.values.get("draft_ready")
            ):
                resume_values = await _ready_external_interrupts(
                    snapshot,
                    title_executor=title_executor,
                    attribute_dependencies=attribute_dependencies,
                    checkpoint_config=checkpoint_config,
                    attribute_executor=attribute_executor,
                    image_executor=image_executor,
                    capability_timeout_seconds=capability_timeout_seconds,
                )
                if resume_values:
                    final_state = await app.ainvoke(
                        Command(resume=resume_values),
                        config=runtime_config,
                    )
                    recovered_capability = False
                    if recovered_title is not None:
                        await app.aupdate_state(
                            runtime_config,
                            {
                                "title_result": recovered_title,
                                "error": "",
                                "draft_issues": [],
                                "messages": [
                                    AIMessage(
                                        content="标题能力状态："
                                        + recovered_title.execution_status.value
                                    )
                                ],
                            },
                            as_node="execute_title",
                        )
                        recovered_capability = True
                    if recovered_attribute is not None:
                        # 先让其他并行 interrupt 落盘，再从已经具备图片结果的
                        # 汇合点替换失败属性，避免提前破坏并行屏障。
                        await app.aupdate_state(
                            runtime_config,
                            {
                                "attribute_result": recovered_attribute,
                                "error": "",
                                "draft_issues": [],
                                "messages": [
                                    AIMessage(
                                        content="属性能力状态："
                                        + recovered_attribute.execution_status.value
                                    )
                                ],
                            },
                            as_node="execute_attributes",
                        )
                        recovered_capability = True
                    if recovered_capability:
                        final_state = await app.ainvoke(
                            None,
                            config=runtime_config,
                        )
                else:
                    final_state = dict(snapshot.values)
                    if recovered_title is not None:
                        final_state["title_result"] = recovered_title
                        final_state["error"] = None
                        final_state["draft_issues"] = []
                    if recovered_attribute is not None:
                        final_state["attribute_result"] = recovered_attribute
                        final_state["error"] = None
                        final_state["draft_issues"] = []
            elif len(pending_interrupts) > 1:
                payload = Command(
                    resume={item.id: True for item in pending_interrupts}
                )
                final_state = await app.ainvoke(payload, config=runtime_config)
            elif pending_interrupts:
                payload = Command(resume=True)
                final_state = await app.ainvoke(payload, config=runtime_config)
            else:
                final_state = await app.ainvoke(None, config=runtime_config)
        elif snapshot.values:
            if recovered_title is not None:
                await app.aupdate_state(
                    runtime_config,
                    {
                        "title_result": recovered_title,
                        "error": "",
                        "draft_issues": [],
                        "messages": [
                            AIMessage(
                                content="标题能力状态："
                                + recovered_title.execution_status.value
                            )
                        ],
                    },
                    as_node="execute_title",
                )
                final_state = await app.ainvoke(None, config=runtime_config)
            elif recovered_attribute is not None:
                await app.aupdate_state(
                    runtime_config,
                    {
                        "attribute_result": recovered_attribute,
                        "error": "",
                        "draft_issues": [],
                        "messages": [
                            AIMessage(
                                content="属性能力状态："
                                + recovered_attribute.execution_status.value
                            )
                        ],
                    },
                    as_node="execute_attributes",
                )
                final_state = await app.ainvoke(None, config=runtime_config)
            else:
                final_state = snapshot.values
        else:
            final_state = await app.ainvoke(initial_state, config=runtime_config)
        snapshot = await app.aget_state(runtime_config)
        pending_interrupts = [item.value for task in snapshot.tasks for item in task.interrupts]
        if pending_interrupts:
            human = next((item for item in pending_interrupts
                          if item.get("type") == "WAITING_FOR_HUMAN"), None)
            confirmation = next(
                (item for item in pending_interrupts if item.get("type") == "CONFIRMATION"),
                None,
            )
            final_state = dict(final_state)
            has_external = any(item.get("type") == "WAITING_EXTERNAL" for item in pending_interrupts)
            waits_for_user = (human is not None or confirmation is not None) and not (review_handler and has_external)
            final_state["waiting_for"] = "USER" if waits_for_user else "EXTERNAL"
            final_state["session_status"] = (
                AgentSessionStatus.WAITING_FOR_USER.value
                if waits_for_user
                else AgentSessionStatus.WAITING_EXTERNAL.value
            )
            if human:
                final_state["pending_interaction"] = {
                    "type": "HUMAN_ACTION",
                    "peer_task_id": str(human.get("peer_task_id") or ""),
                    "message": str(human.get("message") or "同行任务等待人工操作"),
                }
            elif confirmation:
                final_state["publish_decision"] = "CONFIRM"
                final_state["pending_interaction"] = {
                    "type": "CONFIRMATION",
                    "message": str(confirmation.get("message") or "确认发布当前商品？"),
                }
    return cast(ListingGraphState, final_state)
