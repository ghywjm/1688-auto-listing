"""验证应用配置的默认值、路径和敏感字段行为。"""

from pathlib import Path

import pytest

from auto_listing.config import Settings
from auto_listing.storage.database import Postgres


def test_settings_resolve_output_under_project(tmp_path: Path) -> None:
    """验证相对输出目录会解析到指定项目根目录下。"""
    settings = Settings(project_root=tmp_path, output_dir=Path("output"))

    assert settings.resolved_output_dir == tmp_path / "output"


def test_settings_resolve_input_under_project(tmp_path: Path) -> None:
    """验证相对输入目录会解析到指定项目根目录下。"""
    settings = Settings(project_root=tmp_path, input_dir=Path("inputs"))

    assert settings.resolved_input_dir == tmp_path / "inputs"


def test_settings_reject_input_outside_project(tmp_path: Path) -> None:
    """验证输入目录不能逃逸当前项目根目录。"""
    settings = Settings(
        project_root=tmp_path,
        input_dir=tmp_path.parent / "outside",
    )

    with pytest.raises(ValueError, match="输入目录"):
        _ = settings.resolved_input_dir


def test_settings_default_server_is_loopback(tmp_path: Path) -> None:
    """验证本地 API 服务默认只监听回环地址。"""
    settings = Settings(project_root=tmp_path)

    assert settings.host == "127.0.0.1"
    assert settings.port == 4060


def test_automatic_shop_token_refresh_is_opt_in(tmp_path: Path) -> None:
    """自动刷新默认关闭，只有显式配置后才参与后端运行时。"""
    disabled = Settings(project_root=tmp_path, _env_file=None)
    env_file = tmp_path / ".env"
    env_file.write_text(
        "AUTO_LISTING_TOKEN_AUTO_REFRESH_ENABLED=true\n",
        encoding="utf-8",
    )
    enabled = Settings(project_root=tmp_path, _env_file=env_file)

    assert disabled.token_auto_refresh_enabled is False
    assert enabled.token_auto_refresh_enabled is True


def test_cloud_oauth_settings_read_existing_unprefixed_environment_names(
    tmp_path: Path,
) -> None:
    """云端已使用的 OAuth 环境变量名可以直接驱动自动 token 接入。"""
    env_file = tmp_path / ".env"
    env_file.write_text(
        "\n".join(
            (
                "OAUTH_SERVICE_URL=http://oauth.internal:3389",
                "OAUTH_SERVICE_API_TOKEN=service-secret",
                "ALIBABA_MEMBER_ID=member-1",
                "AUTO_LISTING_TOKEN_AUTO_REFRESH_ENABLED=true",
            )
        ),
        encoding="utf-8",
    )

    settings = Settings(project_root=tmp_path, _env_file=env_file)

    assert settings.oauth_service_url == "http://oauth.internal:3389"
    assert settings.oauth_service_api_token.get_secret_value() == "service-secret"
    assert settings.alibaba_member_id == "member-1"
    assert settings.token_auto_refresh_enabled is True


def test_settings_default_request_limit_allows_task_input_snapshot(tmp_path: Path) -> None:
    """生产中间件上限必须覆盖 300 MiB 快照和 multipart 开销。"""
    settings = Settings(project_root=tmp_path)

    assert settings.max_request_body_bytes == 320 * 1024 * 1024


def test_settings_load_local_browser_automation_endpoints(tmp_path: Path) -> None:
    """云端后端必须通过环境变量访问本机浏览器自动化服务。"""
    env_file = tmp_path / ".env"
    env_file.write_text(
        "\n".join(
            (
                "IMAGE_SEARCH_BASE_URL=http://100.64.0.10:3000",
                "IMAGE_SEARCH_API_TOKEN=image-secret",
                "SYCM_BASE_URL=http://100.64.0.10:5090",
                "SYCM_API_TOKEN=sycm-secret",
                "SYCM_SHOP_ID=shop_a",
                "SUGGEST_BASE_URL=http://100.64.0.10:8000",
                "SUGGEST_API_KEY=suggest-secret",
            )
        ),
        encoding="utf-8",
    )

    settings = Settings(project_root=tmp_path, _env_file=env_file)

    assert settings.image_search_base_url == "http://100.64.0.10:3000"
    assert settings.image_search_api_token.get_secret_value() == "image-secret"
    assert settings.sycm_base_url == "http://100.64.0.10:5090"
    assert settings.sycm_api_token.get_secret_value() == "sycm-secret"
    assert settings.sycm_shop_id == "shop_a"
    assert settings.suggest_base_url == "http://100.64.0.10:8000"
    assert settings.suggest_api_key.get_secret_value() == "suggest-secret"


