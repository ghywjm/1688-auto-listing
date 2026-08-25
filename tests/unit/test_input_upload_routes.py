"""验证任务输入快照 multipart 接口的创建与恢复语义。"""

import json
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
from PIL import Image
import pytest

from auto_listing.domain.errors import RevisionConflictError, TaskNotFoundError
from auto_listing.domain.task import ListingTask
from auto_listing.services.shop_credential_manager import TokenRefreshError
from auto_listing.services.input_upload_service import (
    InputUploadService,
    UploadedInputImage,
    UploadedInputVideo,
)
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository
from auto_listing.web.server import create_app


def _png_bytes(color: str) -> bytes:
    """生成用于真实上传校验的 PNG 内容。"""
    stream = BytesIO()
    Image.new("RGB", (2, 2), color).save(stream, format="PNG")
    return stream.getvalue()


def _workflow_parameters() -> dict[str, object]:
    """返回通过三路目录参数契约的最小输入。"""
    return {
        "title": {
            "product_info": "黑胶贝壳帽",
            "current_title": "",
            "task_type": "optimize",
            "max_results": 10,
            "top_k": 10,
            "candidate_count": 3,
            "brand_name": "",
        },
        "images": {
            "parameters": "黑色,卡其色",
            "platform": "1688",
            "Product_Name": "黑胶贝壳帽",
        },
        "shuxing": {
            "lieu": "成人帽",
            "product_name": "黑胶贝壳帽",
        },
    }


def _files(*, sku_color: str = "red") -> list[tuple[str, tuple[str, bytes, str]]]:
    """返回四类输入中的必填图片和两个视频。"""
    return [
        ("sku_images", ("sku.png", _png_bytes(sku_color), "image/png")),
        ("main_images", ("main.png", _png_bytes("blue"), "image/png")),
        ("main_video", ("main.mp4", b"main-video", "video/mp4")),
        ("intro_video", ("intro.mov", b"intro-video", "video/quicktime")),
    ]


def _client(tmp_path: Path) -> tuple[TestClient, SQLiteTaskRepository]:
    """创建注入真实 SQLite 仓储和临时输入根目录的测试客户端。"""
    repository = SQLiteTaskRepository(tmp_path / ".state/tasks.sqlite3")
    settings = SimpleNamespace(resolved_input_dir=tmp_path / "inputs")
    app = create_app(task_repository=repository, settings=settings)
    return TestClient(app), repository


class _ShopManager:
    """记录任务创建前的店铺 Token 校验。"""

    def __init__(self, valid_shop_ids: set[str]) -> None:
        """保存允许创建任务的店铺集合。"""
        self.valid_shop_ids = valid_shop_ids
        self.requested: list[str] = []

    def get_valid_token(self, shop_id: str) -> str:
        """校验店铺并返回模拟 Token。"""
        self.requested.append(shop_id)
        if shop_id not in self.valid_shop_ids:
            raise TokenRefreshError(f"店铺 {shop_id} 不可用")
        return f"token-{shop_id}"


def _shop_client(
    tmp_path: Path,
    manager: _ShopManager,
) -> tuple[TestClient, SQLiteTaskRepository]:
    """创建启用店铺凭证校验的测试客户端。"""
    repository = SQLiteTaskRepository(tmp_path / ".state/tasks.sqlite3")
    settings = SimpleNamespace(resolved_input_dir=tmp_path / "inputs")
    app = create_app(
        task_repository=repository,
        settings=settings,
        shop_credential_manager=manager,
    )
    return TestClient(app), repository


class _ConcurrentSaveRepository:
    """模拟另一个请求抢先完成同一状态更新的仓储。"""

    def __init__(self, delegate: SQLiteTaskRepository) -> None:
        """保存真实仓储，并让第一次保存表现为乐观锁冲突。"""
        self.delegate = delegate
        self.conflicted = False

    def __getattr__(self, name: str) -> object:
        """把非保存操作转发给真实 SQLite 仓储。"""
        return getattr(self.delegate, name)

    def save(self, task: ListingTask, expected_revision: int) -> ListingTask:
        """先代表并发请求保存，再向当前请求报告 revision 冲突。"""
        if not self.conflicted:
            self.conflicted = True
            self.delegate.save(task, expected_revision=expected_revision)
            raise RevisionConflictError("模拟并发请求已抢先保存")
        return self.delegate.save(task, expected_revision=expected_revision)


