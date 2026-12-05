"""人工接管使用隔离存储及明确的测试网关，不调用真实发布。"""

from io import BytesIO

from PIL import Image
import pytest
from fastapi.testclient import TestClient

from auto_listing.agent.checkpoint_config import CheckpointConfig
from auto_listing.agent.listing_agent_graph import run_listing_agent
from auto_listing.domain.agent_session import (
    AgentSession,
    ListingGoal,
    PublishPolicy,
    ListingAction,
)
from auto_listing.domain.draft import DraftSaleProperty, DraftSaleValue, DraftSku
from auto_listing.domain.errors import (
    PublishPreconditionError,
    PublishUnknownError,
    RevisionConflictError,
)
from auto_listing.domain.title_capability import (
    TitleCapabilityResult,
    BusinessStatus,
    ExecutionStatus,
)
from auto_listing.domain.attribute_capability import AttributeCapabilityResult
from auto_listing.domain.marketplace import CategorySelection
from auto_listing.domain.task import TaskState
from auto_listing.services.listing_review_service import ListingReviewService, REVIEW_PATH
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.draft_store import DraftStore
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository
from auto_listing.web.server import create_app
from tests.unit.test_publish_workflow import _create_ready_workflow, FakePublisher


@pytest.fixture
def service(tmp_path):
    tasks = SQLiteTaskRepository(tmp_path / "tasks.db")
    tasks.create("recover", auto_publish=True)
    return ListingReviewService(tasks, DraftStore(tmp_path), ArtifactStore(tmp_path))


def failure_state(policy=PublishPolicy.AUTO):
    return {
        "task_id": "recover",
        "goal": ListingGoal(action=ListingAction.CREATE_LISTING, publish_policy=policy),
        "title_result": TitleCapabilityResult(
            execution_status=ExecutionStatus.FAILED,
            business_status=BusinessStatus.FAILED,
            publishable=False,
            all_candidates=["未审核候选"],
            failure_reason="图搜达到最大重试",
        ),
        "image_result": {
            "main_images": ["https://example.test/main.jpg"],
            "detail_images": [],
            "sku_images": [],
        },
    }


def test_failed_branch_keeps_images_and_latches_manual_review_across_restart(service):
    assert service.capture(failure_state(), force=True)
    review = service.get("recover")
    assert review.manual_required
    assert review.product.images.main_images
    assert review.product.selected_title == ""
    assert {i.field for i in review.issues} >= {"category", "selected_title", "skus"}
    assert service.tasks.load("recover").state is TaskState.REVIEW_REQUIRED
    assert not service.tasks.load("recover").auto_publish
    restored = ListingReviewService(service.tasks, service.drafts, service.artifacts)
    recovered = failure_state()
    recovered["title_result"] = TitleCapabilityResult(
        execution_status=ExecutionStatus.COMPLETED,
        business_status=BusinessStatus.SUCCESS,
        publishable=True,
        selected_title="自动恢复标题",
        valid_count=1,
    )
    restored.capture(recovered)
    assert restored.get("recover").manual_required


def test_incomplete_save_and_late_results_do_not_overwrite_manual_fields(service):
    service.capture(failure_state(), force=True)
    first = service.get("recover")
    saved = service.save(
        "recover", first.revision, {"selected_title": "人工短标题", "images": {"main_images": []}}
    )
    assert any(i.field == "category" for i in saved.issues)
    assert any(i.field == "selected_title" and i.severity == "warning" for i in saved.issues)
    service.capture(failure_state())
    latest = service.get("recover")
    assert latest.product.selected_title == "人工短标题"
    assert latest.product.images.main_images == []
    assert latest.sources["selected_title"] == "manual"
    assert latest.candidates["images"]["main_images"]
    with pytest.raises(RevisionConflictError):
        service.save("recover", first.revision, {"selected_title": "旧页面覆盖"})


@pytest.mark.parametrize("policy", [PublishPolicy.AUTO, PublishPolicy.DRAFT_ONLY])
def test_original_policy_persists(service, policy):
    service.capture(failure_state(policy), force=True)
    assert service.get("recover").publish_policy == policy.value


def test_input_category_survives_failed_attribute_branch_and_loads_schema_independently(service):
    from unittest.mock import Mock
    from auto_listing.domain.marketplace import CategoryCandidate
    from tests.unit.test_phase3_form_and_graph import schema

    service.capture({**failure_state(), "category_intent": "类目"}, force=True)
    gateway = Mock()
    gateway.search.return_value = [CategoryCandidate(category_id=3, name="类目", is_leaf=True)]
    gateway.get_schema_for_category.return_value = (
        CategorySelection(category_id=3, name="类目", scene="popular"), schema())
    service.category_service = gateway
    review = service.resolve_input_category("recover", service.get("recover").revision)
    assert review.input_context["category_intent"] == "类目"
    assert review.product.category.category_id == 3
    assert review.product.attributes
    assert review.category_resolution["status"] == "ready"
    assert review.manual_required
    gateway.search.assert_called_once_with("类目")


