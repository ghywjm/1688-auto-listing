"""验证父图原生子图的断点、失败汇流与主动重试，不调用外部服务。"""

from unittest.mock import Mock

import pytest
from langgraph.graph import END, START, StateGraph

from auto_listing.agent.checkpoint_config import CheckpointConfig
from auto_listing.agent.listing_agent_graph import (
    create_listing_agent_graph,
    run_listing_agent,
)
from auto_listing.domain.agent_session import AgentSession, ProductContext
from auto_listing.domain.title_capability import (
    BusinessStatus,
    ExecutionStatus,
    TitleCapabilityResult,
)
from tests.unit.test_attribute_capability_graph_real_workflow import dependencies


def title_graph(calls):
    """用隔离的两节点标题图验证成功采集复用与模型失败续跑。"""
    from auto_listing.agent.title_capability_graph import (
        TitleGraphState,
        TitleGraphInput,
        TitleGraphOutput,
        _checkpointable_node,
        initialize_title_node,
    )

    graph = StateGraph(
        TitleGraphState, input_schema=TitleGraphInput, output_schema=TitleGraphOutput
    )

    def collect(state):
        """记录已完成的采集。"""
        calls.append("collect")
        return {"competitor_items": [{"title": "同行"}]}

    def generate(state):
        """首轮失败，人工重试后交付合格标题。"""
        calls.append("generate")
        if calls.count("generate") == 1:
            raise ValueError("模型结果格式错误")
        return {
            "title_result": TitleCapabilityResult(
                execution_status=ExecutionStatus.COMPLETED,
                business_status=BusinessStatus.SUCCESS,
                publishable=True,
                selected_title="恢复标题",
            )
        }

    def finish(state):
        """保留隔离生成结果或失败原因。"""
        if state.get("error"):
            return {
                "title_result": TitleCapabilityResult(
                    execution_status=ExecutionStatus.FAILED,
                    business_status=BusinessStatus.FAILED,
                    publishable=False,
                    failure_reason=state["error"],
                )
            }
        return {}

    graph.add_node("initialize", initialize_title_node)
    graph.add_node("collect", _checkpointable_node("collect", collect))
    graph.add_node("generate", _checkpointable_node("generate", generate))
    graph.add_node("finalize", finish)
    graph.add_edge(START, "initialize")
    graph.add_edge("initialize", "collect")
    graph.add_edge("collect", "generate")
    graph.add_edge("generate", "finalize")
    graph.add_edge("finalize", END)
    return graph


def test_parent_discovers_both_native_subgraphs():
    """两条能力必须由 LangGraph 注册，不能隐藏在独立运行入口后。"""
    app = create_listing_agent_graph().compile()
    assert {name for name, _ in app.get_subgraphs()} == {"execute_title", "execute_attributes"}


@pytest.mark.asyncio
async def test_retry_uses_same_subgraph_and_preserves_successful_sibling(tmp_path, monkeypatch):
    """人工重试复用采集和成功属性，次数持久化，结束后仍停在资料确认。"""
    import auto_listing.agent.listing_agent_graph as module

    calls = []
    monkeypatch.setattr(module, "create_title_capability_graph", lambda **kwargs: title_graph(calls))
    deps = dependencies()
    capture = Mock(return_value=True)
    session = AgentSession(
        session_id="native-retry",
        active_task_id="NATIVE-RETRY",
        product_context=ProductContext(product_name="商品", category_intent="类目"),
    )
    args = dict(
        checkpoint_config=CheckpointConfig(tmp_path / "checkpoints.sqlite3"),
        attribute_dependencies=deps,
        image_urls=["https://example.test/main.jpg"],
        review_handler=capture,
    )
    first = await run_listing_agent(session, "", **args)
    assert first["session_status"] == "REVIEW_REQUIRED"
    assert first["title_result"].execution_status == ExecutionStatus.FAILED
    assert first["attribute_result"].publishable
    second = await run_listing_agent(session, "", resume_capability="title", **args)
    assert second["session_status"] == "REVIEW_REQUIRED"
    assert second["title_result"].selected_title == "恢复标题"
    assert second["capability_retries"] == {"title": 1, "attributes": 0}
    assert calls == ["collect", "generate", "generate"]
    deps.category_service.search.assert_called_once()
    deps.peer_collector.submit.assert_called_once()
    import sqlite3

    with sqlite3.connect(args["checkpoint_config"].db_path) as connection:
        threads = connection.execute("SELECT DISTINCT thread_id FROM checkpoints").fetchall()
        namespaces = connection.execute("SELECT DISTINCT checkpoint_ns FROM checkpoints").fetchall()
    assert threads == [("session_native-retry",)]
    assert {name for (name,) in namespaces} == {"", "execute_title", "execute_attributes"}
    with pytest.raises(ValueError):
        await run_listing_agent(session, "", resume_capability="title", **args)


