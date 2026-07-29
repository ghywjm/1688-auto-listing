"""验证 Coze 文件上传、异步提交和运行历史标准化适配器。"""

from pathlib import Path
from types import SimpleNamespace

import pytest

from auto_listing.adapters.coze_client import CozeAsyncClient, object_to_dict
from auto_listing.domain.ai_workflows import RemoteRunStatus
from auto_listing.domain.errors import ExternalWorkflowError


class FakeFiles:
    def __init__(self) -> None:
        self.paths: list[Path] = []

    def upload(self, *, file: Path) -> SimpleNamespace:
        path = Path(file)
        self.paths.append(path)
        return SimpleNamespace(id=f"file-{path.stem}")


class FakeRuns:
    def __init__(self) -> None:
        self.created: dict[str, object] | None = None
        self.history = SimpleNamespace(
            execute_status="Success",
            output='{"image_urls": [], "image_urls_id": ["0", "0", "0"]}',
            error_message="",
        )
        self.run_histories = SimpleNamespace(retrieve=self.retrieve)

    def create(self, **kwargs: object) -> SimpleNamespace:
        self.created = kwargs
        return SimpleNamespace(execute_id="exec-123")

    def retrieve(self, **kwargs: object) -> SimpleNamespace:
        assert kwargs == {"workflow_id": "workflow-1", "execute_id": "exec-123"}
        return self.history


def _client() -> tuple[CozeAsyncClient, SimpleNamespace]:
    runs = FakeRuns()
    sdk = SimpleNamespace(
        files=FakeFiles(),
        workflows=SimpleNamespace(runs=runs),
    )
    return CozeAsyncClient("token-secret", sdk=sdk), sdk


def test_upload_parameters_uploads_all_image_fields(tmp_path: Path) -> None:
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
    assert result["main_image"] == [{"file_id": "file-main"}]
    assert result["detail_image"] == [{"file_id": "file-detail"}]
    assert result["comimage"] == [{"file_id": "file-common"}]
    assert result["sku_info"] == [{"file_id": "file-sku"}]
    assert result["moban"] == {"file_id": "file-template"}
    assert result["category"] == "杯子"


def test_submit_uses_async_mode_and_optional_context() -> None:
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
    client, sdk = _client()
    sdk.workflows.runs.history.execute_status = coze_status

    result = client.retrieve("workflow-1", "exec-123")

    assert result.status is expected
    assert result.remote_id == "exec-123"


def test_rejects_missing_files_ids_and_unknown_status(tmp_path: Path) -> None:
    client, sdk = _client()
    with pytest.raises(ExternalWorkflowError, match="不存在"):
        client.upload_parameters({"main_image": [str(tmp_path / "missing.jpg")]})

    sdk.workflows.runs.create = lambda **kwargs: SimpleNamespace(execute_id="")
    with pytest.raises(ExternalWorkflowError, match="execute_id"):
        client.submit("workflow-1", {})

    sdk.workflows.runs.history.execute_status = "Paused"
    with pytest.raises(ExternalWorkflowError, match="未知状态"):
        client.retrieve("workflow-1", "exec-123")


def test_object_to_dict_recursively_removes_private_fields() -> None:
    value = SimpleNamespace(data=[SimpleNamespace(id="1", _secret="hidden")])

    assert object_to_dict(value) == {"data": [{"id": "1"}]}
