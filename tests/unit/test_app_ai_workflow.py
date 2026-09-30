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
    load_attribute_capability_result,
    load_or_assemble_draft,
    load_title_capability_result,
    wait_for_resumed_attribute,
)
from auto_listing.config import Settings
from auto_listing.domain.ai_workflows import RemoteRunResult, RemoteRunStatus
from auto_listing.domain.attribute_workflows import AttributeWorkflowOutputV2
from auto_listing.domain.errors import ExternalConfigurationError
from auto_listing.domain.task import TaskState
from auto_listing.domain.title_capability import ExecutionStatus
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

    with httpx.Client(trust_env=False) as http_client:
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

    with httpx.Client(trust_env=False) as http_client:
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

    with httpx.Client(trust_env=False) as http_client:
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


def test_build_attribute_ai_workflow_keeps_local_entry_without_bailian_configuration(
    tmp_path: Path,
) -> None:
    """缺少百炼配置仍装配本地能力；执行时报告具体缺失依赖。"""
    settings = _settings(tmp_path)
    repository = SQLiteTaskRepository(settings.resolved_task_database)

    with httpx.Client(trust_env=False) as http_client:
        workflow = build_attribute_ai_workflow(settings, repository, http_client)
        assert workflow.gateway.dependencies.peer_collector is None
        workflow.gateway.close()


def test_build_attribute_ai_workflow_rejects_partial_configuration(
    tmp_path: Path,
) -> None:
    """同行独立服务只配置一半时给出明确配置错误。"""
    settings = _settings(
        tmp_path,
        peer_attribute_base_url="http://peer.test",
    )
    repository = SQLiteTaskRepository(settings.resolved_task_database)

    with httpx.Client(trust_env=False) as http_client:
        with pytest.raises(ExternalConfigurationError, match="属性"):
            build_attribute_ai_workflow(settings, repository, http_client)


def test_build_attribute_ai_workflow_replaces_bailian_with_local_gateway(
    tmp_path: Path,
) -> None:
    """即使保留旧百炼凭证，新属性提交也只走本地图。"""
    settings = _settings(
        tmp_path,
        bailian_attribute_api_key=SecretStr("attribute-key"),
        bailian_attribute_app_id=SecretStr("attribute-app"),
        bailian_attribute_prompt="运行属性 V2",
    )
    repository = SQLiteTaskRepository(settings.resolved_task_database)

    with httpx.Client(trust_env=False) as http_client:
        workflow = build_attribute_ai_workflow(settings, repository, http_client)

    assert workflow is not None
    from auto_listing.adapters.local_attribute_gateway import LocalAttributeGateway
    assert workflow.prompt == ""
    assert isinstance(workflow.gateway, LocalAttributeGateway)
    workflow.gateway.close()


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


def test_agent_title_reader_uses_persisted_normalized_result() -> None:
    """主 Agent 应读取当前任务的正式标题产物并重新执行发布门禁。"""
    title = "贝雷帽女秋冬毛呢百搭显脸小复古文艺气质英伦风圆脸大头围画家帽"

    class Workflow:
        def has_title_result(self, task_id):
            assert task_id == "TASK-1"
            return True

        def load_title_result(self, task_id):
            from auto_listing.domain.ai_workflows import TitleResult

            return TitleResult(raw_text=title, candidates=[title])

    result = load_title_capability_result(Workflow(), "TASK-1")

    assert result.publishable is True
    assert result.selected_title == title
    assert result.evidence_artifact == "TASK-1/title/normalized.json"


def test_agent_attribute_reader_preserves_complete_v2_output() -> None:
    """主 Agent 的属性能力结果必须携带已落盘的完整 V2 产物。"""
    fixture = Path("tests/fixtures/attribute_workflow_output_v2.json")
    output = AttributeWorkflowOutputV2.model_validate_json(fixture.read_text(encoding="utf-8"))

    class Workflow:
        def has_result(self, task_id):
            assert task_id == "TASK-1"
            return True

        def load_result(self, task_id):
            return output

    result = load_attribute_capability_result(Workflow(), "TASK-1")

    assert result.publishable is True
    assert result.output == output
    assert result.selected_attributes == {
        key: value.value for key, value in output.cat_prop.items() if value.value is not None
    }
    assert result.schema_hash == output.workflow_schema_fingerprint


