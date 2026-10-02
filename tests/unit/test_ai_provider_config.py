"""验证 Coze 和代码化模型配置能进入正式运行时。"""

import importlib

from auto_listing.config import Settings
from auto_listing.config.model_config import (
    get_model_config,
    get_model_fallback_config,
    get_service_model,
)


def test_settings_loads_coze_configuration(
    monkeypatch,
) -> None:
    """Coze 图片环境变量必须进入生产配置。"""
    monkeypatch.setenv("COZE_ACCESS_TOKEN", "coze-token")
    monkeypatch.setenv("COZE_WORKFLOW_ID", "coze-workflow")

    settings = Settings(_env_file=None)

    assert settings.coze_access_token is not None
    assert settings.coze_access_token.get_secret_value() == "coze-token"
    assert settings.coze_workflow_id is not None
    assert settings.coze_workflow_id.get_secret_value() == "coze-workflow"


def test_settings_loads_per_node_model_configuration(tmp_path, monkeypatch) -> None:
    """节点模型配置不能因为仅由 model_config 读取 os.environ 而丢失。"""
    monkeypatch.delenv("IMAGE_KEYWORD_FILTER_MODEL", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text(
        "IMAGE_KEYWORD_FILTER_MODEL=qwen3.5-plus\n"
        "IMAGE_KEYWORD_FILTER_TEMPERATURE=0.25\n",
        encoding="utf-8",
    )

    settings = Settings(_env_file=env_file, project_root=tmp_path)

    assert settings.image_keyword_filter_model == "qwen3.5-plus"
    assert settings.image_keyword_filter_temperature == 0.25


def test_runtime_applies_settings_to_model_registry(monkeypatch) -> None:
    """服务运行时必须使用 Settings 中的节点模型，禁止静默回退默认模型。"""
    monkeypatch.delenv("IMAGE_KEYWORD_FILTER_MODEL", raising=False)
    app_module = importlib.import_module("auto_listing.app")
    configure = getattr(app_module, "configure_model_runtime_environment", None)
    assert callable(configure)
    settings = Settings(
        _env_file=None,
        image_keyword_filter_model="qwen3.5-plus",
        image_keyword_filter_temperature=0.25,
    )

    configure(settings)

    assert get_service_model("image_keyword_filter") == "qwen3.5-plus"
    assert get_model_config()["image_keyword_filter"]["temperature"] == 0.25


def test_runtime_applies_six_minute_model_request_timeout(monkeypatch) -> None:
    """标题模型每次请求应获得完整的六分钟响应窗口。"""
    monkeypatch.delenv("MODEL_REQUEST_TIMEOUT_SECONDS", raising=False)
    app_module = importlib.import_module("auto_listing.app")
    settings = Settings(_env_file=None)

    app_module.configure_model_runtime_environment(settings)

    assert settings.model_request_timeout_seconds == 360
    assert __import__("os").environ["MODEL_REQUEST_TIMEOUT_SECONDS"] == "360.0"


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