def test_settings_expose_current_ai_provider_configuration(tmp_path: Path) -> None:
    """验证代码化标题和属性模型配置可用。"""
    settings = Settings(project_root=tmp_path)
    assert hasattr(settings, "listing_model_api_key")
    assert hasattr(settings, "listing_model_base_url")
    assert hasattr(settings, "listing_model")

def test_settings_expose_operations_workbook_configuration(
    tmp_path: Path,
) -> None:
    """运营表路径继续由集中配置管理。"""
    settings = Settings(project_root=tmp_path, _env_file=None)

    assert settings.operations_workbook == Path("config/operations.xlsx")
    assert settings.resolved_operations_workbook == tmp_path / "config/operations.xlsx"


def test_settings_linked_worktree_reads_primary_worktree_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Git worktree 与主工作区必须读取同一份主根目录配置。"""
    monkeypatch.delenv("AUTO_LISTING_API_KEY", raising=False)
    primary = tmp_path / "primary"
    linked = primary / ".worktrees" / "feature"
    worktree_admin = primary / ".git" / "worktrees" / "feature"
    linked.mkdir(parents=True)
    worktree_admin.mkdir(parents=True)
    (primary / ".env").write_text("AUTO_LISTING_API_KEY=shared-secret\n", encoding="utf-8")
    (linked / ".git").write_text(f"gitdir: {worktree_admin}\n", encoding="utf-8")
    (worktree_admin / "commondir").write_text("../..\n", encoding="utf-8")

    settings = Settings(project_root=linked)

    assert settings.api_key is not None
    assert settings.api_key.get_secret_value() == "shared-secret"


def test_settings_regular_checkout_reads_its_own_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """普通检出仍从自身项目根目录读取配置。"""
    monkeypatch.delenv("AUTO_LISTING_API_KEY", raising=False)
    project_root = tmp_path / "regular"
    project_root.mkdir()
    (project_root / ".git").mkdir()
    (project_root / ".env").write_text(
        "AUTO_LISTING_API_KEY=regular-secret\n",
        encoding="utf-8",
    )

    settings = Settings(project_root=project_root)

    assert settings.api_key is not None
    assert settings.api_key.get_secret_value() == "regular-secret"


def test_agent_state_paths_are_independent(tmp_path: Path) -> None:
    """Session、Task、Checkpoint 和提交前素材不得共享存储路径。"""
    settings = Settings(_env_file=None, project_root=tmp_path)

    database_paths = {
        settings.resolved_task_database,
        settings.resolved_agent_session_database,
        settings.resolved_checkpoint_database,
    }

    assert len(database_paths) == 3
    assert settings.resolved_session_asset_dir != settings.resolved_input_dir


def test_postgres_dsn_selects_one_database_for_listing_state(tmp_path: Path) -> None:
    """配置 PostgreSQL 后，任务、会话和 checkpoint 共用统一数据源。"""
    dsn = "postgresql://listing_user:secret@127.0.0.1:15432/bi"
    settings = Settings(
        _env_file=None,
        project_root=tmp_path,
        database_url=dsn,
    )

    assert isinstance(settings.resolved_task_database, Postgres)
    assert isinstance(settings.resolved_agent_session_database, Postgres)
    assert isinstance(settings.resolved_checkpoint_database, Postgres)
    assert settings.resolved_task_database.dsn == dsn
    assert settings.resolved_agent_session_database.dsn == dsn
    assert settings.resolved_checkpoint_database.dsn == dsn
    assert "listing_user:secret" not in repr(settings)
    assert settings.resolved_output_dir == tmp_path / "output" / "listing_agent"
    assert settings.resolved_input_dir == tmp_path / "inputs" / "listing_agent"
    assert settings.resolved_session_asset_dir.is_relative_to(settings.resolved_output_dir)


def test_blank_database_url_keeps_local_sqlite(tmp_path: Path) -> None:
    """留空连接字符串不会让驱动尝试默认数据库。"""
    settings = Settings(_env_file=None, project_root=tmp_path, database_url="  ")
    assert settings.resolved_postgres_database is None
    assert settings.resolved_task_database == tmp_path / "output" / ".state" / "tasks.sqlite3"
