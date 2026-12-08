"""说明 test_competitor_pipeline 模块的用途。"""

import json

import pytest

from auto_listing.services import keyword_parser_service as parser
from auto_listing.services import competitor_result_cleaner as cleaner
from auto_listing.services.candidate_terms_standardizer import CandidateTermsStandardizer
from auto_listing.adapters.image_search_collector_http import ImageSearchCollectorHttpAdapter
from auto_listing.adapters.peer_title_collector_http import PeerTitleCollectorHttpAdapter
from auto_listing.adapters.suggest_collector_http import SuggestCollectorHttpAdapter
from auto_listing.adapters.sycm_collector_http import SycmCollectorHttpAdapter


def test_cleaning_preserves_semantics_and_deduplicates():
    """验证 test_cleaning_preserves_semantics_and_deduplicates 对应的业务约束。"""
    result = cleaner.clean_competitor_result(
        {
            "items": [
                {
                    "offer_id": "1",
                    "title": "找相似冬季女户外骑行防风保暖连体帽 ¥12 运费5元起",
                    "sales": "1.2万件",
                },
                {"offer_id": "1", "title": "冬季女户外骑行防风保暖连体帽"},
                {"offer_id": "2", "raw_text": "加绒加厚针织帽", "sales_num": 2},
            ]
        }
    )
    assert result["valid_item_count"] == 2
    assert result["clean_titles"][0] == "冬季女户外骑行防风保暖连体帽"
    assert result["clean_items"][0]["sales_num"] == 12000
    assert "加绒加厚针织帽" in result["clean_titles"]


def test_empty_titles_rejected():
    """验证 test_empty_titles_rejected 对应的业务约束。"""
    with pytest.raises(ValueError):
        cleaner.clean_competitor_result({"items": [{"price": "12"}]})


def test_local_collectors_ignore_malformed_proxy_environment(monkeypatch):
    """验证 test_local_collectors_ignore_malformed_proxy_environment 对应的业务约束。"""
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,::1")
    monkeypatch.setenv("no_proxy", "127.0.0.1,::1")

    adapters = [
        ImageSearchCollectorHttpAdapter(),
        PeerTitleCollectorHttpAdapter("http://127.0.0.1:3000"),
        SycmCollectorHttpAdapter(),
        SuggestCollectorHttpAdapter("http://127.0.0.1:8000"),
    ]
    try:
        assert all(adapter.client.trust_env is False for adapter in adapters)
    finally:
        for adapter in adapters:
            adapter.close()


def test_parser_requires_complete_nonempty_result():
    """验证 test_parser_requires_complete_nonempty_result 对应的业务约束。"""
    with pytest.raises(ValueError):
        parser.parse_keyword_response("{}")
    data = sample()
    data["keyword_groups"] = {}
    with pytest.raises(ValueError):
        parser.parse_keyword_response(json.dumps(data))


def test_parser_normalizes_observed_model_response_shape():
    """验证 test_parser_normalizes_observed_model_response_shape 对应的业务约束。"""
    data = sample()
    data["relevance_check"] = True
    data["keyword_groups"].pop("brand_words")
    data["risk_control"] = {
        "cautious_words": ["新款"],
        "avoid_words": [],
        "brand_risk_words": [],
        "noise_words": ["跨境"],
    }
    data["condition_limited_words"] = []

    result = parser.parse_keyword_response(json.dumps(data, ensure_ascii=False))

    assert result.relevance_check.is_reliable is True
    assert result.relevance_check.relevance_status == "related"
    assert result.keyword_groups.brand_words == []
    assert result.risk_control.condition_limited_words == []
    assert result.risk_control.noise_words[0].keyword == "跨境"


def sample():
    """执行 sample 对应的处理逻辑。"""
    return {
        "product_anchor": "连体帽",
        "relevance_check": {"is_reliable": True},
        "risk_control": {},
        "keyword_groups": {
            "core_keywords": ["连体帽"],
            "auxiliary_category_words": ["围脖"],
            "long_tail_keywords": [],
            "attribute_words": ["加厚"],
            "description_words": ["百搭"],
            "selling_point_words": ["保暖"],
            "positioning_words": ["工厂"],
            "brand_words": [],
            "context_words": {
                "audience_words": ["女"],
                "season_words": ["冬季"],
                "scenario_words": ["骑行"],
            },
        },
    }


