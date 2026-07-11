"""验证 Coze 文件上传、异步提交和运行历史标准化适配器。"""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from auto_listing.adapters.coze_client import CozeAsyncClient, object_to_dict
from auto_listing.domain.ai_workflows import RemoteRunStatus
from auto_listing.domain.errors import ExternalWorkflowError


class FakeFiles:
    """记录测试上传路径并返回稳定文件 ID。"""

    def __init__(self) -> None:
        """初始化空上传记录。"""
        self.paths: list[Path] = []

    def upload(self, *, file: Path) -> SimpleNamespace:
        """记录文件并以文件名生成测试 ID。"""
        path = Path(file)
        self.paths.append(path)
        return SimpleNamespace(id=f"file-{path.stem}")


class FakeRuns:
    """模拟 Coze 工作流创建和历史查询入口。"""

    def __init__(self) -> None:
        """初始化提交参数和默认成功历史。"""
        self.created: dict[str, object] | None = None
        self.history = SimpleNamespace(
            execute_status="Success",
            output='{"image_urls": [], "image_urls_id": ["0", "0", "0"]}',
            error_message="",
        )
        self.run_histories = SimpleNamespace(retrieve=self.retrieve)

    def create(self, **kwargs: object) -> SimpleNamespace:
        """记录异步提交参数并返回 execute_id。"""
        self.created = kwargs
        return SimpleNamespace(execute_id="exec-123")

    def retrieve(self, **kwargs: object) -> SimpleNamespace:
        """验证查询标识后返回当前测试历史。"""
        assert kwargs == {"workflow_id": "workflow-1", "execute_id": "exec-123"}
        return self.history


def _client() -> tuple[CozeAsyncClient, SimpleNamespace]:
    """创建注入假 SDK 的 Coze 客户端和可检查对象。"""
    runs = FakeRuns()
    sdk = SimpleNamespace(
        files=FakeFiles(),
        workflows=SimpleNamespace(runs=runs),
    )
    return CozeAsyncClient("token-secret", sdk=sdk), sdk


def test_upload_parameters_encodes_arrays_and_single_image(tmp_path: Path) -> None:
    """验证四类数组图片与单图模板按已跑通的 JSON 字符串方式上传。"""
    names = ["main", "detail", "common", "sku", "template"]
    paths = [tmp_path / f"{name}.jpg" for name in names]
    for path in paths:
        path.write_bytes(b"image")
    client, sdk = _client()

    result = client.upload_parameters(
        {
            "main_image": [str(paths[0])],
            "detail_image": [str(paths[1])],
            "comimage": [str(paths[2])],
            "sku_info": [str(paths[3])],
            "moban": str(paths[4]),
            "category": "杯子",
        }
    )

    assert sdk.files.paths == paths
    assert json.loads(result["main_image"]) == [{"file_id": "file-main"}]
    assert json.loads(result["detail_image"]) == [{"file_id": "file-detail"}]
    assert json.loads(result["comimage"]) == [{"file_id": "file-common"}]
    assert json.loads(result["sku_info"]) == [{"file_id": "file-sku"}]
    assert json.loads(result["moban"]) == {"file_id": "file-template"}
    assert result["category"] == "杯子"


def test_upload_parameters_rejects_missing_file(tmp_path: Path) -> None:
    """验证不存在的本地图片不会被提交给 Coze SDK。"""
    client, _ = _client()

    with pytest.raises(ExternalWorkflowError, match="不存在"):
        client.upload_parameters({"main_image": [str(tmp_path / "missing.jpg")]})


def test_submit_uses_async_mode_and_optional_application_context() -> None:
    """验证提交开启异步模式并透传可选机器人上下文。"""
    client, sdk = _client()
    client.bot_id = "bot-1"

    result = client.submit("workflow-1", {"category": "杯子"})

    assert result.remote_id == "exec-123"
    assert result.status is RemoteRunStatus.QUEUED
    assert sdk.workflows.runs.created == {
        "workflow_id": "workflow-1",
        "parameters": {"category": "杯子"},
        "is_async": True,
        "bot_id": "bot-1",
    }


@pytest.mark.parametrize(
    ("coze_status", "expected"),
    [
        ("Running", RemoteRunStatus.RUNNING),
        ("Success", RemoteRunStatus.COMPLETED),
        ("Fail", RemoteRunStatus.FAILED),
    ],
)
def test_retrieve_normalizes_coze_status(
    coze_status: str,
    expected: RemoteRunStatus,
) -> None:
    """验证 Coze 三种运行历史状态映射为统一状态。"""
    client, sdk = _client()
    sdk.workflows.runs.history.execute_status = coze_status

    result = client.retrieve("workflow-1", "exec-123")

    assert result.status is expected
    assert result.remote_id == "exec-123"


def test_submit_rejects_missing_execute_id() -> None:
    """验证缺少 execute_id 时不能生成不可恢复的本地任务。"""
    client, sdk = _client()
    sdk.workflows.runs.create = lambda **kwargs: SimpleNamespace(execute_id="")

    with pytest.raises(ExternalWorkflowError, match="execute_id"):
        client.submit("workflow-1", {})


def test_retrieve_rejects_unknown_status() -> None:
    """验证未知 Coze 状态会显式失败而不是被误判为运行中。"""
    client, sdk = _client()
    sdk.workflows.runs.history.execute_status = "Paused"

    with pytest.raises(ExternalWorkflowError, match="未知状态"):
        client.retrieve("workflow-1", "exec-123")


def test_object_to_dict_recursively_removes_private_fields() -> None:
    """验证 SDK 对象可转换为适合保存且不含私有字段的字典。"""
    value = SimpleNamespace(data=[SimpleNamespace(id="1", _secret="hidden")])

    assert object_to_dict(value) == {"data": [{"id": "1"}]}
