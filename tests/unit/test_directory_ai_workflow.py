"""验证目录输入编排只负责解析、转换并委托现有 AI 工作流。"""

from collections.abc import Callable
from pathlib import Path

import pytest
from PIL import Image

from auto_listing.domain.ai_workflows import (
    ImageWorkflowInput,
    RemoteRunResult,
    RemoteRunStatus,
    TitleWorkflowInput,
)
from auto_listing.domain.directory_workflows import (
    DirectoryInputManifest,
    DirectoryImageWorkflowInput,
    DirectoryTitleWorkflowInput,
)
from auto_listing.domain.errors import WorkflowInputError
from auto_listing.orchestration.directory_ai_workflow import DirectoryAiWorkflow


class FakeAiWorkflow:
    """记录目录编排器委托的远程输入和审计快照。"""

    def __init__(self) -> None:
        """初始化两类提交记录和稳定排队结果。"""
        self.title_calls: list[
            tuple[
                str,
                TitleWorkflowInput,
                DirectoryTitleWorkflowInput,
                DirectoryInputManifest,
            ]
        ] = []
        self.image_calls: list[
            tuple[
                str,
                ImageWorkflowInput,
                DirectoryImageWorkflowInput,
                DirectoryInputManifest,
            ]
        ] = []
        self.result = RemoteRunResult(
            remote_id="remote-1",
            status=RemoteRunStatus.QUEUED,
            raw_response={"status": "queued"},
        )

    def submit_title_deferred(
        self,
        task_id: str,
        input_snapshot: DirectoryTitleWorkflowInput,
        prepare: Callable[[], tuple[TitleWorkflowInput, DirectoryInputManifest]],
    ) -> RemoteRunResult:
        """按需构建并记录标题远程输入及其审计清单。"""
        value, manifest = prepare()
        self.title_calls.append((task_id, value, input_snapshot, manifest))
        return self.result

    def submit_images_deferred(
        self,
        task_id: str,
        input_snapshot: DirectoryImageWorkflowInput,
        prepare: Callable[[], tuple[ImageWorkflowInput, DirectoryInputManifest]],
    ) -> RemoteRunResult:
        """按需构建并记录图片远程输入及其审计清单。"""
        value, manifest = prepare()
        self.image_calls.append((task_id, value, input_snapshot, manifest))
        return self.result


def _write_png(path: Path) -> Path:
    """创建一个可被 Pillow 验证的最小图片。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (2, 2), "white").save(path)
    return path


def _write_valid_image_tree(root: Path) -> None:
    """创建标题和 Coze 都可使用的完整输入目录。"""
    _write_png(root / "main" / "main.png")
    _write_png(root / "detail_image" / "detail.png")
    _write_png(root / "comimage" / "common.png")
    _write_png(root / "sku" / "sku.png")
    _write_png(root / "moban" / "template.png")


def test_submit_title_encodes_main_images_and_uses_request_snapshot(
    tmp_path: Path,
) -> None:
    """标题目录提交应内存编码主图并保存逻辑目录快照。"""
    input_root = tmp_path / "inputs"
    _write_valid_image_tree(input_root / "product")
    target = FakeAiWorkflow()
    request = DirectoryTitleWorkflowInput(
        input_ref="product",
        product_info="保温杯",
        task_type="generate",
    )

    result = DirectoryAiWorkflow(target, input_root).submit_title("JOB-1", request)

    assert result.remote_id == "remote-1"
    task_id, remote, snapshot, manifest = target.title_calls[0]
    assert task_id == "JOB-1"
    assert remote.image_url[0].startswith("data:image/png;base64,")
    assert remote.product_info == "保温杯"
    assert snapshot == request
    assert [item.relative_path for item in manifest.files] == ["main/main.png"]


def test_submit_images_discovers_directories_and_uses_request_snapshot(
    tmp_path: Path,
) -> None:
    """图片目录提交应扫描全部分类并委托既有 Coze 输入。"""
    input_root = tmp_path / "inputs"
    product_root = input_root / "product"
    _write_valid_image_tree(product_root)
    target = FakeAiWorkflow()
    request = DirectoryImageWorkflowInput(
        input_ref="product",
        category="杯子",
        Product_Name="保温杯",
        filename="cup-1",
    )

    result = DirectoryAiWorkflow(target, input_root).submit_images("JOB-1", request)

    assert result.remote_id == "remote-1"
    task_id, remote, snapshot, manifest = target.image_calls[0]
    assert task_id == "JOB-1"
    assert remote.main_image == [str(product_root / "main" / "main.png")]
    assert remote.detail_image == [str(product_root / "detail_image" / "detail.png")]
    assert remote.comimage == [str(product_root / "comimage" / "common.png")]
    assert remote.sku_info == [str(product_root / "sku" / "sku.png")]
    assert remote.moban == str(product_root / "moban" / "template.png")
    assert snapshot == request
    assert [item.relative_path for item in manifest.files] == [
        "main/main.png",
        "detail_image/detail.png",
        "comimage/common.png",
        "sku/sku.png",
        "moban/template.png",
    ]


def test_directory_workflow_rejects_escaping_input_ref(tmp_path: Path) -> None:
    """非法目录引用必须在调用底层 AI 工作流前失败。"""
    target = FakeAiWorkflow()
    request = DirectoryTitleWorkflowInput(
        input_ref="../escape",
        product_info="保温杯",
        task_type="generate",
    )

    with pytest.raises(WorkflowInputError, match="输入目录引用"):
        DirectoryAiWorkflow(target, tmp_path / "inputs").submit_title("JOB-1", request)

    assert target.title_calls == []
