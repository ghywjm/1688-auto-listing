"""测试 Listing Agent Graph (LangGraph 1.x)。"""

import pytest

from auto_listing.agent.listing_agent_graph import (
    ListingGraphState,
    assemble_draft_node,
    execute_images_node,
    prepare_payload_node,
    check_publishable_node,
    decide_after_publishable_check,
    decide_capabilities,
    execute_attributes_node,
    execute_title_node,
    finalize_node,
    interpret_goal_node,
    join_capabilities_node,
    load_context_node,
    plan_capabilities_node,
    run_listing_agent,
)
from auto_listing.domain.ai_workflows import ImageGroups
from auto_listing.agent.checkpoint_config import CheckpointConfig
from auto_listing.domain.agent_session import (
    AgentSession,
    AgentSessionStatus,
    ListingAction,
    ListingGoal,
    PublishPolicy,
)
from auto_listing.domain.attribute_capability import (
    AttributeCapabilityResult,
    BusinessStatus,
    ExecutionStatus,
)
from auto_listing.domain.title_capability import (
    TitleCapabilityResult,
)
from auto_listing.domain.errors import AssetPendingError


def test_interpret_goal_node():
    """测试解释目标节点。"""
    state: ListingGraphState = {
        "session_id": "TEST-001",
        "session_status": AgentSessionStatus.ACTIVE.value,
        "goal": None,
        "user_instruction": "创建新商品上架",
        "product_name": None,
        "product_code": None,
        "category_id": None,
        "category_intent": None,
        "brand_name": None,
        "image_urls": [],
        "product_info": "",
        "messages": [],
        "title_result": None,
        "attribute_result": None,
        "image_result": None,
        "draft_ready": False,
        "draft_issues": [],
        "publish_policy": PublishPolicy.DRAFT_ONLY.value,
        "error": None,
        "waiting_for": None,
    }

    result = interpret_goal_node(state)

    assert result["goal"] is not None
    assert result["goal"].action == ListingAction.CREATE_LISTING
    assert len(result["messages"]) == 2


def test_interpret_goal_preserves_session_publish_policy():
    """主图必须保留 Session 已确认的发布策略，不能覆盖成仅草稿。"""
    goal = ListingGoal(
        action=ListingAction.CREATE_LISTING,
        publish_policy=PublishPolicy.CONFIRM_BEFORE_PUBLISH,
        instruction="创建贝雷帽商品",
    )
    state = {
        "goal": goal,
        "user_instruction": "继续运行",
        "messages": [],
    }

    result = interpret_goal_node(state)

    assert result["goal"] is goal
    assert result["publish_policy"] == PublishPolicy.CONFIRM_BEFORE_PUBLISH.value


def test_load_context_node():
    """测试加载上下文节点。"""
    state: ListingGraphState = {
        "session_id": "TEST-001",
        "session_status": AgentSessionStatus.ACTIVE.value,
        "goal": None,
        "user_instruction": "",
        "product_name": "测试商品",
        "product_code": None,
        "category_id": None,
        "category_intent": None,
        "brand_name": None,
        "image_urls": [],
        "product_info": "商品描述",
        "messages": [],
        "title_result": None,
        "attribute_result": None,
        "image_result": None,
        "draft_ready": False,
        "draft_issues": [],
        "publish_policy": PublishPolicy.DRAFT_ONLY.value,
        "error": None,
        "waiting_for": None,
    }

    result = load_context_node(state)

    assert result["product_name"] == "测试商品"
    assert result["product_info"] == "商品描述"
    assert result["session_status"] == AgentSessionStatus.EXECUTING.value


def test_plan_capabilities_node():
    """测试规划能力节点。"""
    goal = ListingGoal(
        action=ListingAction.CREATE_LISTING,
        scope="full",
        publish_policy=PublishPolicy.DRAFT_ONLY,
        instruction="创建新商品",
    )

    state: ListingGraphState = {
        "session_id": "TEST-001",
        "session_status": AgentSessionStatus.ACTIVE.value,
        "goal": goal,
        "user_instruction": "",
        "product_name": "测试商品",
        "product_code": None,
        "category_id": None,
        "category_intent": None,
        "brand_name": None,
        "image_urls": [],
        "product_info": "",
        "messages": [],
        "title_result": None,
        "attribute_result": None,
        "image_result": None,
        "draft_ready": False,
        "draft_issues": [],
        "publish_policy": PublishPolicy.DRAFT_ONLY.value,
        "error": None,
        "waiting_for": None,
    }

    result = plan_capabilities_node(state)

    assert len(result["messages"]) > 0


def test_decide_capabilities():
    """测试能力决策。"""
    goal = ListingGoal(
        action=ListingAction.CREATE_LISTING,
        scope="full",
        publish_policy=PublishPolicy.DRAFT_ONLY,
        instruction="",
    )

    state: ListingGraphState = {
        "session_id": "TEST-001",
        "session_status": AgentSessionStatus.ACTIVE.value,
        "goal": goal,
        "user_instruction": "",
        "product_name": None,
        "product_code": None,
        "category_id": None,
        "category_intent": None,
        "brand_name": None,
        "image_urls": [],
        "product_info": "",
        "messages": [],
        "title_result": None,
        "attribute_result": None,
        "image_result": None,
        "draft_ready": False,
        "draft_issues": [],
        "publish_policy": PublishPolicy.DRAFT_ONLY.value,
        "error": None,
        "waiting_for": None,
    }

    decision = decide_capabilities(state)

    assert decision == "execute"


@pytest.mark.asyncio
async def test_execute_title_node():
    """测试执行标题节点。"""
    state: ListingGraphState = {
        "session_id": "TEST-001",
        "session_status": AgentSessionStatus.ACTIVE.value,
        "goal": None,
        "user_instruction": "",
        "product_name": "手套",
        "product_code": None,
        "category_id": None,
        "category_intent": None,
        "brand_name": None,
        "image_urls": [],
        "product_info": "",
        "messages": [],
        "title_result": None,
        "attribute_result": None,
        "image_result": None,
        "draft_ready": False,
        "draft_issues": [],
        "publish_policy": PublishPolicy.DRAFT_ONLY.value,
        "error": None,
        "waiting_for": None,
    }

    result = await execute_title_node(state)

    assert result["title_result"] is not None
    assert result["title_result"].publishable is False
    assert "缺少主图" in result["title_result"].failure_reason


@pytest.mark.asyncio
async def test_execute_attributes_node():
    """测试执行属性节点。"""
    state: ListingGraphState = {
        "session_id": "TEST-001",
        "session_status": AgentSessionStatus.ACTIVE.value,
        "goal": None,
        "user_instruction": "",
        "product_name": "手套",
        "product_code": None,
        "category_id": None,
        "category_intent": None,
        "brand_name": None,
        "image_urls": [],
        "product_info": "",
        "messages": [],
        "title_result": None,
        "attribute_result": None,
        "image_result": None,
        "draft_ready": False,
        "draft_issues": [],
        "publish_policy": PublishPolicy.DRAFT_ONLY.value,
        "error": None,
        "waiting_for": None,
    }

    result = await execute_attributes_node(state)

    assert "未注入" in result["error"]
    assert "attribute_result" not in result