def test_category_authorization_error_keeps_known_input_and_reports_real_failure(service):
    from unittest.mock import Mock

    service.capture({**failure_state(), "category_intent": "成人帽"}, force=True)
    gateway = Mock()
    gateway.search.side_effect = RuntimeError("HTTP 401: Request need user authorized")
    service.category_service = gateway
    review = service.resolve_input_category("recover", service.get("recover").revision)
    assert review.input_context["category_intent"] == "成人帽"
    assert review.product.category is None
    assert "授权" in review.category_resolution["message"]
    assert "401" in review.category_resolution["detail"]
    assert review.collection_complete


def test_assembly_cannot_start_before_all_branches_finish(service):
    service.capture(failure_state())
    service.category_service = object()
    with pytest.raises(PublishPreconditionError, match="三路能力尚未全部结束"):
        service.assemble("recover", service.get("recover").revision)


def test_all_publish_entries_require_current_review_version(tmp_path):
    publisher = FakePublisher()
    workflow, tasks, drafts, artifacts = _create_ready_workflow(
        tmp_path, publisher, auto_publish=True
    )
    manifest = artifacts.read_json("JOB-1", "publish_manifest.json")
    record = {
        "revision": 4,
        "prepared_revision": 4,
        "payload_sha256": manifest["payload_sha256"],
        "publish_policy": "AUTO",
        "manual_required": True,
    }
    artifacts.write_json("JOB-1", REVIEW_PATH, record)
    with pytest.raises(PublishPreconditionError):
        workflow.publish_automatically("JOB-1")
    with pytest.raises(PublishPreconditionError):
        workflow.publish("JOB-1", "PUBLISH-JOB-1")
    with pytest.raises(PublishPreconditionError):
        workflow.publish_reviewed("JOB-1", 3, manifest["payload_sha256"])
    assert publisher.calls == 0
    result = workflow.publish_reviewed("JOB-1", 4, manifest["payload_sha256"])
    assert result["item_id"]
    assert workflow.publish_reviewed("JOB-1", 4, manifest["payload_sha256"]) == result
    assert publisher.calls == 1


def test_draft_only_cannot_be_upgraded_by_confirmation(tmp_path):
    publisher = FakePublisher()
    workflow, _, _, artifacts = _create_ready_workflow(tmp_path, publisher)
    manifest = artifacts.read_json("JOB-1", "publish_manifest.json")
    artifacts.write_json(
        "JOB-1",
        REVIEW_PATH,
        {
            "revision": 1,
            "prepared_revision": 1,
            "payload_sha256": manifest["payload_sha256"],
            "publish_policy": "DRAFT_ONLY",
        },
    )
    with pytest.raises(PublishPreconditionError, match="仅生成草稿"):
        workflow.publish_reviewed("JOB-1", 1, manifest["payload_sha256"])
    assert publisher.calls == 0


@pytest.mark.asyncio
async def test_external_probe_has_deadline_and_old_checkpoint_never_restarts_timer():
    import asyncio
    import time
    from types import SimpleNamespace
    from auto_listing.agent.listing_agent_graph import _ready_external_interrupts

    async def stalled(_):
        await asyncio.sleep(10)

    snapshot = SimpleNamespace(
        values={"deadline_at": time.time() + 0.02},
        tasks=[
            SimpleNamespace(
                name="execute_title",
                interrupts=[SimpleNamespace(id="external", value={"type": "WAITING_EXTERNAL"})],
            ),
        ],
    )
    args = dict(
        title_executor=stalled,
        attribute_dependencies=None,
        checkpoint_config=None,
        attribute_executor=None,
        image_executor=None,
    )
    assert await asyncio.wait_for(_ready_external_interrupts(snapshot, **args), 1) == {
        "external": True
    }
    snapshot.values = {}
    args["title_executor"] = lambda _: pytest.fail("旧断点缺计时数据不应再次请求外部服务")
    assert await _ready_external_interrupts(snapshot, **args) == {"external": True}


