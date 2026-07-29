"""验证 Coze 与百炼核心配置仍能通过兼容环境变量加载。"""

from auto_listing.config import Settings


def test_settings_loads_bailian_and_coze_compatibility_names(
    monkeypatch,
) -> None:
    """原有环境变量名称必须继续加载平台凭证。"""
    monkeypatch.setenv("BAILIAN_API_KEY", "bailian-key")
    monkeypatch.setenv("BAILIAN_APP_ID", "bailian-app")
    monkeypatch.setenv("COZE_ACCESS_TOKEN", "coze-token")
    monkeypatch.setenv("COZE_WORKFLOW_ID", "coze-workflow")

    settings = Settings(_env_file=None)

    assert settings.bailian_api_key is not None
    assert settings.bailian_api_key.get_secret_value() == "bailian-key"
    assert settings.bailian_app_id is not None
    assert settings.bailian_app_id.get_secret_value() == "bailian-app"
    assert settings.coze_access_token is not None
    assert settings.coze_access_token.get_secret_value() == "coze-token"
    assert settings.coze_workflow_id is not None
    assert settings.coze_workflow_id.get_secret_value() == "coze-workflow"
