"""属性图契约测试；依赖替身仅用于离线行为验证。"""

from unittest.mock import Mock

import httpx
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
    retry = {
        **initial(),
        "attribute_retry_count": 1,
        "peer_started_at": submitted["peer_started_at"] + 120,
    }
    assert submit_peer_data_node(retry, deps)["peer_started_at"] == retry["peer_started_at"]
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


def test_explicit_retry_replaces_failed_peer_task_once_and_reuses_submission_journal(tmp_path):
    """失败任务重试只提交一次，并复用持久提交记录。"""
    peer = Mock()
    peer.poll.return_value = {"status": "FAILED"}
    peer.submit.return_value = "replacement-task"
    deps = AttributeCapabilityDependencies(peer_collector=peer, submission_journal_dir=tmp_path)
    state = {**initial(), "peer_task_id": "failed-task", "attribute_retry_count": 1}
    submitted = submit_peer_data_node(state, deps)
    assert submitted["peer_task_id"] == "replacement-task"
    assert submit_peer_data_node(state, deps) == submitted
    peer.submit.assert_called_once()


def test_explicit_retry_keeps_running_peer_task():
    """仍在运行的同行任务不重复提交。"""
    peer = Mock()
    peer.poll.return_value = {"status": "RUNNING"}
    deps = AttributeCapabilityDependencies(peer_collector=peer)
    result = submit_peer_data_node(
        {**initial(), "peer_task_id": "running-task", "attribute_retry_count": 1}, deps
    )
    assert result == {"peer_status": {"status": "RUNNING"}}
    peer.submit.assert_not_called()


def test_explicit_retry_replaces_missing_peer_task_once(tmp_path):
    """已不存在的同行任务只补交一次。"""
    peer = Mock()
    response = httpx.Response(404, request=httpx.Request("GET", "https://example.test/tasks/old"))
    peer.poll.side_effect = httpx.HTTPStatusError(
        "任务不存在", request=response.request, response=response
    )
    peer.submit.return_value = "replacement-task"
    deps = AttributeCapabilityDependencies(peer_collector=peer, submission_journal_dir=tmp_path)
    state = {**initial(), "peer_task_id": "missing-task", "attribute_retry_count": 1}
    submitted = submit_peer_data_node(state, deps)
    assert submitted["peer_task_id"] == "replacement-task"
    assert submit_peer_data_node(state, deps) == submitted
    peer.submit.assert_called_once()


@pytest.mark.parametrize("status_code", [401, 500, 503])
def test_explicit_retry_does_not_resubmit_on_other_poll_http_errors(status_code):
    """非任务不存在的轮询错误不能触发重复提交。"""
    peer = Mock()
    response = httpx.Response(
        status_code, request=httpx.Request("GET", "https://example.test/tasks/old")
    )
    peer.poll.side_effect = httpx.HTTPStatusError(
        "查询失败", request=response.request, response=response
    )
    deps = AttributeCapabilityDependencies(peer_collector=peer)
    with pytest.raises(httpx.HTTPStatusError):
        submit_peer_data_node(
            {**initial(), "peer_task_id": "old-task", "attribute_retry_count": 1}, deps
        )
    peer.submit.assert_not_called()


def test_explicit_retry_does_not_resubmit_on_poll_timeout():
    """轮询超时不能触发新的同行任务提交。"""
    peer = Mock()
    peer.poll.side_effect = httpx.ReadTimeout("查询超时")
    deps = AttributeCapabilityDependencies(peer_collector=peer)
    with pytest.raises(httpx.ReadTimeout):
        submit_peer_data_node(
            {**initial(), "peer_task_id": "old-task", "attribute_retry_count": 1}, deps
        )
    peer.submit.assert_not_called()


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
    """验证来源失败会被记录且独立来源仍会执行。"""
    result = await create_attribute_capability_graph().compile().ainvoke(initial())
    assert result["attribute_result"].stop_reason == "search_category"
    assert {"search_category", "query_jushuitan", "submit_peer_data"} <= result[
        "attribute_result"
    ].node_failures.keys()
    assert result["attribute_result"].publishable is False
    assert "未配置" in result["attribute_result"].failure_reason
    assert "current_schema" not in result
