"""验证属性工作流通过新任务状态机组装内部草稿。"""

from pathlib import Path

import pytest

from auto_listing.application.contracts import (
    AttributeWorkflowInputV1,
    AttributeWorkflowOutputV1,
    CategoryContextV1,
    ImageResultV1,
    ProductContextV1,
)
from auto_listing.domain.errors import ExternalWorkflowError
from auto_listing.domain.ai_workflows import ImageGroups, TitleResult
from auto_listing.domain.marketplace import NormalizedSchema, SchemaOption, SchemaProperty
from auto_listing.domain.task import TaskState
from auto_listing.orchestration.attribute_pipeline_service import AttributePipelineService
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.draft_store import DraftStore
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository


def _workflow_input(task_id: str = "TASK-1") -> AttributeWorkflowInputV1:
    """构造可由属性工作流完整解析的最小输入。"""
    schema = NormalizedSchema(
        category_id=1829,
        scene="popular",
        context_path="/popular",
        active_component_ids=[],
        components=[],
        item_properties=[
            SchemaProperty(
                name="p-1",
                property_id=1,
                label="功能",
                ui_type="select",
                field_type="enum",
                prop_type="normal",
                required=True,
                options=[SchemaOption(value=10, text="遮阳")],
            )
        ],
        sale_properties=[],
        schema_hash="A" * 64,
    )
    return AttributeWorkflowInputV1(
        job_id=task_id,
        category=CategoryContextV1(category_id=1829, name="成人帽", scene="popular"),
        schema_hash="A" * 64,
        schema=schema,
        product_context=ProductContextV1(product_name="遮阳帽"),
        image_result=ImageResultV1(
            image_urls=["https://example.com/main.png"],
            image_labels=["主图1"],
        ),
    )


class FakeAttributeGateway:
    """返回固定属性结果并记录输入。"""

    def __init__(self) -> None:
        """初始化调用记录。"""
        self.calls: list[AttributeWorkflowInputV1] = []

    def execute(self, value: AttributeWorkflowInputV1) -> AttributeWorkflowOutputV1:
        """返回符合当前 Schema 的普通属性。"""
        self.calls.append(value)
        return AttributeWorkflowOutputV1(
            schema_hash=value.schema_hash,
            cat_prop={"功能": "遮阳"},
        )


class FailingAttributeGateway:
    """模拟可安全重试的属性工作流失败。"""

    def execute(self, value: AttributeWorkflowInputV1) -> AttributeWorkflowOutputV1:
        """抛出明确的外部工作流错误。"""
        raise ExternalWorkflowError("属性工作流暂时不可用")


def _service(
    tmp_path: Path,
    gateway: FakeAttributeGateway | FailingAttributeGateway,
) -> tuple[AttributePipelineService, SQLiteTaskRepository]:
    """装配使用真实 SQLite 和文件存储的属性流水线。"""
    repository = SQLiteTaskRepository(tmp_path / ".state/tasks.sqlite3")
    repository.create("TASK-1")
    return (
        AttributePipelineService(
            repository,
            DraftStore(tmp_path),
            ArtifactStore(tmp_path),
            gateway,
        ),
        repository,
    )


def test_attribute_pipeline_advances_to_draft_ready_without_waiting_for_edit(
    tmp_path: Path,
) -> None:
    """严格工作流结果应直接生成草稿并完整记录状态事件。"""
    gateway = FakeAttributeGateway()
    service, repository = _service(tmp_path, gateway)

    draft = service.run("TASK-1", _workflow_input())

    assert draft.attributes["p-1"].value == 10
    assert repository.load("TASK-1").state is TaskState.DRAFT_READY
    assert [event.to_state for event in repository.list_state_events("TASK-1")] == [
        TaskState.CREATED,
        TaskState.CONTEXT_READY,
        TaskState.WORKFLOWS_RUNNING,
        TaskState.RESULTS_READY,
        TaskState.DRAFT_READY,
    ]
    assert len(gateway.calls) == 1


def test_attribute_pipeline_keeps_retryable_state_and_error_on_gateway_failure(
    tmp_path: Path,
) -> None:
    """远程失败不能伪造结果，任务保留在运行态供同输入重试。"""
    service, repository = _service(tmp_path, FailingAttributeGateway())

    with pytest.raises(ExternalWorkflowError, match="暂时不可用"):
        service.run("TASK-1", _workflow_input())

    task = repository.load("TASK-1")
    assert task.state is TaskState.WORKFLOWS_RUNNING
    # 错误消息现在包含重试信息
    assert "属性工作流失败" in task.last_error
    assert "属性工作流暂时不可用" in task.last_error
    assert "3/3" in task.last_error  # 验证显示了重试次数


def test_attribute_pipeline_returns_existing_draft_without_recalling_gateway(
    tmp_path: Path,
) -> None:
    """任务已到草稿就绪时重复请求必须幂等返回，不能再次调用外部工作流。"""
    gateway = FakeAttributeGateway()
    service, _ = _service(tmp_path, gateway)
    first = service.run("TASK-1", _workflow_input())

    second = service.run("TASK-1", _workflow_input())

    assert second == first
    assert len(gateway.calls) == 1


class FakeAiResultReader:
    """返回已经完成的标题候选和 Coze 图片分组。"""

    title_enabled = True
    images_enabled = True

    def has_title_result(self, job_id: str) -> bool:
        """表示标题结果已经完成。"""
        return True

    def has_image_groups(self, job_id: str) -> bool:
        """表示图片结果已经完成。"""
        return True

    def load_title_result(self, job_id: str) -> TitleResult:
        """返回固定标题候选。"""
        return TitleResult(raw_text="生成标题", candidates=["生成标题"])

    def load_image_groups(self, job_id: str) -> ImageGroups:
        """返回固定图片分组。"""
        return ImageGroups(
            image_urls=[
                "https://example.com/generated-main.jpg",
                "https://example.com/generated-detail.jpg",
            ],
            image_urls_id=["1", "1", "0"],
            main_images=["https://example.com/generated-main.jpg"],
            detail_images=["https://example.com/generated-detail.jpg"],
            sku_images=[],
        )


def test_attribute_pipeline_uses_completed_title_and_image_workflows(
    tmp_path: Path,
) -> None:
    """AI 核心结果必须进入草稿，不能继续退化为商品名和占位图片。"""
    gateway = FakeAttributeGateway()
    repository = SQLiteTaskRepository(tmp_path / ".state/tasks.sqlite3")
    repository.create("TASK-1")
    service = AttributePipelineService(
        repository,
        DraftStore(tmp_path),
        ArtifactStore(tmp_path),
        gateway,
        ai_result_reader=FakeAiResultReader(),
    )

    draft = service.run("TASK-1", _workflow_input())

    assert draft.title_candidates == ["生成标题"]
    assert draft.selected_title == "生成标题"
    assert draft.images.main_images == ["https://example.com/generated-main.jpg"]
    assert draft.images.detail_images == ["https://example.com/generated-detail.jpg"]
