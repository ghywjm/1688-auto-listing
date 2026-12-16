"""通过真实上架服务和 HTTP MockTransport 验证协议，不调用外部模型。"""

import asyncio
from email.parser import BytesParser
from email.policy import default
from hashlib import sha256
from io import BytesIO
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from threading import Thread
from unittest.mock import Mock

import httpx
from fastapi.testclient import TestClient
from PIL import Image
import pytest

from auto_listing.adapters.image_generation_http import ImageGenerationClient, ImageAPIError
from auto_listing.domain.agent_session import AgentSession
from auto_listing.domain.draft import DraftSku
from auto_listing.domain.image_generation import (
    DeliverySlot,
    ImageGenerationInput,
    ImageStopCommand,
)
from auto_listing.domain.errors import PublishPreconditionError, RevisionConflictError
from auto_listing.domain.agent_session import ListingExecutionInput
from auto_listing.services.image_generation_service import ImageGenerationService
from auto_listing.services.listing_review_service import ListingReviewService
from auto_listing.services.task_stop_service import TaskStopService
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.draft_store import DraftStore
from auto_listing.storage.image_generation_repository import ImageGenerationRepository
from auto_listing.storage.session_asset_store import SessionAssetStore
from auto_listing.storage.sqlite_agent_session_repository import SQLiteAgentSessionRepository
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository
from auto_listing.web.server import create_app


@pytest.mark.parametrize("no_proxy", ["", "::1"])
@pytest.mark.parametrize("through_server", [False, True])
def test_image_client_connects_directly_despite_environment_proxies(
    monkeypatch, tmp_path, no_proxy, through_server
):
    """本机代理不可达或绕过列表无效时，仍通过直连调用生图服务。"""
    for name in (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
    ):
        monkeypatch.setenv(name, "http://127.0.0.1:1")
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.setenv(name, no_proxy)
    received = []

    class Handler(BaseHTTPRequestHandler):
        """提供真实本地 HTTP 边界，验证请求没有经过环境代理。"""

        def do_GET(self):
            """记录实际请求并返回协议版本。"""
            received.append((self.path, self.headers.get("Authorization")))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"protocol_version":"2.0"}')

        def log_message(self, *_args):
            """关闭测试服务的访问日志。"""

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            base_url = f"http://127.0.0.1:{server.server_port}"
            if through_server:
                from auto_listing import app as application
                from auto_listing.config import Settings

                # 共享平台客户端仍读取代理；此处用合法但不可达的代理验证生图独立直连。
                monkeypatch.setenv("NO_PROXY", "")
                monkeypatch.setenv("no_proxy", "")
                clients = []

                def inspect_application(**dependencies):
                    """捕获正式服务装配的生图客户端，不启动任何任务。"""
                    clients.append(dependencies["image_generation_service"].client)
                    return clients[-1]

                def serve(client, **_kwargs):
                    """代替监听服务，只通过实际装配的客户端发出能力查询。"""
                    assert client.capabilities()["protocol_version"] == "2.0"

                monkeypatch.setattr(application, "create_app", inspect_application)
                monkeypatch.setattr(application.uvicorn, "run", serve)
                monkeypatch.setattr(application, "AssistantIntentParser", lambda: object())
                monkeypatch.setattr(
                    application, "configure_model_runtime_environment", lambda _settings: None
                )
                settings = Settings(
                    project_root=tmp_path,
                    _env_file=None,
                    api_key="local-test",
                    image_service_base_url=base_url,
                    image_service_api_token="test-token",
                    token_auto_refresh_enabled=False,
                )
                application.run_server(settings, host=None, port=None)
                assert clients[-1].client.is_closed
            else:
                client = ImageGenerationClient(base_url, "test-token")
                with client.client:
                    assert client.capabilities()["protocol_version"] == "2.0"
            assert received == [("/v2/capabilities", "Bearer test-token")]
        finally:
            server.shutdown()
            worker.join()


def png(color):
    """构造无需外部调用的确定性图片字节。"""
    stream = BytesIO()
    Image.new("RGB", (32, 32), color).save(stream, format="PNG")
    return stream.getvalue()


def info(image_id, content):
    """建立与夹具原始字节一致的文件元信息。"""
    return {
        "image_id": image_id,
        "sha256": sha256(content).hexdigest(),
        "mime": "image/png",
        "width": 32,
        "height": 32,
        "byte_size": len(content),
    }