@pytest.mark.asyncio
async def test_execute_attributes_forwards_human_resume_to_capability(monkeypatch):
    """人工确认后由属性图恢复原 checkpoint，不经过旧 AttributeAiWorkflow。"""
    captured = {}

    async def fake_run(session, *args, **kwargs):
        captured["session_id"] = session.session_id
        captured.update(kwargs)
        return AttributeCapabilityResult(
            execution_status=ExecutionStatus.COMPLETED,
            business_status=BusinessStatus.SUCCESS,
            publishable=True,
            selected_attributes={"categoryId": 123},
            all_candidates=[{"categoryId": 123}],
            valid_count=1,
        )

    monkeypatch.setattr(
        "auto_listing.agent.attribute_capability_graph.run_attribute_capability",
        fake_run,
    )
    result = await execute_attributes_node(
        {
            "session_id": "SESSION-1",
            "task_id": "TASK-1",
            "product_name": "贝雷帽",
            "category_id": None,
            "category_intent": "成人帽",
            "image_urls": ["/tmp/main.jpg"],
            "product_info": "",
            "messages": [],
        },
        dependencies=object(),
        resume_human=True,
    )

    assert result["attribute_result"].publishable is True
    assert captured["resume_human"] is True
    assert captured["session_id"] == "TASK-1"


def test_join_capabilities_node():
    """测试汇总能力节点。"""
    title_result = TitleCapabilityResult(
        execution_status=ExecutionStatus.COMPLETED,
        business_status=BusinessStatus.SUCCESS,
        publishable=True,
        selected_title="测试标题",
        all_candidates=["测试标题"],
        valid_count=1,
    )

    attribute_result = AttributeCapabilityResult(
        execution_status=ExecutionStatus.COMPLETED,
        business_status=BusinessStatus.SUCCESS,
        publishable=True,
        selected_attributes={"categoryId": "1234"},
        all_candidates=[{"categoryId": "1234"}],
        valid_count=1,
    )

    state: ListingGraphState = {
        "session_id": "TEST-001",
        "session_status": AgentSessionStatus.ACTIVE.value,
        "goal": None,
        "user_instruction": "",
        "product_name": None,
        "product_code": None,
        "category_id": None,
        "category_intent": None,
        "brand_name": None,
        "image_urls": [],
        "product_info": "",
        "messages": [],
        "title_result": title_result,
        "attribute_result": attribute_result,
        "image_result": None,
        "draft_ready": False,
        "draft_issues": [],
        "publish_policy": PublishPolicy.DRAFT_ONLY.value,
        "error": None,
        "waiting_for": None,
    }

    result = join_capabilities_node(state)

    assert result["waiting_for"] is None


def test_check_publishable_node_success():
    """测试可发布性检查：成功。"""
    title_result = TitleCapabilityResult(
        execution_status=ExecutionStatus.COMPLETED,
        business_status=BusinessStatus.SUCCESS,
        publishable=True,
        selected_title="测试标题",
        all_candidates=["测试标题"],
        valid_count=1,
    )

    attribute_result = AttributeCapabilityResult(
        execution_status=ExecutionStatus.COMPLETED,
        business_status=BusinessStatus.SUCCESS,
        publishable=True,
        selected_attributes={"categoryId": "1234"},
        all_candidates=[{"categoryId": "1234"}],
        valid_count=1,
    )

    state: ListingGraphState = {
        "session_id": "TEST-001",
        "session_status": AgentSessionStatus.ACTIVE.value,
        "goal": None,
        "user_instruction": "",
        "product_name": None,
        "product_code": None,
        "category_id": None,
        "category_intent": None,
        "brand_name": None,
        "image_urls": [],
        "product_info": "",
        "messages": [],
        "title_result": title_result,
        "attribute_result": attribute_result,
        "image_result": ImageGroups(
            image_urls=["https://img/main.jpg"],
            image_urls_id=["主图1"],
            main_images=["https://img/main.jpg"],
            detail_images=[],
            sku_images=[],
        ),
        "draft_ready": False,
        "draft_issues": [],
        "publish_policy": PublishPolicy.DRAFT_ONLY.value,
        "error": None,
        "waiting_for": None,
    }

    result = check_publishable_node(state)

    assert result["draft_ready"] is True
    assert len(result["draft_issues"]) == 0


def test_check_publishable_requires_real_image_result():
    """标题和属性成功时仍必须等待真实图片结果。"""
    state = {
        "title_result": TitleCapabilityResult(
            execution_status=ExecutionStatus.COMPLETED,
            business_status=BusinessStatus.SUCCESS,
            publishable=True,
            selected_title="测试标题",
            all_candidates=["测试标题"],
            valid_count=1,
        ),
        "attribute_result": AttributeCapabilityResult(
            execution_status=ExecutionStatus.COMPLETED,
            business_status=BusinessStatus.SUCCESS,
            publishable=True,
            selected_attributes={"categoryId": 1829},
            all_candidates=[{"categoryId": 1829}],
            valid_count=1,
        ),
        "image_result": None,
        "messages": [],
        "error": None,
    }

    result = check_publishable_node(state)

    assert result["draft_ready"] is False
    assert "图片结果尚未完成" in result["draft_issues"]


def test_check_publishable_node_failure():
    """测试可发布性检查：失败。"""
    title_result = TitleCapabilityResult(
        execution_status=ExecutionStatus.COMPLETED,
        business_status=BusinessStatus.FAILED,
        publishable=False,
        selected_title=None,
        all_candidates=["暂无合格标题"],
        valid_count=0,
    )

    attribute_result = AttributeCapabilityResult(
        execution_status=ExecutionStatus.COMPLETED,
        business_status=BusinessStatus.FAILED,
        publishable=False,
        selected_attributes=None,
        all_candidates=[],
        valid_count=0,
    )

    state: ListingGraphState = {
        "session_id": "TEST-001",
        "session_status": AgentSessionStatus.ACTIVE.value,
        "goal": None,
        "user_instruction": "",
        "product_name": None,
        "product_code": None,
        "category_id": None,
        "category_intent": None,
        "brand_name": None,
        "image_urls": [],
        "product_info": "",
        "messages": [],
        "title_result": title_result,
        "attribute_result": attribute_result,
        "image_result": None,
        "draft_ready": False,
        "draft_issues": [],
        "publish_policy": PublishPolicy.DRAFT_ONLY.value,
        "error": None,
        "waiting_for": None,
    }

    result = check_publishable_node(state)

    assert result["draft_ready"] is False
    assert result["draft_issues"] == [
        "标题不可发布",
        "属性不可发布",
        "图片结果尚未完成",
    ]
    assert "标题不可发布" in result["draft_issues"]
    assert "属性不可发布" in result["draft_issues"]


def test_decide_after_publishable_check_assemble():
    """测试可发布性检查后的决策：组装 Draft。"""
    state: ListingGraphState = {
        "session_id": "TEST-001",
        "session_status": AgentSessionStatus.ACTIVE.value,
        "goal": None,
        "user_instruction": "",
        "product_name": None,
        "product_code": None,
        "category_id": None,
        "category_intent": None,
        "brand_name": None,
        "image_urls": [],
        "product_info": "",
        "messages": [],
        "title_result": None,
        "attribute_result": None,
        "image_result": None,
        "draft_ready": True,
        "draft_issues": [],
        "publish_policy": PublishPolicy.DRAFT_ONLY.value,
        "error": None,
        "waiting_for": None,
    }

    decision = decide_after_publishable_check(state)

    assert decision == "assemble"


def test_decide_after_publishable_check_finalize():
    """测试可发布性检查后的决策：等待或失败。"""
    state: ListingGraphState = {
        "session_id": "TEST-001",
        "session_status": AgentSessionStatus.ACTIVE.value,
        "goal": None,
        "user_instruction": "",
        "product_name": None,
        "product_code": None,
        "category_id": None,
        "category_intent": None,
        "brand_name": None,
        "image_urls": [],
        "product_info": "",
        "messages": [],
        "title_result": None,
        "attribute_result": None,
        "image_result": None,
        "draft_ready": False,
        "draft_issues": ["标题不可发布"],
        "publish_policy": PublishPolicy.DRAFT_ONLY.value,
        "error": None,
        "waiting_for": None,
    }

    decision = decide_after_publishable_check(state)

    assert decision == "finalize"


