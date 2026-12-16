"""说明 test_title_generation_loop 模块的用途。"""

from auto_listing.agent import title_capability_graph as graph
from auto_listing.domain.title_capability import BusinessStatus
from auto_listing.domain.title_models import TitleCandidate
from auto_listing.services.keyword_plan_normalizer import KeywordPlanNormalizer
from auto_listing.services.standardized_filter_service import StandardizedFilterService
from auto_listing.services.title_generator_service import (
    CandidateCheck,
    SemanticReviewResult,
    TitleCandidate as GeneratedTitleCandidate,
    TitleGenerationResult,
)
from auto_listing.services.title_validator import validate_title_hard_rules


def exact_title(suffix="保"):
    """执行 exact_title 对应的处理逻辑。"""
    return "面罩针织帽" + suffix * 25


def semantic_check(index, status="pass"):
    """执行 semantic_check 对应的处理逻辑。"""
    failures = [] if status == "pass" else ["语义不通顺"]
    return CandidateCheck(
        candidate_index=index,
        overall_status=status,
        stacking_status=status,
        fluency_status=status,
        template_status=status,
        difference_status=status,
        semantic_score=90 if status == "pass" else 40,
        failure_codes=[] if status == "pass" else ["SEMANTIC_REVIEW_FAILED"],
        failure_reasons=failures,
    )


def test_keyword_plan_normalizer_preserves_priority_and_context():
    """验证 test_keyword_plan_normalizer_preserves_priority_and_context 对应的业务约束。"""
    normalized = KeywordPlanNormalizer().normalize(
        {
            "keyword_groups": {
                "core_keywords": [{"term_text": "面罩针织帽", "priority": "P0"}],
                "attribute_words": [{"term_text": "加绒", "priority": "P3"}],
                "context_words": {
                    "audience": [{"term_text": "女士", "priority": "P2"}],
                    "season": [{"term_text": "冬季", "priority": "P2"}],
                    "scenario": [{"term_text": "骑行", "priority": "P2"}],
                },
            },
            "blocked_terms": ["防晒帽"],
        }
    )

    all_keywords = normalized.usable_keywords + normalized.reference_keywords
    by_text = {item.term_text: item for item in all_keywords}
    assert by_text["面罩针织帽"].rank == "P0"
    assert by_text["加绒"].rank == "P3"
    assert by_text["女士"].category == "audience_words"
    assert by_text["冬季"].category == "season_words"
    assert by_text["骑行"].category == "scenario_words"
    assert normalized.blocked_terms == ["防晒帽"]
    assert normalized.blocked_keywords[0].term_text == "防晒帽"
    assert normalized.blocked_keywords[0].rank == "P4"
    assert normalized.validation_summary["issues"] == []


def test_visual_filter_recomputes_candidate_count():
    """验证 test_visual_filter_recomputes_candidate_count 对应的业务约束。"""
    result = StandardizedFilterService().filter_by_visual_audit(
        standardized_result={
            "candidate_terms": [
                {"term_id": "t_1", "term_text": "面罩针织帽"},
                {"term_id": "t_2", "term_text": "防晒帽"},
            ],
            "source_stats": {"candidate_term_count": 2, "active_candidate_count": 2},
        },
        visual_audit_result={"remove_term_ids": ["t_2"]},
    )

    assert len(result["candidate_terms"]) == 1
    assert result["source_stats"]["candidate_term_count"] == 1
    assert result["source_stats"]["active_candidate_count"] == 1


def test_semantic_review_node_persists_model_result(monkeypatch):
    """验证 test_semantic_review_node_persists_model_result 对应的业务约束。"""
    review = SemanticReviewResult(
        candidate_checks=[semantic_check(1)],
        review_summary="通过",
    )
    monkeypatch.setattr(
        graph.TitleSemanticReviewer,
        "review_titles",
        lambda self, **kwargs: review,
    )
    candidate = TitleCandidate(candidate_index=1, title=exact_title())
    state = {
        "product_info": "商品名称: 面罩针织帽",
        "title_candidates": [candidate],
        "validation_results": [validate_title_hard_rules(candidate.title, "面罩针织帽")],
    }

    result = graph.semantic_review_node(state)

    assert result["semantic_review_result"]["review_summary"] == "通过"
    assert result["semantic_review_result"]["candidate_checks"][0]["overall_status"] == "pass"