class RemoteService:
    """确定性生图 HTTP 夹具，保留创建、命令和图片请求记录。"""

    def __init__(self):
        """初始化隔离服务事实及响应丢失开关。"""
        self.files = {}
        self.upload_owners = []
        self.calls = []
        self.created = None
        self.status = "waiting_review"
        self.lose_create = False
        self.invalid_create_response = False
        self.lose_command = False
        self.command_payloads = {}
        self.bad_download = False

    def snapshot(self):
        """按当前夹具事实返回 API 2.0 任务快照。"""
        return {
            "protocol_version": "2.0",
            "task_id": "it_fixture",
            "client_task_id": self.created["client_task_id"],
            "client_request_id": self.created["client_request_id"],
            "generation_revision": self.created["generation_revision"],
            "run_no": 1,
            "status": self.status,
            "reason": None,
            "available_actions": ["review", "stop"]
            if self.status == "waiting_review"
            else ["delivery"]
            if self.status == "done"
            else ["resume"],
            "progress": {
                "total_images": 1,
                "generated_images": 1,
                "finalized_images": 0,
                "dropped_images": 0,
            },
            "command": {
                "command_id": "create_x",
                "operation": "create",
                "status": "succeeded",
                "error": None,
            },
        }

    def handle(self, request):
        """模拟完整 HTTP 边界并记录所有发送动作。"""
        self.calls.append((request.method, request.url.path, request.headers.get("authorization")))
        assert request.url.host == "image.test"
        assert request.headers["authorization"] == "Bearer test-token"
        path = request.url.path
        if path == "/v2/capabilities":
            return httpx.Response(
                200, json={"protocol_version": "2.0", "max_upload_bytes": 20 * 1024 * 1024}
            )
        if path == "/v2/images":
            message = BytesParser(policy=default).parsebytes(
                b"Content-Type: "
                + request.headers["content-type"].encode()
                + b"\r\n\r\n"
                + request.content
            )
            fields = {
                p.get_param("name", header="content-disposition"): p.get_payload(decode=True)
                for p in message.iter_parts()
            }
            content = fields["file"]
            self.upload_owners.append(fields["client_task_id"].decode())
            image_id = "img_" + sha256(content).hexdigest()[:16]
            self.files[image_id] = content
            return httpx.Response(200, json=info(image_id, content))
        if path.startswith("/v2/task-requests/"):
            return (
                httpx.Response(200, json=self.snapshot())
                if self.created
                else httpx.Response(404, json={"error": {"code": "not_found", "message": "未找到"}})
            )
        if path == "/v2/tasks":
            self.created = json.loads(request.content)
            if self.lose_create:
                self.lose_create = False
                raise httpx.ReadTimeout("创建响应丢失", request=request)
            if self.invalid_create_response:
                self.invalid_create_response = False
                return httpx.Response(202, json={"status": "accepted"})
            return httpx.Response(202, json=self.snapshot())
        if path.endswith("/delivery"):
            rows = []
            for i, (role, variant) in enumerate(
                [("detail", None), ("main", None), ("sku", "black")], 1
            ):
                content = png((i * 50, 40, 50))
                image_id = "final_" + str(i)
                self.files[image_id] = content
                rows.append(
                    {
                        **info(image_id, content),
                        "image_key": role + "_10",
                        "image_type": role,
                        "role": role,
                        "position": 1,
                        "client_variant_id": variant,
                        "review_status": "approved" if role != "sku" else "accepted",
                    }
                )
            return httpx.Response(
                200,
                json={
                    "task_id": "it_fixture",
                    "generation_revision": self.created["generation_revision"],
                    "run_no": 1,
                    "delivery_revision": "a" * 64,
                    "complete": True,
                    "images": rows,
                    "dropped": [],
                },
            )
        if "/images/" in path:
            content = self.files[path.rsplit("/", 1)[-1]]
            return httpx.Response(
                200,
                content=content if not self.bad_download else b"corrupt",
                headers={"content-type": "image/png"},
            )
        if path.endswith("/review") and request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "task_id": "it_fixture",
                    "generation_revision": self.created["generation_revision"],
                    "run_no": 1,
                    "review_token": "current-token",
                    "submission_mode": "all_pending",
                    "images": [],
                },
            )
        if request.method == "POST":
            payload = json.loads(request.content)
            key = payload["command_id"]
            if path.endswith("/review") and payload["review_token"] != "current-token":
                return httpx.Response(
                    409, json={"error": {"code": "review_expired", "message": "审核已过期"}}
                )
            self.command_payloads[key] = payload
            if path.endswith("/stop"):
                self.status = "stopped"
            if self.lose_command:
                self.lose_command = False
                raise httpx.ReadTimeout("命令响应丢失", request=request)
            return httpx.Response(202, json=self.snapshot())
        return httpx.Response(200, json=self.snapshot())


@pytest.fixture
def setup(tmp_path, request):
    """装配真实上架存储与仅使用 MockTransport 的生图客户端。"""
    shop_id = getattr(request, "param", "jumiao")
    sessions = SQLiteAgentSessionRepository(tmp_path / "session.db")
    sessions.save(AgentSession(session_id="session", shop_id=shop_id))
    tasks = SQLiteTaskRepository(tmp_path / "tasks.db")
    tasks.create("task", shop_id=shop_id)
    sessions.link_session_task("session", "task")
    # link_session_task 保存关联表；真实 commit 也更新 Session 的 active_task_id。
    session = sessions.load("session")
    sessions.save(session.model_copy(update={"active_task_id": "task"}))
    assets = SessionAssetStore(tmp_path / "assets")
    asset = assets.add("session", slot="main", filename="black.png", content=png("black"))
    spec = ImageGenerationInput(
        product_name="帽子",
        product_asset_ids=[asset.asset_id],
        front_asset_id=asset.asset_id,
        variants=[{"client_variant_id": "black", "color_name": "黑色", "is_main": True}],
    )
    reviews = ListingReviewService(
        tasks, DraftStore(tmp_path / "out"), ArtifactStore(tmp_path / "out")
    )
    remote = RemoteService()
    client = ImageGenerationClient(
        "http://image.test",
        "test-token",
        client=httpx.Client(transport=httpx.MockTransport(remote.handle)),
    )
    service = ImageGenerationService(
        ImageGenerationRepository(sessions.db_path), client, sessions, assets, tasks, reviews
    )
    return service, remote, spec


