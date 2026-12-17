"""集中读取本地服务、任务目录和外部平台凭证配置。"""

from __future__ import annotations

from functools import cached_property
from pathlib import Path
from typing import Any, Literal

from pydantic import AliasChoices, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic_settings.sources import ENV_FILE_SENTINEL, DotenvType

from auto_listing.storage.database import Database, Postgres

DEFAULT_MAX_REQUEST_BODY_BYTES = 320 * 1024 * 1024
MAX_REQUEST_BODY_BYTES = 512 * 1024 * 1024


def _default_project_root() -> Path:
    """根据当前源码位置返回独立项目根目录。"""
    return Path(__file__).resolve().parents[2]


def _shared_env_file(project_root: Path) -> Path:
    """让 linked worktree 与主工作区共享主根目录的 .env。"""
    local_env = project_root / ".env"
    git_pointer = project_root / ".git"
    if not git_pointer.is_file():
        return local_env
    try:
        marker = git_pointer.read_text(encoding="utf-8").strip()
        prefix = "gitdir:"
        if not marker.lower().startswith(prefix):
            return local_env
        git_dir = Path(marker[len(prefix) :].strip()).expanduser()
        if not git_dir.is_absolute():
            git_dir = (project_root / git_dir).resolve()
        common_dir_marker = git_dir / "commondir"
        if not common_dir_marker.is_file():
            return local_env
        common_dir = Path(common_dir_marker.read_text(encoding="utf-8").strip())
        if not common_dir.is_absolute():
            common_dir = (git_dir / common_dir).resolve()
        return common_dir.parent / ".env"
    except OSError:
        return local_env


