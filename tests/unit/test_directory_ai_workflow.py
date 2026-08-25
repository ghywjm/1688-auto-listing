"""验证目录输入编排只负责解析、转换并委托现有 AI 工作流。"""

import hashlib
import json
from collections.abc import Callable
from pathlib import Path

import pytest
from PIL import Image
from pydantic import ValidationError

from auto_listing.domain.ai_workflows import (
    ImageWorkflowInput,
    RemoteRunResult,
    RemoteRunStatus,
    TitleWorkflowInput,
)
from auto_listing.domain.attribute_workflows import AttributeWorkflowTaskInputV2
from auto_listing.domain.directory_workflows import (
    DirectoryAttributeWorkflowInput,
    DirectoryInputFile,
    DirectoryInputManifest,
    DirectoryImageWorkflowInput,
    DirectoryTitleWorkflowInput,
    DirectoryWorkflowReference,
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
        self.title_retry_calls: list[
            tuple[
                str,
                RemoteRunResult,
                TitleWorkflowInput,
                DirectoryTitleWorkflowInput,
                DirectoryInputManifest,
            ]
        ] = []
        self.title_input_snapshot: object | None = None
        self.image_calls: list[
            tuple[
                str,
                ImageWorkflowInput,
                DirectoryImageWorkflowInput,
                DirectoryInputManifest,
            ]
        ] = []
        self.image_content_hashes: list[list[str]] = []
        self.attribute_calls: list[
            tuple[
                str,
                AttributeWorkflowTaskInputV2,
                dict[str, object],
                DirectoryInputManifest,
            ]
        ] = []
        self.attribute_retry_calls: list[
            tuple[
                str,
                RemoteRunResult,
                AttributeWorkflowTaskInputV2,
                dict[str, object],
                DirectoryInputManifest,
            ]
        ] = []
        self.attribute_input_snapshot: object | None = None
        self.fail_image_submission = False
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
        paths = [
            *(Path(item) for item in value.main_image),
            Path(value.moban),
        ]
        self.image_content_hashes.append(
            [hashlib.sha256(path.read_bytes()).hexdigest() for path in paths]
        )
        self.image_calls.append((task_id, value, input_snapshot, manifest))
        if self.fail_image_submission:
            raise RuntimeError("模拟 Coze 上传失败")
        return self.result

    def load_title_input_snapshot(self, task_id: str) -> object:
        """返回测试预置的持久化标题目录快照。"""
        assert self.title_input_snapshot is not None
        return self.title_input_snapshot

    def retry_title_deferred(
        self,
        task_id: str,
        failed: RemoteRunResult,
        input_snapshot: DirectoryTitleWorkflowInput,
        prepare: Callable[[], tuple[TitleWorkflowInput, DirectoryInputManifest]],
    ) -> RemoteRunResult:
        """按需重建并记录标题重试入参。"""
        value, manifest = prepare()
        self.title_retry_calls.append(
            (task_id, failed, value, input_snapshot, manifest)
        )
        return self.result

    def submit_prepared(
        self,
        task_id: str,
        value: AttributeWorkflowTaskInputV2,
        biz_params: dict[str, object],
        manifest: DirectoryInputManifest,
    ) -> RemoteRunResult:
        """记录属性远程参数和共用主图清单。"""
        self.attribute_calls.append((task_id, value, biz_params, manifest))
        return self.result

    def load_input_snapshot(self, task_id: str) -> object:
        """返回测试预置的属性 V2 输入快照。"""
        assert self.attribute_input_snapshot is not None
        return self.attribute_input_snapshot

    def retry_prepared(
        self,
        task_id: str,
        failed: RemoteRunResult,
        value: AttributeWorkflowTaskInputV2,
        biz_params: dict[str, object],
        manifest: DirectoryInputManifest,
    ) -> RemoteRunResult:
        """记录目录层重新构造的属性远程参数。"""
        self.attribute_retry_calls.append(
            (task_id, failed, value, biz_params, manifest)
        )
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


def _write_workflow_file(root: Path) -> None:
    """写入不含任何图片路径的完整工作流参数文件。"""
    (root / "workflow.json").write_text(
        json.dumps(
            {
                "title": {
                    "product_info": "保温杯",
                    "max_results": 10,
                    "top_k": 10,
                    "candidate_count": 5,
                },
                "images": {
                    "Product_Name": "保温杯",
                },
                "shuxing": {
                    "product_name": "按动橡皮擦",
                    "lieu": "橡皮擦",
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


@pytest.mark.parametrize(
    "relative_path",
    [
        "",
        ".",
        "../secret.png",
        "main/../../secret.png",
        "/tmp/secret.png",
        r"C:\secret.png",
    ],
)
def test_directory_input_file_rejects_nonportable_relative_paths(
    relative_path: str,
) -> None:
    """审计清单模型自身必须拒绝绝对、跳级和平台相关路径。"""
    with pytest.raises(ValidationError):
        DirectoryInputFile(
            relative_path=relative_path,
            size_bytes=1,
            media_type="image/png",
            sha256="a" * 64,
        )


def test_submit_title_encodes_main_images_and_uses_request_snapshot(
    tmp_path: Path,
) -> None:
    """标题目录提交应内存编码主图并保存逻辑目录快照。"""
    input_root = tmp_path / "inputs"
    product_root = input_root / "product"
    _write_valid_image_tree(product_root)
    _write_workflow_file(product_root)
    target = FakeAiWorkflow()
    request = DirectoryWorkflowReference(input_ref="product")

    result = DirectoryAiWorkflow(target, input_root).submit_title("JOB-1", request)

    assert result.remote_id == "remote-1"
    task_id, remote, snapshot, manifest = target.title_calls[0]
    assert task_id == "JOB-1"
    assert remote.image_url[0].startswith("data:image/png;base64,")
    assert remote.product_info == "保温杯"
    assert remote.task_type == ""
    assert remote.top_k == 10
    assert remote.candidate_count == 5
    assert snapshot.input_ref == request.input_ref
    assert snapshot.product_info == "保温杯"
    assert [item.relative_path for item in manifest.files] == ["main/main.png"]


def test_retry_title_rebuilds_remote_input_from_persisted_directory_snapshot(
    tmp_path: Path,
) -> None:
    """目录重试必须从 input_ref 重新读取图片，不能把目录快照当远程入参。"""
    input_root = tmp_path / "inputs"
    product_root = input_root / "product"
    _write_valid_image_tree(product_root)
    _write_workflow_file(product_root)
    target = FakeAiWorkflow()
    target.title_input_snapshot = DirectoryTitleWorkflowInput(
        input_ref="product",
        product_info="保温杯",
        max_results=10,
        top_k=10,
        candidate_count=5,
    ).model_dump(mode="json")
    failed = RemoteRunResult(
        remote_id="remote-failed",
        status=RemoteRunStatus.FAILED,
        raw_response={"status": "failed"},
        error_message="模型调度暂时失败",
    )

    result = DirectoryAiWorkflow(target, input_root).retry_title("JOB-1", failed)

    assert result.remote_id == "remote-1"
    task_id, retried, remote, snapshot, manifest = target.title_retry_calls[0]
    assert task_id == "JOB-1"
    assert retried.remote_id == "remote-failed"
    assert remote.image_url[0].startswith("data:image/png;base64,")
    assert remote.product_info == "保温杯"
    assert snapshot.input_ref == "product"
    assert [item.relative_path for item in manifest.files] == ["main/main.png"]


def test_submit_images_discovers_directories_and_uses_request_snapshot(
    tmp_path: Path,
) -> None:
    """图片目录提交应扫描全部分类并委托既有 Coze 输入。"""
    input_root = tmp_path / "inputs"
    product_root = input_root / "product"
    _write_valid_image_tree(product_root)
    _write_workflow_file(product_root)
    target = FakeAiWorkflow()
    request = DirectoryWorkflowReference(input_ref="product")

    result = DirectoryAiWorkflow(target, input_root).submit_images("JOB-1", request)

    assert result.remote_id == "remote-1"
    task_id, remote, snapshot, manifest = target.image_calls[0]
    assert task_id == "JOB-1"
    remote_paths = [
        *(Path(item) for item in remote.main_image),
        Path(remote.moban),
    ]
    assert all(not path.is_relative_to(product_root) for path in remote_paths)
    assert all(not path.exists() for path in remote_paths)
    assert snapshot.input_ref == request.input_ref
    assert snapshot.product_name == "保温杯"
    assert snapshot.filename == ""
    assert [item.relative_path for item in manifest.files] == [
        "sku/sku.png",
        "moban/template.png",
    ]
    assert target.image_content_hashes[0] == [item.sha256 for item in manifest.files]


def test_submit_attributes_reuses_title_main_images(tmp_path: Path) -> None:
    """属性目录提交必须复用标题主图并映射真实百炼开始节点。"""
    input_root = tmp_path / "inputs"
    _write_valid_image_tree(input_root / "product")
    _write_workflow_file(input_root / "product")
    target = FakeAiWorkflow()
    request = DirectoryAttributeWorkflowInput(
        input_ref="product",
        product_code="ADXPC",
    )

    result = DirectoryAiWorkflow(
        target,
        input_root,
        attribute_ai_workflow=target,
    ).submit_attributes("JOB-1", request)

    assert result.remote_id == "remote-1"
    task_id, remote, biz_params, manifest = target.attribute_calls[0]
    assert task_id == "JOB-1"
    assert remote.job_id == "JOB-1"
    assert remote.product_code == "ADXPC"
    assert remote.facts["lieu"] == "橡皮擦"
    assert biz_params["task_id"] == "JOB-1"
    assert biz_params["lieu"] == "橡皮擦"
    assert biz_params["product_name"] == "按动橡皮擦"
    image = biz_params["image"]
    assert isinstance(image, list)
    assert image[0]["url"].startswith("data:image/png;base64,")
    assert [item.relative_path for item in manifest.files] == ["main/main.png"]


def test_retry_attributes_rebuilds_exact_remote_mapping_from_directory(
    tmp_path: Path,
) -> None:
    """属性重试必须重新生成 image、lieu、product_name 三个开始节点参数。"""
    input_root = tmp_path / "inputs"
    product_root = input_root / "product"
    _write_valid_image_tree(product_root)
    _write_workflow_file(product_root)
    target = FakeAiWorkflow()
    target.attribute_input_snapshot = AttributeWorkflowTaskInputV2(
        job_id="JOB-1",
        product_code="ADXPC",
        product_name="按动橡皮擦",
        input_ref="product",
        facts={"lieu": "橡皮擦"},
    ).model_dump(mode="json")
    failed = RemoteRunResult(
        remote_id="attribute-failed",
        status=RemoteRunStatus.FAILED,
        raw_response={"status": "failed"},
        error_message="自动化服务暂时不可达",
    )

    result = DirectoryAiWorkflow(
        target,
        input_root,
        attribute_ai_workflow=target,
    ).retry_attributes("JOB-1", failed)

    assert result.remote_id == "remote-1"
    task_id, retried, snapshot, biz_params, manifest = (
        target.attribute_retry_calls[0]
    )
    assert task_id == "JOB-1"
    assert retried.remote_id == "attribute-failed"
    assert snapshot.input_ref == "product"
    assert set(biz_params) == {"image", "task_id", "lieu", "product_name"}
    assert biz_params["task_id"] == "JOB-1"
    assert biz_params["lieu"] == "橡皮擦"
    assert biz_params["product_name"] == "按动橡皮擦"
    image = biz_params["image"]
    assert isinstance(image, list)
    assert image[0]["url"].startswith("data:image/png;base64,")
    assert [item.relative_path for item in manifest.files] == ["main/main.png"]


def test_directory_workflow_rejects_escaping_input_ref(tmp_path: Path) -> None:
    """非法目录引用必须在调用底层 AI 工作流前失败。"""
    target = FakeAiWorkflow()
    request = DirectoryWorkflowReference(input_ref="../escape")

    with pytest.raises(WorkflowInputError, match="输入目录引用"):
        DirectoryAiWorkflow(target, tmp_path / "inputs").submit_title("JOB-1", request)

    assert target.title_calls == []


def test_submit_images_releases_private_copies_when_upload_fails(
    tmp_path: Path,
) -> None:
    """Coze 上传失败时也必须释放本轮私有临时图片。"""
    input_root = tmp_path / "inputs"
    product_root = input_root / "product"
    _write_valid_image_tree(product_root)
    _write_workflow_file(product_root)
    target = FakeAiWorkflow()
    target.fail_image_submission = True
    request = DirectoryWorkflowReference(input_ref="product")

    with pytest.raises(RuntimeError, match="上传失败"):
        DirectoryAiWorkflow(target, input_root).submit_images("JOB-1", request)

    remote = target.image_calls[0][1]
    remote_paths = [
        *(Path(item) for item in remote.main_image),
        Path(remote.moban),
    ]
    assert all(not path.exists() for path in remote_paths)


def test_directory_workflow_requires_workflow_json(tmp_path: Path) -> None:
    """商品目录缺少参数文件时必须在远程提交前失败。"""
    input_root = tmp_path / "inputs"
    _write_valid_image_tree(input_root / "product")
    target = FakeAiWorkflow()

    with pytest.raises(WorkflowInputError, match=r"workflow\.json.*不存在"):
        DirectoryAiWorkflow(target, input_root).submit_title(
            "JOB-1",
            DirectoryWorkflowReference(input_ref="product"),
        )

    assert target.title_calls == []


def test_directory_workflow_rejects_invalid_workflow_json(tmp_path: Path) -> None:
    """参数文件不是合法 JSON 时必须返回明确输入错误。"""
    input_root = tmp_path / "inputs"
    product_root = input_root / "product"
    _write_valid_image_tree(product_root)
    (product_root / "workflow.json").write_text("{", encoding="utf-8")
    target = FakeAiWorkflow()

    with pytest.raises(WorkflowInputError, match=r"workflow\.json.*JSON"):
        DirectoryAiWorkflow(target, input_root).submit_images(
            "JOB-1",
            DirectoryWorkflowReference(input_ref="product"),
        )

    assert target.image_calls == []