def test_identify_issues_locks_only_hard_and_semantic_passes():
    """验证 test_identify_issues_locks_only_hard_and_semantic_passes 对应的业务约束。"""
    accepted = TitleCandidate(candidate_index=1, title=exact_title("保"))
    rejected = TitleCandidate(candidate_index=2, title="面罩针织帽太短")
    state = {
        "product_name": "面罩针织帽",
        "current_target_count": 5,
        "title_candidates": [accepted, rejected],
        "validation_results": [
            validate_title_hard_rules(accepted.title, "面罩针织帽"),
            validate_title_hard_rules(rejected.title, "面罩针织帽"),
        ],
        "semantic_review_result": {"candidate_checks": [semantic_check(1).model_dump(mode="json")]},
        "locked_valid_candidates": [],
    }

    result = graph.identify_issues_node(state)

    assert [item["title"] for item in result["locked_valid_candidates"]] == [accepted.title]
    failed = {item["candidate_index"]: item for item in result["failed_candidate_slots"]}
    assert "CHAR_UNITS_NOT_60" in failed[2]["failure_codes"]
    assert set(failed) == {2, 3, 4, 5}


def test_identify_issues_preserves_semantic_score_on_locked_candidate():
    """锁定候选时保留语义评分，供最终选择使用。"""
    accepted = TitleCandidate(candidate_index=1, title=exact_title("保"))
    state = {
        "product_name": "面罩针织帽",
        "current_target_count": 1,
        "title_candidates": [accepted],
        "validation_results": [validate_title_hard_rules(accepted.title, "面罩针织帽")],
        "semantic_review_result": {"candidate_checks": [semantic_check(1).model_dump(mode="json")]},
        "locked_valid_candidates": [],
    }

    result = graph.identify_issues_node(state)

    assert result["locked_valid_candidates"][0]["semantic_score"] == 90


def test_prepare_retry_enters_single_title_fallback_on_last_round():
    """验证 test_prepare_retry_enters_single_title_fallback_on_last_round 对应的业务约束。"""
    result = graph.repair_slots_node(
        {
            "iteration": 2,
            "max_iterations": 4,
            "current_target_count": 5,
            "failed_candidate_slots": [
                {
                    "candidate_index": index,
                    "previous_title": "",
                    "failure_codes": [],
                    "failure_reasons": [],
                }
                for index in range(1, 6)
            ],
            "locked_valid_candidates": [],
        }
    )

    assert result["iteration"] == 3
    assert result["fallback_mode"] is True
    assert result["current_target_count"] == 1
    assert [item["candidate_index"] for item in result["failed_candidate_slots"]] == [1]


def test_finalize_publishes_only_locked_valid_candidates(monkeypatch):
    """验证 test_finalize_publishes_only_locked_valid_candidates 对应的业务约束。"""
    monkeypatch.setattr(graph.TitleResultStore, "save_result", lambda *args, **kwargs: "ref")
    approved = exact_title()
    result = graph.finalize_node(
        {
            "session_id": "loop-test",
            "error": None,
            "iteration": 3,
            "seen_titles": ["面罩针织帽太短", approved],
            "locked_valid_candidates": [{"candidate_index": 1, "title": approved}],
        }
    )["title_result"]

    assert result.publishable is True
    assert result.selected_title == approved
    assert result.valid_count == 1
    assert result.business_status == BusinessStatus.PARTIAL_SUCCESS


def test_finalize_selects_highest_semantic_score(monkeypatch):
    """最终标题按语义评分降序选择，而不是固定选择候选 1。"""
    monkeypatch.setattr(graph.TitleResultStore, "save_result", lambda *args, **kwargs: "ref")
    first = exact_title("保")
    highest = exact_title("暖")

    result = graph.finalize_node(
        {
            "session_id": "loop-test",
            "error": None,
            "iteration": 1,
            "seen_titles": [first, highest],
            "locked_valid_candidates": [
                {"candidate_index": 1, "title": first, "semantic_score": 85},
                {"candidate_index": 2, "title": highest, "semantic_score": 90},
            ],
        }
    )["title_result"]

    assert result.selected_title == highest