class Settings(BaseSettings):
    """集中管理本地服务、任务目录和外部平台凭证。"""

    model_config = SettingsConfigDict(
        env_prefix="AUTO_LISTING_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    def __init__(
        self,
        _env_file: DotenvType | None = ENV_FILE_SENTINEL,
        **values: Any,
    ) -> None:
        """默认按项目 Git 归属解析唯一配置文件，同时允许显式禁用。"""
        if _env_file == ENV_FILE_SENTINEL:
            configured_root = values.get("project_root")
            project_root = (
                Path(configured_root)
                if isinstance(configured_root, (str, Path))
                else _default_project_root()
            )
            _env_file = _shared_env_file(project_root.resolve())
        super().__init__(_env_file=_env_file, **values)

    project_root: Path = Field(default_factory=_default_project_root)
    output_dir: Path = Path("output")
    input_dir: Path = Path("inputs")
    host: str = "127.0.0.1"
    port: int = Field(default=4060, ge=1, le=65535)
    public_base_url: str = Field(
        default="",
        validation_alias=AliasChoices(
            "PUBLIC_BASE_URL",
            "AUTO_LISTING_PUBLIC_BASE_URL",
        ),
    )
    api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("AUTO_LISTING_API_KEY"),
    )
    database_url: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("AUTO_LISTING_DATABASE_URL"),
    )
    max_request_body_bytes: int = Field(
        default=DEFAULT_MAX_REQUEST_BODY_BYTES,
        ge=1,
        le=MAX_REQUEST_BODY_BYTES,
    )
    task_active_retention_days: int = Field(default=7, ge=1, le=365)
    task_published_retention_days: int = Field(default=30, ge=1, le=3650)
    task_rejected_retention_days: int = Field(default=14, ge=1, le=3650)
    workflow_poll_interval_seconds: float = Field(default=10.0, ge=2.0, le=300.0)
    token_auto_refresh_enabled: bool = False
    oauth_service_url: str = Field(
        default="",
        validation_alias=AliasChoices(
            "OAUTH_SERVICE_URL",
            "AUTO_LISTING_OAUTH_SERVICE_URL",
        ),
    )
    oauth_service_api_token: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "OAUTH_SERVICE_API_TOKEN",
            "AUTO_LISTING_OAUTH_SERVICE_API_TOKEN",
        ),
    )
    alibaba_member_id: str = Field(
        default="",
        validation_alias=AliasChoices(
            "ALIBABA_MEMBER_ID",
            "AUTO_LISTING_ALIBABA_MEMBER_ID",
        ),
    )
    alibaba_shop_member_ids: dict[str, str] = Field(
        default_factory=dict,
        validation_alias=AliasChoices(
            "ALIBABA_SHOP_MEMBER_IDS", "AUTO_LISTING_ALIBABA_SHOP_MEMBER_IDS"
        ),
    )
    image_service_base_url: str = ""
    image_service_api_token: SecretStr | None = None
    image_service_poll_seconds: float = Field(default=10, ge=2, le=300)
    feishu_enabled: bool = False
    feishu_app_id: str = ""
    feishu_app_secret: SecretStr | None = None
    feishu_base_token: str = ""
    feishu_table_id: str = ""
    feishu_ready_field: str = Field(default="提交上架", min_length=1)
    feishu_poll_seconds: float = Field(default=600, ge=5, le=3600)
    feishu_max_active_tasks: int = Field(default=3, ge=1)
    image_search_base_url: str = Field(
        default="http://127.0.0.1:3000",
        validation_alias=AliasChoices(
            "IMAGE_SEARCH_BASE_URL",
            "AUTO_LISTING_IMAGE_SEARCH_BASE_URL",
        ),
    )
    image_search_api_token: SecretStr = Field(
        default=SecretStr("123456"),
        validation_alias=AliasChoices(
            "IMAGE_SEARCH_API_TOKEN",
            "AUTO_LISTING_IMAGE_SEARCH_API_TOKEN",
        ),
    )
    sycm_base_url: str = Field(
        default="http://127.0.0.1:5090",
        validation_alias=AliasChoices("SYCM_BASE_URL", "AUTO_LISTING_SYCM_BASE_URL"),
    )
    sycm_api_token: SecretStr = Field(
        default=SecretStr("123456"),
        validation_alias=AliasChoices("SYCM_API_TOKEN", "AUTO_LISTING_SYCM_API_TOKEN"),
    )
    sycm_shop_id: str = Field(
        default="",
        pattern=r"^[a-zA-Z0-9_-]{0,64}$",
        validation_alias=AliasChoices("SYCM_SHOP_ID", "AUTO_LISTING_SYCM_SHOP_ID"),
    )
    suggest_base_url: str = Field(
        default="http://127.0.0.1:8000",
        validation_alias=AliasChoices(
            "SUGGEST_BASE_URL",
            "AUTO_LISTING_SUGGEST_BASE_URL",
        ),
    )
    suggest_api_key: SecretStr = Field(
        default=SecretStr("123456"),
        validation_alias=AliasChoices(
            "SUGGEST_API_KEY",
            "AUTO_LISTING_SUGGEST_API_KEY",
        ),
    )
    peer_attribute_base_url: str = Field(
        default="",
        validation_alias=AliasChoices(
            "PEER_ATTRIBUTE_BASE_URL", "AUTO_LISTING_PEER_ATTRIBUTE_BASE_URL"
        ),
    )
    peer_attribute_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "PEER_ATTRIBUTE_API_KEY", "AUTO_LISTING_PEER_ATTRIBUTE_API_KEY"
        ),
    )
    peer_attribute_poll_interval_seconds: float = Field(default=2, gt=0)
    peer_attribute_poll_timeout_seconds: float = Field(default=600, gt=0)
    listing_model: str = Field(default="gpt-6.1-sol", validation_alias="LISTING_MODEL")
    listing_model_base_url: str = Field(default="", validation_alias="LISTING_MODEL_BASE_URL")
    listing_model_api_key: SecretStr | None = Field(
        default=None,
        validation_alias="LISTING_MODEL_API_KEY",
    )
    listing_model_protocol: Literal["chat_completions", "responses"] = Field(
        default="chat_completions",
        validation_alias="LISTING_MODEL_PROTOCOL",
    )
    listing_model_headers: dict[str, str] = Field(
        default_factory=dict,
        validation_alias="LISTING_MODEL_HEADERS",
    )
    listing_model_fallback_base_url: str = Field(
        default="",
        validation_alias="LISTING_MODEL_FALLBACK_BASE_URL",
    )
    listing_model_fallback_api_key: SecretStr | None = Field(
        default=None,
        validation_alias="LISTING_MODEL_FALLBACK_API_KEY",
    )
    listing_model_fallback_model: str = Field(
        default="", validation_alias="LISTING_MODEL_FALLBACK_MODEL"
    )
    listing_model_fallback_protocol: Literal["chat_completions", "responses"] = Field(
        default="chat_completions", validation_alias="LISTING_MODEL_FALLBACK_PROTOCOL"
    )
    listing_model_fallback_headers: dict[str, str] = Field(
        default_factory=dict, validation_alias="LISTING_MODEL_FALLBACK_HEADERS"
    )
    listing_model_fallback_2_base_url: str = Field(
        default="", validation_alias="LISTING_MODEL_FALLBACK_2_BASE_URL"
    )
    listing_model_fallback_2_api_key: SecretStr | None = Field(
        default=None, validation_alias="LISTING_MODEL_FALLBACK_2_API_KEY"
    )
    listing_model_fallback_2_model: str = Field(
        default="", validation_alias="LISTING_MODEL_FALLBACK_2_MODEL"
    )
    listing_model_fallback_2_protocol: Literal["chat_completions", "responses"] = Field(
        default="chat_completions", validation_alias="LISTING_MODEL_FALLBACK_2_PROTOCOL"
    )
    listing_model_fallback_2_headers: dict[str, str] = Field(
        default_factory=dict, validation_alias="LISTING_MODEL_FALLBACK_2_HEADERS"
    )
    keyword_parser_temperature: float = Field(
        default=0.3,
        validation_alias=AliasChoices("KEYWORD_PARSER_TEMPERATURE"),
    )
    keyword_planner_temperature: float = Field(
        default=0.3,
        validation_alias=AliasChoices("KEYWORD_PLANNER_TEMPERATURE"),
    )
    title_generator_temperature: float = Field(
        default=0.7,
        validation_alias=AliasChoices("TITLE_GENERATOR_TEMPERATURE"),
    )
    title_semantic_reviewer_temperature: float = Field(
        default=0.3,
        validation_alias=AliasChoices("TITLE_SEMANTIC_REVIEWER_TEMPERATURE"),
    )
    title_slot_repair_temperature: float = Field(
        default=0.5,
        validation_alias=AliasChoices("TITLE_SLOT_REPAIR_TEMPERATURE"),
    )
    image_keyword_filter_temperature: float = Field(
        default=0.3,
        validation_alias=AliasChoices("IMAGE_KEYWORD_FILTER_TEMPERATURE"),
    )
    assistant_model_api_key: SecretStr | None = Field(
        default=None,
        validation_alias="OPENAI_API_KEY",
    )
    assistant_model_base_url: str | None = Field(default=None, validation_alias="OPENAI_BASE_URL")
    assistant_model: str = Field(
        default="qwen3.6-plus",
        validation_alias=AliasChoices("ASSISTANT_MODEL"),
    )
    assistant_temperature: float = Field(
        default=0.2,
        validation_alias=AliasChoices("ASSISTANT_TEMPERATURE"),
    )
    model_request_timeout_seconds: float = Field(
        default=360,
        gt=0,
        validation_alias=AliasChoices("MODEL_REQUEST_TIMEOUT_SECONDS"),
    )
    model_retry_max_attempts: int = Field(
        default=3,
        ge=1,
        validation_alias=AliasChoices("MODEL_RETRY_MAX_ATTEMPTS"),
    )
    model_retry_initial_delay_seconds: float = Field(
        default=0.5,
        ge=0,
        validation_alias=AliasChoices("MODEL_RETRY_INITIAL_DELAY_SECONDS"),
    )
    model_retry_max_delay_seconds: float = Field(
        default=8,
        ge=0,
        validation_alias=AliasChoices("MODEL_RETRY_MAX_DELAY_SECONDS"),
    )
    model_retry_backoff_multiplier: float = Field(
        default=2,
        ge=1,
        validation_alias=AliasChoices("MODEL_RETRY_BACKOFF_MULTIPLIER"),
    )
    model_fallback_base_url: str = Field(
        default="https://gpt.wlc-fyj.asia/v1",
        validation_alias=AliasChoices("MODEL_FALLBACK_BASE_URL"),
    )
    model_fallback_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("MODEL_FALLBACK_API_KEY"),
    )
    model_fallback_model: str = Field(
        default="",
        validation_alias=AliasChoices("MODEL_FALLBACK_MODEL"),
    )
    operations_workbook: Path = Path("config/operations.xlsx")

    alibaba_app_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("ALIBABA_APP_KEY", "AUTO_LISTING_ALIBABA_APP_KEY"),
    )
    alibaba_app_secret: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("ALIBABA_APP_SECRET", "AUTO_LISTING_ALIBABA_APP_SECRET"),
    )
    alibaba_access_token: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("ALIBABA_ACCESS_TOKEN", "AUTO_LISTING_ALIBABA_ACCESS_TOKEN"),
    )
    alibaba_refresh_token: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "ALIBABA_REFRESH_TOKEN", "AUTO_LISTING_ALIBABA_REFRESH_TOKEN"
        ),
    )
    alibaba_album_name: str = "1688自动上架"
    alibaba_buyer_protection_fhbz_service_code: str = "ssbxsfh"
    jushuitan_app_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "JUSHUITAN_APP_KEY",
            "AUTO_LISTING_JUSHUITAN_APP_KEY",
        ),
    )
    jushuitan_app_secret: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "JUSHUITAN_APP_SECRET",
            "AUTO_LISTING_JUSHUITAN_APP_SECRET",
        ),
    )
    jushuitan_access_token: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "JUSHUITAN_ACCESS_TOKEN",
            "AUTO_LISTING_JUSHUITAN_ACCESS_TOKEN",
        ),
    )
    jushuitan_base_url: str = Field(
        default="https://openapi.jushuitan.com",
        validation_alias=AliasChoices(
            "JUSHUITAN_BASE_URL",
            "AUTO_LISTING_JUSHUITAN_BASE_URL",
        ),
    )

    @property
    def resolved_output_dir(self) -> Path:
        """返回位于项目根目录内的绝对输出目录。"""
        project_root = self.project_root.resolve()
        candidate = self.output_dir
        if not candidate.is_absolute():
            candidate = project_root / candidate
        if self.resolved_postgres_database:
            candidate /= "listing_agent"
        resolved = candidate.resolve()

        # 输出目录必须位于独立项目内，防止错误配置覆盖旧测试项目或系统文件。
        if not resolved.is_relative_to(project_root):
            raise ValueError("任务输出目录必须位于当前项目根目录内")
        return resolved

    @property
    def resolved_input_dir(self) -> Path:
        """返回位于项目根目录内的绝对工作流输入目录。"""
        project_root = self.project_root.resolve()
        candidate = self.input_dir
        if not candidate.is_absolute():
            candidate = project_root / candidate
        if self.resolved_postgres_database:
            candidate /= "listing_agent"
        resolved = candidate.resolve()
        if not resolved.is_relative_to(project_root):
            raise ValueError("工作流输入目录必须位于当前项目根目录内")
        return resolved

    @property
    def resolved_task_database(self) -> Database:
        """返回 PostgreSQL 数据源或兼容开发模式的 SQLite 路径。"""
        return (
            self.resolved_postgres_database or self.resolved_output_dir / ".state" / "tasks.sqlite3"
        )

    @property
    def resolved_agent_session_database(self) -> Database:
        """返回 PostgreSQL 数据源或兼容开发模式的 Session SQLite 路径。"""
        return (
            self.resolved_postgres_database
            or self.resolved_output_dir / ".state" / "agent_sessions.sqlite3"
        )

    @property
    def resolved_checkpoint_database(self) -> Database:
        """返回 PostgreSQL 数据源或兼容开发模式的 checkpoint SQLite 路径。"""
        return (
            self.resolved_postgres_database
            or self.resolved_output_dir / ".state" / "langgraph_checkpoints.sqlite3"
        )

    @cached_property
    def resolved_postgres_database(self) -> Postgres | None:
        """返回统一的 listing_agent PostgreSQL 连接配置。"""
        dsn = self.database_url.get_secret_value().strip() if self.database_url else ""
        return Postgres(dsn) if dsn else None

    @property
    def resolved_session_asset_dir(self) -> Path:
        """返回 commit 前 Session 素材的独立存储目录。"""
        return self.resolved_output_dir / ".state" / "session_assets"

    @property
    def resolved_operations_workbook(self) -> Path:
        """返回项目根目录内的运营工作簿路径。"""
        project_root = self.project_root.resolve()
        candidate = self.operations_workbook
        if not candidate.is_absolute():
            candidate = project_root / candidate
        resolved = candidate.resolve()
        if not resolved.is_relative_to(project_root):
            raise ValueError("运营工作簿必须位于当前项目根目录内")
        return resolved
