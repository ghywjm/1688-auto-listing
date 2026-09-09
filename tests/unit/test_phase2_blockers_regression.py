from pathlib import Path

from auto_listing.agent.title_capability_graph import (
    collect_keyword_sources_node,
    normalize_evidence_node,
    load_title_writing_rules_node,
)
from auto_listing.services.title_generator_service import TitleGeneratorService, TitleSemanticReviewer


def test_collect_node_passes_local_path_to_image_search(monkeypatch, tmp_path):
    calls = {}
    class Adapter:
        def collect_sync(self, **kwargs):
            calls.update(kwargs)
            class Item:
                title = "面罩针织帽冬季保暖"
            class Result:
                items = [Item()]
            return Result()
    class Collector:
        def __init__(self, **kwargs):
            self.image_search_collector = Adapter()
        async def collect_all_sources(self, **kwargs):
            calls.update(kwargs)
            return type("Pool", (), {"peer_titles": [], "image_search_titles": [], "sycm_keywords": [], "suggest_keywords": []})()
    monkeypatch.setattr("auto_listing.agent.title_capability_graph.KeywordSourceCollector", Collector)
    import asyncio
    asyncio.run(collect_keyword_sources_node({"product_name":"面罩针织帽", "image_urls":[str(tmp_path/"1.jpg")] }))
    assert calls["local_image_path"] == str(tmp_path/"1.jpg")
    assert calls["image_url"] is None


def test_normalize_node_uses_normalizer_argument_names(monkeypatch):
    captured = {}
    class N:
        def normalize_all(self, **kwargs):
            captured.update(kwargs)
            return "ok"
    monkeypatch.setattr("auto_listing.agent.title_capability_graph.TitleEvidenceNormalizer", N)
    pool = type("Pool", (), {"peer_titles": [], "image_search_titles":["x"], "sycm_keywords":[], "suggest_keywords":["y"]})()
    result = normalize_evidence_node({"keyword_pool":pool})
    assert result["normalized_evidence"] == "ok"
    assert captured["image_titles"] == ["x"]
    assert captured["suggestions"] == ["y"]


def test_title_generator_and_reviewer_interfaces_match_graph():
    assert "title_planning_json" in __import__("inspect").signature(TitleGeneratorService.generate_titles).parameters
    assert not hasattr(TitleSemanticReviewer, "review_title")


def test_generation_result_uses_candidate_titles_field():
    from auto_listing.services.title_generator_service import TitleGenerationResult
    assert hasattr(TitleGenerationResult, "model_fields")
    assert "candidate_titles" in TitleGenerationResult.model_fields


def test_rule_loading_uses_existing_rule_fields():
    assert load_title_writing_rules_node({})["error"] is None
