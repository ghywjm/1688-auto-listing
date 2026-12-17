"""上架父图：管理标题、属性原生子图与组装前的商品资料确认。"""

from __future__ import annotations

import asyncio
import inspect
from typing import TypedDict, cast

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from auto_listing.agent.attribute_capability_graph import (
    AttributeGraphInput,
    AttributeGraphOutput,
    AttributeGraphState,
    create_attribute_capability_graph,
)
from auto_listing.agent.checkpoint_config import CheckpointConfig, create_checkpointed_graph
from auto_listing.agent.title_capability_graph import (
    TitleGraphInput,
    TitleGraphOutput,
    TitleGraphState,
    create_title_capability_graph,
)
from auto_listing.domain.agent_session import AgentSession, AgentSessionStatus, PublishPolicy
from auto_listing.domain.attribute_capability import AttributeCapabilityResult
from auto_listing.domain.errors import AssetPendingError
from auto_listing.domain.task_input import MEASUREMENT_SLOTS
from auto_listing.domain.title_capability import (
    BusinessStatus,
    ExecutionStatus,
    TitleCapabilityResult,
)


class ListingGraphState(TypedDict, total=False):
    """父图保留输入、能力成果、操作次数和确认版本，子图内部状态独立。"""

    session_id: str
    shop_id: str
    task_id: str | None
    product_name: str | None
    category_id: str | None
    category_intent: str | None
    review_category: dict | None
    sku_colors: list[str]
    sku_codes: list[str]
    measured_image_verify: bool
    image_urls: list[str]
    product_info: str
    goal: object
    publish_policy: str
    title_retry_count: int
    attribute_retry_count: int
    capability_retries: dict[str, int]
    title_result: TitleCapabilityResult
    attribute_result: AttributeCapabilityResult
    session_status: str
    publish_decision: str
    pending_interaction: dict | None
    confirmed_revision: int | None
    prepared_revision: int | None
    payload_sha256: str | None
    publish_result: dict | None
    error: str | None
    graph_version: int
    retry_target: str | None
    handled_command_id: str | None


def _executor_subgraph(capability, executor):
    """把注入的能力执行器接成同样的原生子图，用于隔离外部调用的测试。"""
    title = capability == "title"
    graph = StateGraph(
        TitleGraphState if title else AttributeGraphState,
        input_schema=TitleGraphInput if title else AttributeGraphInput,
        output_schema=TitleGraphOutput if title else AttributeGraphOutput,
    )

    async def execute(state):
        """执行能力并以规范化失败结果汇流。"""
        result_type = TitleCapabilityResult if title else AttributeCapabilityResult
        try:
            value = executor(state)
            if inspect.isawaitable(value):
                value = await value
            result = result_type.model_validate(value)
        except Exception as exc:
            result = result_type(
                execution_status=ExecutionStatus.FAILED,
                business_status=BusinessStatus.FAILED,
                publishable=False,
                failure_reason=str(exc),
            )
        return {"title_result" if title else "attribute_result": result}

    graph.add_node("execute", execute, metadata={"listing_scope": capability})
    graph.add_edge(START, "execute")
    graph.add_edge("execute", END)
    return graph


