"""说明 test_phase2_blockers_regression 模块的用途。"""


from auto_listing.agent.title_capability_graph import (
    collect_image_search_node,
    load_title_writing_rules_node,
    standardize_candidate_terms_node,
)
from auto_listing.services.title_generator_service import TitleGeneratorService, TitleSemanticReviewer


def test_collect_node_passes_local_path_to_image_search(monkeypatch, tmp_path):
    """验证 test_collect_node_passes_local_path_to_image_search 对应的业务约束。"""
    calls = {}
    class Adapter:
        """说明 Adapter 的职责。"""
        def __enter__(self):
            """管理当前对象的上下文生命周期。"""
            return self
        def __exit__(self, *args):
            """管理当前对象的上下文生命周期。"""
            return None
        def collect_raw(self, **kwargs):
            """执行 collect_raw 对应的处理逻辑。"""
            calls.update(kwargs)
            return {"items": [{"title": "面罩针织帽冬季保暖"}]}
    monkeypatch.setattr(
        "auto_listing.agent.title_capability_graph.ImageSearchCollectorHttpAdapter",
        Adapter,
    )
    result = collect_image_search_node(
        {"product_name": "面罩针织帽", "image_urls": [str(tmp_path / "1.jpg")]}
    )
    assert result["error"] is None
    assert calls["local_image_path"] == str(tmp_path/"1.jpg")
    assert calls["image_url"] is None


def test_standardize_node_uses_current_standardizer_argument_names(monkeypatch):
    """验证 test_standardize_node_uses_current_standardizer_argument_names 对应的业务约束。"""
    captured = {}
    class N:
        """说明 N 的职责。"""
        def standardize(self, **kwargs):
            """执行 standardize 对应的处理逻辑。"""
            captured.update(kwargs)
            return type("Result", (), {"model_dump": lambda self: {"ok": True}})()
    monkeypatch.setattr(
        "auto_listing.agent.title_capability_graph.CandidateTermsStandardizer", N
    )
    pool = type(
        "Pool",
        (),
        {
            "competitor_parse_result": {"keyword_groups": {}},
            "suggest_keywords": ["y"],
            "sycm_keywords": [],
        },
    )()
    result = standardize_candidate_terms_node(
        {"keyword_pool": pool, "product_name": "面罩针织帽", "product_info": "针织帽"}
    )
    assert result["standardized_result"] == {"ok": True}
    assert captured["high_freq_result"] == {"keyword_groups": {}}
    assert captured["dropdown_result"]["suggestions"] == ["y"]


def test_title_generator_and_reviewer_interfaces_match_graph():
    """验证 test_title_generator_and_reviewer_interfaces_match_graph 对应的业务约束。"""
    assert "title_planning_json" in __import__("inspect").signature(TitleGeneratorService.generate_titles).parameters
    assert not hasattr(TitleSemanticReviewer, "review_title")


def test_generation_result_uses_candidate_titles_field():
    """验证 test_generation_result_uses_candidate_titles_field 对应的业务约束。"""
    from auto_listing.services.title_generator_service import TitleGenerationResult
    assert hasattr(TitleGenerationResult, "model_fields")
    assert "candidate_titles" in TitleGenerationResult.model_fields


def test_rule_loading_uses_existing_rule_fields():
    """验证 test_rule_loading_uses_existing_rule_fields 对应的业务约束。"""
    assert load_title_writing_rules_node({})["error"] is None
