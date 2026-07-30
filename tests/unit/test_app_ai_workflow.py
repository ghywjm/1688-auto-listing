"""验证应用按完整配置装配百炼与 Coze 核心工作流。"""

from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr

from auto_listing.app import (
    build_ai_workflow,
    build_attribute_ai_workflow,
    build_directory_ai_workflow,
    build_draft_assembly_workflow,
)
from auto_listing.config import Settings
from auto_listing.domain.errors import ExternalConfigurationError
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository


def _settings(tmp_path: Path, **values: object) -> Settings:
    """创建不读取本地环境的隔离配置。"""
    return Settings(
        project_root=tmp_path,
        output_dir=Path("output"),
        _env_file=None,
        **values,
    )


def test_build_ai_workflow_returns_none_without_provider_configuration(
    tmp_path: Path,
) -> None:
    """未配置平台时不装配空编排器。"""
    settings = _settings(tmp_path)
    repository = SQLiteTaskRepository(settings.resolved_task_database)

    with httpx.Client() as http_client:
        assert build_ai_workflow(settings, repository, http_client) is None


def test_build_ai_workflow_rejects_partial_bailian_configuration(
    tmp_path: Path,
) -> None:
    """百炼凭证只配置一半时必须拒绝启动。"""
    settings = _settings(
        tmp_path,
        bailian_api_key=SecretStr("key"),
    )
    repository = SQLiteTaskRepository(settings.resolved_task_database)

    with httpx.Client() as http_client:
        with pytest.raises(ExternalConfigurationError, match="百炼"):
            build_ai_workflow(settings, repository, http_client)


def test_build_ai_workflow_enables_bailian_independently(tmp_path: Path) -> None:
    """百炼配置完整时允许独立启用标题能力。"""
    settings = _settings(
        tmp_path,
        bailian_api_key=SecretStr("key"),
        bailian_app_id=SecretStr("app"),
    )
    repository = SQLiteTaskRepository(settings.resolved_task_database)

    with httpx.Client() as http_client:
        workflow = build_ai_workflow(settings, repository, http_client)

    assert workflow is not None
    assert workflow.bailian_client is not None
    assert workflow.coze_client is None


def test_build_directory_ai_workflow_returns_none_without_ai_workflow(
    tmp_path: Path,
) -> None:
    """未启用任何 AI 平台时不应装配无效目录入口。"""
    settings = _settings(tmp_path)

    assert build_directory_ai_workflow(settings, None) is None


def test_build_directory_ai_workflow_uses_resolved_input_root(
    tmp_path: Path,
) -> None:
    """目录适配层必须受配置解析后的项目内输入根目录约束。"""
    settings = _settings(tmp_path, input_dir=Path("workflow-inputs"))
    target = object()

    workflow = build_directory_ai_workflow(settings, target)

    assert workflow is not None
    assert workflow.ai_workflow is target
    assert workflow.input_resolver.root == tmp_path / "workflow-inputs"


def test_build_directory_ai_workflow_wires_attribute_branch(
    tmp_path: Path,
) -> None:
    """属性分支可独立接入同一受限输入目录。"""
    settings = _settings(tmp_path, input_dir=Path("workflow-inputs"))
    attribute_target = object()

    workflow = build_directory_ai_workflow(
        settings,
        None,
        attribute_target,
    )

    assert workflow is not None
    assert workflow.ai_workflow is None
    assert workflow.attribute_ai_workflow is attribute_target
    assert workflow.input_resolver.root == tmp_path / "workflow-inputs"


def test_build_attribute_ai_workflow_returns_none_without_configuration(
    tmp_path: Path,
) -> None:
    """属性百炼应用未配置时不装配空编排器。"""
    settings = _settings(tmp_path)
    repository = SQLiteTaskRepository(settings.resolved_task_database)

    with httpx.Client() as http_client:
        assert build_attribute_ai_workflow(settings, repository, http_client) is None


def test_build_attribute_ai_workflow_rejects_partial_configuration(
    tmp_path: Path,
) -> None:
    """属性应用凭证只配置一半时拒绝启动。"""
    settings = _settings(
        tmp_path,
        bailian_attribute_app_id=SecretStr("attribute-app"),
    )
    repository = SQLiteTaskRepository(settings.resolved_task_database)

    with httpx.Client() as http_client:
        with pytest.raises(ExternalConfigurationError, match="属性"):
            build_attribute_ai_workflow(settings, repository, http_client)


def test_build_attribute_ai_workflow_uses_dedicated_application(
    tmp_path: Path,
) -> None:
    """属性分支必须使用独立 App ID，不复用标题应用。"""
    settings = _settings(
        tmp_path,
        bailian_attribute_api_key=SecretStr("attribute-key"),
        bailian_attribute_app_id=SecretStr("attribute-app"),
        bailian_attribute_prompt="运行属性 V2",
    )
    repository = SQLiteTaskRepository(settings.resolved_task_database)

    with httpx.Client() as http_client:
        workflow = build_attribute_ai_workflow(settings, repository, http_client)

    assert workflow is not None
    assert workflow.prompt == "运行属性 V2"
    assert workflow.gateway.api_key == "attribute-key"
    assert workflow.gateway.app_id == "attribute-app"


def test_build_draft_assembly_requires_all_three_branches(tmp_path: Path) -> None:
    """缺少标题、图片或属性任一分支时不暴露无效汇合入口。"""
    settings = _settings(tmp_path)
    repository = SQLiteTaskRepository(settings.resolved_task_database)

    assert (
        build_draft_assembly_workflow(
            settings,
            repository,
            None,
            None,
            None,
        )
        is None
    )