def test_assemble_draft_node():
    """测试组装 Draft 节点。"""
    state: ListingGraphState = {
        "session_id": "TEST-001",
        "session_status": AgentSessionStatus.ACTIVE.value,
        "goal": None,
        "user_instruction": "",
        "product_name": None,
        "product_code": None,
        "category_id": None,
        "category_intent": None,
        "brand_name": None,
        "image_urls": [],
        "product_info": "",
        "messages": [],
        "title_result": None,
        "attribute_result": None,
        "image_result": None,
        "draft_ready": True,
        "draft_issues": [],
        "publish_policy": PublishPolicy.DRAFT_ONLY.value,
        "error": None,
        "waiting_for": None,
    }

    result = assemble_draft_node(state)

    assert len(result["messages"]) > 0


def test_execute_images_node_requires_real_executor():
    """图片能力没有注入真实执行器时必须显式失败，不能返回模拟结果。"""
    state: ListingGraphState = {
        "session_id": "TEST-IMAGE",
        "session_status": AgentSessionStatus.ACTIVE.value,
        "goal": None,
        "user_instruction": "",
        "product_name": "贝雷帽",
        "product_code": None,
        "category_id": None,
        "category_intent": "成人帽",
        "brand_name": None,
        "image_urls": ["/tmp/main.jpg"],
        "product_info": "",
        "messages": [],
        "title_result": None,
        "attribute_result": None,
        "image_result": None,
        "draft_ready": False,
        "draft_issues": [],
        "publish_policy": PublishPolicy.DRAFT_ONLY.value,
        "error": None,
        "waiting_for": None,
    }

    result = execute_images_node(state)

    assert "未注入" in result["error"]
    assert "image_result" not in result


def test_assemble_draft_node_calls_injected_assembler():
    """主图/标题/属性汇合后必须调用正式草稿汇合器并保留 ProductDraft。"""
    state: ListingGraphState = {
        "session_id": "TEST-DRAFT",
        "session_status": AgentSessionStatus.ACTIVE.value,
        "goal": None,
        "user_instruction": "",
        "product_name": "贝雷帽",
        "product_code": None,
        "category_id": "1829",
        "category_intent": "成人帽",
        "brand_name": None,
        "image_urls": ["/tmp/main.jpg"],
        "product_info": "",
        "messages": [],
        "title_result": None,
        "attribute_result": None,
        "image_result": ImageGroups(
            image_urls=["https://img/main.jpg"],
            image_urls_id=["1"],
            main_images=["https://img/main.jpg"],
            detail_images=[],
            sku_images=[],
        ),
        "draft_ready": True,
        "draft_issues": [],
        "publish_policy": PublishPolicy.DRAFT_ONLY.value,
        "error": None,
        "waiting_for": None,
    }
    calls: list[str] = []
    sentinel = object()

    def assembler(received_state):
        """记录调用并返回一个可识别的草稿哨兵对象。"""
        calls.append(received_state["session_id"])
        return sentinel

    result = assemble_draft_node(state, assembler)

    assert calls == ["TEST-DRAFT"]
    assert result["draft"] is sentinel
    assert result["draft_ready"] is True
    assert not result["draft_issues"]


def test_prepare_payload_node_calls_formal_payload_workflow():
    """草稿成功后必须进入正式 PayloadWorkflow，而不是直接结束。"""
    state = {"task_id": "TASK-PAYLOAD", "draft_ready": True, "draft_issues": []}
    calls = []

    class Payload:
        """记录正式 Payload 准备调用。"""

        def prepare(self, task_id):
            """返回已准备的发布参数哨兵。"""
            calls.append(task_id)
            return {"task_id": task_id, "status": "READY_FOR_PUBLISH"}

    result = prepare_payload_node(state, Payload())

    assert calls == ["TASK-PAYLOAD"]
    assert result["payload_ready"] is True
    assert result["payload"]["status"] == "READY_FOR_PUBLISH"


def test_finalize_node_success():
    """测试完成节点：成功。"""
    state: ListingGraphState = {
        "session_id": "TEST-001",
        "session_status": AgentSessionStatus.ACTIVE.value,
        "goal": None,
        "user_instruction": "",
        "product_name": None,
        "product_code": None,
        "category_id": None,
        "category_intent": None,
        "brand_name": None,
        "image_urls": [],
        "product_info": "",
        "messages": [],
        "title_result": None,
        "attribute_result": None,
        "image_result": None,
        "draft_ready": True,
        "draft_issues": [],
        "publish_policy": PublishPolicy.DRAFT_ONLY.value,
        "error": None,
        "waiting_for": None,
    }

    result = finalize_node(state)

    assert result["session_status"] == AgentSessionStatus.REVIEW_REQUIRED.value


def test_finalize_node_error():
    """测试完成节点：错误。"""
    state: ListingGraphState = {
        "session_id": "TEST-001",
        "session_status": AgentSessionStatus.ACTIVE.value,
        "goal": None,
        "user_instruction": "",
        "product_name": None,
        "product_code": None,
        "category_id": None,
        "category_intent": None,
        "brand_name": None,
        "image_urls": [],
        "product_info": "",
        "messages": [],
        "title_result": None,
        "attribute_result": None,
        "image_result": None,
        "draft_ready": False,
        "draft_issues": ["标题不可发布"],
        "publish_policy": PublishPolicy.DRAFT_ONLY.value,
        "error": None,
        "waiting_for": None,
    }

    result = finalize_node(state)

    assert result["session_status"] == AgentSessionStatus.ERROR.value


@pytest.mark.asyncio
async def test_run_listing_agent_reuses_main_graph_checkpoint(
    tmp_path, monkeypatch
):
    """相同 Session 的已完成主图不得从第一个节点重新执行。"""
    import auto_listing.agent.listing_agent_graph as graph_module

    calls = 0
    original = graph_module.interpret_goal_node

    def counted_interpret(state):
        """执行 counted_interpret 对应的处理逻辑。"""
        nonlocal calls
        calls += 1
        return original(state)

    monkeypatch.setattr(graph_module, "interpret_goal_node", counted_interpret)
    session = AgentSession(session_id="SESSION-CHECKPOINT")
    checkpoint = CheckpointConfig(tmp_path / "checkpoints/main.sqlite3")

    first = await run_listing_agent(
        session,
        "创建商品",
        checkpoint_config=checkpoint,
    )
    second = await run_listing_agent(
        session,
        "创建商品",
        checkpoint_config=checkpoint,
    )

    assert first["session_status"] == AgentSessionStatus.ERROR.value
    assert second["session_status"] == first["session_status"]
    assert calls == 1