def create_listing_agent_graph(
    *,
    attribute_dependencies=None,
    title_executor=None,
    attribute_executor=None,
    review_handler=None,
    review_service=None,
) -> StateGraph:
    """显式注册两个持久子图，所有恢复命令由父图确认点分发。"""
    graph = StateGraph(ListingGraphState)
    title = (
        _executor_subgraph("title", title_executor)
        if title_executor
        else create_title_capability_graph(artifact_store=getattr(review_service, "artifacts", None))
    )
    attributes = (
        _executor_subgraph("attributes", attribute_executor)
        if attribute_executor
        else create_attribute_capability_graph(attribute_dependencies)
    )
    graph.add_node("execute_title", title.compile(checkpointer=True))
    graph.add_node("execute_attributes", attributes.compile(checkpointer=True))

    def collect(state):
        """在两个分支均返回后落盘成果；人工重试只更新候选。"""
        if state.get("title_result") is None or state.get("attribute_result") is None:
            return {}
        if review_handler is not None:
            captured = dict(state)
            if state.get("retry_target"):
                sibling = "attribute_result" if state["retry_target"] == "title" else "title_result"
                captured.pop(sibling, None)
            review_handler(captured, force=True)
        return {
            "session_status": AgentSessionStatus.REVIEW_REQUIRED.value,
            "publish_decision": "REVIEW",
            "error": None,
            "retry_target": None,
            "capability_retries": {
                "title": state.get("title_retry_count", 0),
                "attributes": state.get("attribute_retry_count", 0),
            },
        }

    def review(state):
        """接受一次目标能力重试或绑定版本的商品资料确认。"""
        action = interrupt(
            {
                "type": "PRODUCT_REVIEW",
                "message": "请补全或确认商品资料",
                "task_id": state.get("task_id"),
            }
        )
        if action["action"] == "retry":
            name = action["capability"]
            key = "title_retry_count" if name == "title" else "attribute_retry_count"
            return Command(
                update={
                    key: 1,
                    "session_status": "EXECUTING",
                    "retry_target": name,
                    "review_category": action.get("review_category"),
                    "handled_command_id": action.get("command_id"),
                },
                goto="execute_title" if name == "title" else "execute_attributes",
            )
        revision = action["expected_revision"]
        update = {
            "confirmed_revision": revision,
            "session_status": "EXECUTING",
            "handled_command_id": action.get("command_id"),
            "error": None,
        }
        if action.get("publish_policy"):
            update.update(goal=action["goal"], publish_policy=action["publish_policy"])
        return Command(
            update=update,
            goto="assemble_draft",
        )

    async def assemble(state):
        """使用确认版本组装草稿，校验问题返回同一资料处理点。"""
        try:
            current = await asyncio.to_thread(
                review_service.assemble_confirmed, state["task_id"], state["confirmed_revision"]
            )
            if current.assembled_revision is None:
                return Command(update={"error": "商品资料校验未通过"}, goto="review")
            return Command(update={"confirmed_revision": current.revision}, goto="prepare_payload")
        except Exception as exc:
            return Command(update={"error": str(exc)}, goto="review")

    async def prepare(state):
        """准备参数；资产处理中恢复此节点，其余问题返回资料处理点。"""
        try:
            current = await asyncio.to_thread(
                review_service.prepare_confirmed, state["task_id"], state["confirmed_revision"]
            )
        except AssetPendingError as exc:
            return Command(update={"error": str(exc)}, goto="wait_assets")
        except Exception as exc:
            return Command(update={"error": str(exc)}, goto="review")
        if current.prepared_revision is None:
            return Command(update={"error": "发布参数校验未通过"}, goto="review")
        return Command(
            update={
                "prepared_revision": current.revision,
                "error": None,
                "payload_sha256": current.payload_sha256,
            },
            goto="publish",
        )

    def wait_assets(state):
        """只在等待节点中断，恢复后每个调度 tick 查询一次资产。"""
        interrupt({"type": "WAITING_EXTERNAL", "message": state["error"]})
        return Command(goto="prepare_payload")

    async def publish(state):
        """沿确认授权发布当前资料，保留仅草稿和发布未知的原有门禁。"""
        if state["publish_policy"] == PublishPolicy.DRAFT_ONLY.value:
            return {"session_status": "COMPLETED", "publish_decision": "DRAFT_ONLY"}
        try:
            receipt = await asyncio.to_thread(
                review_service.publish_workflow.publish_reviewed,
                state["task_id"],
                state["prepared_revision"],
                state["payload_sha256"],
            )
        except Exception as exc:
            return Command(
                update={"error": str(exc), "session_status": "REVIEW_REQUIRED"}, goto="review"
            )
        return {
            "session_status": "COMPLETED",
            "publish_decision": "PUBLISHED",
            "publish_result": receipt,
            "error": None,
        }

    graph.add_node("collect_results", collect)
    graph.add_node("review", review)
    graph.add_node("assemble_draft", assemble)
    graph.add_node("prepare_payload", prepare)
    graph.add_node("wait_assets", wait_assets)
    graph.add_node("publish", publish)
    graph.add_edge(START, "execute_title")
    graph.add_edge(START, "execute_attributes")
    # 同一 superstep 的两个分支完成后只汇流一次；单路重试亦只重新汇流。
    graph.add_edge("execute_title", "collect_results")
    graph.add_edge("execute_attributes", "collect_results")
    graph.add_conditional_edges(
        "collect_results",
        lambda state: (
            "review"
            if state.get("title_result") is not None and state.get("attribute_result") is not None
            else END
        ),
    )
    graph.add_edge("publish", END)
    return graph


