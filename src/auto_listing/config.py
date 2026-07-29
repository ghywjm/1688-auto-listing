"""集中读取本地服务、任务目录和外部平台凭证配置。"""

from __future__ import annotations

from pathlib import Path

from pydantic import AliasChoices, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_project_root() -> Path:
    """根据当前源码位置返回独立项目根目录。"""
    return Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """集中管理本地服务、任务目录和外部平台凭证。"""

    model_config = SettingsConfigDict(
        env_prefix="AUTO_LISTING_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    project_root: Path = Field(default_factory=_default_project_root)
    output_dir: Path = Path("output")
    input_dir: Path = Path("inputs")
    host: str = "127.0.0.1"
    port: int = Field(default=4060, ge=1, le=65535)
    api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("AUTO_LISTING_API_KEY"),
    )
    max_request_body_bytes: int = Field(default=2 * 1024 * 1024, ge=1, le=20 * 1024 * 1024)
    task_active_retention_days: int = Field(default=7, ge=1, le=365)
    task_published_retention_days: int = Field(default=30, ge=1, le=3650)
    task_rejected_retention_days: int = Field(default=14, ge=1, le=3650)
    attribute_workflow_url: str = ""
    attribute_workflow_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "ATTRIBUTE_WORKFLOW_API_KEY",
            "AUTO_LISTING_ATTRIBUTE_WORKFLOW_API_KEY",
        ),
    )
    bailian_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "BAILIAN_API_KEY",
            "AUTO_LISTING_BAILIAN_API_KEY",
        ),
    )
    bailian_app_id: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "BAILIAN_APP_ID",
            "AUTO_LISTING_BAILIAN_APP_ID",
        ),
    )
    bailian_prompt: str = "根据我输入参数生成标题"
    bailian_attribute_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "BAILIAN_ATTRIBUTE_API_KEY",
            "AUTO_LISTING_BAILIAN_ATTRIBUTE_API_KEY",
        ),
    )
    bailian_attribute_app_id: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "BAILIAN_ATTRIBUTE_APP_ID",
            "AUTO_LISTING_BAILIAN_ATTRIBUTE_APP_ID",
        ),
    )
    bailian_attribute_prompt: str = "执行商品属性工作流"
    operations_workbook: Path = Path("config/operations.xlsx")
    coze_access_token: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "COZE_ACCESS_TOKEN",
            "AUTO_LISTING_COZE_ACCESS_TOKEN",
        ),
    )
    coze_workflow_id: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "COZE_WORKFLOW_ID",
            "AUTO_LISTING_COZE_WORKFLOW_ID",
        ),
    )
    coze_base_url: str = "https://api.coze.cn"
    coze_bot_id: str = ""
    coze_app_id: str = ""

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
    alibaba_album_name: str = "1688自动上架"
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
        resolved = candidate.resolve()
        if not resolved.is_relative_to(project_root):
            raise ValueError("工作流输入目录必须位于当前项目根目录内")
        return resolved

    @property
    def resolved_task_database(self) -> Path:
        """返回新流水线独立于任务产物目录的 SQLite 路径。"""
        return self.resolved_output_dir / ".state" / "tasks.sqlite3"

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