class _ConcurrentCreateRepository:
    """模拟另一请求用不同店铺抢先创建同一任务。"""

    def __init__(self, delegate: SQLiteTaskRepository) -> None:
        """保存真实仓储并让首次读取表现为任务不存在。"""
        self.delegate = delegate
        self.first_load = True

    def __getattr__(self, name: str) -> object:
        """把其他操作转发给真实 SQLite 仓储。"""
        return getattr(self.delegate, name)

    def load(self, task_id: str) -> ListingTask:
        """首次读取报不存在，之后返回并发创建的任务。"""
        if self.first_load:
            self.first_load = False
            raise TaskNotFoundError(f"任务不存在: {task_id}")
        return self.delegate.load(task_id)

    def create(
        self,
        task_id: str,
        *,
        auto_publish: bool = True,
        shop_id: str | None = None,
    ) -> ListingTask:
        """先用另一店铺创建，再触发已存在冲突。"""
        self.delegate.create(task_id, auto_publish=auto_publish, shop_id="shop-b")
        return self.delegate.create(
            task_id,
            auto_publish=auto_publish,
            shop_id=shop_id,
        )


def test_put_task_input_snapshot_creates_task_and_context(tmp_path: Path) -> None:
    """首次上传应创建任务、保存双视频并推进到上下文就绪。"""
    client, repository = _client(tmp_path)

    response = client.put(
        "/api/v2/tasks/TASK-001/input-snapshot",
        data={
            "album_name": "1688自动上架",
            "workflow_json": json.dumps(_workflow_parameters(), ensure_ascii=False),
        },
        files=_files(),
    )

    assert response.status_code == 201
    body = response.json()
    assert body["created"] is True
    assert body["task"]["state"] == "CONTEXT_READY"
    assert body["task"]["auto_publish"] is True
    assert body["task"]["album_name"] == "1688自动上架"
    assert body["snapshot"]["task_id"] == "TASK-001"
    assert body["snapshot"]["album_name"] == "1688自动上架"
    assert repository.load("TASK-001").state.value == "CONTEXT_READY"
    assert (tmp_path / "inputs/TASK-001/videos/main.mp4").is_file()
    assert (tmp_path / "inputs/TASK-001/videos/intro.mov").is_file()


def test_put_task_input_snapshot_binds_validated_shop(tmp_path: Path) -> None:
    """生产店铺管理启用时，任务和快照必须锁定已验证店铺。"""
    manager = _ShopManager({"shop-a"})
    client, repository = _shop_client(tmp_path, manager)

    response = client.put(
        "/api/v2/tasks/TASK-SHOP/input-snapshot",
        data={
            "shop_id": "shop-a",
            "album_name": "1688自动上架",
            "workflow_json": json.dumps(_workflow_parameters(), ensure_ascii=False),
        },
        files=_files(),
    )

    assert response.status_code == 201
    assert manager.requested == ["shop-a"]
    assert response.json()["task"]["shop_id"] == "shop-a"
    assert response.json()["snapshot"]["shop_id"] == "shop-a"
    assert repository.load("TASK-SHOP").shop_id == "shop-a"


def test_put_task_input_snapshot_requires_shop_when_manager_is_enabled(
    tmp_path: Path,
) -> None:
    """多店铺服务启用后不得创建无店铺任务。"""
    manager = _ShopManager({"shop-a"})
    client, repository = _shop_client(tmp_path, manager)

    response = client.put(
        "/api/v2/tasks/TASK-NO-SHOP/input-snapshot",
        data={"workflow_json": json.dumps(_workflow_parameters(), ensure_ascii=False)},
        files=_files(),
    )

    assert response.status_code == 422
    assert "店铺" in response.json()["detail"]
    with pytest.raises(TaskNotFoundError):
        repository.load("TASK-NO-SHOP")