@pytest.mark.asyncio
async def test_normal_external_polling_finishes_without_parent_interrupt(tmp_path):
    """正常采集在一次父图调用内持续查询；已完成父图再次读取不重复执行。"""
    deps = dependencies()
    calls = []

    def title(_):
        """交付隔离标题结果。"""
        calls.append("title")
        return TitleCapabilityResult(
            execution_status=ExecutionStatus.COMPLETED,
            business_status=BusinessStatus.SUCCESS,
            publishable=True,
            selected_title="测试标题",
        )

    session = AgentSession(
        session_id="native-wait",
        active_task_id="NATIVE-WAIT",
        product_context=ProductContext(product_name="商品", category_intent="类目"),
    )
    args = dict(
        checkpoint_config=CheckpointConfig(tmp_path / "checkpoint.sqlite3"),
        attribute_dependencies=deps,
        title_executor=title,
        image_urls=["https://example.test/main.jpg"],
        review_handler=Mock(return_value=True),
    )
    ready = deps.peer_collector.poll.return_value
    deps.peer_collector.poll.side_effect = [
        {"status": "RUNNING"},
        {"status": "QUEUED"},
        {"status": "RUNNING"},
        ready,
    ]
    complete = await run_listing_agent(session, "", **args)
    assert complete["attribute_result"].publishable
    assert complete["session_status"] == "REVIEW_REQUIRED"
    assert calls == ["title"]
    deps.peer_collector.submit.assert_called_once()
    assert deps.peer_collector.poll.call_count == 4
    args["review_handler"].assert_called_once()
    await run_listing_agent(session, "", **args)
    assert deps.peer_collector.poll.call_count == 4
    assert calls == ["title"]


@pytest.mark.asyncio
async def test_attribute_retry_uses_manually_selected_leaf_after_failed_match(tmp_path):
    """验证属性重试采用人工指定的叶子类目。"""
    deps = dependencies()
    deps.peer_collector.submit.side_effect = [ValueError("未连接"), "task-1"]
    session = AgentSession(
        session_id="category-retry",
        active_task_id="CATEGORY-RETRY",
        product_context=ProductContext(product_name="商品", category_intent="解压玩具"),
    )
    args = dict(
        checkpoint_config=CheckpointConfig(tmp_path / "cp.sqlite3"),
        attribute_dependencies=deps,
        image_urls=["https://example.test/image.jpg"],
        title_executor=lambda _: TitleCapabilityResult(
            execution_status="COMPLETED", business_status="SUCCESS", publishable=True,
            selected_title="正常标题",
        ),
        review_handler=Mock(),
    )
    first = await run_listing_agent(session, "", **args)
    assert "resolve_category" in first["attribute_result"].node_failures
    service = Mock()
    review = service.get.return_value
    review.manual_fields = ["category"]
    review.product.category.category_id = 3
    review.product.category.name = "类目"
    recovered = await run_listing_agent(
        session, "", resume_capability="attributes", review_service=service, **args
    )
    assert recovered["attribute_result"].publishable
    deps.category_service.search.assert_called_once_with("解压玩具")
    deps.category_service.get_schema_for_category.assert_called_once_with(3)
    assert deps.peer_collector.submit.call_args.kwargs["category_name"] == "类目"
    deps.jushuitan_gateway.query_product_facts.assert_called_once()


@pytest.mark.asyncio
async def test_replacement_category_restarts_peer_and_schema_only(tmp_path):
    deps = dependencies()
    deps.peer_collector.submit.side_effect = ["old", "new"]
    deps.peer_collector.poll.side_effect = [{"status": "FAILED"}, deps.peer_collector.poll.return_value]
    deps.category_service.get_leaf_schema.return_value = {
        **deps.category_service.get_schema_for_category.return_value[1],
        "global": {"systemParam": {"catIds": "1>2>4"}},
    }
    session = AgentSession(
        session_id="replace", active_task_id="REPLACE",
        product_context=ProductContext(product_name="商品", category_intent="类目"),
    )
    titles = Mock(return_value=TitleCapabilityResult(
        execution_status="COMPLETED", business_status="SUCCESS", publishable=True, selected_title="保留标题",
    ))
    args = dict(
        checkpoint_config=CheckpointConfig(tmp_path / "cp.sqlite3"), attribute_dependencies=deps,
        image_urls=["https://example.test/image.jpg"], title_executor=titles, review_handler=Mock(),
    )
    first = await run_listing_agent(session, "", **args)
    assert first["attribute_result"].peer_task_id == "old"
    result = await run_listing_agent(
        session, "", resume_capability="attributes",
        replacement_category={"category_id": 4, "name": "对联/春联", "scene": "popular", "previous_id": 3},
        **args,
    )
    attrs = result["attribute_result"]
    assert attrs.publishable, attrs.node_failures
    assert attrs.peer_task_id == "new"
    assert attrs.partial_artifacts["selected_category"]["category_id"] == 4
    assert [c.kwargs["category_name"] for c in deps.peer_collector.submit.call_args_list] == ["类目", "对联/春联"]
    assert deps.category_service.get_leaf_schema.call_args.args[0].category_id == 4
    deps.jushuitan_gateway.query_product_facts.assert_called_once()
    titles.assert_called_once()


