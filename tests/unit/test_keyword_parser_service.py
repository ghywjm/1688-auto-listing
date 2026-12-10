"""关键词解析当前结构化输出契约测试。"""

import json
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from auto_listing.services.keyword_parser_service import (
    KeywordGroups,
    KeywordParseResult,
    KeywordParserService,
    parse_keyword_response,
)
from auto_listing.services.retry_service import ModelRetryConfig


def test_keyword_groups_preserve_all_supported_categories() -> None:
    """验证 test_keyword_groups_preserve_all_supported_categories 对应的业务约束。"""
    groups = KeywordGroups(
        core_keywords=["手套"],
        attribute_words=["防滑", "保暖"],
        long_tail_keywords=["冬季骑行手套"],
    )

    assert groups.core_keywords == ["手套"]
    assert groups.attribute_words == ["防滑", "保暖"]
    assert groups.long_tail_keywords == ["冬季骑行手套"]


def test_parse_keyword_response_accepts_current_complete_contract() -> None:
    """验证 test_parse_keyword_response_accepts_current_complete_contract 对应的业务约束。"""
    raw = json.dumps(
        {
            "product_anchor": "手套",
            "relevance_check": {
                "is_reliable": True,
                "relevance_status": "related",
                "relevance_reason": "同行商品一致",
            },
            "keyword_groups": KeywordGroups(
                core_keywords=["手套"], attribute_words=["防滑"]
            ).model_dump(mode="json"),
            "risk_control": {
                "cautious_words": [],
                "avoid_words": [],
                "brand_risk_words": [],
                "noise_words": [],
            },
        },
        ensure_ascii=False,
    )

    result = parse_keyword_response(raw)

    assert result.product_anchor == "手套"
    assert result.keyword_groups.core_keywords == ["手套"]
    assert result.risk_control.condition_limited_words == []


def test_parse_keyword_response_normalizes_string_brand_risk_words() -> None:
    """兼容真实模型返回的字符串品牌/达人/同款风险词。"""
    raw = json.dumps(
        {
            "product_anchor": "贝雷帽",
            "relevance_check": {
                "is_reliable": True,
                "relevance_status": "related",
            },
            "keyword_groups": KeywordGroups(
                core_keywords=["贝雷帽"],
            ).model_dump(mode="json"),
            "risk_control": {
                "cautious_words": [],
                "avoid_words": [],
                "brand_risk_words": ["赵露思", "同款"],
                "noise_words": [],
            },
        },
        ensure_ascii=False,
    )

    result = parse_keyword_response(raw)

    assert [item.keyword for item in result.risk_control.brand_risk_words] == [
        "赵露思",
        "同款",
    ]
    assert all(item.reason == "模型未提供原因" for item in result.risk_control.brand_risk_words)


def test_text_model_timeout_switches_to_configured_fallback(monkeypatch) -> None:
    """关键词文本节点必须把同一请求转交给备用中转站。"""
    raw = json.dumps(
        {
            "product_anchor": "手套",
            "relevance_check": {
                "is_reliable": True,
                "relevance_status": "related",
            },
            "keyword_groups": KeywordGroups(core_keywords=["手套"]).model_dump(
                mode="json"
            ),
            "risk_control": {
                "cautious_words": [],
                "avoid_words": [],
                "brand_risk_words": [],
                "noise_words": [],
            },
        },
        ensure_ascii=False,
    )
    created: list[dict] = []

    def fake_chat_openai(**kwargs):
        """记录两个通道绑定的结构化输出及底层模型配置。"""
        created.append(kwargs)

        def with_structured_output(schema, *, include_raw):
            """主通道超时后，备用通道继续要求商品主体为字符串。"""
            assert schema is KeywordParseResult
            assert schema.model_json_schema()["properties"]["product_anchor"]["type"] == "string"
            assert include_raw
            if kwargs.get("base_url") == "https://fallback.example/v1":
                return RunnableLambda(lambda _: {
                    "raw": AIMessage(content=raw),
                    "parsed": parse_keyword_response(raw),
                    "parsing_error": None,
                })

            def timeout(_):
                """模拟主模型尚未返回关键词时超时。"""
                raise TimeoutError("primary request timed out")

            return RunnableLambda(timeout)

        return SimpleNamespace(with_structured_output=with_structured_output)

    from auto_listing.services import keyword_parser_service as service_module

    monkeypatch.setattr(service_module, "ChatOpenAI", fake_chat_openai)
    monkeypatch.setenv("LISTING_MODEL_BASE_URL", "https://primary.example/v1")
    monkeypatch.setenv("LISTING_MODEL_API_KEY", "primary-key")
    monkeypatch.setenv("LISTING_MODEL_PROTOCOL", "responses")
    monkeypatch.setenv("LISTING_MODEL_FALLBACK_BASE_URL", "https://fallback.example/v1")
    monkeypatch.setenv("LISTING_MODEL_FALLBACK_API_KEY", "fallback-key")

    result = KeywordParserService(
        model_name="primary-text",
        retry_config=ModelRetryConfig(max_attempts=2, initial_delay=0),
    ).parse_keywords(
        product_info="手套",
        current_title="",
        task_type="new_listing",
        clean_titles=["冬季保暖手套"],
    )

    assert result.product_anchor == "手套"
    assert len(created) == 2
    assert created[0]["model"] == "primary-text"
    assert created[0]["use_responses_api"] is True
    assert created[1]["use_responses_api"] is False
    assert created[1]["model"] == "primary-text"
    assert created[1]["base_url"] == "https://fallback.example/v1"


@pytest.mark.skip(reason="需要标题模型通道的真实凭证，手动集成测试")
def test_parse_keywords_real_llm() -> None:
    """验证 test_parse_keywords_real_llm 对应的业务约束。"""
    parser = KeywordParserService(model_name="gpt-4o-mini")
    result = parser.parse_keywords(
        product_info="防滑手套",
        current_title="",
        task_type="new_listing",
        clean_titles=[
            "防滑保暖手套冬季骑行加厚触屏",
            "加厚保暖手套防风防滑触屏手套",
        ],
    )
    assert result.keyword_groups.core_keywords