async def test_poll_loop_continues_after_database_outage(setup, monkeypatch):
    """首轮读列表失败，下轮继续发送已持久化的同一条审核。"""
    service, remote, spec = setup
    service.create("task", 1, spec)
    service.tick("task", 1)
    service.queue_command("task", 1, "review", {
        "command_id": "existing", "review_token": "current-token",
    })
    service.poll_seconds = 0.01
    loop = asyncio.get_running_loop()
    original = service.repository.list
    calls = 0

    def read_tasks():
        """模拟首轮断线，并在下一轮读取成功后结束测试。"""
        nonlocal calls
        calls += 1
        if calls == 1:
            raise ConnectionError("临时断线")
        loop.call_soon_threadsafe(service.shutdown)
        return original()

    monkeypatch.setattr(service.repository, "list", read_tasks)
    await asyncio.wait_for(service.run(), timeout=3)
    assert calls == 2
    assert service.repository.commands("task", 1)[0]["status"] == "accepted"
    assert list(remote.command_payloads) == ["existing"]
    assert sum(method == "POST" and path.endswith("/review") for method, path, _ in remote.calls) == 1


def test_poll_command_failure_does_not_block_other_tasks(setup, monkeypatch):
    """一条任务的命令查询失败时，仍能继续处理下一条任务。"""
    service, remote, spec = setup
    service.create("task", 1, spec)
    current = service.repository.get("task")
    other = current.model_copy(update={"task_id": "other", "phase": "stopped"})
    monkeypatch.setattr(service.repository, "list", lambda: [other, current])
    commands = service.repository.commands

    def read_commands(task_id, revision):
        """只让第一条任务的命令查询失败。"""
        if task_id == "other":
            raise ConnectionError("临时断线")
        return commands(task_id, revision)

    monkeypatch.setattr(service.repository, "commands", read_commands)
    service.poll_once()
    assert remote.created["client_task_id"] == current.client_task_id


def test_preview_uses_verified_candidates_and_private_thumbnails(setup, monkeypatch):
    """验证缩略图复用已核验原图，并在候选撤销后拒绝访问。"""
    service, remote, spec = setup
    service.create("task", 1, spec)
    service.tick("task", 1)
    stream = BytesIO()
    Image.new("RGB", (600, 900), "blue").save(stream, format="PNG")
    remote.files["candidate"] = stream.getvalue()
    candidate = {**info("candidate", stream.getvalue()), "width": 600, "height": 900}
    review = Mock(return_value={"task_id": "it_fixture", "generation_revision": 1,
                                "run_no": 1, "images": [{"history": [{"image": candidate}]}]})
    monkeypatch.setattr(service.client, "review", review)
    app = create_app(task_repository=service.tasks, image_generation_service=service, api_key="test")
    client = TestClient(app)
    base = "/api/v2/tasks/task/image-generations/1"
    path = f"{base}/images/candidate"
    assert client.get(path).status_code == 401
    client.headers["X-API-Key"] = "test"
    assert client.get(base + "/review").headers["cache-control"] == "no-store"
    context = client.get(base + "/context").json()
    assert set(context) == {"state", "revision", "image_replacements"}
    small = client.get(path + "?thumbnail=true")
    assert small.headers["content-type"] == "image/webp"
    assert "private" in small.headers["cache-control"]
    assert Image.open(BytesIO(small.content)).size == (160, 240)
    assert client.get(path).content == stream.getvalue()
    assert client.get(path + "?thumbnail=true").content == small.content
    assert client.get(base + "/images/unknown").status_code == 404
    assert review.call_count == 1
    assert sum(p.endswith("/images/candidate") for _, p, _ in remote.calls) == 1
    review.return_value["images"] = []
    assert client.get(base + "/review").is_success
    assert client.get(path).status_code == 404


@pytest.mark.parametrize("setup", ["second"], indirect=True)
def test_inactive_shop_pauses_creation_and_pending_commands_until_reenabled(setup):
    """停店期间不上传、不轮询、不发送命令，启用后沿用原任务。"""
    service, remote, spec = setup
    service.create("task", 1, spec)
    shops = Mock()
    shops.get_shop.return_value.is_active = False
    worker = ImageGenerationService(
        service.repository, service.client, service.sessions, service.assets, service.tasks,
        service.reviews, shops=shops,
    )
    worker.poll_once()
    shops.get_shop.assert_called_once_with("second")
    assert remote.calls == []

    shops.get_shop.return_value.is_active = True
    worker.poll_once()
    assert remote.created["client_task_id"] == service.repository.get("task").client_task_id
    worker.queue_command("task", 1, "stop", {"command_id": "stop"})
    shops.get_shop.return_value.is_active = False
    remote.calls.clear()
    worker.poll_once()
    assert remote.calls == []
    assert worker.get("task")["commands"][0]["status"] == "pending"

    shops.get_shop.return_value.is_active = True
    worker.poll_once()
    assert remote.status == "stopped"
    assert all(path != "/v2/tasks" for _, path, _ in remote.calls)