@pytest.mark.asyncio
async def test_main_graph_joins_injected_task_results_before_confirmation(tmp_path):
    """主 Agent 必须读取同一任务的正式三路结果并停在人工确认。"""
    calls: list[tuple[str, str]] = []
    title = TitleCapabilityResult(
        execution_status=ExecutionStatus.COMPLETED,
        business_status=BusinessStatus.SUCCESS,
        publishable=True,
        selected_title="贝雷帽测试标题",
        all_candidates=["贝雷帽测试标题"],
        valid_count=1,
    )
    attributes = AttributeCapabilityResult(
        execution_status=ExecutionStatus.COMPLETED,
        business_status=BusinessStatus.SUCCESS,
        publishable=True,
        selected_attributes={"p-364": 29572},
        all_candidates=[{"p-364": 29572}],
        valid_count=1,
        final_schema_stable=True,
    )
    images = ImageGroups(
        image_urls=["https://img/main.jpg"],
        image_urls_id=["主图1"],
        main_images=["https://img/main.jpg"],
        detail_images=[],
        sku_images=[],
    )

    def title_reader(state):
        calls.append(("title", state["task_id"]))
        return title

    def attribute_reader(state):
        calls.append(("attributes", state["task_id"]))
        return attributes

    def image_reader(state):
        calls.append(("images", state["task_id"]))
        return images

    def assemble(state):
        calls.append(("draft", state["task_id"]))
        return {"job_id": state["task_id"]}

    def prepare(task_id):
        calls.append(("payload", task_id))
        return {"job_id": task_id, "status": "READY_FOR_PUBLISH"}

    session = AgentSession(
        session_id="SESSION-PHASE5-JOIN",
        active_task_id="TASK-PHASE5-JOIN",
        goal=ListingGoal(
            action=ListingAction.CREATE_LISTING,
            publish_policy=PublishPolicy.CONFIRM_BEFORE_PUBLISH,
            instruction="创建贝雷帽商品",
        ),
    )
    result = await run_listing_agent(
        session,
        "创建贝雷帽商品",
        checkpoint_config=CheckpointConfig(tmp_path / "checkpoints/main.sqlite3"),
        image_urls=["/tmp/main.jpg"],
        title_executor=title_reader,
        attribute_executor=attribute_reader,
        image_executor=image_reader,
        draft_assembler=assemble,
        payload_preparer=prepare,
    )

    assert {name for name, _ in calls} == {"title", "attributes", "images", "draft", "payload"}
    assert all(task_id == "TASK-PHASE5-JOIN" for _, task_id in calls)
    assert result["publish_decision"] == "CONFIRM"
    assert result["waiting_for"] == "USER"
    assert result["session_status"] == AgentSessionStatus.WAITING_FOR_USER.value


@pytest.mark.asyncio
async def test_main_graph_resumes_three_pending_branches_from_checkpoint(tmp_path, monkeypatch):
    """外部三路完成后应从 checkpoint 恢复分支，不重跑已完成前置节点。"""
    import auto_listing.agent.listing_agent_graph as graph_module

    ready = {"title": False, "attributes": False, "images": False}
    interpret_calls = 0
    branch_calls = {"title": 0, "attributes": 0, "images": 0}
    original_interpret = graph_module.interpret_goal_node

    def counted_interpret(state):
        nonlocal interpret_calls
        interpret_calls += 1
        return original_interpret(state)

    monkeypatch.setattr(graph_module, "interpret_goal_node", counted_interpret)

    def title_reader(_state):
        branch_calls["title"] += 1
        if not ready["title"]:
            return TitleCapabilityResult(
                execution_status=ExecutionStatus.WAITING_EXTERNAL,
                business_status=BusinessStatus.NOT_APPLICABLE,
                publishable=False,
                failure_reason="标题结果等待外部完成",
            )
        return TitleCapabilityResult(
            execution_status=ExecutionStatus.COMPLETED,
            business_status=BusinessStatus.SUCCESS,
            publishable=True,
            selected_title="贝雷帽测试标题",
            all_candidates=["贝雷帽测试标题"],
            valid_count=1,
        )

    def attribute_reader(_state):
        branch_calls["attributes"] += 1
        if not ready["attributes"]:
            return AttributeCapabilityResult(
                execution_status=ExecutionStatus.WAITING_EXTERNAL,
                business_status=BusinessStatus.NOT_APPLICABLE,
                publishable=False,
                failure_reason="属性结果等待外部完成",
            )
        return AttributeCapabilityResult(
            execution_status=ExecutionStatus.COMPLETED,
            business_status=BusinessStatus.SUCCESS,
            publishable=True,
            selected_attributes={"p-364": 29572},
            all_candidates=[{"p-364": 29572}],
            valid_count=1,
            final_schema_stable=True,
        )

    def image_reader(_state):
        branch_calls["images"] += 1
        if not ready["images"]:
            raise AssetPendingError(
                "图片结果等待外部完成",
                retry_after_seconds=10,
            )
        return ImageGroups(
            image_urls=["https://img/main.jpg"],
            image_urls_id=["主图1"],
            main_images=["https://img/main.jpg"],
            detail_images=[],
            sku_images=[],
        )

    checkpoint = CheckpointConfig(tmp_path / "checkpoints/resume.sqlite3")
    session = AgentSession(
        session_id="SESSION-PHASE5-RESUME",
        active_task_id="TASK-PHASE5-RESUME",
        goal=ListingGoal(
            action=ListingAction.CREATE_LISTING,
            publish_policy=PublishPolicy.CONFIRM_BEFORE_PUBLISH,
            instruction="创建贝雷帽商品",
        ),
    )
    first = await run_listing_agent(
        session,
        "创建贝雷帽商品",
        checkpoint_config=checkpoint,
        image_urls=["/tmp/main.jpg"],
        title_executor=title_reader,
        attribute_executor=attribute_reader,
        image_executor=image_reader,
        draft_assembler=lambda state: {"job_id": state["task_id"]},
        payload_preparer=lambda task_id: {"job_id": task_id},
    )

    assert first.get("publish_decision") is None
    ready["attributes"] = True
    partial = await run_listing_agent(
        session,
        "创建贝雷帽商品",
        checkpoint_config=checkpoint,
        image_urls=["/tmp/main.jpg"],
        title_executor=title_reader,
        attribute_executor=attribute_reader,
        image_executor=image_reader,
        draft_assembler=lambda state: {"job_id": state["task_id"]},
        payload_preparer=lambda task_id: {"job_id": task_id},
    )

    assert partial["session_status"] == AgentSessionStatus.WAITING_EXTERNAL.value
    assert partial["attribute_result"].execution_status is ExecutionStatus.COMPLETED
    ready.update(title=True, images=True)
    completed = await run_listing_agent(
        session,
        "创建贝雷帽商品",
        checkpoint_config=checkpoint,
        image_urls=["/tmp/main.jpg"],
        title_executor=title_reader,
        attribute_executor=attribute_reader,
        image_executor=image_reader,
        draft_assembler=lambda state: {"job_id": state["task_id"]},
        payload_preparer=lambda task_id: {"job_id": task_id},
    )

    assert completed["publish_decision"] == "CONFIRM", (completed, branch_calls)
    assert interpret_calls == 1
    assert branch_calls == {"title": 5, "attributes": 4, "images": 5}


@pytest.mark.asyncio
async def test_failed_title_capability_can_retry_without_rerunning_siblings(tmp_path):
    """单标题恢复只替换失败结果，不重新执行属性或图片。"""
    calls = {"title": 0, "attributes": 0, "images": 0}

    def title_reader(_state):
        """说明 title_reader 的职责。"""
        calls["title"] += 1
        if calls["title"] == 1:
            return TitleCapabilityResult(
                execution_status=ExecutionStatus.FAILED,
                business_status=BusinessStatus.FAILED,
                publishable=False,
                failure_reason="captcha_required",
            )
        return TitleCapabilityResult(
            execution_status=ExecutionStatus.COMPLETED,
            business_status=BusinessStatus.SUCCESS,
            publishable=True,
            selected_title="波浪手套测试标题",
            all_candidates=["波浪手套测试标题"],
            valid_count=1,
        )

    def attribute_reader(_state):
        """说明 attribute_reader 的职责。"""
        calls["attributes"] += 1
        return AttributeCapabilityResult(
            execution_status=ExecutionStatus.FAILED,
            business_status=BusinessStatus.FAILED,
            publishable=False,
            failure_reason="聚水潭白名单失败",
        )

    def image_reader(_state):
        """说明 image_reader 的职责。"""
        calls["images"] += 1
        return ImageGroups(
            image_urls=["https://img/main.jpg"],
            image_urls_id=["主图1"],
            main_images=["https://img/main.jpg"],
            detail_images=[],
            sku_images=[],
        )

    checkpoint = CheckpointConfig(tmp_path / "title-selective-resume.sqlite3")
    session = AgentSession(
        session_id="SESSION-TITLE-SELECTIVE-RESUME",
        active_task_id="TASK-TITLE-SELECTIVE-RESUME",
        goal=ListingGoal(
            action=ListingAction.CREATE_LISTING,
            publish_policy=PublishPolicy.DRAFT_ONLY,
        ),
    )
    options = dict(
        checkpoint_config=checkpoint,
        image_urls=["/tmp/main.jpg"],
        title_executor=title_reader,
        attribute_executor=attribute_reader,
        image_executor=image_reader,
        draft_assembler=lambda state: {"job_id": state["task_id"]},
        payload_preparer=lambda task_id: {"job_id": task_id},
    )

    failed = await run_listing_agent(session, "执行", **options)
    assert failed["title_result"].execution_status is ExecutionStatus.FAILED

    resumed = await run_listing_agent(
        session,
        "恢复标题",
        resume_capability="title",
        **options,
    )

    assert resumed["title_result"].publishable is True
    assert resumed["attribute_result"].publishable is False
    assert calls == {"title": 2, "attributes": 1, "images": 1}


