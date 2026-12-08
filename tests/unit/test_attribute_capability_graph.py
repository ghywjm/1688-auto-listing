"""属性图契约测试；依赖替身仅用于离线行为验证。"""

from unittest.mock import Mock

import pytest

from auto_listing.agent.attribute_capability_graph import (
    AttributeCapabilityDependencies,
    create_attribute_capability_graph,
    evaluate_peer_relevance_node,
    prepare_input_node,
    resolve_category_node,
    submit_peer_data_node,
)
from auto_listing.services.peer_attribute_normalizer import PeerAttributeNormalizer
from auto_listing.services.peer_attribute_relevance import PeerRelevanceResult


def initial():
    return {
        "session_id": "s1",
        "product_name": "商品",
        "category_name": "类目",
        "image_urls": ["https://example.test/main.jpg"],
    }


@pytest.mark.parametrize("missing", ["product_name", "category_name", "image_urls"])
def test_required_input_cannot_be_replaced_by_category_id(missing):
    state = initial()
    state[missing] = None
    state["category_id"] = 3
    with pytest.raises(ValueError, match="缺少"):
        prepare_input_node(state)


def test_category_requires_unique_leaf_and_deduplicates_same_id():
    state = {
        **initial(),
        "category_candidates": [
            {"category_id": 3, "name": "父类>类目", "is_leaf": True},
            {"category_id": 3, "name": "父类>类目", "is_leaf": True},
            {"category_id": 4, "name": "类目", "is_leaf": False},
        ],
    }
    assert resolve_category_node(state, None)["category_id"] == 3
    state["category_candidates"].append({"category_id": 5, "name": "其他>类目", "is_leaf": True})
    with pytest.raises(ValueError, match="唯一"):
        resolve_category_node(state, None)


def test_submit_journal_prevents_repeat_after_checkpoint_gap(tmp_path):
    peer = Mock()
    peer.submit.return_value = "real-task-id"
    deps = AttributeCapabilityDependencies(peer_collector=peer, submission_journal_dir=tmp_path)
    submitted = submit_peer_data_node(initial(), deps)
    assert submitted["peer_task_id"] == "real-task-id"
    assert submitted["peer_started_at"] > 0
    assert submit_peer_data_node(initial(), deps) == submitted
    peer.submit.assert_called_once()


def test_ambiguous_submit_is_not_retried(tmp_path):
    peer = Mock()
    peer.submit.side_effect = TimeoutError("response lost")
    deps = AttributeCapabilityDependencies(peer_collector=peer, submission_journal_dir=tmp_path)
    with pytest.raises(TimeoutError):
        submit_peer_data_node(initial(), deps)
    with pytest.raises(ValueError, match="禁止自动重复"):
        submit_peer_data_node(initial(), deps)
    peer.submit.assert_called_once()


def test_model_node_only_needs_cleaned_peers_and_main_image():
    evidence = PeerAttributeNormalizer().normalize({"products": [{"attributes": {"材质": "棉"}}]})
    evaluator = Mock()
    evaluator.evaluate.return_value = PeerRelevanceResult(
        attribute_candidates=[
            {"attribute_name": "材质", "candidates": [{"text": "棉", "match_score": 0.8}]}
        ]
    )
    deps = AttributeCapabilityDependencies(peer_relevance_evaluator=evaluator)
    result = evaluate_peer_relevance_node(
        {
            "image_urls": ["https://example.test/main.jpg"],
            "peer_evidence": evidence.model_dump(mode="json"),
        },
        deps,
    )
    assert result["filtered_candidates"][0]["value_text"] == "棉"
    evaluator.evaluate.assert_called_once()
    assert evaluator.evaluate.call_args.args[0] == "https://example.test/main.jpg"
    assert len(evaluator.evaluate.call_args.args) == 2


@pytest.mark.asyncio
async def test_failures_are_recorded_and_independent_sources_are_attempted():
    result = await create_attribute_capability_graph().compile().ainvoke(initial())
    assert result["attribute_result"].stop_reason == "search_category"
    assert {"search_category", "query_jushuitan", "submit_peer_data"} <= result[
        "attribute_result"
    ].node_failures.keys()
    assert result["attribute_result"].publishable is False
    assert "未配置" in result["attribute_result"].failure_reason
    assert "current_schema" not in result
