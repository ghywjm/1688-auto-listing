"""测试图片优化工作流的集成逻辑。"""

from unittest.mock import MagicMock, patch

import pytest

from auto_listing.domain.ai_workflows import RemoteRunResult, RemoteRunStatus
from auto_listing.domain.draft import (
    DraftCategory,
    DraftImages,
    ImageOptimizationTarget,
    ProductDraft,
    create_product_draft,
)
from auto_listing.domain.errors import ExternalWorkflowError
from auto_listing.orchestration.image_optimization_workflow import ImageOptimizationWorkflow
from auto_listing.services.image_optimization_service import ImageOptimizationService
from auto_listing.storage.draft_store import DraftStore
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository


@pytest.fixture
def mock_coze_client():
    """创建模拟的 Coze 客户端。"""
    client = MagicMock()
    return client


@pytest.fixture
def workflow(tmp_path, mock_coze_client):
    """创建图片优化工作流实例。"""
    # 创建临时数据库和输出目录
    db_path = tmp_path / "test.db"
    output_dir = tmp_path / "output"
    output_dir.mkdir()

    task_repo = SQLiteTaskRepository(db_path)
    draft_store = DraftStore(output_dir)
    service = ImageOptimizationService()

    return ImageOptimizationWorkflow(
        task_repo,
        draft_store,
        service,
        coze_client=mock_coze_client,
        coze_workflow_id="test-workflow-id",
        output_dir=output_dir,
        poll_interval=0.1,  # 快速轮询用于测试
        max_poll_time=5,
    )


@pytest.fixture
def setup_task_and_draft(workflow, tmp_path):
    """创建测试任务和草稿。"""
    job_id = "TEST-IMG-OPT-001"

    # 创建任务
    from auto_listing.domain.task import TaskState
    task = workflow._task_repository.create(job_id)

    # 创建草稿
    category = DraftCategory(
        category_id=123456,
        name="测试类目",
        scene="cbu",
        schema_hash="a" * 64,
    )
    draft = create_product_draft(job_id, category)
    draft = draft.model_copy(
        update={
            "images": DraftImages(
                main_images=["https://original-main1.jpg", "https://original-main2.jpg"],
                detail_images=["https://original-detail1.jpg"],
                sku_images=["https://original-sku1.jpg"],
            )
        }
    )

    # 直接写入文件（绕过乐观锁检查）
    import json
    draft_dir = tmp_path / "output" / job_id
    draft_dir.mkdir(parents=True, exist_ok=True)
    draft_file = draft_dir / "draft.json"
    draft_file.write_text(draft.model_dump_json(indent=2))

    return job_id, draft


def test_submit_optimization_with_coze_success(workflow, setup_task_and_draft, mock_coze_client):
    """成功提交优化请求并调用 Coze 工作流。"""
    job_id, original_draft = setup_task_and_draft

    # 模拟 Coze 提交成功
    mock_coze_client.submit.return_value = RemoteRunResult(
        remote_id="execute-123",
        status=RemoteRunStatus.QUEUED,
        raw_response={},
    )

    # 模拟 Coze 轮询成功
    mock_coze_client.retrieve.return_value = RemoteRunResult(
        remote_id="execute-123",
        status=RemoteRunStatus.COMPLETED,
        raw_response={
            "data": {
                "image_urls1": [
                    "https://new-main2.jpg",
                    "https://new-detail1.jpg",
                ]
            }
        },
    )

    # 模拟上传参数
    mock_coze_client.upload_parameters.side_effect = lambda x: x

    # 提交优化请求
    targets = [
        ImageOptimizationTarget(
            slot="主图2",
            reason_tags=["背景杂乱"],
            reason_text="背景太暗",
            reference_images=["ref1.jpg"],
        ),
        ImageOptimizationTarget(
            slot="详情图1",
            reason_tags=["细节模糊"],
            reason_text="",
            reference_images=[],
        ),
    ]

    updated_draft = workflow.submit_optimization(job_id, targets)

    # 验证 Coze 客户端调用
    assert mock_coze_client.submit.called
    assert mock_coze_client.retrieve.called

    # 验证图片已回填
    assert updated_draft.images.main_images[1] == "https://new-main2.jpg"
    assert updated_draft.images.detail_images[0] == "https://new-detail1.jpg"

    # 验证其他图片未变
    assert updated_draft.images.main_images[0] == "https://original-main1.jpg"
    assert updated_draft.images.sku_images[0] == "https://original-sku1.jpg"

    # 验证审核状态
    assert updated_draft.image_review is not None
    assert updated_draft.image_review.status == "optimizing"


