"""完整本地属性图协议测试；不代表外部真实服务验收。"""
from unittest.mock import Mock

import pytest

from auto_listing.agent.attribute_capability_graph import (
    AttributeCapabilityDependencies, create_attribute_capability_graph, run_attribute_capability,
)
from auto_listing.agent.checkpoint_config import CheckpointConfig
from auto_listing.domain.agent_session import AgentSession, ProductContext
from auto_listing.domain.marketplace import CategoryCandidate, CategorySelection
from auto_listing.domain.title_capability import ExecutionStatus
from auto_listing.services.peer_attribute_relevance import PeerRelevanceResult
from tests.unit.test_phase3_form_and_graph import schema, facts
from tests.unit.test_attribute_capability_graph import initial


class CandidateEvaluator:
    """仅验证同行筛选模型的双输入交接，不代替真实调用。"""

    def __init__(self):
        self.calls = []

    def evaluate(self, image, evidence):
        self.calls.append((image, evidence))
        selected = {"材质": "棉", "功能": "保暖"}
        return PeerRelevanceResult(attribute_candidates=[
            {
                "attribute_name": statistic.property_name,
                "candidates": [{"text": selected.get(statistic.property_name,
                                                   next(candidate.value_text for candidate in evidence.candidates
                                                        if candidate.property_name == statistic.property_name)),
                                "match_score": 0.8}],
            }
            for statistic in evidence.statistics
        ])


class FailOnceCandidateEvaluator(CandidateEvaluator):
    """第一次在模型节点失败，显式断点恢复后返回有效结果。"""

    def evaluate(self, image, evidence):
        """说明 evaluate 的职责。"""
        if not self.calls:
            self.calls.append((image, evidence))
            raise ValueError("模型候选数量越界")
        return super().evaluate(image, evidence)


def dependencies():
    category = Mock()
    category.search.return_value = [CategoryCandidate(category_id=3, name="类目", is_leaf=True)]
    category.get_schema_for_category.return_value = (CategorySelection(category_id=3, name="类目", scene="popular"), schema())
    category.get_sub_schema.return_value = {"data": {}}
    peer = Mock()
    peer.submit.return_value = "task-1"
    peer.poll.return_value = {"status": "COMPLETED", "result": {"products": [
        {"attributes": {"材质": "棉", "功能": "保暖"}}]}}
    jst = Mock()
    jst.query_product_facts.return_value = facts()
    custom = Mock()
    custom.query_custom_services.return_value = {"model": {"sellerCustomService": {"customServiceProps": [
        {"propId": 1, "name": "标识", "dataStr": [{"id": 2, "name": "印字"}]}]}}}
    evaluator = CandidateEvaluator()
    return AttributeCapabilityDependencies(category_service=category, peer_collector=peer,
        jushuitan_gateway=jst, customization_gateway=custom, peer_relevance_evaluator=evaluator,
        poll_interval_seconds=.001, poll_timeout_seconds=30)


@pytest.mark.asyncio
async def test_full_graph_order_and_ranked_peer_candidates_reach_final_output():
    deps = dependencies()
    app = create_attribute_capability_graph(deps).compile()
    names, updates = [], {}
    async for update in app.astream(initial(), stream_mode="updates"):
        names.extend(update)
        updates.update(update)
    assert names == ["prepare_input", "search_category", "query_jushuitan", "resolve_category", "query_schema", "split_schema",
        "query_customization", "submit_peer_data", "poll_peer_data", "clean_peer_data", "fixed_config", "evaluate_peer_relevance",
        "fill_attributes", "dynamic_schema", "finalize"]
    result = updates["finalize"]["result"]
    assert result.publishable, result.failure_reason
    assert result.output.cat_prop["p-11"].text == "保暖"
    assert result.output.cat_prop["p-10"].text == "棉"
    assert all(row.stock == 57897 for row in result.output.sku_table)
    assert result.output.customization.selections[0].value_ids == [2]
    deps.category_service.search.assert_called_once_with("类目")
    deps.jushuitan_gateway.query_product_facts.assert_called_once_with("商品", exact_match=True)
    assert len(deps.peer_relevance_evaluator.calls) == 1
    assert deps.peer_relevance_evaluator.calls[0][0] == initial()["image_urls"][0]
    selected = updates["evaluate_peer_relevance"]["filtered_candidates"]
    assert all("occurrence_count" in item and "source_peer_ids" in item for item in selected)