def test_put_task_input_snapshot_rejects_shop_change_on_replay(tmp_path: Path) -> None:
    """已绑定店铺的快照重放不得更换店铺。"""
    manager = _ShopManager({"shop-a", "shop-b"})
    client, _ = _shop_client(tmp_path, manager)
    common = {
        "album_name": "1688自动上架",
        "workflow_json": json.dumps(_workflow_parameters(), ensure_ascii=False),
    }
    first = client.put(
        "/api/v2/tasks/TASK-FIXED-SHOP/input-snapshot",
        data={**common, "shop_id": "shop-a"},
        files=_files(),
    )
    changed = client.put(
        "/api/v2/tasks/TASK-FIXED-SHOP/input-snapshot",
        data={**common, "shop_id": "shop-b"},
        files=_files(),
    )

    assert first.status_code == 201
    assert changed.status_code == 409
    assert "店铺" in changed.json()["detail"]


def test_put_task_input_snapshot_rechecks_shop_after_concurrent_create(
    tmp_path: Path,
) -> None:
    """并发创建冲突后必须再次校验已落盘店铺。"""
    delegate = SQLiteTaskRepository(tmp_path / ".state/tasks.sqlite3")
    repository = _ConcurrentCreateRepository(delegate)
    settings = SimpleNamespace(resolved_input_dir=tmp_path / "inputs")
    client = TestClient(
        create_app(
            task_repository=repository,
            settings=settings,
            shop_credential_manager=_ShopManager({"shop-a", "shop-b"}),
        )
    )

    response = client.put(
        "/api/v2/tasks/TASK-RACE-SHOP/input-snapshot",
        data={
            "shop_id": "shop-a",
            "workflow_json": json.dumps(_workflow_parameters(), ensure_ascii=False),
        },
        files=_files(),
    )

    assert response.status_code == 409
    assert delegate.load("TASK-RACE-SHOP").shop_id == "shop-b"


def test_put_task_input_snapshot_persists_disabled_auto_publish(tmp_path: Path) -> None:
    """multipart 创建入口必须保存关闭后的人工发布策略。"""
    client, repository = _client(tmp_path)

    response = client.put(
        "/api/v2/tasks/TASK-MANUAL/input-snapshot",
        data={
            "album_name": "1688自动上架",
            "auto_publish": "false",
            "workflow_json": json.dumps(_workflow_parameters(), ensure_ascii=False),
        },
        files=_files(),
    )

    assert response.status_code == 201
    assert response.json()["task"]["auto_publish"] is False
    assert repository.load("TASK-MANUAL").auto_publish is False


def test_put_task_input_snapshot_rejects_publish_policy_change_before_writing(
    tmp_path: Path,
) -> None:
    """已创建任务的发布策略不得被 multipart 快照请求改写。"""
    client, repository = _client(tmp_path)
    repository.create("TASK-FIXED", auto_publish=False)

    response = client.put(
        "/api/v2/tasks/TASK-FIXED/input-snapshot",
        data={
            "album_name": "1688自动上架",
            "auto_publish": "true",
            "workflow_json": json.dumps(_workflow_parameters(), ensure_ascii=False),
        },
        files=_files(),
    )

    assert response.status_code == 409
    assert "发布策略" in response.json()["detail"]
    assert not (tmp_path / "inputs/TASK-FIXED/input_snapshot.v1.json").exists()


def test_put_task_input_snapshot_replays_identical_request(tmp_path: Path) -> None:
    """相同请求重放应返回当前任务，不重复创建或回退状态。"""
    client, _ = _client(tmp_path)
    request = {
        "data": {
            "album_name": "1688自动上架",
            "workflow_json": json.dumps(_workflow_parameters(), ensure_ascii=False),
        },
        "files": _files(),
    }
    first = client.put("/api/v2/tasks/TASK-001/input-snapshot", **request)
    second = client.put(
        "/api/v2/tasks/TASK-001/input-snapshot",
        data=request["data"],
        files=_files(),
    )

    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json()["created"] is False
    assert second.json()["snapshot"]["snapshot_sha256"] == first.json()["snapshot"][
        "snapshot_sha256"
    ]