def test_unknown_publish_result_cannot_be_submitted_twice(tmp_path):
    class UnknownPublisher(FakePublisher):
        def publish_product(self, payload):
            self.calls += 1
            raise TimeoutError("测试网络结果未知")

    publisher = UnknownPublisher()
    workflow, _, _, artifacts = _create_ready_workflow(tmp_path, publisher)
    manifest = artifacts.read_json("JOB-1", "publish_manifest.json")
    digest = manifest["payload_sha256"]
    artifacts.write_json(
        "JOB-1",
        REVIEW_PATH,
        {
            "revision": 1,
            "prepared_revision": 1,
            "payload_sha256": digest,
            "publish_policy": "CONFIRM_BEFORE_PUBLISH",
        },
    )
    with pytest.raises(PublishUnknownError):
        workflow.publish_reviewed("JOB-1", 1, digest)
    with pytest.raises((PublishUnknownError, PublishPreconditionError)):
        workflow.publish_reviewed("JOB-1", 1, digest)
    assert publisher.calls == 1


def test_two_service_instances_cannot_overwrite_same_revision(service):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    service.capture(failure_state(), force=True)
    revision = service.get("recover").revision
    other = ListingReviewService(
        service.tasks, service.drafts, ArtifactStore(service.artifacts.root)
    )
    barrier = Barrier(2)

    def save(instance, title):
        barrier.wait(timeout=5)
        try:
            return instance.save("recover", revision, {"selected_title": title})
        except RevisionConflictError:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda args: save(*args), [(service, "编辑一"), (other, "编辑二")]))
    assert results.count("conflict") == 1
    winner = next(value for value in results if value != "conflict")
    assert service.get("recover").product.selected_title == winner.product.selected_title


def test_sku_image_binding_syncs_and_reports_conflicting_images(service):
    service.capture(failure_state(), force=True)
    product = service.get("recover").product
    product.images.sku_images = ["https://example.test/red.jpg", "https://example.test/other.jpg"]
    product.sale_properties = {
        "p-1": DraftSaleProperty(
            name="p-1",
            property_id=1,
            label="颜色",
            required=True,
            support_img=True,
            values=[DraftSaleValue(value="red", text="红色")],
        )
    }
    product.skus = [
        DraftSku(
            combination_key="red",
            sale_values={"p-1": "red"},
            price="1",
            stock=1,
            image_url=product.images.sku_images[0],
        )
    ]
    service._validate(product)
    assert product.sale_properties["p-1"].values[0].image_url == product.images.sku_images[0]
    product.skus.append(
        product.skus[0].model_copy(
            update={"combination_key": "other", "image_url": product.images.sku_images[1]}
        )
    )
    assert any("多张不同" in issue.message for issue in service._validate(product))


def test_video_sources_cannot_be_ambiguous(service):
    service.capture(failure_state(), force=True)
    product = service.get("recover").product
    product.videos.main_video_url = "https://example.test/video.mp4"
    product.videos.main_video_local_path = "inputs/video.mp4"
    assert any("同时选择" in issue.message for issue in service._validate(product))


@pytest.mark.asyncio
async def test_multiple_failed_branches_join_review_without_running_publish(service, tmp_path):
    service.tasks.save(
        service.tasks.load("recover").model_copy(update={"state": TaskState.CONTEXT_READY}), 0
    )
    calls = []

    async def bad_title(_):
        raise RuntimeError("同行链接获取失败")

    async def attributes(_):
        calls.append("attributes")
        return AttributeCapabilityResult(
            execution_status=ExecutionStatus.FAILED,
            business_status=BusinessStatus.FAILED,
            publishable=False,
            failure_reason="聚水潭失败",
            partial_artifacts={"peer_evidence": {"peer_count": 2}},
        )

    def images(_):
        calls.append("images")
        raise RuntimeError("Coze失败")

    session = AgentSession(
        session_id="session-recovery",
        active_task_id="recover",
        goal=ListingGoal(action=ListingAction.CREATE_LISTING, publish_policy=PublishPolicy.AUTO),
    )
    result = await run_listing_agent(
        session,
        "",
        checkpoint_config=CheckpointConfig(tmp_path / "checkpoint.db"),
        title_executor=bad_title,
        attribute_executor=attributes,
        image_executor=images,
        review_handler=service.capture,
        publisher=lambda _: pytest.fail("异常任务不得自动发布"),
    )
    assert result["session_status"] == "REVIEW_REQUIRED"
    assert set(calls) == {"attributes", "images"}
    assert (
        service.get("recover").candidates["attributes"]["partial_artifacts"]["peer_evidence"][
            "peer_count"
        ]
        == 2
    )


