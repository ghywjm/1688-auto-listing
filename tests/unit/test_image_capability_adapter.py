"""验证主 Agent 的 Coze 图片 capability 适配器。"""

from pathlib import Path

import pytest
from PIL import Image

from auto_listing.domain.ai_workflows import (
    ImageGroups,
    RemoteRunResult,
    RemoteRunStatus,
)
from auto_listing.domain.errors import AssetPendingError
import auto_listing.orchestration.directory_ai_workflow as directory_module


def _write_image(path: Path, color: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (4, 4), color).save(path)


def test_image_capability_submits_once_then_refreshes_to_groups(tmp_path: Path) -> None:
    """图片分支只保留 Coze 合同，并以单次 tick 方式等待外部结果。"""
    adapter_type = getattr(directory_module, "ImageDirectoryCapability", None)
    assert adapter_type is not None

    task_root = tmp_path / "TASK-1"
    _write_image(task_root / "sku/0000.jpg", "red")
    _write_image(task_root / "moban/0000.jpg", "blue")

    expected = ImageGroups(
        image_urls=["https://img/main.jpg"],
        image_urls_id=["主图1"],
        main_images=["https://img/main.jpg"],
        detail_images=[],
        sku_images=[],
    )

    class Workflow:
        submitted = False
        ready = False
        submit_calls = 0
        refresh_calls = 0

        def has_image_groups(self, task_id):
            assert task_id == "TASK-1"
            return self.ready

        def has_image_submission(self, task_id):
            return self.submitted

        def submit_images_deferred(self, task_id, input_snapshot, prepare):
            self.submit_calls += 1
            value, manifest = prepare()
            assert input_snapshot.product_name == "贝雷帽"
            assert input_snapshot.parameters == "黑色,卡其色"
            assert value.parameters == "黑色,卡其色"
            assert len(value.main_image) == 1
            assert len(manifest.files) == 2
            self.submitted = True
            return RemoteRunResult(
                remote_id="coze-1",
                status=RemoteRunStatus.RUNNING,
                raw_response={},
            )

        def refresh_images(self, task_id):
            self.refresh_calls += 1
            self.ready = True
            return RemoteRunResult(
                remote_id="coze-1",
                status=RemoteRunStatus.COMPLETED,
                raw_response={},
            )

        def load_image_groups(self, task_id):
            return expected

    workflow = Workflow()
    adapter = adapter_type(workflow, tmp_path, retry_after_seconds=0)
    state = {
        "task_id": "TASK-1",
        "product_name": "贝雷帽",
        "product_code": "BLM-1",
        "image_instruction": "黑色,卡其色",
    }

    with pytest.raises(AssetPendingError, match="图片任务等待外部完成"):
        adapter(state)

    assert adapter(state) == expected
    assert workflow.submit_calls == 1
    assert workflow.refresh_calls == 1