def test_finalize_keeps_candidate_order_when_scores_tie_or_are_missing(monkeypatch):
    """同分或历史检查点缺少评分时按候选编号稳定选择。"""
    monkeypatch.setattr(graph.TitleResultStore, "save_result", lambda *args, **kwargs: "ref")
    first = exact_title("保")
    second = exact_title("暖")
    historical = exact_title("防")

    tied_result = graph.finalize_node(
        {
            "session_id": "loop-test",
            "error": None,
            "iteration": 1,
            "seen_titles": [second, first],
            "locked_valid_candidates": [
                {"candidate_index": 2, "title": second, "semantic_score": 90},
                {"candidate_index": 1, "title": first, "semantic_score": 90},
            ],
        }
    )["title_result"]
    historical_result = graph.finalize_node(
        {
            "session_id": "loop-test",
            "error": None,
            "iteration": 1,
            "seen_titles": [historical],
            "locked_valid_candidates": [
                {"candidate_index": 1, "title": historical},
            ],
        }
    )["title_result"]

    assert tied_result.selected_title == first
    assert historical_result.selected_title == historical


def test_finalize_rejects_unreviewed_candidates(monkeypatch):
    """验证 test_finalize_rejects_unreviewed_candidates 对应的业务约束。"""
    monkeypatch.setattr(graph.TitleResultStore, "save_result", lambda *args, **kwargs: "ref")
    result = graph.finalize_node(
        {
            "session_id": "loop-test",
            "error": None,
            "iteration": 3,
            "seen_titles": [exact_title()],
            "locked_valid_candidates": [],
        }
    )["title_result"]

    assert result.publishable is False
    assert result.selected_title is None
    assert result.valid_count == 0


