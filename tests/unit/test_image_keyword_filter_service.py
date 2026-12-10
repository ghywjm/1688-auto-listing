"""模块用途说明。"""
from __future__ import annotations

from langchain_core.messages import AIMessage

from auto_listing.services import image_keyword_filter_service as service_module
from auto_listing.services.image_keyword_filter_service import (
    FilterSummary,
    ImageKeywordFilterResult,
    ImageKeywordFilterService,
    TermDecision,
    VisualProductAnchor,
)
from auto_listing.services.retry_service import ModelRetryConfig, ModelRetryExhaustedError


def _valid_result() -> ImageKeywordFilterResult:
    """说明 _valid_result 的职责。"""
    return ImageKeywordFilterResult(
        visual_product_anchor=VisualProductAnchor(
            primary_product="贝雷帽",
            visual_category="帽子",
        ),
        keep_keywords=["贝雷帽"],
        term_decisions=[
            TermDecision(
                term_id="t_001",
                keyword="贝雷帽",
                decision="keep",
                reason="商品主体一致",
                confidence="high",
            )
        ],
        filter_summary=FilterSummary(
            total_terms_checked=1,
            remove_count=0,
            keep_count=1,
            uncertain_count=0,
        ),
    )


class _FakeStructuredModel:
    """说明 _FakeStructuredModel 的职责。"""
    def __init__(self, responses: list[dict]):
        """说明 __init__ 的职责。"""
        self.responses = responses
        self.calls = 0

    def invoke(self, messages):
        """说明 invoke 的职责。"""
        response = self.responses[self.calls]
        self.calls += 1
        return response


class _FakeChatOpenAI:
    """说明 _FakeChatOpenAI 的职责。"""
    responses: list[dict] = []
    structured_model: _FakeStructuredModel | None = None

    def __init__(self, **kwargs):
        """说明 __init__ 的职责。"""
        self.kwargs = kwargs

    def with_structured_output(self, schema, *, include_raw=False):
        """说明 with_structured_output 的职责。"""
        assert schema is ImageKeywordFilterResult
        assert include_raw is True
        self.__class__.structured_model = _FakeStructuredModel(self.responses)
        return self.__class__.structured_model


class _FailoverStructuredModel:
    """说明 _FailoverStructuredModel 的职责。"""
    def __init__(self, *, fallback: bool, expected: ImageKeywordFilterResult):
        """说明 __init__ 的职责。"""
        self.fallback = fallback
        self.expected = expected

    def invoke(self, messages):
        """说明 invoke 的职责。"""
        assert isinstance(messages[0].content, list)
        assert messages[0].content[1]["type"] == "image_url"
        if not self.fallback:
            raise TimeoutError("primary vision request timed out")
        return {"raw": AIMessage(content="{}"), "parsed": self.expected}


class _FailoverChatOpenAI:
    """说明 _FailoverChatOpenAI 的职责。"""
    created: list[dict] = []
    expected: ImageKeywordFilterResult

    def __init__(self, **kwargs):
        """说明 __init__ 的职责。"""
        self.kwargs = kwargs
        self.__class__.created.append(kwargs)

    def with_structured_output(self, schema, *, include_raw=False):
        """说明 with_structured_output 的职责。"""
        return _FailoverStructuredModel(
            fallback=self.kwargs["base_url"] == "https://fallback.example/v1",
            expected=self.expected,
        )


def test_retries_once_when_model_returns_schema_list(monkeypatch):
    """说明 test_retries_once_when_model_returns_schema_list 的职责。"""
    expected = _valid_result()
    _FakeChatOpenAI.responses = [
        {
            "raw": AIMessage(content='[{"$defs": {}, "type": "object"}]'),
            "parsed": None,
            "parsing_error": ValueError("Input should be an object"),
        },
        {
            "raw": AIMessage(content=expected.model_dump_json()),
            "parsed": expected,
            "parsing_error": None,
        },
    ]
    monkeypatch.setattr(service_module, "ChatOpenAI", _FakeChatOpenAI)
    monkeypatch.setenv("LISTING_MODEL_BASE_URL", "https://primary.example/v1")
    monkeypatch.setenv("LISTING_MODEL_API_KEY", "primary-key")

    result = ImageKeywordFilterService(retry_config=ModelRetryConfig(max_attempts=2, initial_delay=0)).filter_candidate_terms(
        image_url="data:image/jpeg;base64,AA==",
        product_info="商品名称：贝雷帽",
        candidate_terms=[{"term_id": "t_001", "keyword": "贝雷帽"}],
    )

    assert result == expected
    assert _FakeChatOpenAI.structured_model is not None
    assert _FakeChatOpenAI.structured_model.calls == 2


def test_reports_raw_shape_after_structured_output_retries_exhausted(monkeypatch):
    """说明 test_reports_raw_shape_after_structured_output_retries_exhausted 的职责。"""
    malformed = {
        "raw": AIMessage(content='[{"$defs": {}, "type": "object"}]'),
        "parsed": None,
        "parsing_error": ValueError("Input should be an object"),
    }
    _FakeChatOpenAI.responses = [malformed, malformed]
    monkeypatch.setattr(service_module, "ChatOpenAI", _FakeChatOpenAI)
    monkeypatch.setenv("LISTING_MODEL_BASE_URL", "https://primary.example/v1")
    monkeypatch.setenv("LISTING_MODEL_API_KEY", "primary-key")

    try:
        ImageKeywordFilterService(retry_config=ModelRetryConfig(max_attempts=2, initial_delay=0)).filter_candidate_terms(
            image_url="data:image/jpeg;base64,AA==",
            product_info="商品名称：贝雷帽",
            candidate_terms=[{"term_id": "t_001", "keyword": "贝雷帽"}],
        )
    except ModelRetryExhaustedError as exc:
        message = str(exc)
    else:
        raise AssertionError("连续结构化输出失败时应抛出 RuntimeError")

    assert "2 次尝试后仍失败" in message
    assert "raw_content_type=str" in message
    assert "$defs" in message


def test_multimodal_timeout_switches_to_configured_fallback(monkeypatch):
    """说明 test_multimodal_timeout_switches_to_configured_fallback 的职责。"""
    expected = _valid_result()
    _FailoverChatOpenAI.created = []
    _FailoverChatOpenAI.expected = expected
    monkeypatch.setattr(service_module, "ChatOpenAI", _FailoverChatOpenAI)
    monkeypatch.setenv("LISTING_MODEL_BASE_URL", "https://primary.example/v1")
    monkeypatch.setenv("LISTING_MODEL_API_KEY", "primary-key")
    monkeypatch.setenv("LISTING_MODEL_FALLBACK_BASE_URL", "https://fallback.example/v1")
    monkeypatch.setenv("LISTING_MODEL_FALLBACK_API_KEY", "fallback-key")

    result = ImageKeywordFilterService(
        model_name="primary-vision",
        retry_config=ModelRetryConfig(max_attempts=2, initial_delay=0),
    ).filter_candidate_terms(
        image_url="data:image/jpeg;base64,AA==",
        product_info="商品名称：贝雷帽",
        candidate_terms=[{"term_id": "t_001", "keyword": "贝雷帽"}],
    )

    assert result == expected
    assert len(_FailoverChatOpenAI.created) == 2
    assert _FailoverChatOpenAI.created[0]["model"] == "primary-vision"
    assert _FailoverChatOpenAI.created[1]["model"] == "primary-vision"
    assert _FailoverChatOpenAI.created[1]["api_key"] == "fallback-key"
