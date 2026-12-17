"""完整本地属性图协议测试；不代表外部真实服务验收。"""

from unittest.mock import Mock

import pytest

from auto_listing.agent.attribute_capability_graph import (
    AttributeCapabilityDependencies,
    create_attribute_capability_graph,
)
from auto_listing.domain.marketplace import CategoryCandidate, CategorySelection
from auto_listing.services.peer_attribute_relevance import PeerRelevanceResult
from tests.unit.test_phase3_form_and_graph import schema, facts
from tests.unit.test_attribute_capability_graph import initial


@pytest.mark.parametrize("provided", [False, True])
async def test_measurement_verification_follows_task_input_through_dynamic_schema(provided):
    """验真开关进入初始填写及动态预检，并保留平台其他物流参数。"""
    from copy import deepcopy
    from auto_listing.services.listing_policy import load_listing_policy

    deps = dependencies()
    deps.policy = load_listing_policy()
    original = deepcopy(deps.policy)
    raw = deps.category_service.get_schema_for_category.return_value[1]
    raw["data"]["officialLogistics"] = {
        "type": "officialLogistics",
        "fields": {
            "label": "件重尺", "uiType": "officialLogistics",
            "value": {"showLogisticsCategory": "sku", "measuredImageVerify": True},
        },
    }
    raw["hierarchy"]["structure"][raw["hierarchy"]["root"]].append("officialLogistics")
    state = await create_attribute_capability_graph(deps).compile().ainvoke({
        **initial(), "measured_image_verify": provided,
    })
    result = state["attribute_result"]
    assert result.publishable, result.failure_reason
    logistics = result.output.component_values["officialLogistics"]
    assert logistics["measuredImageVerify"] is provided
    assert logistics["showLogisticsCategory"] == "sku"
    assert deps.policy == original
    assert deps.category_service.get_sub_schema.called
    for request in deps.category_service.get_sub_schema.call_args_list:
        assert request.args[2]["data"]["officialLogistics"]["measuredImageVerify"] is provided


class CandidateEvaluator:
    """仅验证同行筛选模型的双输入交接，不代替真实调用。"""

    def __init__(self):
        self.calls = []

    def evaluate(self, image, evidence):
        self.calls.append((image, evidence))
        selected = {"材质": "棉", "功能": "保暖"}
        return PeerRelevanceResult(
            attribute_candidates=[
                {
                    "attribute_name": statistic.property_name,
                    "candidates": [
                        {
                            "text": selected.get(
                                statistic.property_name,
                                next(
                                    candidate.value_text
                                    for candidate in evidence.candidates
                                    if candidate.property_name == statistic.property_name
                                ),
                            ),
                            "match_score": 0.8,
                        }
                    ],
                }
                for statistic in evidence.statistics
            ]
        )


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
    category.get_schema_for_category.return_value = (
        CategorySelection(category_id=3, name="类目", scene="popular"),
        schema(),
    )
    category.get_sub_schema.return_value = {"data": {}}
    peer = Mock()
    peer.submit.return_value = "task-1"
    peer.poll.return_value = {
        "status": "COMPLETED",
        "result": {"products": [{"attributes": {"材质": "棉", "功能": "保暖"}}]},
    }
    jst = Mock()
    jst.query_product_facts.return_value = facts()
    custom = Mock()
    custom.query_custom_services.return_value = {
        "model": {
            "sellerCustomService": {
                "customServiceProps": [
                    {"propId": 1, "name": "标识", "dataStr": [{"id": 2, "name": "印字"}]}
                ]
            }
        }
    }
    evaluator = CandidateEvaluator()
    return AttributeCapabilityDependencies(
        category_service=category,
        peer_collector=peer,
        jushuitan_gateway=jst,
        customization_gateway=custom,
        peer_relevance_evaluator=evaluator,
        poll_interval_seconds=0.001,
        poll_timeout_seconds=30,
    )