@pytest.mark.asyncio
async def test_peer_failure_preserves_schema_and_jushuitan_and_continues_resolver():
    deps = dependencies()
    deps.peer_collector.submit.side_effect = TimeoutError("同行服务不可用")
    final = await create_attribute_capability_graph(deps).compile().ainvoke(initial())
    result = final["result"]
    assert not result.publishable
    assert result.partial_artifacts["selected_category"]["category_id"] == 3
    assert result.partial_artifacts["jushuitan_facts"]["skus"]
    assert "attributes_form" in result.partial_artifacts
    assert "submit_peer_data" in result.node_failures
    assert deps.peer_relevance_evaluator.calls == []


@pytest.mark.asyncio
async def test_jushuitan_failure_keeps_schema_and_peer_candidates():
    deps = dependencies()
    deps.jushuitan_gateway.query_product_facts.side_effect = TimeoutError("库存服务不可用")
    final = await create_attribute_capability_graph(deps).compile().ainvoke(initial())
    result = final["result"]
    assert not result.publishable
    assert result.partial_artifacts["selected_category"]["category_id"] == 3
    assert result.partial_artifacts["filtered_candidates"]
    assert "query_jushuitan" in result.node_failures
    assert "jushuitan_facts" not in result.partial_artifacts


@pytest.mark.asyncio
async def test_external_peer_wait_has_persisted_deadline():
    import time
    from auto_listing.agent.attribute_capability_graph import poll_peer_data_node
    deps = dependencies()
    deps.poll_timeout_seconds = 1
    with pytest.raises(TimeoutError, match="等待已超时"):
        await poll_peer_data_node({"peer_task_id": "task-1", "peer_started_at": time.time() - 2}, deps)
    deps.peer_collector.poll.assert_not_called()
    with pytest.raises(TimeoutError, match="旧断点缺少等待起点"):
        await poll_peer_data_node({"peer_task_id": "task-1"}, deps)
    deps.peer_collector.poll.assert_not_called()


@pytest.mark.asyncio
async def test_sqlite_resume_across_new_graph_instances_never_resubmits(tmp_path):
    deps = dependencies()
    deps.poll_timeout_seconds = 30
    deps.peer_collector.poll.return_value = {"status": "RUNNING"}
    config = CheckpointConfig(tmp_path / "checkpoints.db")
    session = AgentSession(session_id="resume-test", product_context=ProductContext(product_name="商品", category_intent="类目"))
    args = {"image_urls": initial()["image_urls"], "dependencies": deps, "checkpoint_config": config}
    first = await run_attribute_capability(session, "商品", **args)
    assert first.execution_status == ExecutionStatus.WAITING_EXTERNAL
    deps.peer_collector.poll.return_value = {"status": "COMPLETED", "result": {"products": [{"attributes": {"材质": "棉"}}]}}
    second = await run_attribute_capability(session, "商品", **args)
    assert second.publishable, second.failure_reason
    deps.peer_collector.submit.assert_called_once()
    assert all(call.args == ("task-1",) for call in deps.peer_collector.poll.call_args_list)
    third = await run_attribute_capability(session, "商品", **args)
    assert third.publishable
    assert deps.category_service.search.call_count == 1
    with pytest.raises(ValueError, match="输入已锁定"):
        await run_attribute_capability(session, "另一个商品", **args)


@pytest.mark.asyncio
async def test_failed_model_node_resumes_from_its_previous_checkpoint(tmp_path):
    """模型节点失败后只重跑该节点及下游，不重复同行和业务接口。"""
    deps = dependencies()
    evaluator = FailOnceCandidateEvaluator()
    deps.peer_relevance_evaluator = evaluator
    session = AgentSession(
        session_id="failed-model-resume",
        product_context=ProductContext(product_name="商品", category_intent="类目"),
    )
    args = {
        "image_urls": initial()["image_urls"],
        "dependencies": deps,
        "checkpoint_config": CheckpointConfig(tmp_path / "checkpoints.db"),
    }

    failed = await run_attribute_capability(session, "商品", **args)
    assert failed.execution_status is ExecutionStatus.FAILED
    assert failed.stop_reason == "evaluate_peer_relevance"

    resumed = await run_attribute_capability(
        session,
        "商品",
        retry_failed=True,
        **args,
    )

    assert resumed.publishable, resumed.failure_reason
    assert len(evaluator.calls) == 2
    deps.peer_collector.submit.assert_called_once()
    deps.category_service.search.assert_called_once()
    deps.jushuitan_gateway.query_product_facts.assert_called_once()