@pytest.mark.asyncio
async def test_title_resume_marks_inner_capability_for_failed_checkpoint_retry(
    tmp_path,
    monkeypatch,
):
    """恢复标题时必须让真实标题子图越过已终止的失败 checkpoint。"""
    import auto_listing.agent.title_capability_graph as title_graph_module

    retry_flags = []

    async def fake_run_title_capability(
        _session,
        _product_name,
        _image_urls,
        _product_info,
        max_iterations=4,
        *,
        retry_failed=False,
    ):
        """说明 fake_run_title_capability 的职责。"""
        del max_iterations
        retry_flags.append(retry_failed)
        if not retry_failed:
            return TitleCapabilityResult(
                execution_status=ExecutionStatus.FAILED,
                business_status=BusinessStatus.FAILED,
                publishable=False,
                failure_reason="captcha_required",
            )
        return TitleCapabilityResult(
            execution_status=ExecutionStatus.COMPLETED,
            business_status=BusinessStatus.SUCCESS,
            publishable=True,
            selected_title="波浪手套恢复标题",
            all_candidates=["波浪手套恢复标题"],
            valid_count=1,
        )

    monkeypatch.setattr(
        title_graph_module,
        "run_title_capability",
        fake_run_title_capability,
    )

    checkpoint = CheckpointConfig(tmp_path / "title-inner-retry.sqlite3")
    session = AgentSession(
        session_id="SESSION-TITLE-INNER-RETRY",
        active_task_id="TASK-TITLE-INNER-RETRY",
        goal=ListingGoal(
            action=ListingAction.CREATE_LISTING,
            publish_policy=PublishPolicy.DRAFT_ONLY,
        ),
    )
    attributes = AttributeCapabilityResult(
        execution_status=ExecutionStatus.COMPLETED,
        business_status=BusinessStatus.SUCCESS,
        publishable=True,
        selected_attributes={"p-364": 29572},
        all_candidates=[{"p-364": 29572}],
        valid_count=1,
        final_schema_stable=True,
    )
    images = ImageGroups(
        image_urls=["https://img/main.jpg"],
        image_urls_id=["main-1"],
        main_images=["https://img/main.jpg"],
        detail_images=[],
        sku_images=[],
    )
    options = dict(
        checkpoint_config=checkpoint,
        image_urls=["/tmp/main.jpg"],
        attribute_executor=lambda _state: attributes,
        image_executor=lambda _state: images,
        draft_assembler=lambda state: {"job_id": state["task_id"]},
        payload_preparer=lambda task_id: {"job_id": task_id},
    )

    failed = await run_listing_agent(session, "执行", **options)
    assert failed["title_result"].execution_status is ExecutionStatus.FAILED

    resumed = await run_listing_agent(
        session,
        "恢复标题",
        resume_capability="title",
        **options,
    )

    assert retry_flags == [False, True]
    assert resumed["title_result"].publishable is True


@pytest.mark.asyncio
async def test_recovered_title_clears_stale_terminal_error_before_rejoining(tmp_path):
    """后置节点失败后复用成功标题时，必须清除旧错误并重新进入草稿汇合。"""
    title = TitleCapabilityResult(
        execution_status=ExecutionStatus.COMPLETED,
        business_status=BusinessStatus.SUCCESS,
        publishable=True,
        selected_title="波浪手套测试标题",
        all_candidates=["波浪手套测试标题"],
        valid_count=1,
    )
    attributes = AttributeCapabilityResult(
        execution_status=ExecutionStatus.COMPLETED,
        business_status=BusinessStatus.SUCCESS,
        publishable=True,
        selected_attributes={"p-364": 29572},
        all_candidates=[{"p-364": 29572}],
        valid_count=1,
        final_schema_stable=True,
    )
    images = ImageGroups(
        image_urls=["https://img/main.jpg"],
        image_urls_id=["main-1"],
        main_images=["https://img/main.jpg"],
        detail_images=[],
        sku_images=[],
    )
    draft_calls = 0

    def assemble(state):
        """说明 assemble 的职责。"""
        nonlocal draft_calls
        draft_calls += 1
        if draft_calls == 1:
            raise RuntimeError("旧的 Schema 401")
        return {"job_id": state["task_id"]}

    session = AgentSession(
        session_id="SESSION-TITLE-REJOIN",
        active_task_id="TASK-TITLE-REJOIN",
        goal=ListingGoal(
            action=ListingAction.CREATE_LISTING,
            publish_policy=PublishPolicy.DRAFT_ONLY,
        ),
    )
    options = dict(
        checkpoint_config=CheckpointConfig(tmp_path / "title-rejoin.sqlite3"),
        image_urls=["/tmp/main.jpg"],
        title_executor=lambda _state: title,
        attribute_executor=lambda _state: attributes,
        image_executor=lambda _state: images,
        draft_assembler=assemble,
        payload_preparer=lambda task_id: {"job_id": task_id},
    )

    failed = await run_listing_agent(session, "执行", **options)
    assert failed["error"] == "旧的 Schema 401"

    resumed = await run_listing_agent(
        session,
        "恢复后置流程",
        recovered_title_result=title,
        **options,
    )

    assert draft_calls == 2
    assert resumed["error"] is None
    assert resumed["draft_ready"] is True
    assert resumed["payload_ready"] is True


@pytest.mark.asyncio
async def test_title_capability_retry_restarts_completed_failed_checkpoint(
    tmp_path,
    monkeypatch,
):
    """标题子图的显式重试必须重新从 START 执行，而不是返回旧失败结果。"""
    from contextlib import asynccontextmanager

    from langgraph.graph import END, START, StateGraph

    import auto_listing.agent.title_capability_graph as title_graph_module

    calls = 0

    def build_test_graph():
        """说明 build_test_graph 的职责。"""
        graph = StateGraph(title_graph_module.TitleGraphState)

        def collect(_state):
            """说明 collect 的职责。"""
            nonlocal calls
            calls += 1
            return {"image_search_raw": {"success": calls > 1}}

        def parse(state):
            """说明 parse 的职责。"""
            if not state["image_search_raw"]["success"]:
                raise RuntimeError("captcha_required")
            result = TitleCapabilityResult(
                execution_status=ExecutionStatus.COMPLETED,
                business_status=BusinessStatus.SUCCESS,
                publishable=True,
                selected_title="波浪手套恢复标题",
                all_candidates=["波浪手套恢复标题"],
                valid_count=1,
            )
            return {"result": result}

        graph.add_node("collect", collect)
        graph.add_node("parse_image_search_result", parse)
        graph.add_edge(START, "collect")
        graph.add_edge("collect", "parse_image_search_result")
        graph.add_edge("parse_image_search_result", END)
        return graph

    checkpoint = CheckpointConfig(tmp_path / "title-restart.sqlite3")
    original_create_checkpointed_graph = title_graph_module.create_checkpointed_graph

    @asynccontextmanager
    async def use_test_checkpoint(graph, session_id):
        """说明 use_test_checkpoint 的职责。"""
        async with original_create_checkpointed_graph(
            graph,
            session_id,
            checkpoint_config=checkpoint,
        ) as compiled:
            yield compiled

    monkeypatch.setattr(title_graph_module, "create_title_capability_graph", build_test_graph)
    monkeypatch.setattr(
        title_graph_module,
        "create_checkpointed_graph",
        use_test_checkpoint,
    )
    session = AgentSession(session_id="TASK-TITLE-CHECKPOINT-RETRY")

    with pytest.raises(RuntimeError, match="captcha_required"):
        await title_graph_module.run_title_capability(
            session,
            "波浪手套",
            ["/tmp/main.jpg"],
            "",
        )
    resumed = await title_graph_module.run_title_capability(
        session,
        "波浪手套",
        ["/tmp/main.jpg"],
        "",
        retry_failed=True,
    )

    assert resumed.publishable is True
    assert calls == 2