def test_agent_attribute_reader_exposes_browser_human_wait() -> None:
    class Workflow:
        def has_result(self, task_id):
            return False

        def pending_human_interaction(self, task_id):
            assert task_id == "TASK-1"
            return {"peer_task_id": "browser-task-1", "message": "请完成浏览器登录"}

    result = load_attribute_capability_result(Workflow(), "TASK-1")
    assert result.execution_status is ExecutionStatus.WAITING_USER
    assert result.stop_reason == "WAITING_FOR_HUMAN"
    assert result.peer_task_id == "browser-task-1"


@pytest.mark.asyncio
async def test_human_resume_waits_for_attribute_before_main_graph() -> None:
    class Workflow:
        def __init__(self):
            self.statuses = iter((RemoteRunStatus.RUNNING, RemoteRunStatus.COMPLETED))
            self.calls = []

        def refresh(self, task_id):
            self.calls.append(task_id)
            return RemoteRunResult(remote_id="attribute-run", status=next(self.statuses),
                                   raw_response={})

    workflow = Workflow()
    result = await wait_for_resumed_attribute(workflow, "TASK-1", 0)
    assert result.status is RemoteRunStatus.COMPLETED
    assert workflow.calls == ["TASK-1", "TASK-1"]


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [RemoteRunStatus.WAITING_USER, RemoteRunStatus.FAILED])
async def test_human_resume_exposes_new_wait_or_failure(status) -> None:
    class Workflow:
        def refresh(self, task_id):
            return RemoteRunResult(remote_id="attribute-run", status=status,
                                   raw_response={}, error_message="采集失败")

    if status is RemoteRunStatus.FAILED:
        with pytest.raises(RuntimeError, match="采集失败"):
            await wait_for_resumed_attribute(Workflow(), "TASK-1", 0)
    else:
        assert (await wait_for_resumed_attribute(Workflow(), "TASK-1", 0)).status is status


def test_agent_draft_reader_reuses_ready_for_publish_draft() -> None:
    """已准备好 Payload 的任务必须复用草稿，不能重新触发汇合副作用。"""
    from types import SimpleNamespace

    expected = object()
    calls = {"load": 0, "assemble": 0}

    class Tasks:
        def load(self, task_id):
            return SimpleNamespace(state=TaskState.READY_FOR_PUBLISH)

    class Drafts:
        def load(self, task_id):
            calls["load"] += 1
            return expected

    class Assembly:
        def assemble(self, task_id):
            calls["assemble"] += 1
            return object()

    result = load_or_assemble_draft(Tasks(), Drafts(), Assembly(), "TASK-1")

    assert result is expected
    assert calls == {"load": 1, "assemble": 0}


def test_agent_draft_reader_reuses_draft_while_assets_are_preparing() -> None:
    """视频或图片准备失败后恢复时必须复用已锁定草稿。"""
    from types import SimpleNamespace

    expected = object()
    calls = {"load": 0, "assemble": 0}

    class Tasks:
        """说明 Tasks 的职责。"""
        def load(self, task_id):
            """说明 load 的职责。"""
            return SimpleNamespace(state=TaskState.ASSET_PREPARING)

    class Drafts:
        """说明 Drafts 的职责。"""
        def load(self, task_id):
            """说明 load 的职责。"""
            calls["load"] += 1
            return expected

    class Assembly:
        """说明 Assembly 的职责。"""
        def assemble(self, task_id):
            """说明 assemble 的职责。"""
            calls["assemble"] += 1
            return object()

    result = load_or_assemble_draft(Tasks(), Drafts(), Assembly(), "TASK-1")

    assert result is expected
    assert calls == {"load": 1, "assemble": 0}