@pytest.mark.asyncio
async def test_human_wait_requires_explicit_resume_and_reuses_peer_task(tmp_path):
    deps = dependencies()
    deps.peer_collector.poll.side_effect = [
        {"status": "WAITING_FOR_HUMAN", "task_id": "task-1"},
        {"status": "COMPLETED", "result": {"products": [
            {"attributes": {"材质": "棉", "功能": "保暖"}}
        ]}},
    ]
    config = CheckpointConfig(tmp_path / "checkpoints.db")
    session = AgentSession(session_id="human-resume", product_context=ProductContext(
        product_name="商品", category_intent="类目"))
    args = {"image_urls": initial()["image_urls"], "dependencies": deps,
            "checkpoint_config": config}

    waiting = await run_attribute_capability(session, "商品", **args)
    assert waiting.execution_status == ExecutionStatus.WAITING_USER
    assert waiting.stop_reason == "WAITING_FOR_HUMAN"
    assert waiting.peer_task_id == "task-1"

    again = await run_attribute_capability(session, "商品", **args)
    assert again.execution_status == ExecutionStatus.WAITING_USER
    assert deps.peer_collector.poll.call_count == 1
    deps.peer_collector.submit.assert_called_once()

    resumed = await run_attribute_capability(session, "商品", resume_human=True, **args)
    assert resumed.publishable, resumed.failure_reason
    assert deps.peer_collector.poll.call_count == 2
    deps.peer_collector.submit.assert_called_once()
    deps.peer_collector.resume.assert_called_once_with("task-1")
    assert all(call.args == ("task-1",) for call in deps.peer_collector.poll.call_args_list)


@pytest.mark.asyncio
async def test_running_then_human_wait_then_running_keeps_polling_same_task(tmp_path):
    deps = dependencies()
    deps.peer_collector.poll.side_effect = [
        {"status": "RUNNING"},
        {"status": "WAITING_FOR_HUMAN", "task_id": "task-1"},
        {"status": "RUNNING"},
        {"status": "COMPLETED", "result": {"products": [
            {"attributes": {"材质": "棉", "功能": "保暖"}}
        ]}},
    ]
    session = AgentSession(session_id="changing-peer-status", product_context=ProductContext(
        product_name="商品", category_intent="类目"))
    args = {"image_urls": initial()["image_urls"], "dependencies": deps,
            "checkpoint_config": CheckpointConfig(tmp_path / "checkpoints.db")}

    external = await run_attribute_capability(session, "商品", **args)
    assert external.execution_status is ExecutionStatus.WAITING_EXTERNAL
    assert external.peer_task_id == "task-1"
    assert deps.peer_collector.poll.call_count == 1

    human = await run_attribute_capability(session, "商品", **args)
    assert human.execution_status is ExecutionStatus.WAITING_USER
    assert human.peer_task_id == "task-1"
    assert deps.peer_collector.poll.call_count == 2
    assert (await run_attribute_capability(session, "商品", **args)).execution_status is ExecutionStatus.WAITING_USER
    assert deps.peer_collector.poll.call_count == 2

    again = await run_attribute_capability(session, "商品", resume_human=True, **args)
    assert again.execution_status is ExecutionStatus.WAITING_EXTERNAL
    assert deps.peer_collector.poll.call_count == 3

    completed = await run_attribute_capability(session, "商品", **args)
    assert completed.publishable, completed.failure_reason
    assert deps.peer_collector.poll.call_count == 4
    deps.peer_collector.submit.assert_called_once()
    deps.peer_collector.resume.assert_called_once_with("task-1")