@pytest.mark.asyncio
async def test_title_capability_retry_resumes_failed_model_node_without_recollecting(
    tmp_path,
    monkeypatch,
):
    """模型节点失败时应从原节点重试，保留已完成的图搜和关键词规划。"""
    from contextlib import asynccontextmanager

    from langgraph.graph import END, START, StateGraph

    import auto_listing.agent.title_capability_graph as title_graph_module

    collect_calls = 0
    generate_calls = 0

    def build_test_graph():
        """说明 build_test_graph 的职责。"""
        graph = StateGraph(title_graph_module.TitleGraphState)

        def collect(_state):
            """说明 collect 的职责。"""
            nonlocal collect_calls
            collect_calls += 1
            return {
                "competitor_items": [{"title": "同行标题"}],
                "normalized_keyword_plan": {"core": ["波浪手套"]},
            }

        def generate(state):
            """说明 generate 的职责。"""
            nonlocal generate_calls
            generate_calls += 1
            assert state["competitor_items"] == [{"title": "同行标题"}]
            assert state["normalized_keyword_plan"] == {"core": ["波浪手套"]}
            if generate_calls == 1:
                raise TimeoutError("Request timed out")
            return {
                "result": TitleCapabilityResult(
                    execution_status=ExecutionStatus.COMPLETED,
                    business_status=BusinessStatus.SUCCESS,
                    publishable=True,
                    selected_title="波浪手套恢复标题",
                    all_candidates=["波浪手套恢复标题"],
                    valid_count=1,
                )
            }

        graph.add_node("collect", collect)
        graph.add_node("generate_titles", generate)
        graph.add_edge(START, "collect")
        graph.add_edge("collect", "generate_titles")
        graph.add_edge("generate_titles", END)
        return graph

    checkpoint = CheckpointConfig(tmp_path / "title-model-node-resume.sqlite3")
    original_create_checkpointed_graph = title_graph_module.create_checkpointed_graph

    @asynccontextmanager
    async def use_test_checkpoint(graph, session_id):
        """说明 use_test_checkpoint 的职责。"""
        async with original_create_checkpointed_graph(
            graph,
            session_id,
            checkpoint_config=checkpoint,
        ) as compiled:
            yield compiled

    monkeypatch.setattr(title_graph_module, "create_title_capability_graph", build_test_graph)
    monkeypatch.setattr(
        title_graph_module,
        "create_checkpointed_graph",
        use_test_checkpoint,
    )
    session = AgentSession(session_id="TASK-TITLE-MODEL-NODE-RESUME")

    with pytest.raises(TimeoutError, match="Request timed out"):
        await title_graph_module.run_title_capability(
            session,
            "波浪手套",
            ["/tmp/main.jpg"],
            "",
        )
    resumed = await title_graph_module.run_title_capability(
        session,
        "波浪手套",
        ["/tmp/main.jpg"],
        "",
        retry_failed=True,
    )

    assert resumed.publishable is True
    assert collect_calls == 1
    assert generate_calls == 2


@pytest.mark.asyncio
async def test_failed_title_capability_can_retry_while_image_keeps_waiting(tmp_path):
    """单标题恢复应立即持久化，并在图片完成后参与汇合。"""
    calls = {"title": 0, "attributes": 0, "images": 0}
    image_ready = False

    def title_reader(_state):
        calls["title"] += 1
        if calls["title"] == 1:
            return TitleCapabilityResult(
                execution_status=ExecutionStatus.FAILED,
                business_status=BusinessStatus.FAILED,
                publishable=False,
                failure_reason="模型暂时不可用",
            )
        return TitleCapabilityResult(
            execution_status=ExecutionStatus.COMPLETED,
            business_status=BusinessStatus.SUCCESS,
            publishable=True,
            selected_title="贝雷帽恢复标题",
            all_candidates=["贝雷帽恢复标题"],
            valid_count=1,
        )

    def attribute_reader(_state):
        calls["attributes"] += 1
        return AttributeCapabilityResult(
            execution_status=ExecutionStatus.COMPLETED,
            business_status=BusinessStatus.SUCCESS,
            publishable=True,
            selected_attributes={"p-364": 29572},
            all_candidates=[{"p-364": 29572}],
            valid_count=1,
            final_schema_stable=True,
        )

    def image_reader(_state):
        calls["images"] += 1
        if not image_ready:
            raise AssetPendingError("图片结果等待外部完成", retry_after_seconds=10)
        return ImageGroups(
            image_urls=["https://img/main.jpg"],
            image_urls_id=["主图1"],
            main_images=["https://img/main.jpg"],
            detail_images=[],
            sku_images=[],
        )

    checkpoint = CheckpointConfig(tmp_path / "title-resume-image-wait.sqlite3")
    session = AgentSession(
        session_id="SESSION-TITLE-RESUME-IMAGE-WAIT",
        active_task_id="TASK-TITLE-RESUME-IMAGE-WAIT",
        goal=ListingGoal(
            action=ListingAction.CREATE_LISTING,
            publish_policy=PublishPolicy.DRAFT_ONLY,
        ),
    )
    options = dict(
        checkpoint_config=checkpoint,
        image_urls=["/tmp/main.jpg"],
        title_executor=title_reader,
        attribute_executor=attribute_reader,
        image_executor=image_reader,
        draft_assembler=lambda state: {"job_id": state["task_id"]},
        payload_preparer=lambda task_id: {"job_id": task_id},
    )

    waiting = await run_listing_agent(session, "执行", **options)
    assert waiting["title_result"].execution_status is ExecutionStatus.FAILED

    resumed = await run_listing_agent(
        session,
        "恢复标题",
        resume_capability="title",
        **options,
    )
    assert resumed["session_status"] == AgentSessionStatus.WAITING_EXTERNAL.value
    assert resumed["title_result"].selected_title == "贝雷帽恢复标题"
    assert calls["title"] == 2
    assert calls["attributes"] == 1

    image_ready = True
    completed = await run_listing_agent(
        session,
        "继续",
        recovered_title_result=resumed["title_result"],
        **options,
    )
    assert completed["publish_decision"] == "DRAFT_ONLY"
    assert completed["title_result"].selected_title == "贝雷帽恢复标题"
    assert calls["title"] == 2
    assert calls["attributes"] == 1