async def run_listing_agent(
    session: AgentSession,
    user_instruction: str,
    *,
    checkpoint_config: CheckpointConfig,
    attribute_dependencies=None,
    asset_store=None,
    image_urls=None,
    title_executor=None,
    attribute_executor=None,
    review_handler=None,
    review_service=None,
    resume_external=False,
    resume_capability=None,
    replacement_category=None,
    confirm_revision=None,
    publish_confirmed=False,
    command_id=None,
) -> ListingGraphState:
    """只运行或恢复同一父图，能力状态不通过独立执行器回填。"""
    graph = create_listing_agent_graph(
        attribute_dependencies=attribute_dependencies,
        title_executor=title_executor,
        attribute_executor=attribute_executor,
        review_handler=review_handler,
        review_service=review_service,
    )
    async with create_checkpointed_graph(
        graph, session.session_id, checkpoint_config=checkpoint_config
    ) as (app, config):
        config["recursion_limit"] = 150
        snapshot = await app.aget_state(config)
        if snapshot.values and snapshot.values.get("graph_version") != 2:
            raise ValueError("该任务使用旧独立图断点，请保留已生成资料人工完成，禁止自动重跑")
        if snapshot.values:
            # Run 恢复可能重放已写入图的命令；原 Run ID 只恢复后续节点。
            if command_id and snapshot.values.get("handled_command_id") == command_id:
                resume_capability, confirm_revision = None, None
            pending = [item for task in snapshot.tasks for item in task.interrupts]
            review_interrupt = next(
                (item for item in pending if item.value.get("type") == "PRODUCT_REVIEW"), None
            )
            value: Command | bool | None
            if resume_capability or confirm_revision is not None:
                completed_draft = (
                    publish_confirmed
                    and confirm_revision is not None
                    and not snapshot.next
                    and not pending
                    and snapshot.values.get("publish_decision") == "DRAFT_ONLY"
                )
                if review_interrupt is None and not completed_draft:
                    raise ValueError("当前能力尚在执行，暂不能重试或确认资料")
                if resume_capability:
                    if resume_capability not in {"title", "attributes"}:
                        raise ValueError("仅支持标题、属性重试")
                    result = snapshot.values.get(
                        "title_result" if resume_capability == "title" else "attribute_result"
                    )
                    if (
                        result is None
                        or result.publishable
                        or snapshot.values.get("capability_retries", {}).get(resume_capability, 0)
                        >= 1
                    ):
                        raise ValueError("该能力不可重试或一次人工重试机会已使用")
                    action = {
                        "action": "retry",
                        "capability": resume_capability,
                        "command_id": command_id,
                    }
                    if resume_capability == "attributes" and replacement_category:
                        action["review_category"] = {
                            "category_id": replacement_category["category_id"],
                            "category_name": replacement_category["name"],
                            "scene": replacement_category["scene"],
                            "previous_id": replacement_category.get("previous_id"),
                        }
                    elif resume_capability == "attributes" and review_service is not None:
                        review = review_service.get(snapshot.values["task_id"])
                        category = review.product.category
                        if "category" in review.manual_fields and category:
                            action["review_category"] = {
                                "category_id": category.category_id,
                                "category_name": category.name,
                            }
                else:
                    if review_service is None:
                        raise ValueError("商品资料服务尚未配置")
                    # 在消耗持久化中断前检查版本；失败时原确认点仍可再次操作。
                    review_service.confirm(
                        snapshot.values["task_id"],
                        confirm_revision,
                        authorize_publish=publish_confirmed,
                    )
                    action = {
                        "action": "confirm",
                        "expected_revision": confirm_revision,
                        "command_id": command_id,
                    }
                    if publish_confirmed:
                        action.update(
                            goal=session.goal,
                            publish_policy=session.goal.publish_policy.value,
                        )
                if completed_draft:
                    value = Command(
                        update={
                            "confirmed_revision": confirm_revision,
                            "session_status": "EXECUTING",
                            "handled_command_id": command_id,
                            "goal": action["goal"],
                            "publish_policy": action["publish_policy"],
                            "error": None,
                        },
                        goto="assemble_draft",
                    )
                else:
                    value = Command(resume={review_interrupt.id: action})
            elif pending:
                external = {
                    item.id: True
                    for item in pending
                    if item.value.get("type") == "WAITING_EXTERNAL"
                }
                value = Command(resume=external) if resume_external and external else False
            else:
                value = None if snapshot.next else False
            if value is not False:
                await app.ainvoke(value, config)
        else:
            if resume_capability or confirm_revision is not None:
                raise ValueError("主图尚未运行，不能恢复或确认")
            images = list(image_urls or [])
            if not images and asset_store is not None:
                for asset in asset_store.list(session.session_id):
                    if asset.slot == "main":
                        asset_store.read(asset)
                        images.append(
                            str(asset_store.root / session.session_id / asset.stored_name)
                        )
                        break
            context = session.product_context
            measurement_slots = (
                {asset.slot for asset in asset_store.list(session.session_id)}
                if asset_store is not None else set()
            )
            initial = {
                "graph_version": 2,
                "session_id": session.session_id,
                "shop_id": session.shop_id,
                "task_id": session.active_task_id,
                "product_name": context.product_name,
                "category_id": context.category_id,
                "category_intent": context.category_intent,
                "sku_colors": context.sku_colors,
                "sku_codes": context.sku_codes,
                "measured_image_verify": set(MEASUREMENT_SLOTS) <= measurement_slots,
                "image_urls": images,
                "product_info": user_instruction,
                "goal": session.goal,
                "publish_policy": session.goal.publish_policy.value
                if session.goal
                else PublishPolicy.CONFIRM_BEFORE_PUBLISH.value,
                "title_retry_count": 0,
                "attribute_retry_count": 0,
                "capability_retries": {"title": 0, "attributes": 0},
                "session_status": "EXECUTING",
                "error": None,
            }
            await app.ainvoke(initial, config)
        snapshot = await app.aget_state(config)
        state = cast(ListingGraphState, dict(snapshot.values))
        pending = [item for task in snapshot.tasks for item in task.interrupts]
        if any(item.value.get("type") == "WAITING_EXTERNAL" for item in pending):
            state["session_status"] = "WAITING_EXTERNAL"
        elif any(item.value.get("type") == "PRODUCT_REVIEW" for item in pending):
            state["session_status"] = "REVIEW_REQUIRED"
            state["publish_decision"] = "REVIEW"
        state["pending_interaction"] = None
        return state