def test_full_input_excludes_obsolete_fields_and_requires_explicit_variants(setup):
    """验证完整素材转换、规格身份及废弃字段不进入协议。"""
    service, remote, spec = setup
    service.create("task", 1, spec)
    assert remote.calls == []
    service.tick("task", 1)
    body = remote.created
    assert body["input"]["product_name"] == "帽子"
    assert body["variant_bindings"] == [{"client_variant_id": "black", "input_sku_index": 1}]
    assert body["input"]["skus"][0]["reference_image_id"] == body["input"]["front_image_id"]
    assert not {"brand_design_card_md", "template_image_id", "parent_thread_id"} & set(
        body["input"]
    )
    data = spec.model_dump()
    data["variants"].append({"client_variant_id": "white", "color_name": "白色"})
    with pytest.raises(ValueError, match="同规格"):
        ImageGenerationInput.model_validate(data)


def test_lost_creation_finds_original_after_repository_restart(setup):
    """验证创建响应丢失后跨仓储重建找回同一任务。"""
    service, remote, spec = setup
    remote.lose_create = True
    service.create("task", 1, spec)
    service.tick("task", 1)
    assert service.repository.get("task").phase == "creating"
    restored = ImageGenerationService(
        ImageGenerationRepository(service.repository.path),
        service.client,
        service.sessions,
        service.assets,
        service.tasks,
        service.reviews,
    )
    restored.tick("task", 1)
    assert restored.get("task")["remote"]["task_id"] == "it_fixture"
    assert len([c for c in remote.calls if c[:2] == ("POST", "/v2/tasks")]) == 1
    restored.create("task", 1, spec)
    changed = spec.model_copy(update={"product_name": "新帽子"})
    with pytest.raises(ValueError, match="不同输入"):
        restored.create("task", 1, changed)


def test_review_command_response_loss_reuses_key_and_stale_token_is_not_reapplied(setup):
    """验证审核响应未知沿用原键，旧凭据不会自动套用。"""
    service, remote, spec = setup
    service.create("task", 1, spec)
    service.tick("task", 1)
    body = {
        "command_id": "review-1",
        "expected_run_no": 1,
        "review_token": "current-token",
        "items": [{"image_key": "main", "decision": "drop"}],
        "reviewer": "",
    }
    service.queue_command("task", 1, "review", body)
    remote.lose_command = True
    service.tick("task", 1)
    assert service.get("task")["commands"][0]["status"] == "pending"
    service.tick("task", 1)
    assert len(remote.command_payloads) == 1
    assert service.get("task")["commands"][0]["status"] == "accepted"
    with pytest.raises(ValueError, match="命令键"):
        service.queue_command("task", 1, "review", {**body, "review_token": "changed"})
    service.queue_command(
        "task", 1, "review", {**body, "command_id": "old", "review_token": "old-token"}
    )
    service.tick("task", 1)
    assert service.get("task")["commands"][-1]["status"] == "rejected"


def test_local_stop_does_not_create_and_unknown_creation_is_found_then_stopped(setup):
    """验证本地停止不创建任务，未知创建先找回再停止。"""
    service, remote, spec = setup
    service.create("task", 1, spec)
    service.stop_all("task")
    service.tick("task", 1)
    assert service.get("task")["phase"] == "stopped"
    assert remote.calls == []
    service.create("task", 2, spec)
    remote.lose_create = True
    service.tick("task", 2)
    service.stop_all("task")
    service.tick("task", 2)
    assert remote.status == "stopped"
    assert len([c for c in remote.calls if c[:2] == ("POST", "/v2/tasks")]) == 1


def test_task_stop_queues_remote_stop_and_query_does_not_resume(setup):
    """验证整任务停止传递到生图，查询不触发恢复。"""
    service, remote, spec = setup
    service.create("task", 1, spec)
    service.tick("task", 1)
    task = service.tasks.load("task")
    TaskStopService(service.tasks, service).stop("task", expected_revision=task.revision)
    service.tick("task", 1)
    assert remote.status == "stopped"
    assert not any(c[1].endswith("/resume") for c in remote.calls)