@pytest.mark.asyncio
async def test_failed_attribute_capability_can_retry_while_image_keeps_waiting(tmp_path):
    """单属性恢复只替换失败结果，不重跑标题或重新提交图片。"""
    calls = {"title": 0, "attributes": 0, "images": 0}
    image_ready = False

    def title_reader(_state):
        """说明 title_reader 的职责。"""
        calls["title"] += 1
        return TitleCapabilityResult(
            execution_status=ExecutionStatus.COMPLETED,
            business_status=BusinessStatus.SUCCESS,
            publishable=True,
            selected_title="波浪手套测试标题",
            all_candidates=["波浪手套测试标题"],
            valid_count=1,
        )

    def attribute_reader(_state):
        """说明 attribute_reader 的职责。"""
        calls["attributes"] += 1
        if calls["attributes"] == 1:
            return AttributeCapabilityResult(
                execution_status=ExecutionStatus.FAILED,
                business_status=BusinessStatus.FAILED,
                publishable=False,
                stop_reason="evaluate_peer_relevance",
                failure_reason="模型候选数量越界",
            )
        return AttributeCapabilityResult(
            execution_status=ExecutionStatus.COMPLETED,
            business_status=BusinessStatus.SUCCESS,
            publishable=True,
            selected_attributes={"p-364": 29572},
            all_candidates=[{"p-364": 29572}],
            valid_count=1,
            final_schema_stable=True,
        )

    def image_reader(_state):
        """说明 image_reader 的职责。"""
        calls["images"] += 1
        if not image_ready:
            raise AssetPendingError("图片结果等待外部完成", retry_after_seconds=10)
        return ImageGroups(
            image_urls=["https://img/main.jpg"],
            image_urls_id=["主图1"],
            main_images=["https://img/main.jpg"],
            detail_images=[],
            sku_images=[],
        )

    checkpoint = CheckpointConfig(tmp_path / "selective-resume.sqlite3")
    session = AgentSession(
        session_id="SESSION-SELECTIVE-RESUME",
        active_task_id="TASK-SELECTIVE-RESUME",
        goal=ListingGoal(
            action=ListingAction.CREATE_LISTING,
            publish_policy=PublishPolicy.DRAFT_ONLY,
        ),
    )
    options = dict(
        checkpoint_config=checkpoint,
        image_urls=["/tmp/main.jpg"],
        title_executor=title_reader,
        attribute_executor=attribute_reader,
        image_executor=image_reader,
        draft_assembler=lambda state: {"job_id": state["task_id"]},
        payload_preparer=lambda task_id: {"job_id": task_id},
    )

    waiting = await run_listing_agent(session, "执行", **options)
    assert waiting["attribute_result"].execution_status is ExecutionStatus.FAILED

    resumed = await run_listing_agent(
        session,
        "恢复属性",
        resume_capability="attributes",
        **options,
    )
    assert resumed["session_status"] == AgentSessionStatus.WAITING_EXTERNAL.value, resumed
    assert resumed["attribute_result"].publishable is True
    assert calls["title"] == 1
    assert calls["attributes"] == 2

    image_ready = True
    completed = await run_listing_agent(
        session,
        "继续",
        recovered_attribute_result=resumed["attribute_result"],
        **options,
    )
    assert completed["publish_decision"] == "DRAFT_ONLY", completed
    assert completed["attribute_result"].publishable is True
    assert calls["title"] == 1
    assert calls["attributes"] == 2


@pytest.mark.asyncio
async def test_image_resume_rejoins_failed_checkpoint_without_rerunning_siblings(tmp_path):
    """图片完成后恢复同一 checkpoint，并只继续图片后的汇合节点。"""
    image_ready = False
    calls = {"title": 0, "attributes": 0, "images": 0}

    def title_reader(_state):
        """说明 title_reader 的职责。"""
        calls["title"] += 1
        return TitleCapabilityResult(
            execution_status=ExecutionStatus.COMPLETED,
            business_status=BusinessStatus.SUCCESS,
            publishable=True,
            selected_title="测试标题",
            all_candidates=["测试标题"],
            valid_count=1,
        )

    def attribute_reader(_state):
        """说明 attribute_reader 的职责。"""
        calls["attributes"] += 1
        return AttributeCapabilityResult(
            execution_status=ExecutionStatus.FAILED,
            business_status=BusinessStatus.FAILED,
            publishable=False,
            failure_reason="主 checkpoint 中的属性结果已丢失",
        )

    def image_reader(_state):
        """说明 image_reader 的职责。"""
        calls["images"] += 1
        if not image_ready:
            raise ValueError("图片输出暂时无效")
        return ImageGroups(
            image_urls=["https://img/main.jpg"],
            image_urls_id=["主图1"],
            main_images=["https://img/main.jpg"],
            detail_images=[],
            sku_images=[],
        )

    session = AgentSession(
        session_id="SESSION-IMAGE-RESUME",
        active_task_id="TASK-IMAGE-RESUME",
        goal=ListingGoal(
            action=ListingAction.CREATE_LISTING,
            publish_policy=PublishPolicy.DRAFT_ONLY,
        ),
    )
    options = dict(
        checkpoint_config=CheckpointConfig(tmp_path / "image-resume.sqlite3"),
        image_urls=["/tmp/main.jpg"],
        title_executor=title_reader,
        attribute_executor=attribute_reader,
        image_executor=image_reader,
        draft_assembler=lambda state: {"job_id": state["task_id"]},
        payload_preparer=lambda task_id: {"job_id": task_id},
    )

    waiting = await run_listing_agent(session, "执行", **options)
    assert waiting["session_status"] == AgentSessionStatus.ERROR.value
    assert calls == {"title": 1, "attributes": 1, "images": 1}

    image_ready = True
    recovered_attribute = AttributeCapabilityResult(
        execution_status=ExecutionStatus.COMPLETED,
        business_status=BusinessStatus.SUCCESS,
        publishable=True,
        selected_attributes={"p-364": 29572},
        all_candidates=[{"p-364": 29572}],
        valid_count=1,
        final_schema_stable=True,
    )
    completed = await run_listing_agent(
        session,
        "恢复图片",
        resume_capability="images",
        recovered_attribute_result=recovered_attribute,
        **options,
    )
    assert completed["session_status"] == AgentSessionStatus.REVIEW_REQUIRED.value, completed
    assert completed["draft_ready"] is True
    assert calls["title"] == 1
    assert calls["attributes"] == 1
    assert calls["images"] == 2


@pytest.mark.asyncio
async def test_main_graph_human_wait_does_not_resume_without_acknowledgement(tmp_path):
    ready = False
    attribute_calls = 0

    def read_attributes(_state):
        nonlocal attribute_calls
        attribute_calls += 1
        if not ready:
            return AttributeCapabilityResult(
                execution_status=ExecutionStatus.WAITING_USER,
                business_status=BusinessStatus.NOT_APPLICABLE,
                publishable=False,
                stop_reason="WAITING_FOR_HUMAN",
                peer_task_id="browser-task-1",
                failure_reason="请完成浏览器登录",
            )
        return AttributeCapabilityResult(
            execution_status=ExecutionStatus.COMPLETED,
            business_status=BusinessStatus.SUCCESS,
            publishable=True,
            selected_attributes={"p-364": 29572},
            all_candidates=[{"p-364": 29572}],
            valid_count=1,
            final_schema_stable=True,
        )

    session = AgentSession(session_id="SESSION-HUMAN", active_task_id="TASK-HUMAN",
        goal=ListingGoal(action=ListingAction.CREATE_LISTING,
            publish_policy=PublishPolicy.DRAFT_ONLY))
    options = dict(checkpoint_config=CheckpointConfig(tmp_path / "checkpoint.db"),
        image_urls=["/tmp/main.jpg"],
        title_executor=lambda _state: TitleCapabilityResult(
            execution_status=ExecutionStatus.COMPLETED,
            business_status=BusinessStatus.SUCCESS,
            publishable=True, selected_title="贝雷帽测试标题",
            all_candidates=["贝雷帽测试标题"], valid_count=1),
        attribute_executor=read_attributes,
        image_executor=lambda _state: ImageGroups(image_urls=["https://img/main.jpg"],
            image_urls_id=["主图1"], main_images=["https://img/main.jpg"],
            detail_images=[], sku_images=[]),
        draft_assembler=lambda state: {"job_id": state["task_id"]},
        payload_preparer=lambda task_id: {"job_id": task_id})

    waiting = await run_listing_agent(session, "执行", **options)
    assert waiting["session_status"] == AgentSessionStatus.WAITING_FOR_USER.value
    assert waiting["pending_interaction"]["type"] == "HUMAN_ACTION"
    assert waiting["pending_interaction"]["peer_task_id"] == "browser-task-1"
    again = await run_listing_agent(session, "继续", **options)
    assert again["pending_interaction"] == waiting["pending_interaction"]
    assert attribute_calls == 1

    ready = True
    resumed = await run_listing_agent(session, "已登录", resume_human=True, **options)
    assert resumed["publish_decision"] == "DRAFT_ONLY"
    assert attribute_calls == 2


