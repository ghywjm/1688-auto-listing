"""测试 Listing Agent Graph (LangGraph 1.x)。"""

import pytest

from auto_listing.agent.listing_agent_graph import (
    ListingGraphState,
    assemble_draft_node,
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
from auto_listing.domain.draft import DraftImages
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
        "image_result": DraftImages(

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

    assert result["draft_ready"] is False
    assert result["draft_issues"] == ["请在商品表单核对上架图片并确认资料"]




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
        "请在商品表单核对上架图片并确认资料",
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
        "image_result": DraftImages(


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
    assert calls == {"title": 2, "attributes": 1, "images": 0}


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
    images = DraftImages(


        main_images=["https://img/main.jpg"],
        detail_images=[],
        sku_images=[],
    )
    options = dict(
        checkpoint_config=checkpoint,
        image_urls=["/tmp/main.jpg"],
        attribute_executor=lambda _state: attributes,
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
    assert resumed["draft_ready"] is False
    assert "请在商品表单核对上架图片并确认资料" in resumed["draft_issues"]
    assert attribute_calls == 2
