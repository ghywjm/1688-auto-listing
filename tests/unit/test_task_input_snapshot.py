"""验证任务输入快照的稳定摘要和原子物化。"""

from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from auto_listing.domain.agent_session import ListingExecutionInput, PublishPolicy
from auto_listing.domain.task_input import (
    TaskInputFile,
    build_task_input_snapshot,
    build_task_input_snapshot_v2,
)
from auto_listing.domain.errors import WorkflowInputError
from auto_listing.services.input_upload_service import (
    InputUploadService,
    UploadedInputImage,
    UploadedInputVideo,
)


def _file(*, slot: str, relative_path: str, sha256: str) -> TaskInputFile:
    """构造只包含测试所需字段的输入文件。"""
    return TaskInputFile(
        slot=slot,
        relative_path=relative_path,
        original_name=relative_path.rsplit("/", 1)[-1],
        media_type="image/jpeg",
        size_bytes=12,
        sha256=sha256,
    )


def test_snapshot_sha_is_independent_from_dictionary_and_file_order() -> None:
    """同一参数和文件集合不应因字典或列表顺序产生不同摘要。"""
    first_file = _file(
        slot="sku",
        relative_path="sku/0000.jpg",
        sha256="a" * 64,
    )
    second_file = _file(
        slot="main",
        relative_path="main/0000.jpg",
        sha256="b" * 64,
    )

    left = build_task_input_snapshot(
        task_id="TASK-001",
        workflow_parameters={"title": {"top_k": 10, "max_results": 20}},
        files=[first_file, second_file],
    )
    right = build_task_input_snapshot(
        task_id="TASK-001",
        workflow_parameters={"title": {"max_results": 20, "top_k": 10}},
        files=[second_file, first_file],
    )

    assert left.snapshot_sha256 == right.snapshot_sha256


def test_snapshot_sha_changes_when_file_content_changes() -> None:
    """文件内容摘要变化时必须产生新的输入快照摘要。"""
    original = build_task_input_snapshot(
        task_id="TASK-001",
        workflow_parameters={"title": {"top_k": 10}},
        files=[
            _file(
                slot="sku",
                relative_path="sku/0000.jpg",
                sha256="a" * 64,
            )
        ],
    )
    changed = build_task_input_snapshot(
        task_id="TASK-001",
        workflow_parameters={"title": {"top_k": 10}},
        files=[
            _file(
                slot="sku",
                relative_path="sku/0000.jpg",
                sha256="c" * 64,
            )
        ],
    )

    assert original.snapshot_sha256 != changed.snapshot_sha256


def test_snapshot_v2_sha_is_stable_for_equivalent_execution_input() -> None:
    """V2 摘要必须只由规范化执行输入和有序文件决定。"""
    execution_input = ListingExecutionInput(
        product_name="测试商品",
        product_code="TEST-001",
        category_intent="测试类目",
        category_id=123,
        pricing_intent="specification",
        publish_policy=PublishPolicy.CONFIRM_BEFORE_PUBLISH,
        preferences={"b": 2, "a": 1},
    )
    first_file = _file(
        slot="sku", relative_path="sku/0000.jpg", sha256="a" * 64
    )
    second_file = _file(
        slot="main", relative_path="main/0000.jpg", sha256="b" * 64
    )

    left = build_task_input_snapshot_v2(
        task_id="TASK-001",
        album_name="测试相册",
        execution_input=execution_input,
        files=[first_file, second_file],
    )
    right = build_task_input_snapshot_v2(
        task_id="TASK-001",
        album_name="测试相册",
        execution_input=execution_input.model_copy(
            update={"preferences": {"a": 1, "b": 2}}
        ),
        files=[second_file, first_file],
    )

    assert left.version == 2
    assert left.files == right.files
    assert left.snapshot_sha256 == right.snapshot_sha256
    assert left.canonical_json() == right.canonical_json()


def _png_bytes(color: str) -> bytes:
    """生成能够通过真实图片解码校验的 PNG 内容。"""
    stream = BytesIO()
    Image.new("RGB", (2, 2), color).save(stream, format="PNG")
    return stream.getvalue()


def _required_images() -> list[UploadedInputImage]:
    """返回满足目录工作流最低约束的 SKU 图和主图。"""
    return [
        UploadedInputImage(slot="sku", filename="sku.png", content=_png_bytes("red")),
        UploadedInputImage(slot="main", filename="main.png", content=_png_bytes("blue")),
    ]


def test_materialize_saves_main_and_intro_video(tmp_path: Path) -> None:
    """一次物化应保存两个独立视频并写入快照清单。"""
    service = InputUploadService(tmp_path)

    result = service.materialize(
        "TASK-001",
        _required_images(),
        {"title": {"top_k": 10}},
        videos=[
            UploadedInputVideo(
                slot="main_video",
                filename="main.mp4",
                content=b"main-video",
            ),
            UploadedInputVideo(
                slot="intro_video",
                filename="intro.mov",
                content=b"intro-video",
            ),
        ],
    )

    assert result.created is True
    assert (tmp_path / "TASK-001/videos/main.mp4").read_bytes() == b"main-video"
    assert (tmp_path / "TASK-001/videos/intro.mov").read_bytes() == b"intro-video"
    assert {item.slot for item in result.snapshot.files} >= {
        "main_video",
        "intro_video",
    }


def test_materialize_returns_existing_snapshot_for_identical_replay(tmp_path: Path) -> None:
    """相同内容重放应返回原快照，不重复写入输入目录。"""
    service = InputUploadService(tmp_path)
    first = service.materialize(
        "TASK-001",
        _required_images(),
        {"title": {"top_k": 10}},
    )
    second = service.materialize(
        "TASK-001",
        _required_images(),
        {"title": {"top_k": 10}},
    )

    assert first.created is True
    assert second.created is False
    assert second.snapshot.snapshot_sha256 == first.snapshot.snapshot_sha256


def test_materialize_rejects_different_content_for_existing_input(tmp_path: Path) -> None:
    """同一任务已有快照时不得用不同文件覆盖。"""
    service = InputUploadService(tmp_path)
    service.materialize(
        "TASK-001",
        _required_images(),
        {"title": {"top_k": 10}},
    )
    changed_images = _required_images()
    changed_images[0] = UploadedInputImage(
        slot="sku",
        filename="sku.png",
        content=_png_bytes("green"),
    )

    with pytest.raises(WorkflowInputError, match="输入快照不一致"):
        service.materialize(
            "TASK-001",
            changed_images,
            {"title": {"top_k": 10}},
        )