@pytest.mark.asyncio
async def test_login_failure_joins_review_and_retry_resumes_original_peer_task(tmp_path):
    """验证码按失败交付其他成果，人工重试继续原同行任务，仍只提交一次。"""
    deps = dependencies()
    deps.peer_collector.poll.return_value = {"status": "WAITING_FOR_HUMAN"}
    session = AgentSession(
        session_id="login",
        active_task_id="LOGIN",
        product_context=ProductContext(product_name="商品", category_intent="类目"),
    )
    args = dict(
        checkpoint_config=CheckpointConfig(tmp_path / "cp.sqlite3"),
        attribute_dependencies=deps,
        image_urls=["https://example.test/image.jpg"],
        title_executor=lambda _: TitleCapabilityResult(
            execution_status="COMPLETED",
            business_status="SUCCESS",
            publishable=True,
            selected_title="正常标题",
        ),
        review_handler=Mock(),
    )
    first = await run_listing_agent(session, "", **args)
    assert first["session_status"] == "REVIEW_REQUIRED"
    assert "验证码" in first["attribute_result"].failure_reason
    assert first["attribute_result"].partial_artifacts["jushuitan_facts"]["skus"]
    deps.peer_collector.resume.assert_not_called()
    deps.peer_collector.poll.return_value = {
        "status": "COMPLETED",
        "result": {"products": [{"attributes": {"材质": "棉", "功能": "保暖"}}]},
    }
    recovered = await run_listing_agent(session, "", resume_capability="attributes", **args)
    assert recovered["attribute_result"].publishable
    deps.peer_collector.resume.assert_called_once_with("task-1")
    deps.peer_collector.submit.assert_called_once()
    deps.category_service.search.assert_called_once()


async def test_legacy_checkpoint_is_not_silently_reexecuted(tmp_path):
    """旧父图断点明确拒绝自动迁移，保存的商品产物和远端任务不被重跑。"""
    from auto_listing.agent.checkpoint_config import create_checkpointed_graph
    from auto_listing.agent.listing_agent_graph import ListingGraphState

    checkpoint = CheckpointConfig(tmp_path / "legacy.sqlite3")
    legacy = StateGraph(ListingGraphState)
    legacy.add_edge(START, END)
    async with create_checkpointed_graph(legacy, "legacy", checkpoint_config=checkpoint) as (
        app,
        config,
    ):
        await app.ainvoke({"session_id": "legacy"}, config)
    executor = Mock(side_effect=AssertionError("不能重跑外部能力"))
    with pytest.raises(ValueError, match="旧独立图断点"):
        await run_listing_agent(
            AgentSession(session_id="legacy", active_task_id="LEGACY"),
            "",
            checkpoint_config=checkpoint,
            title_executor=executor,
            attribute_executor=executor,
        )
    executor.assert_not_called()


@pytest.mark.asyncio
async def test_attribute_retry_reuses_sources_but_recomputes_dependent_form(tmp_path):
    """筛选失败重试复用 Schema、库存、同行，只重新计算受影响的属性表单。"""
    from tests.unit.test_attribute_capability_graph_real_workflow import (
        FailOnceCandidateEvaluator,
    )

    deps = dependencies()
    deps.peer_relevance_evaluator = FailOnceCandidateEvaluator()
    session = AgentSession(
        session_id="native-attr-retry",
        active_task_id="NATIVE-ATTR-RETRY",
        product_context=ProductContext(product_name="商品", category_intent="类目"),
    )
    args = dict(
        checkpoint_config=CheckpointConfig(tmp_path / "checkpoint.sqlite3"),
        attribute_dependencies=deps,
        title_executor=lambda _: TitleCapabilityResult(
            execution_status="COMPLETED",
            business_status="SUCCESS",
            publishable=True,
            selected_title="标题",
        ),
        image_urls=["https://example.test/main.jpg"],
        review_handler=Mock(return_value=True),
    )
    first = await run_listing_agent(session, "", **args)
    assert first["attribute_result"].execution_status == ExecutionStatus.FAILED
    recovered = await run_listing_agent(session, "", resume_capability="attributes", **args)
    assert recovered["attribute_result"].publishable
    assert recovered["attribute_result"].output.cat_prop["p-11"].text == "保暖"
    deps.category_service.search.assert_called_once()
    deps.jushuitan_gateway.query_product_facts.assert_called_once()
    deps.peer_collector.submit.assert_called_once()
    assert deps.peer_collector.poll.call_count == 2