@pytest.mark.asyncio
async def test_draft_assembly_failure_never_prepares_payload(tmp_path):
    """Draft Gate 失败后必须结构性终止，不能读取或复用残留草稿生成 Payload。"""
    payload_calls = 0

    def prepare(_task_id):
        nonlocal payload_calls
        payload_calls += 1
        return {"status": "READY_FOR_PUBLISH"}

    session = AgentSession(
        session_id="SESSION-DRAFT-GATE",
        active_task_id="TASK-DRAFT-GATE",
        goal=ListingGoal(
            action=ListingAction.CREATE_LISTING,
            publish_policy=PublishPolicy.AUTO,
        ),
    )
    result = await run_listing_agent(
        session,
        "执行",
        checkpoint_config=CheckpointConfig(tmp_path / "draft-gate.db"),
        image_urls=["/tmp/main.jpg"],
        title_executor=lambda _state: TitleCapabilityResult(
            execution_status=ExecutionStatus.COMPLETED,
            business_status=BusinessStatus.SUCCESS,
            publishable=True,
            selected_title="贝雷帽测试标题",
            all_candidates=["贝雷帽测试标题"],
            valid_count=1,
        ),
        attribute_executor=lambda _state: AttributeCapabilityResult(
            execution_status=ExecutionStatus.COMPLETED,
            business_status=BusinessStatus.SUCCESS,
            publishable=True,
            selected_attributes={"p-364": 29572},
            all_candidates=[{"p-364": 29572}],
            valid_count=1,
            final_schema_stable=True,
        ),
        image_executor=lambda _state: ImageGroups(
            image_urls=["https://img/main.jpg"],
            image_urls_id=["主图1"],
            main_images=["https://img/main.jpg"],
            detail_images=[],
            sku_images=[],
        ),
        draft_assembler=lambda _state: (_ for _ in ()).throw(RuntimeError("汇合失败")),
        payload_preparer=prepare,
        publisher=lambda _task_id: {"item_id": "should-not-publish"},
    )

    assert payload_calls == 0
    assert result["session_status"] == AgentSessionStatus.ERROR.value
    assert result.get("publish_decision") is None


@pytest.mark.asyncio
async def test_payload_pending_resumes_from_checkpoint(tmp_path):
    """视频转码等 Payload 外部等待应由同一 checkpoint 续跑。"""
    payload_calls = 0

    def prepare(task_id):
        nonlocal payload_calls
        payload_calls += 1
        if payload_calls == 1:
            raise AssetPendingError("视频正在转码", retry_after_seconds=0)
        return {"job_id": task_id, "status": "READY_FOR_PUBLISH"}

    session = AgentSession(
        session_id="SESSION-PAYLOAD-PENDING",
        active_task_id="TASK-PAYLOAD-PENDING",
        goal=ListingGoal(
            action=ListingAction.CREATE_LISTING,
            publish_policy=PublishPolicy.DRAFT_ONLY,
        ),
    )
    options = dict(
        checkpoint_config=CheckpointConfig(tmp_path / "payload-pending.db"),
        image_urls=["/tmp/main.jpg"],
        title_executor=lambda _state: TitleCapabilityResult(
            execution_status=ExecutionStatus.COMPLETED,
            business_status=BusinessStatus.SUCCESS,
            publishable=True,
            selected_title="贝雷帽测试标题",
            all_candidates=["贝雷帽测试标题"],
            valid_count=1,
        ),
        attribute_executor=lambda _state: AttributeCapabilityResult(
            execution_status=ExecutionStatus.COMPLETED,
            business_status=BusinessStatus.SUCCESS,
            publishable=True,
            selected_attributes={"p-364": 29572},
            all_candidates=[{"p-364": 29572}],
            valid_count=1,
            final_schema_stable=True,
        ),
        image_executor=lambda _state: ImageGroups(
            image_urls=["https://img/main.jpg"],
            image_urls_id=["主图1"],
            main_images=["https://img/main.jpg"],
            detail_images=[],
            sku_images=[],
        ),
        draft_assembler=lambda state: {"job_id": state["task_id"]},
        payload_preparer=prepare,
    )

    waiting = await run_listing_agent(session, "执行", **options)
    completed = await run_listing_agent(session, "继续", **options)

    assert waiting["session_status"] == AgentSessionStatus.WAITING_EXTERNAL.value
    assert completed["publish_decision"] == "DRAFT_ONLY"
    assert payload_calls == 2


@pytest.mark.asyncio
async def test_confirmation_resumes_checkpoint_and_publishes(tmp_path):
    """默认确认策略必须持久等待，并在明确确认后从发布节点继续。"""
    publish_calls = 0

    def publish(task_id):
        nonlocal publish_calls
        publish_calls += 1
        return {"item_id": "1688-1", "task_id": task_id}

    session = AgentSession(
        session_id="SESSION-CONFIRM",
        active_task_id="TASK-CONFIRM",
        goal=ListingGoal(
            action=ListingAction.CREATE_LISTING,
            publish_policy=PublishPolicy.CONFIRM_BEFORE_PUBLISH,
        ),
    )
    options = dict(
        checkpoint_config=CheckpointConfig(tmp_path / "confirm.db"),
        image_urls=["/tmp/main.jpg"],
        title_executor=lambda _state: TitleCapabilityResult(
            execution_status=ExecutionStatus.COMPLETED,
            business_status=BusinessStatus.SUCCESS,
            publishable=True,
            selected_title="贝雷帽测试标题",
            all_candidates=["贝雷帽测试标题"],
            valid_count=1,
        ),
        attribute_executor=lambda _state: AttributeCapabilityResult(
            execution_status=ExecutionStatus.COMPLETED,
            business_status=BusinessStatus.SUCCESS,
            publishable=True,
            selected_attributes={"p-364": 29572},
            all_candidates=[{"p-364": 29572}],
            valid_count=1,
            final_schema_stable=True,
        ),
        image_executor=lambda _state: ImageGroups(
            image_urls=["https://img/main.jpg"],
            image_urls_id=["主图1"],
            main_images=["https://img/main.jpg"],
            detail_images=[],
            sku_images=[],
        ),
        draft_assembler=lambda state: {"job_id": state["task_id"]},
        payload_preparer=lambda task_id: {"job_id": task_id},
        publisher=publish,
    )

    waiting = await run_listing_agent(session, "执行", **options)
    still_waiting = await run_listing_agent(session, "继续", **options)
    completed = await run_listing_agent(
        session, "确认发布", confirm_publish=True, **options
    )

    assert waiting["pending_interaction"]["type"] == "CONFIRMATION"
    assert still_waiting["session_status"] == AgentSessionStatus.WAITING_FOR_USER.value
    assert publish_calls == 1
    assert completed["publish_decision"] == "PUBLISHED"
    assert completed["session_status"] == AgentSessionStatus.COMPLETED.value