def test_delivery_preserves_originals_and_explicit_one_to_many_sku_binding(setup):
    """验证原始成品保真、人工整组保护和一图对应多个尺码。"""
    service, remote, spec = setup
    service.create("task", 1, spec)
    service.reviews.capture({"task_id": "task"}, force=True)
    review = service.reviews.get("task")
    service.reviews.save(
        "task",
        review.revision,
        {
            "skus": [
                DraftSku(combination_key=key, sale_values={}).model_dump(mode="json")
                for key in ("black-S", "black-M")
            ]
        },
    )
    service.bind("task", 1, {"black": ["black-S", "black-M"]})
    remote.status = "done"
    service.tick("task", 1)
    # 人工 SKU 整组受保护，自动结果不能覆盖。
    assert service.get("task")["import_status"] == "manual_required"
    review = service.reviews.get("task")
    service.adopt("task", 1, expected_revision=review.revision)
    value = service.repository.get("task")
    review = service.reviews.get("task")
    assert value.import_status == "adopted"
    assert review.product.skus[0].image_url == review.product.skus[1].image_url
    assert review.sources["images"] == "manual_image_delivery"
    assert review.prepared_revision is None
    for image in value.delivery.images:
        file = value.imported_files[image.image_id]
        assert sha256(open(file["original_path"], "rb").read()).hexdigest() == image.sha256
    assert not any(c[1].endswith("/resume") for c in remote.calls)


@pytest.mark.parametrize("dropped_role", ["detail", "main", "sku"])
def test_dropped_slots_are_excluded_and_only_required_images_remain_issues(setup, dropped_role):
    """弃用图位无需补图，缺少主图或 SKU 关联时仍保留真实问题。"""
    service, remote, spec = setup
    service.create("task", 1, spec)
    service.reviews.capture({"task_id": "task"}, force=True)
    review = service.reviews.get("task")
    service.reviews.save(
        "task",
        review.revision,
        {
            "skus": [
                DraftSku(combination_key="black", sale_values={}, stock=1).model_dump(mode="json")
            ]
        },
    )
    service.bind("task", 1, {"black": ["black"]})
    remote.status = "done"
    service.tick("task", 1)
    generation = service.repository.get("task")
    dropped = next(image for image in generation.delivery.images if image.role == dropped_role)
    generation.delivery.images.remove(dropped)
    generation.delivery.dropped.append(DeliverySlot.model_validate(dropped.model_dump()))
    generation.delivery.complete = False
    service.repository.save(generation)

    review = service.reviews.get("task")
    review.failures["images"] = "存在放弃图位或尚未关联的 SKU，请补全图片与规格对应"
    service.reviews._write(review)
    service.adopt("task", 1, expected_revision=review.revision)

    adopted = service.reviews.get("task")
    groups = {"main": "main_images", "detail": "detail_images", "sku": "sku_images"}
    assert getattr(adopted.product.images, groups[dropped_role]) == []
    if dropped_role == "sku":
        assert adopted.image_generation["status"] == "manual"
        assert adopted.failures["images"] == "存在尚未关联的 SKU，请补全图片与规格对应"
        assert adopted.product.skus[0].image_url is None
    else:
        assert adopted.image_generation["status"] == "adopted"
        assert "images" not in adopted.failures
        assert adopted.product.skus[0].image_url
    assert any(issue.field == "images.main_images" for issue in adopted.issues) == (
        dropped_role == "main"
    )


def test_operator_replacement_for_dropped_slot_is_adopted(setup, monkeypatch):
    """弃用槽位已有运营替换图时，继续采用该替换成品。"""
    service, remote, spec = setup
    service.create("task", 1, spec)
    service.reviews.capture({"task_id": "task"}, force=True)
    service.tick("task", 1)
    slot = {"image_key": "detail_10", "role": "detail", "position": 1}
    monkeypatch.setattr(
        service.client,
        "review",
        lambda _: {"task_id": "it_fixture", "generation_revision": 1, "images": [slot]},
    )
    before = service.reviews.get("task")
    saved = service.replace_image("task", 1, slot["image_key"], before.revision, png("red"))
    replacement_url = saved.image_replacements["1:detail_10"]["url"]
    remote.status = "done"
    service.tick("task", 1)
    generation = service.repository.get("task")
    dropped = next(image for image in generation.delivery.images if image.role == "detail")
    generation.delivery.images.remove(dropped)
    generation.delivery.dropped.append(DeliverySlot.model_validate(dropped.model_dump()))
    generation.delivery.complete = False
    service.repository.save(generation)

    service.adopt("task", 1, expected_revision=service.reviews.get("task").revision)

    adopted = service.reviews.get("task")
    assert adopted.product.images.detail_images == [replacement_url]


def test_resumed_review_clears_stale_image_failure_once(setup):
    """补检恢复后只移除图片旧报错，保留人工审核和其他分支的错误。"""
    service, remote, spec = setup
    service.create("task", 1, spec)
    service.tick("task", 1)
    review = service.reviews.get("task")
    review.failures.update(images="上次质检未完成", title="标题待处理")
    review.manual_required = True
    service.reviews._write(review)
    service.tick("task", 1)
    restored = service.reviews.get("task")
    assert restored.failures == {"title": "标题待处理"}
    assert restored.manual_required
    assert restored.image_generation["status"] == "pending"
    service.tick("task", 1)
    assert service.reviews.get("task").revision == restored.revision


