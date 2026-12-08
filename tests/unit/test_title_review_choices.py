"""验证差异提示和跨轮标题候选交付，运营保留最终选择权。"""

from auto_listing.agent import title_capability_graph as graph
from auto_listing.domain.title_models import TitleCandidate
from auto_listing.services.title_generator_service import CandidateCheck
from auto_listing.services.title_result_store import TitleResultStore
from auto_listing.storage.artifact_store import ArtifactStore
from tests.unit import test_listing_review_service as review_fixtures
from tests.unit.test_listing_review_service import failure_state

service = review_fixtures.service


def title(char="保"):
    """构造包含完整商品名且为六十字单位的标题。"""
    return "面罩针织帽" + char * 25


def test_difference_only_is_warning_and_does_not_create_failed_slot():
    """模型即使把差异不足判失败，确定性规则也应将其降为提示。"""
    check = CandidateCheck(
        candidate_index=1,
        overall_status="fail",
        stacking_status="pass",
        fluency_status="pass",
        template_status="pass",
        difference_status="fail",
        semantic_score=78,
        failure_codes=["DIFFERENCE_INSUFFICIENT"],
        failure_reasons=["与候选2表达方向相近"],
    )
    assert check.overall_status == "pass"
    assert check.failure_codes == []
    assert check.warning_codes == ["DIFFERENCE_INSUFFICIENT"]
    candidate = TitleCandidate(candidate_index=1, title=title())
    state = {
        "product_name": "面罩针织帽",
        "title_candidates": [candidate],
        "current_target_count": 1,
    }
    state.update(graph.validate_titles_node(state))
    state["semantic_review_result"] = {"candidate_checks": [check.model_dump(mode="json")]}
    outcome = graph.identify_issues_node(state)
    assert outcome["failed_candidate_slots"] == []
    assert outcome["locked_valid_candidates"][0]["title"] == title()


def test_all_length_valid_candidates_survive_later_round_and_failed_review(tmp_path, monkeypatch):
    """历史长度合格候选不因语义失败或最后一轮过短而丢失。"""
    monkeypatch.setattr(graph.TitleResultStore, "save_result", lambda *a, **k: "ref")
    first = TitleCandidate(candidate_index=1, title=title())
    state = {"product_name": "面罩针织帽", "title_candidates": [first], "iteration": 0}
    state.update(graph.validate_titles_node(state))
    state["semantic_review_result"] = {
        "candidate_checks": [
            {
                "candidate_index": 1,
                "overall_status": "fail",
                "failure_codes": ["KEYWORD_STACKING"],
                "failure_reasons": ["词语重复"],
                "semantic_score": 40,
            }
        ]
    }
    state.update(graph.identify_issues_node(state))
    state.update(
        {
            "iteration": 1,
            "title_candidates": [
                TitleCandidate(candidate_index=1, title=title()),
                TitleCandidate(candidate_index=2, title=title("暖")),
                TitleCandidate(candidate_index=3, title="太短"),
            ],
        }
    )
    state.update(graph.validate_titles_node(state))
    state.update(
        {"iteration": 3, "title_candidates": [TitleCandidate(candidate_index=1, title="仍然太短")]}
    )
    state.update(graph.validate_titles_node(state))
    state["seen_titles"] = [title(), title("暖"), "太短", "仍然太短"]
    result = graph.finalize_node(state)["title_result"]
    assert [v.title for v in result.review_candidates] == [title(), title("暖")]
    assert result.review_candidates[0].semantic_review["failure_codes"] == ["KEYWORD_STACKING"]
    assert result.selected_title is None
    monkeypatch.undo()
    store = TitleResultStore(ArtifactStore(tmp_path))
    store.save_result("choices", result)
    assert store.load_result("choices").review_candidates == result.review_candidates


def test_review_api_exposes_all_length_valid_choices_and_keeps_manual_title(service):
    """资料接口显示所有长度合格候选，人工标题不被自动候选覆盖。"""
    from fastapi.testclient import TestClient
    from auto_listing.web.server import create_app
    from auto_listing.domain.title_capability import TitleCapabilityResult

    state = failure_state()
    state["title_result"] = TitleCapabilityResult(
        execution_status="COMPLETED",
        business_status="FAILED",
        publishable=False,
        all_candidates=[title(), "太短"],
        review_candidates=[
            {
                "title": title(),
                "round": 1,
                "char_units": 60,
                "hard_pass": True,
                "semantic_review": {"failure_codes": ["KEYWORD_STACKING"]},
            }
        ],
    )
    service.capture(state, force=True)
    with TestClient(
        create_app(task_repository=service.tasks, listing_review_service=service)
    ) as client:
        path = "/api/v2/tasks/recover/review"
        review = client.get(path).json()
        assert review["product"]["title_candidates"] == [title()]
        assert review["candidates"]["title"]["review_candidates"][0]["semantic_review"]
        saved = client.patch(
            path,
            json={"expected_revision": review["revision"], "changes": {"selected_title": title()}},
        )
        assert saved.status_code == 200
        assert saved.json()["confirmed_revision"] is None
    service.capture(state, force=True)
    assert service.get("recover").product.selected_title == title()


def test_difference_warning_does_not_remove_real_content_failures():
    """差异降为提示时，堆词等其他审核失败仍保留。"""
    check = CandidateCheck(
        candidate_index=1,
        overall_status="fail",
        stacking_status="fail",
        fluency_status="pass",
        template_status="pass",
        difference_status="fail",
        semantic_score=72,
        failure_codes=["DIFFERENCE_INSUFFICIENT", "KEYWORD_STACKING"],
        failure_reasons=["与候选相近", "季节词重复"],
    )
    assert check.overall_status == "fail"
    assert check.failure_codes == ["KEYWORD_STACKING"]
    assert "DIFFERENCE_INSUFFICIENT" in check.warning_codes