def test_api_saves_partial_materials_and_checks_media_ownership(service):
    service.capture(failure_state(), force=True)
    app = create_app(task_repository=service.tasks, listing_review_service=service)
    with TestClient(app) as client:
        review = client.get("/api/v2/tasks/recover/review").json()
        saved = client.patch(
            "/api/v2/tasks/recover/review",
            json={
                "expected_revision": review["revision"],
                "changes": {"selected_title": "人工标题"},
            },
        )
        assert saved.status_code == 200
        assert saved.json()["product"]["selected_title"] == "人工标题"
        assert (
            client.get(
                "/api/v2/tasks/recover/review/asset", params={"source": "/etc/passwd"}
            ).status_code
            == 404
        )
        stream = BytesIO()
        Image.new("RGB", (40, 40), "red").save(stream, format="PNG")
        uploaded = client.post(
            "/api/v2/tasks/recover/review/media",
            files={"file": ("image.png", stream.getvalue(), "image/png")},
        )
        assert uploaded.status_code == 200
        assert client.get(uploaded.json()["preview_url"]).status_code == 200


def test_stopped_task_cannot_be_reopened(service):
    service.capture(failure_state(), force=True)
    task = service.tasks.load("recover")
    service.tasks.save(task.model_copy(update={"state": TaskState.WORKFLOW_STOPPED}), task.revision)
    with pytest.raises(PublishPreconditionError):
        service.save("recover", service.get("recover").revision, {"selected_title": "新标题"})


def test_manual_short_title_can_prepare_real_payload_and_edit_invalidates_it(service):
    import httpx
    from auto_listing.adapters.alibaba_listing_mapper import AlibabaListingMapper
    from auto_listing.orchestration.payload_workflow import PayloadWorkflow
    from auto_listing.orchestration.publish_workflow import PublishWorkflow
    from auto_listing.storage.upload_store import UploadStore
    from auto_listing.storage.upload_event_store import UploadEventStore
    from auto_listing.services.temporary_image_workspace import TemporaryImageWorkspace
    from tests.unit.test_payload_workflow import FakeAlbumClient

    raw = {
        "data": {
            "title": {
                "type": "title",
                "fields": {"uiType": "input", "label": "标题", "required": True},
            }
        },
        "hierarchy": {"root": "title", "structure": {"title": []}},
    }

    class Category:
        def get_schema_for_category(self, category_id):
            return CategorySelection(category_id=category_id, name="测试类目", scene="popular"), raw

        def get_sub_schema(self, *_):
            return {"data": {}}

    service.category_service = Category()
    service.capture(failure_state(), force=True)
    review = service.select_category("recover", service.get("recover").revision, 1001)
    stream = BytesIO()
    Image.new("RGB", (80, 80), "blue").save(stream, format="PNG")
    media = service.upload_image("recover", stream.getvalue())
    review = service.save(
        "recover",
        review.revision,
        {
            "selected_title": "人工杯子",
            "images": {"main_images": [media["url"]]},
            "skus": [
                DraftSku(
                    combination_key="manual", sale_values={}, price="9.9", stock=10
                ).model_dump(mode="json")
            ],
        },
    )
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: pytest.fail("本地图片不得请求远程下载"))
    ) as client:
        service.payload_workflow = PayloadWorkflow(
            service.tasks,
            service.drafts,
            service.artifacts,
            UploadStore(service.artifacts.root),
            UploadEventStore(service.artifacts.root),
            AlibabaListingMapper(),
            lambda: TemporaryImageWorkspace(client),
            FakeAlbumClient(),
            client,
            "测试相册",
        )
        assembled = service.assemble("recover", review.revision)
        assert assembled.assembled_revision == assembled.revision
        assert service.tasks.load("recover").state is TaskState.DRAFT_READY
        assert not service.artifacts.exists("recover", "publish_manifest.json")
        prepared = service.prepare("recover", assembled.revision)
    assert not [i for i in prepared.issues if i.severity == "error"], prepared.model_dump_json()
    assert prepared.prepared_revision == prepared.revision
    assert prepared.payload_sha256
    assert any(i.severity == "warning" for i in prepared.issues)
    assert service.tasks.load("recover").state is TaskState.READY_FOR_PUBLISH
    publisher = FakePublisher()
    workflow = PublishWorkflow(service.tasks, service.drafts, service.artifacts, publisher)
    changed = service.save("recover", prepared.revision, {"selected_title": "修改后的标题"})
    assert changed.prepared_revision is None
    with pytest.raises(PublishPreconditionError):
        workflow.publish_reviewed("recover", prepared.revision, prepared.payload_sha256)
    assert publisher.calls == 0

    def stop_during_schema(*_):
        task = service.tasks.load("recover")
        service.tasks.save(
            task.model_copy(update={"state": TaskState.WORKFLOW_STOPPED}), task.revision
        )
        return {"data": {}}

    service.category_service.get_sub_schema = stop_during_schema
    stopped = service.prepare("recover", changed.revision)
    assert service.tasks.load("recover").state is TaskState.WORKFLOW_STOPPED
    assert stopped.prepared_revision is None