def test_delivery_reuses_only_matching_preview_originals(setup, monkeypatch):
    """命中原图直接归档，损坏或仅有缩略图时重新下载对应原图。"""
    service, remote, spec = setup
    service.create("task", 1, spec)
    service.tick("task", 1)
    remote.status = "done"
    images = service.client.delivery("it_fixture").images
    first, second, third = images
    monkeypatch.setattr(service.client, "review", Mock(return_value={
        "task_id": "it_fixture", "generation_revision": 1,
        "images": [{"history": [{"image": first.model_dump()}]}],
    }))
    service.preview("task", 1, first.image_id, thumbnail=True)
    service.artifacts.write_bytes("task", f"image-api/g1/previews/{second.sha256}", b"bad")
    service.artifacts.write_bytes("task", f"image-api/g1/previews/{third.sha256}.240.webp", b"small")
    remote.calls.clear()
    service.tick("task", 1)
    result = service.get("task")
    assert result["import_status"] == "ready"
    assert [path.rsplit("/", 1)[-1] for _, path, _ in remote.calls if "/images/" in path] == [
        second.image_id, third.image_id,
    ]
    for image in images:
        original = Path(result["files"][image.image_id]["original_path"])
        assert original.read_bytes() == remote.files[image.image_id]


def test_download_failure_retries_download_and_keeps_generation(setup):
    """验证文件导入失败只重下载，不重新生成。"""
    service, remote, spec = setup
    service.create("task", 1, spec)
    remote.status = "done"
    remote.bad_download = True
    service.tick("task", 1)
    assert service.get("task")["import_status"] == "downloading"
    assert "摘要" in service.get("task")["last_error"]
    remote.bad_download = False
    service.tick("task", 1)
    assert service.get("task")["import_status"] == "ready"
    assert len([c for c in remote.calls if c[:2] == ("POST", "/v2/tasks")]) == 1


def test_waiting_images_block_assembly_until_manual_takeover(setup):
    """验证生图待处理阻断组装，允许明确转人工补齐。"""
    service, remote, spec = setup
    service.create("task", 1, spec)
    service.reviews.category_service = object()
    review = service.reviews.get("task")
    with pytest.raises(PublishPreconditionError, match="生图尚未"):
        service.reviews.assemble("task", review.revision)
    service.manual("task", 1)
    assert service.reviews.get("task").image_generation["status"] == "manual"
    assert service.reviews.get("task").manual_required


def test_new_version_requires_old_stopped_and_does_not_reuse_upload_ids(setup):
    """验证新版本要求旧任务结束，逻辑素材不跨版本复用。"""
    service, remote, spec = setup
    service.create("task", 1, spec)
    service.tick("task", 1)
    with pytest.raises(ValueError, match="先停止"):
        service.create("task", 2, spec)
    service.queue_command("task", 1, "stop", ImageStopCommand(command_id="stop").model_dump())
    service.tick("task", 1)
    service.create("task", 2, spec)
    assert not service.repository.get("task", 1).selected
    assert service.repository.get("task", 2).remote_materials == {}


def test_task_list_and_detail_read_selected_image_status_without_remote_calls(setup):
    """列表和详情只读当前版本，旧版已完成时仍能显示新版本的本地阶段。"""
    service, remote, spec = setup
    service.tasks.create("no-images")
    client = TestClient(create_app(task_repository=service.tasks, image_generation_service=service))

    def check_status(status):
        """核对生图任务的状态响应。"""
        remote.calls.clear()
        rows = client.get("/api/v2/tasks").json()["items"]
        workflows = {row["task_id"]: row["workflows"] for row in rows}
        assert "images" not in workflows["no-images"]
        image = workflows["task"]["images"]
        assert image["status"] == status
        assert image["max_attempts"] == image["remaining_attempts"] == 0
        assert image == client.get("/api/v2/tasks/task").json()["workflows"]["images"]
        assert remote.calls == []

    service.create("task", 1, spec)
    remote.status = "done"
    service.tick("task", 1)
    check_status("DONE")
    service.create("task", 2, spec)
    check_status("PREPARED")
    remote.status = "waiting_review"
    service.tick("task", 2)
    check_status("WAITING_REVIEW")


def test_task_page_reads_image_history_without_image_service(setup):
    """未启用外部生图服务时，仍可从本地仓储读取历史任务状态。"""
    service, remote, spec = setup
    service.create("task", 1, spec)
    service.stop_all("task")
    service.tick("task", 1)
    client = TestClient(
        create_app(task_repository=service.tasks, image_generation_repository=service.repository)
    )
    rows = client.get("/api/v2/tasks").json()["items"]
    assert rows[0]["workflows"]["images"]["status"] == "STOPPED"
    assert client.get("/api/v2/tasks?page=2").json()["items"] == []
    assert remote.calls == []


