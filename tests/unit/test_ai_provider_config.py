"""验证代码化模型配置能进入正式运行时。"""

import importlib

from auto_listing.config import Settings
from auto_listing.config.model_config import (
    get_listing_model_provider,
    get_model_config,
    get_model_fallback_config,
    get_service_model,
)


def test_settings_loads_shared_listing_model_configuration(tmp_path, monkeypatch) -> None:
    """统一模型和单节点温度都从项目环境文件读取。"""
    monkeypatch.delenv("LISTING_MODEL", raising=False)
    monkeypatch.delenv("IMAGE_KEYWORD_FILTER_TEMPERATURE", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text(
        "LISTING_MODEL=listing-test-model\nIMAGE_KEYWORD_FILTER_TEMPERATURE=0.25\n",
        encoding="utf-8",
    )

    settings = Settings(_env_file=env_file, project_root=tmp_path)

    assert settings.listing_model == "listing-test-model"
    assert settings.image_keyword_filter_temperature == 0.25


def test_listing_model_default_targets_gpt_61_sol(monkeypatch) -> None:
    """标题与属性节点的默认模型应切换到星池的新模型。"""
    monkeypatch.delenv("LISTING_MODEL", raising=False)
    get_model_config.cache_clear()

    settings = Settings(_env_file=None)

    assert settings.listing_model == "gpt-6.1-sol"
    assert get_service_model("title_generator") == "gpt-6.1-sol"
    assert get_service_model("attribute_relevance") == "gpt-6.1-sol"


def test_runtime_applies_settings_to_model_registry(monkeypatch) -> None:
    """标题和属性使用同一模型名称，并按通道使用相应的接口。"""
    monkeypatch.setenv("TITLE_GENERATOR_MODEL", "legacy-title-model")
    monkeypatch.setenv("ATTRIBUTE_RELEVANCE_MODEL", "legacy-attribute-model")
    for name in (
        "LISTING_MODEL",
        "LISTING_MODEL_BASE_URL",
        "LISTING_MODEL_API_KEY",
        "LISTING_MODEL_PROTOCOL",
        "LISTING_MODEL_HEADERS",
        "LISTING_MODEL_FALLBACK_BASE_URL",
        "LISTING_MODEL_FALLBACK_API_KEY",
        "IMAGE_KEYWORD_FILTER_TEMPERATURE",
    ):
        monkeypatch.delenv(name, raising=False)
    app_module = importlib.import_module("auto_listing.app")
    configure = getattr(app_module, "configure_model_runtime_environment", None)
    assert callable(configure)
    settings = Settings(
        _env_file=None,
        listing_model="listing-test-model",
        listing_model_base_url="https://primary.example/v1",
        listing_model_api_key="primary-test-key",
        listing_model_protocol="responses",
        listing_model_headers={"User-Agent": "codex_cli_rs/test", "originator": "codex_cli_rs"},
        listing_model_fallback_base_url="https://fallback.example/v1",
        listing_model_fallback_api_key="fallback-test-key",
        image_keyword_filter_temperature=0.25,
    )

    configure(settings)

    listing_nodes = (
        "keyword_parser",
        "keyword_planner",
        "title_generator",
        "title_semantic_reviewer",
        "title_slot_repair",
        "image_keyword_filter",
        "attribute_relevance",
    )
    assert {get_service_model(node) for node in listing_nodes} == {"listing-test-model"}
    assert get_model_config()["image_keyword_filter"]["temperature"] == 0.25
    primary = get_listing_model_provider()
    fallback = get_listing_model_provider(fallback=True)
    assert primary.enabled and primary.base_url == "https://primary.example/v1"
    assert primary.use_responses_api is True
    assert primary.default_headers == settings.listing_model_headers
    assert fallback.enabled and fallback.base_url == "https://fallback.example/v1"
    assert fallback.use_responses_api is False
    assert fallback.default_headers == {}


def test_runtime_applies_six_minute_model_request_timeout(monkeypatch) -> None:
    """标题模型每次请求应获得完整的六分钟响应窗口。"""
    monkeypatch.delenv("MODEL_REQUEST_TIMEOUT_SECONDS", raising=False)
    app_module = importlib.import_module("auto_listing.app")
    settings = Settings(_env_file=None)

    app_module.configure_model_runtime_environment(settings)

    assert settings.model_request_timeout_seconds == 360
    assert __import__("os").environ["MODEL_REQUEST_TIMEOUT_SECONDS"] == "360.0"


def test_listing_fallback_has_independent_model_protocol_and_headers(monkeypatch) -> None:
    """切换主模型后，星池备用独立使用 gpt-6.1-sol、Responses 和身份请求头。"""
    for name in (
        "LISTING_MODEL", "LISTING_MODEL_PROTOCOL", "LISTING_MODEL_HEADERS",
        "LISTING_MODEL_FALLBACK_BASE_URL", "LISTING_MODEL_FALLBACK_API_KEY",
        "LISTING_MODEL_FALLBACK_MODEL", "LISTING_MODEL_FALLBACK_PROTOCOL",
        "LISTING_MODEL_FALLBACK_HEADERS",
        "LISTING_MODEL_FALLBACK_2_BASE_URL", "LISTING_MODEL_FALLBACK_2_API_KEY",
        "LISTING_MODEL_FALLBACK_2_MODEL", "LISTING_MODEL_FALLBACK_2_PROTOCOL",
        "LISTING_MODEL_FALLBACK_2_HEADERS",
    ):
        monkeypatch.delenv(name, raising=False)
    settings = Settings(
        _env_file=None,
        listing_model="gpt-6-luna",
        listing_model_protocol="chat_completions",
        listing_model_headers={},
        listing_model_fallback_base_url="https://fallback.example/v1",
        listing_model_fallback_api_key="test-key",
        listing_model_fallback_model="gpt-6.1-sol",
        listing_model_fallback_protocol="responses",
        listing_model_fallback_headers={"originator": "test-client"},
        listing_model_fallback_2_base_url="https://second.example/v1",
        listing_model_fallback_2_api_key="second-key",
        listing_model_fallback_2_model="gpt-6-luna",
    )
    importlib.import_module("auto_listing.app").configure_model_runtime_environment(settings)
    primary = get_listing_model_provider()
    fallback = get_listing_model_provider(fallback=True)
    assert primary.use_responses_api is False
    assert primary.default_headers == {}
    assert fallback.model == "gpt-6.1-sol"
    assert fallback.use_responses_api is True
    assert fallback.default_headers == {"originator": "test-client"}
    second = get_listing_model_provider(fallback=2)
    assert second.enabled and second.base_url == "https://second.example/v1"
    assert second.api_key == "second-key"
    assert second.model == "gpt-6-luna"
    assert second.use_responses_api is False
    assert second.default_headers == {}


def test_settings_loads_and_applies_fallback_model_configuration(monkeypatch) -> None:
    """说明 test_settings_loads_and_applies_fallback_model_configuration 的职责。"""
    monkeypatch.delenv("MODEL_FALLBACK_BASE_URL", raising=False)
    monkeypatch.delenv("MODEL_FALLBACK_API_KEY", raising=False)
    monkeypatch.delenv("MODEL_FALLBACK_MODEL", raising=False)
    app_module = importlib.import_module("auto_listing.app")
    settings = Settings(
        _env_file=None,
        model_fallback_base_url="https://fallback.example/v1",
        model_fallback_api_key="fallback-secret",
        model_fallback_model="fallback-vision-model",
    )

    app_module.configure_model_runtime_environment(settings)

    fallback = get_model_fallback_config()
    assert fallback.enabled is True
    assert fallback.base_url == "https://fallback.example/v1"
    assert fallback.api_key == "fallback-secret"
    assert fallback.model == "fallback-vision-model"


def test_fallback_model_is_disabled_without_api_key(monkeypatch) -> None:
    """说明 test_fallback_model_is_disabled_without_api_key 的职责。"""
    monkeypatch.setenv("MODEL_FALLBACK_BASE_URL", "https://fallback.example/v1")
    monkeypatch.delenv("MODEL_FALLBACK_API_KEY", raising=False)

    fallback = get_model_fallback_config()

    assert fallback.enabled is False


def test_settings_loads_and_applies_assistant_model_configuration(monkeypatch) -> None:
    """助手模型必须进入与其他代码化模型相同的运行时配置。"""
    monkeypatch.delenv("ASSISTANT_MODEL", raising=False)
    monkeypatch.delenv("ASSISTANT_TEMPERATURE", raising=False)
    app_module = importlib.import_module("auto_listing.app")
    settings = Settings(
        _env_file=None,
        assistant_model="assistant-test-model",
        assistant_temperature=0.15,
    )

    app_module.configure_model_runtime_environment(settings)

    assert get_service_model("assistant") == "assistant-test-model"
    assert get_model_config()["assistant"]["temperature"] == 0.15