async def test_graph_runs_three_repairs_then_single_title_fallback(monkeypatch):
    """验证 test_graph_runs_three_repairs_then_single_title_fallback 对应的业务约束。"""
    early_nodes = [
        "collect_image_search_node",
        "parse_image_search_result_node",
        "clean_competitor_items_node",
        "build_keyword_parse_request_node",
        "infer_competitor_keywords_node",
        "parse_competitor_keywords_node",
        "validate_competitor_keywords_node",
        "collect_keyword_sources_node",
        "standardize_candidate_terms_node",
        "image_keyword_filter_node",
        "standardized_filter_node",
        "load_keyword_planning_rules_node",
        "plan_keywords_node",
    ]
    for node_name in early_nodes:
        monkeypatch.setattr(graph, node_name, lambda state: {"error": None})
    monkeypatch.setattr(
        graph,
        "normalize_keyword_plan_node",
        lambda state: {"normalized_keyword_plan": {"keyword_groups": {}}, "error": None},
    )
    monkeypatch.setattr(
        graph,
        "load_title_writing_rules_node",
        lambda state: {"title_template_rules": "", "platform_rules": "", "error": None},
    )
    calls = []

    def generate(self, **kwargs):
        """执行 generate 对应的处理逻辑。"""
        calls.append(
            {
                "iteration": kwargs["iteration"],
                "target_count": kwargs["target_count"],
                "retry_feedback": kwargs["retry_feedback_json"],
                "failed_slots": kwargs["failed_candidate_slots_json"],
            }
        )
        if kwargs["target_count"] == 1:
            candidates = [
                GeneratedTitleCandidate(
                    candidate_index=1,
                    title=exact_title(),
                    title_direction="降级",
                    used_template_name="测试模板",
                )
            ]
        else:
            candidates = [
                GeneratedTitleCandidate(
                    candidate_index=index,
                    title=f"面罩针织帽短标题{index}",
                    title_direction="测试",
                    used_template_name="测试模板",
                )
                for index in range(1, 6)
            ]
        return TitleGenerationResult(candidate_titles=candidates)

    monkeypatch.setattr(graph.TitleGeneratorService, "generate_titles", generate)
    monkeypatch.setattr(
        graph.TitleSemanticReviewer,
        "review_titles",
        lambda self, **kwargs: SemanticReviewResult(
            candidate_checks=[semantic_check(1)],
            review_summary="降级标题通过",
        ),
    )
    monkeypatch.setattr(graph.TitleResultStore, "save_result", lambda *args, **kwargs: "ref")

    from langgraph.checkpoint.memory import InMemorySaver

    app = graph.create_title_capability_graph().compile(checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": "fallback"}}
    result = await app.ainvoke(
        {
            "session_id": "fallback-graph-test",
            "product_name": "面罩针织帽",
            "product_info": "商品名称: 面罩针织帽",
            "normalized_keyword_plan": None,
            "title_candidates": [],
            "validation_results": [],
            "semantic_review_result": None,
            "identified_issues": [],
            "locked_valid_candidates": [],
            "failed_candidate_slots": [],
            "seen_titles": [],
            "keyword_usage_ledger": {},
            "retry_feedback": {},
            "current_target_count": 5,
            "fallback_mode": False,
            "repair_round": 0,
            "iteration": 0,
            "max_iterations": 4,
            "candidates": [],
            "error": None,
        },
        config=config,
    )
    final_state = (await app.aget_state(config)).values

    assert [call["target_count"] for call in calls] == [5, 5, 5, 1]
    assert calls[-1]["retry_feedback"]["fallback_mode"] is True
    assert calls[-1]["failed_slots"][0]["candidate_index"] == 1
    assert final_state["validation_results"][0].is_valid is True
    assert final_state["semantic_review_result"]["candidate_checks"][0]["overall_status"] == "pass"
    assert final_state["locked_valid_candidates"]
    assert result["title_result"].publishable is True
    assert result["title_result"].selected_title == exact_title()
    assert result["title_result"].iterations == 4


def test_finalize_reuses_only_available_selling_points_and_excludes_blocked_terms():
    """验证只复用可用卖点并排除禁用词。"""
    result = graph.finalize_node({
        "normalized_keyword_plan": {
            "usable_keywords": [
                {"category": "selling_point_words", "term_text": "柔软回弹"},
                {"category": "selling_point_words", "term_text": "柔软回弹"},
                {"category": "selling_point_words", "term_text": "错误卖点"},
                {"category": "attribute_words", "term_text": "黄色"},
            ],
            "blocked_terms": ["错误卖点"],
        },
        "competitor_parse_result": {"keyword_groups": {"selling_point_words": ["同行其他卖点"]}},
        "competitor_cleaning_result": {"clean_titles": ["同行其他卖点香蕉玩具"]},
    })["title_result"]
    assert result.selling_points == ["柔软回弹"]


def test_finalize_falls_back_to_peer_selling_points_with_original_title_evidence():
    """验证缺少卖点时从有原始标题证据的同行结果提取。"""
    result = graph.finalize_node({
        "normalized_keyword_plan": {"blocked_terms": ["不应使用"]},
        "competitor_parse_result": {"keyword_groups": {
            "selling_point_words": ["软弹解压", "凭空生成", "不应使用"],
        }},
        "competitor_cleaning_result": {"clean_titles": ["香蕉玩具软弹解压不应使用"]},
    })["title_result"]
    assert result.selling_points == ["软弹解压"]


def test_selling_points_survive_result_storage_and_fill_assembled_draft(tmp_path, monkeypatch):
    """验证卖点经结果存储后可进入草稿。"""
    from auto_listing.storage.artifact_store import ArtifactStore
    from auto_listing.services.title_result_store import TitleResultStore
    from tests.unit import test_attribute_result_v2_assembler as fixtures

    artifacts = ArtifactStore(tmp_path)
    graph.finalize_node({
        "session_id": "points-task", "task_id": "points-task",
        "normalized_keyword_plan": {"usable_keywords": [
            {"category": "selling_point_words", "term_text": "柔软回弹"},
        ]},
    }, artifact_store=artifacts)
    assert TitleResultStore(artifacts).load_result("points-task").selling_points == ["柔软回弹"]
    title = fixtures._title()
    title.selling_points = ["柔软回弹"]
    monkeypatch.setattr(fixtures, "_title", lambda: title)
    draft = fixtures._assemble()
    assert [(a.propName, a.text) for a in draft.custom_attributes] == [("核心卖点", "柔软回弹")]