def test_submit_optimization_coze_timeout(workflow, setup_task_and_draft, mock_coze_client):
    """Coze 工作流超时应抛出异常。"""
    job_id, _ = setup_task_and_draft

    # 模拟 Coze 提交成功
    mock_coze_client.submit.return_value = RemoteRunResult(
        remote_id="execute-123",
        status=RemoteRunStatus.QUEUED,
        raw_response={},
    )

    # 模拟 Coze 一直处于运行中
    mock_coze_client.retrieve.return_value = RemoteRunResult(
        remote_id="execute-123",
        status=RemoteRunStatus.RUNNING,
        raw_response={},
    )

    mock_coze_client.upload_parameters.side_effect = lambda x: x

    targets = [
        ImageOptimizationTarget(
            slot="主图1",
            reason_tags=["测试"],
            reason_text="",
            reference_images=[],
        ),
    ]

    # 应该抛出超时异常
    with pytest.raises(ExternalWorkflowError, match="超时"):
        workflow.submit_optimization(job_id, targets)


def test_submit_optimization_coze_failed(workflow, setup_task_and_draft, mock_coze_client):
    """Coze 工作流执行失败应抛出异常。"""
    job_id, _ = setup_task_and_draft

    # 模拟 Coze 提交成功
    mock_coze_client.submit.return_value = RemoteRunResult(
        remote_id="execute-123",
        status=RemoteRunStatus.QUEUED,
        raw_response={},
    )

    # 模拟 Coze 执行失败
    mock_coze_client.retrieve.return_value = RemoteRunResult(
        remote_id="execute-123",
        status=RemoteRunStatus.FAILED,
        raw_response={"error": "工作流内部错误"},
    )

    mock_coze_client.upload_parameters.side_effect = lambda x: x

    targets = [
        ImageOptimizationTarget(
            slot="主图1",
            reason_tags=["测试"],
            reason_text="",
            reference_images=[],
        ),
    ]

    # 应该抛出失败异常
    with pytest.raises(ExternalWorkflowError, match="执行失败"):
        workflow.submit_optimization(job_id, targets)


def test_submit_optimization_without_coze(workflow, setup_task_and_draft):
    """没有配置 Coze 客户端时只标记状态不调用工作流。"""
    job_id, _ = setup_task_and_draft

    # 移除 Coze 客户端
    workflow._coze_client = None

    targets = [
        ImageOptimizationTarget(
            slot="主图1",
            reason_tags=["测试"],
            reason_text="",
            reference_images=[],
        ),
    ]

    updated_draft = workflow.submit_optimization(job_id, targets)

    # 验证只标记了状态，图片未变化
    assert updated_draft.image_review is not None
    assert updated_draft.image_review.status == "optimizing"
    assert updated_draft.images.main_images[0] == "https://original-main1.jpg"


def test_parse_optimization_result_success(workflow):
    """解析 Coze 返回结果成功。"""
    raw_response = {
        "data": {
            "image_urls1": [
                "https://new-url-1.jpg",
                "https://new-url-2.jpg",
            ]
        }
    }

    result = workflow._parse_optimization_result(raw_response)

    assert len(result) == 2
    assert result[0] == "https://new-url-1.jpg"
    assert result[1] == "https://new-url-2.jpg"


def test_parse_optimization_result_missing_data(workflow):
    """解析缺少 data 字段的响应应抛出异常。"""
    raw_response = {}

    with pytest.raises(ExternalWorkflowError, match="缺少 data 字段"):
        workflow._parse_optimization_result(raw_response)


def test_parse_optimization_result_missing_image_urls1(workflow):
    """解析缺少 image_urls1 字段的响应应抛出异常。"""
    raw_response = {"data": {}}

    with pytest.raises(ExternalWorkflowError, match="缺少 image_urls1 字段"):
        workflow._parse_optimization_result(raw_response)


def test_parse_optimization_result_empty_list(workflow):
    """解析空的 image_urls1 应抛出异常。"""
    raw_response = {"data": {"image_urls1": []}}

    with pytest.raises(ExternalWorkflowError, match="image_urls1 为空"):
        workflow._parse_optimization_result(raw_response)