def test_resume_replay_requires_explicit_consent_and_service_token_stays_backend(setup):
    """验证同端点重发需要人工确认，服务令牌不暴露给浏览器。"""
    service, remote, spec = setup
    service.create("task", 1, spec)
    service.tick("task", 1)
    app = create_app(task_repository=service.tasks, image_generation_service=service)
    client = TestClient(app)
    path = "/api/v2/tasks/task/image-generations/1/resume"
    body = {"command_id": "resume", "expected_run_no": 1, "allow_uncertain_replay": True}
    assert client.post(path, json=body).status_code == 422
    assert client.post(path, json={**body, "confirmed_replay": True}).status_code == 202
    result = client.get("/api/v2/tasks/task/image-generations").json()
    assert "test-token" not in json.dumps(result)
    assert client.get("/api/v2/tasks/missing/image-generations").status_code == 404
    assert not any(c[1].endswith("/resume") for c in remote.calls)
    service.tick("task", 1)
    assert remote.command_payloads["resume"]["allow_uncertain_replay"] is True
    assert "confirmed_replay" not in remote.command_payloads["resume"]


def test_client_refuses_redirect_and_never_sends_token_to_other_origin():
    """验证下载不跟随重定向，也不把令牌发送到其他源站。"""
    calls = []

    def handler(request):
        """模拟跨源重定向响应并记录实际访问源站。"""
        calls.append(request.url.host)
        return httpx.Response(302, headers={"location": "http://other.test/file"})

    client = ImageGenerationClient(
        "http://image.test", "secret", client=httpx.Client(transport=httpx.MockTransport(handler))
    )
    with pytest.raises(ImageAPIError):
        client.download("task", RemoteImageForTest())
    assert calls == ["image.test"]


def test_disabled_generation_keeps_existing_execution_snapshot():
    """验证未启用生图不改变历史执行快照结构。"""
    value = ListingExecutionInput(
        product_name="帽子",
        product_code="cap",
        category_intent="帽子",
        pricing_intent="specification",
        publish_policy="DRAFT_ONLY",
    )
    assert "image_generation" not in value.model_dump(mode="json")


def test_manual_changes_can_be_explicitly_replaced_by_same_delivery(setup):
    """验证用户能重新明确采用同版成品替换人工图片。"""
    service, remote, spec = setup
    service.create("task", 1, spec)
    service.reviews.capture({"task_id": "task"}, force=True)
    remote.status = "done"
    service.tick("task", 1)
    before = service.reviews.get("task")
    service.reviews.save("task", before.revision, {"images": {"main_images": ["manual.jpg"]}})
    edited = service.reviews.get("task")
    service.adopt("task", 1, expected_revision=edited.revision)
    assert service.reviews.get("task").product.images.main_images != ["manual.jpg"]


def test_operator_replacement_persists_and_enters_delivered_images(setup, monkeypatch):
    """运营图片按图位保存，交付采用后保留，重复采用也不覆盖。"""
    service, remote, spec = setup
    service.create("task", 1, spec)
    service.reviews.capture({"task_id": "task"}, force=True)
    service.tick("task", 1)
    slot = {"image_key": "detail_10", "role": "detail", "position": 1}
    monkeypatch.setattr(
        service.client,
        "review",
        lambda _: {"task_id": "it_fixture", "generation_revision": 1, "images": [slot]},
    )
    before = service.reviews.get("task")
    saved = service.replace_image("task", 1, slot["image_key"], before.revision, png("red"))
    replacement = saved.image_replacements[f"1:{slot['image_key']}"]
    assert saved.revision > before.revision
    assert service.reviews.get("task").image_replacements == saved.image_replacements
    with pytest.raises(RevisionConflictError):
        service.replace_image("task", 1, slot["image_key"], before.revision, png("blue"))
    remote.status = "done"
    service.tick("task", 1)
    delivered = service.reviews.get("task")
    group = {"main": "main_images", "detail": "detail_images", "sku": "sku_images"}[slot["role"]]
    assert replacement["url"] in getattr(delivered.product.images, group)
    service.adopt("task", 1, expected_revision=delivered.revision)
    assert replacement["url"] in getattr(service.reviews.get("task").product.images, group)


def test_operator_replacement_saved_before_delivery_is_used_on_automatic_adoption(
    setup, monkeypatch
):
    """交付前保存的运营替换图会随自动交付进入商品图片。"""
    service, remote, spec = setup
    service.create("task", 1, spec)
    service.reviews.capture({"task_id": "task"}, force=True)
    service.tick("task", 1)
    slot = {"image_key": "detail_10", "role": "detail", "position": 1}
    monkeypatch.setattr(
        service.client,
        "review",
        lambda _: {
            "task_id": "it_fixture",
            "generation_revision": 1,
            "images": [slot],
        },
    )

    before = service.reviews.get("task")
    saved = service.replace_image("task", 1, slot["image_key"], before.revision, png("red"))
    replacement = saved.image_replacements[f"1:{slot['image_key']}"]
    assert saved.product.images.detail_images == []
    assert "images" not in saved.manual_fields

    remote.status = "done"
    service.tick("task", 1)

    adopted = service.reviews.get("task")
    assert service.get("task")["import_status"] == "adopted"
    assert replacement["url"] in adopted.product.images.detail_images