def test_all_groups_survive_standardization():
    """验证 test_all_groups_survive_standardization 对应的业务约束。"""
    parsed = parser.parse_keyword_response(json.dumps(sample(), ensure_ascii=False))
    result = CandidateTermsStandardizer().standardize(
        high_freq_result=parsed.model_dump(),
        dropdown_result={"suggestions": ["连体帽定制"]},
        sycm_filter_result=None,
        product_info="连体帽",
        brand_name="",
        safe_brand_words=None,
    )
    terms = {x.term_text: x for x in result.candidate_terms}
    for word in ["连体帽", "围脖", "加厚", "百搭", "保暖", "工厂", "女", "冬季", "骑行"]:
        assert word in terms
    assert terms["连体帽定制"].sources == ["dropdown"]


async def test_graph_failure_stops_before_market_and_retains_raw(monkeypatch):
    """验证 test_graph_failure_stops_before_market_and_retains_raw 对应的业务约束。"""
    from langgraph.checkpoint.memory import InMemorySaver
    from auto_listing.agent import title_capability_graph as graph

    monkeypatch.setattr(
        graph,
        "collect_image_search_node",
        lambda state: {
            "image_search_raw": {"success": True, "items": [{"title": "冬季女骑行保暖连体帽"}]},
            "error": None,
        },
    )
    monkeypatch.setattr(graph.KeywordParserService, "generate_raw", lambda self, request: "{}")
    monkeypatch.setattr(graph.TitleResultStore, "save_result", lambda *args, **kwargs: "ref")
    app = graph.create_title_capability_graph().compile(checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": "parse-failure-test"}}

    result = await app.ainvoke(
        {"session_id": "parse-failure", "product_info": "连体帽", "product_name": "连体帽"},
        config=config,
    )
    snapshot = await app.aget_state(config)
    assert snapshot.values["keyword_parse_raw"] == "{}"
    assert snapshot.values["failed_node"] == "parse_competitor_keywords"
    assert not snapshot.values["keyword_pool"]
    assert not snapshot.next
    assert not result["title_result"].publishable


def test_graph_success_preserves_context_and_sources(monkeypatch):
    """验证 test_graph_success_preserves_context_and_sources 对应的业务约束。"""
    for key in (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "NO_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
        "no_proxy",
    ):
        monkeypatch.delenv(key, raising=False)
    import asyncio
    from auto_listing.agent import title_capability_graph as graph
    from auto_listing.services.keyword_source_collector import KeywordPool

    monkeypatch.setattr(
        graph,
        "collect_image_search_node",
        lambda state: {
            "image_search_raw": {
                "success": True,
                "items": [{"title": "冬季女骑行保暖连体帽工厂加厚百搭围脖"}],
            },
            "error": None,
        },
    )
    requests = []

    def infer(self, request):
        """执行 infer 对应的处理逻辑。"""
        requests.append(request)
        return json.dumps(sample(), ensure_ascii=False)

    monkeypatch.setattr(graph.KeywordParserService, "generate_raw", infer)

    async def market(self, **kwargs):
        """执行 market 对应的处理逻辑。"""
        return KeywordPool(
            competitor_parse_result=kwargs["competitor_parse_result"],
            suggest_keywords=["连体帽定制"],
        )

    monkeypatch.setattr(graph.KeywordSourceCollector, "collect_all_sources", market)
    from langgraph.checkpoint.memory import InMemorySaver

    app = graph.create_title_capability_graph().compile(
        checkpointer=InMemorySaver(),
        interrupt_after=["standardize_candidate_terms"],
    )
    config = {"configurable": {"thread_id": "parse-success"}}
    result = asyncio.run(
        app.ainvoke(
            {
                "session_id": "parse-success",
                "product_info": "商品名称：连体帽",
                "product_name": "连体帽",
            },
            config=config,
        )
    )
    assert requests[0]["product_info"] == "商品名称：连体帽"
    result = app.get_state(config).values
    assert result["error"] is None
    assert result["keyword_parse_stats"]["unique_terms"] == 9
    terms = {x["term_text"]: x for x in result["standardized_result"]["candidate_terms"]}
    assert terms["骑行"]["sources"] == ["competitor"]
    assert terms["连体帽定制"]["sources"] == ["dropdown"]