def test_put_task_input_snapshot_rejects_changed_replay(tmp_path: Path) -> None:
    """同一任务 ID 不得用不同图片覆盖已经保存的输入。"""
    client, _ = _client(tmp_path)
    data = {
        "album_name": "1688自动上架",
        "workflow_json": json.dumps(_workflow_parameters(), ensure_ascii=False),
    }
    first = client.put(
        "/api/v2/tasks/TASK-001/input-snapshot",
        data=data,
        files=_files(),
    )
    changed = client.put(
        "/api/v2/tasks/TASK-001/input-snapshot",
        data=data,
        files=_files(sku_color="green"),
    )

    assert first.status_code == 201
    assert changed.status_code == 409
    assert "禁止覆盖" in changed.json()["detail"]


def test_put_task_input_snapshot_recovers_after_files_were_saved_first(
    tmp_path: Path,
) -> None:
    """快照先落盘而任务未创建时，重放应补建任务并报告创建成功。"""
    client, repository = _client(tmp_path)
    InputUploadService(tmp_path / "inputs").materialize(
        "TASK-001",
        [
            UploadedInputImage(
                slot="sku",
                filename="sku.png",
                content=_png_bytes("red"),
            ),
            UploadedInputImage(
                slot="main",
                filename="main.png",
                content=_png_bytes("blue"),
            ),
        ],
        _workflow_parameters(),
        album_name="1688自动上架",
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

    response = client.put(
        "/api/v2/tasks/TASK-001/input-snapshot",
        data={
            "album_name": "1688自动上架",
            "workflow_json": json.dumps(_workflow_parameters(), ensure_ascii=False),
        },
        files=_files(),
    )

    assert response.status_code == 201
    assert response.json()["created"] is True
    assert repository.load("TASK-001").state.value == "CONTEXT_READY"


def test_put_task_input_snapshot_converges_after_concurrent_identical_save(
    tmp_path: Path,
) -> None:
    """相同并发请求抢先推进状态时，当前请求应重读并正常返回。"""
    client, repository = _client(tmp_path)
    concurrent = _ConcurrentSaveRepository(repository)
    client.app.state.task_repository = concurrent

    response = client.put(
        "/api/v2/tasks/TASK-001/input-snapshot",
        data={
            "album_name": "1688自动上架",
            "workflow_json": json.dumps(_workflow_parameters(), ensure_ascii=False),
        },
        files=_files(),
    )

    assert response.status_code == 201
    assert response.json()["task"]["state"] == "CONTEXT_READY"
    assert repository.load("TASK-001").album_name == "1688自动上架"


def test_legacy_upload_endpoint_still_materializes_without_creating_task(
    tmp_path: Path,
) -> None:
    """旧上传接口应复用新物化逻辑，但保持不创建任务的兼容语义。"""
    client, repository = _client(tmp_path)

    response = client.post(
        "/api/v2/inputs/upload",
        data={
            "input_ref": "TASK-LEGACY",
            "workflow_json": json.dumps(_workflow_parameters(), ensure_ascii=False),
        },
        files=[
            ("sku_images", ("sku.png", _png_bytes("red"), "image/png")),
            ("main_images", ("main.png", _png_bytes("blue"), "image/png")),
        ],
    )

    assert response.status_code == 201
    assert response.json()["input_ref"] == "TASK-LEGACY"
    assert response.json()["counts"]["sku"] == 1
    assert (tmp_path / "inputs/TASK-LEGACY/input_snapshot.v1.json").is_file()
    with pytest.raises(TaskNotFoundError):
        repository.load("TASK-LEGACY")


def test_put_task_input_snapshot_rejects_invalid_task_id(tmp_path: Path) -> None:
    """非法任务标识应返回可修正的校验错误而不是服务器异常。"""
    client, _ = _client(tmp_path)

    response = client.put(
        "/api/v2/tasks/BAD.ID/input-snapshot",
        data={"workflow_json": json.dumps(_workflow_parameters(), ensure_ascii=False)},
        files=_files(),
    )

    assert response.status_code == 422
    assert "任务标识" in response.json()["detail"]