@pytest.mark.parametrize("failure_flag", ["success", "collection_success"])
async def test_title_retry_recollects_failed_image_search_from_legacy_checkpoint(
    monkeypatch, failure_flag
):
    """旧断点将失败的图搜记作采集成功，重试必须重新取图搜结果。"""
    from langgraph.checkpoint.memory import InMemorySaver

    from auto_listing.agent import title_capability_graph as module

    items = [{"title": "豹纹渔夫帽"}]
    collect = Mock(return_value={"success": True, "items": items})
    monkeypatch.setattr(module.ImageSearchCollectorHttpAdapter, "collect_raw", collect)
    app = module.create_title_capability_graph().compile(
        checkpointer=InMemorySaver(), interrupt_after=["parse_image_search_result"]
    )
    config = {"configurable": {"thread_id": "legacy-image-search"}}
    await app.aupdate_state(
        config,
        {
            "last_retry_count": 0,
            "completed_nodes": ["collect_image_search"],
            "failed_node": "parse_image_search_result",
            "image_search_raw": {failure_flag: False, "failure_reason": "本地图片不存在"},
            "error": "parse_image_search_result: 解析图搜结果: 本地图片不存在",
        },
        as_node="finalize",
    )
    await app.ainvoke(
        {
            "session_id": "legacy-image-search",
            "image_urls": ["https://example.test/main.png"],
            "title_retry_count": 1,
        },
        config,
    )
    state = (await app.aget_state(config)).values
    collect.assert_called_once()
    assert state["competitor_items"] == items
    assert state["completed_nodes"] == ["collect_image_search", "parse_image_search_result"]
    assert state["error"] is None


def test_image_search_business_failure_is_reported_at_collection(monkeypatch):
    """HTTP 成功但图搜失败时，采集节点不能提交为成功。"""
    from auto_listing.agent import title_capability_graph as module

    failure = {"success": True, "collection_success": False, "failure_reason": "本地图片不存在"}
    monkeypatch.setattr(module.ImageSearchCollectorHttpAdapter, "collect_raw", Mock(return_value=failure))
    result = module.collect_image_search_node({"image_urls": ["https://example.test/main.png"]})
    assert result == {"error": "图搜采集: 本地图片不存在"}


async def test_production_title_failure_retains_resume_node_through_finalize(tmp_path, monkeypatch):
    """真实标题图结束节点保留失败位置，人工重试跳过所有成功来源步骤。"""
    from auto_listing.agent import title_capability_graph as module

    calls = []
    stages = [
        "collect_image_search",
        "parse_image_search_result",
        "clean_competitor_items",
        "build_keyword_parse_request",
        "infer_competitor_keywords",
        "parse_competitor_keywords",
        "validate_competitor_keywords",
        "collect_keyword_sources",
        "standardize_candidate_terms",
        "image_keyword_filter",
        "standardized_filter",
        "load_keyword_planning_rules",
        "plan_keywords",
        "normalize_keyword_plan",
        "load_title_writing_rules",
        "validate_titles",
        "semantic_review",
        "identify_issues",
    ]
    for stage in stages:

        def record(state, name=stage):
            """隔离外部调用，同时保留真实图节点与结束逻辑。"""
            calls.append(name)
            return {}

        monkeypatch.setattr(module, stage + "_node", record)

    def generate(state):
        """首轮模型失败，重试生成已完成双审核的候选。"""
        calls.append("generate_titles")
        if calls.count("generate_titles") == 1:
            raise RuntimeError("模型调用失败")
        return {
            "current_target_count": 1,
            "seen_titles": ["已审核标题"],
            "locked_valid_candidates": [{"title": "已审核标题"}],
        }

    monkeypatch.setattr(module, "generate_titles_node", generate)
    monkeypatch.setattr(module.TitleResultStore, "save_result", lambda *args, **kwargs: "ref")
    session = AgentSession(session_id="production-title", active_task_id="PRODUCTION-TITLE")
    args = dict(
        checkpoint_config=CheckpointConfig(tmp_path / "title.sqlite3"),
        attribute_executor=lambda _: {
            "execution_status": "COMPLETED",
            "business_status": "SUCCESS",
            "publishable": True,
        },
        review_handler=Mock(),
    )
    first = await run_listing_agent(session, "", **args)
    assert not first["title_result"].publishable
    assert "generate_titles" in first["title_result"].failure_reason
    second = await run_listing_agent(session, "", resume_capability="title", **args)
    assert second["title_result"].selected_title == "已审核标题"
    assert calls.count("collect_image_search") == 1
    assert calls.count("load_title_writing_rules") == 1
    assert calls.count("generate_titles") == 2
