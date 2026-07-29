"""验证应用配置的默认值、路径和敏感字段行为。"""

from pathlib import Path

from auto_listing.config import Settings


def test_settings_resolve_output_under_project(tmp_path: Path) -> None:
    """验证相对输出目录会解析到指定项目根目录下。"""
    settings = Settings(project_root=tmp_path, output_dir=Path("output"))

    assert settings.resolved_output_dir == tmp_path / "output"


def test_settings_default_server_is_loopback(tmp_path: Path) -> None:
    """验证本地 API 服务默认只监听回环地址。"""
    settings = Settings(project_root=tmp_path)

    assert settings.host == "127.0.0.1"
    assert settings.port == 4060


def test_settings_expose_only_generic_attribute_workflow_configuration(
    tmp_path: Path,
) -> None:
    """验证新配置不再暴露已经删除的百炼和 Coze 客户端字段。"""
    settings = Settings(project_root=tmp_path)

    assert hasattr(settings, "attribute_workflow_url")
    assert hasattr(settings, "attribute_workflow_api_key")
    assert not hasattr(settings, "bailian_api_key")
    assert not hasattr(settings, "bailian_app_id")
    assert not hasattr(settings, "bailian_prompt")
    assert not hasattr(settings, "coze_access_token")
    assert not hasattr(settings, "coze_workflow_id")
    assert not hasattr(settings, "coze_base_url")
    assert not hasattr(settings, "coze_bot_id")
    assert not hasattr(settings, "coze_app_id")