def test_uncertain_create_stop_waits_for_lookup_without_reposting(setup):
    """验证未知创建请求在停止后只查询，不补发创建。"""
    service, remote, spec = setup
    remote.lose_create = True
    service.create("task", 1, spec)
    service.tick("task", 1)
    remote.created = None  # 模拟原请求是否接受尚无法查明
    service.stop_all("task")
    service.tick("task", 1)
    assert service.repository.get("task").phase == "creating"
    assert len([c for c in remote.calls if c[:2] == ("POST", "/v2/tasks")]) == 1


def test_malformed_create_response_stays_unknown_and_finds_original(setup):
    """验证创建响应格式错误仍保留原意图，不生成新任务。"""
    service, remote, spec = setup
    remote.invalid_create_response = True
    service.create("task", 1, spec)
    service.tick("task", 1)
    assert service.repository.get("task").phase == "creating"
    with pytest.raises(ValueError, match="先停止"):
        service.create("task", 2, spec)
    service.tick("task", 1)
    assert service.repository.get("task").remote.task_id == "it_fixture"
    assert len([c for c in remote.calls if c[:2] == ("POST", "/v2/tasks")]) == 1


def test_pending_stop_cancels_unsent_review_and_later_resume_is_explicit(setup):
    """验证停止阻止未发审核，后续恢复仍须明确命令。"""
    service, remote, spec = setup
    service.create("task", 1, spec)
    service.tick("task", 1)
    service.queue_command(
        "task",
        1,
        "review",
        {
            "command_id": "not-sent",
            "expected_run_no": 1,
            "review_token": "current-token",
            "items": [{"image_key": "main", "decision": "drop"}],
        },
    )
    service.stop_all("task")
    service.tick("task", 1)
    assert "not-sent" not in remote.command_payloads
    assert service.get("task")["commands"][0]["status"] == "cancelled"
    service.queue_command(
        "task",
        1,
        "resume",
        {"command_id": "explicit-resume", "expected_run_no": 1, "allow_uncertain_replay": False},
    )
    service.tick("task", 1)
    assert "explicit-resume" in remote.command_payloads


def test_cleanup_requires_remote_stop_confirmation(setup):
    """验证删除本地商品前必须确认远端生图停止。"""
    from auto_listing.services.task_cleanup_service import TaskCleanupService
    from auto_listing.domain.errors import TaskDeletionNotAllowedError

    service, remote, spec = setup
    service.create("task", 1, spec)
    service.tick("task", 1)
    stopped = TaskStopService(service.tasks, service).stop(
        "task", expected_revision=service.tasks.load("task").revision
    )
    cleanup = TaskCleanupService(
        service.tasks, service.artifacts, image_generation_repository=service.repository
    )
    with pytest.raises(TaskDeletionNotAllowedError, match="停止尚未确认"):
        cleanup.delete_manual("task", expected_revision=stopped.revision)
    service.tick("task", 1)
    previous_request = service.repository.get("task").client_request_id
    previous_owner = remote.created["client_task_id"]
    cleanup.delete_manual("task", expected_revision=stopped.revision)
    assert service.repository.list("task") == []
    # 同一飞书行重新领取时，商品编号和首版版本号均会重复。
    service.tasks.create("task", shop_id="jumiao")
    service.create("task", 1, spec)
    new_request = service.repository.get("task").client_request_id
    assert new_request != previous_request
    service.create("task", 1, spec)
    assert service.repository.get("task").client_request_id == new_request
    service.tick("task", 1)
    new_owner = remote.created["client_task_id"]
    assert new_owner != previous_owner
    assert remote.upload_owners == [previous_owner, new_owner]
    assert service.get("task")["phase"] == "active"
    service.create("task", 2, spec)
    assert service.repository.get("task", 2).client_task_id == new_owner


def test_existing_image_record_keeps_original_remote_owner(setup):
    """升级前已发出的请求必须按旧商品号找回，不能另发创建请求。"""
    service, remote, spec = setup
    service.create("task", 1, spec)
    record = service.repository.get("task")
    legacy = record.model_validate(record.model_dump(exclude={"client_task_id"}))
    service.repository.save(legacy)
    remote.lose_create = True
    service.tick("task", 1)
    service.tick("task", 1)
    assert remote.created["client_task_id"] == "task"
    assert service.get("task")["phase"] == "active"
    assert sum(path == "/v2/tasks" for _, path, _ in remote.calls) == 1


def test_persistent_manual_takeover_is_authoritative_for_assembly(setup):
    """人工接管已落盘时，不依赖可能尚未刷新的表单状态副本。"""
    service, remote, spec = setup
    service.create("task", 1, spec)
    service.reviews.capture({"task_id": "task"}, force=True)
    value = service.repository.get("task")
    value.manual_takeover = True
    service.repository.save(value)
    service.reviews.category_service = object()
    review = service.reviews.get("task")
    result = service.reviews.assemble("task", review.revision)
    assert result.issues  # 缺失商品资料仍按表单字段返回，生图不再拦截。


def RemoteImageForTest():
    """构造下载限制回归使用的图片元信息。"""
    from auto_listing.domain.image_generation import RemoteImage

    return RemoteImage.model_validate(info("image", png("black")))