@pytest.mark.asyncio
async def test_full_graph_order_and_ranked_peer_candidates_reach_final_output():
    deps = dependencies()
    app = create_attribute_capability_graph(deps).compile()
    names, updates = [], {}
    async for update in app.astream(initial(), stream_mode="updates"):
        names.extend(update)
        updates.update(update)
    assert names == [
        "initialize",
        "prepare_input",
        "search_category",
        "query_jushuitan",
        "resolve_category",
        "query_schema",
        "split_schema",
        "query_customization",
        "submit_peer_data",
        "poll_peer_data",
        "clean_peer_data",
        "fixed_config",
        "evaluate_peer_relevance",
        "fill_attributes",
        "dynamic_schema",
        "finalize",
    ]
    result = updates["finalize"]["attribute_result"]
    assert result.publishable, result.failure_reason
    assert result.output.cat_prop["p-11"].text == "保暖"
    assert result.output.cat_prop["p-10"].text == "棉"
    assert all(row.stock == 57897 for row in result.output.sku_table)
    assert result.output.customization.selections[0].value_ids == [2]
    deps.category_service.search.assert_called_once_with("类目")
    assert deps.peer_collector.submit.call_args.kwargs["minimum_comment_count"] == 0
    deps.jushuitan_gateway.query_product_facts.assert_called_once_with("商品", exact_match=True)
    assert len(deps.peer_relevance_evaluator.calls) == 1
    assert deps.peer_relevance_evaluator.calls[0][0] == initial()["image_urls"][0]
    selected = updates["evaluate_peer_relevance"]["filtered_candidates"]
    assert all("occurrence_count" in item and "source_peer_ids" in item for item in selected)


@pytest.mark.asyncio
async def test_peer_failure_preserves_schema_and_jushuitan_and_continues_resolver():
    """验证同行采集失败后仍可继续解析现有资料。"""
    deps = dependencies()
    deps.peer_collector.submit.side_effect = TimeoutError("同行服务不可用")
    final = await create_attribute_capability_graph(deps).compile().ainvoke(initial())
    result = final["attribute_result"]
    assert not result.publishable
    assert result.partial_artifacts["selected_category"]["category_id"] == 3
    assert result.partial_artifacts["jushuitan_facts"]["skus"]
    assert "attributes_form" in result.partial_artifacts
    assert "submit_peer_data" in result.node_failures
    assert deps.peer_relevance_evaluator.calls == []


@pytest.mark.asyncio
async def test_peer_failure_reports_verification_and_collection_counts():
    """同行服务失败时保留验证及采集统计信息。"""
    from auto_listing.agent.attribute_capability_graph import poll_peer_data_node

    deps = dependencies()
    deps.peer_collector.poll.return_value = {
        "status": "FAILED",
        "error": "任务处理失败，详情请查看服务端日志",
        "result": {
            "errors": [{"error_code": "verification_required"}],
            "summary": {
                "unique_candidate_count": 20,
                "success_count": 0,
                "category_mismatched_count": 6,
                "error_count": 10,
            },
        },
    }
    with pytest.raises(ValueError, match="部分同行商品详情需要验证.*候选 20 条.*成功 0 条"):
        await poll_peer_data_node({"peer_task_id": "task-1"}, deps)


@pytest.mark.asyncio
async def test_jushuitan_failure_keeps_schema_and_peer_candidates():
    """验证聚水潭失败时保留类目及同行候选。"""
    deps = dependencies()
    deps.jushuitan_gateway.query_product_facts.side_effect = TimeoutError("库存服务不可用")
    final = await create_attribute_capability_graph(deps).compile().ainvoke(initial())
    result = final["attribute_result"]
    assert not result.publishable
    assert result.partial_artifacts["selected_category"]["category_id"] == 3
    assert result.partial_artifacts["filtered_candidates"]
    assert "query_jushuitan" in result.node_failures
    assert "jushuitan_facts" not in result.partial_artifacts


@pytest.mark.asyncio
async def test_external_peer_wait_has_persisted_deadline():
    """验证等待同行结果的截止时间可恢复。"""
    import time
    from auto_listing.agent.attribute_capability_graph import poll_peer_data_node

    deps = dependencies()
    deps.poll_timeout_seconds = 1
    deps.peer_collector.poll.return_value = {"status": "RUNNING"}
    with pytest.raises(TimeoutError, match="等待已超时"):
        await poll_peer_data_node(
            {"peer_task_id": "task-1", "peer_started_at": time.time() - 2}, deps
        )
    assert deps.peer_collector.poll.call_count == 1
    with pytest.raises(TimeoutError, match="旧断点缺少等待起点"):
        await poll_peer_data_node({"peer_task_id": "task-1"}, deps)
    assert deps.peer_collector.poll.call_count == 2
