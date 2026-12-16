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
    """为测试建立隔离的资料库和任务。"""
    tasks = SQLiteTaskRepository(tmp_path / "tasks.db")
    tasks.create("recover", auto_publish=True)
    return ListingReviewService(tasks, DraftStore(tmp_path), ArtifactStore(tmp_path))


def failure_state(policy=PublishPolicy.AUTO):
    """构造需要人工恢复的任务状态。"""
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
    }


def test_failed_branch_keeps_images_and_latches_manual_review_across_restart(service):
    """验证失败分支保留图片且重启后仍需人工审核。"""
    assert service.capture(failure_state(), force=True)
    review = service.get("recover")
    assert review.manual_required
    assert review.product.images.main_images == []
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
    """验证延迟返回的结果不覆盖人工修改。"""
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
    assert set(latest.candidates) == {"title"}
    with pytest.raises(RevisionConflictError):
        service.save("recover", first.revision, {"selected_title": "旧页面覆盖"})


@pytest.mark.parametrize("policy", [PublishPolicy.AUTO, PublishPolicy.DRAFT_ONLY])
def test_original_policy_persists(service, policy):
    """验证原始发布策略持久化。"""
    service.capture(failure_state(policy), force=True)
    assert service.get("recover").publish_policy == policy.value


def test_input_category_survives_failed_attribute_branch_and_loads_schema_independently(service):
    """验证属性失败后仍能单独加载输入类目的规则。"""
    from unittest.mock import Mock
    from auto_listing.domain.marketplace import CategoryCandidate
    from tests.unit.test_phase3_form_and_graph import schema

    service.capture({**failure_state(), "category_intent": "类目"}, force=True)
    gateway = Mock()
    gateway.search.return_value = [CategoryCandidate(category_id=3, name="类目", is_leaf=True)]
    gateway.get_schema_for_category.return_value = (
        CategorySelection(category_id=3, name="类目", scene="popular"),
        schema(),
    )
    service.category_service = gateway
    review = service.resolve_input_category("recover", service.get("recover").revision)
    assert review.input_context["category_intent"] == "类目"
    assert review.product.category.category_id == 3
    assert review.product.attributes
    assert review.category_resolution["status"] == "ready"
    assert review.manual_required
    gateway.search.assert_called_once_with("类目")


def test_category_authorization_error_keeps_known_input_and_reports_real_failure(service):
    """验证类目授权错误保留已知输入并呈现真实原因。"""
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
    """验证各分支完成前不能开始组装。"""
    service.capture(failure_state())
    service.category_service = object()
    with pytest.raises(PublishPreconditionError, match="三路能力尚未全部结束"):
        service.assemble("recover", service.get("recover").revision)


def test_all_publish_entries_require_current_review_version(tmp_path):
    """验证各发布入口必须使用当前审核版本。"""
    publisher = FakePublisher()
    workflow, tasks, drafts, artifacts = _create_ready_workflow(
        tmp_path, publisher, auto_publish=True
    )
    manifest = artifacts.read_json("JOB-1", "publish_manifest.json")
    record = {
        "revision": 4,
        "prepared_revision": 4,
        "confirmed_revision": 4,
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
    """验证仅草稿策略不可通过确认升级为发布。"""
    publisher = FakePublisher()
    workflow, _, _, artifacts = _create_ready_workflow(tmp_path, publisher)
    manifest = artifacts.read_json("JOB-1", "publish_manifest.json")
    artifacts.write_json(
        "JOB-1",
        REVIEW_PATH,
        {
            "revision": 1,
            "prepared_revision": 1,
            "confirmed_revision": 1,
            "payload_sha256": manifest["payload_sha256"],
            "publish_policy": "DRAFT_ONLY",
        },
    )
    with pytest.raises(PublishPreconditionError, match="仅生成草稿"):
        workflow.publish_reviewed("JOB-1", 1, manifest["payload_sha256"])
    assert publisher.calls == 0


def test_unknown_publish_result_cannot_be_submitted_twice(tmp_path):
    """验证发布结果未知时不会重复提交。"""
    class UnknownPublisher(FakePublisher):
        """模拟提交后结果未知的发布端。"""
        def publish_product(self, payload):
            """模拟结果不确定的商品发布。"""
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
            "confirmed_revision": 1,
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
    """验证两个实例无法覆盖同一资料版本。"""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    service.capture(failure_state(), force=True)
    revision = service.get("recover").revision
    other = ListingReviewService(
        service.tasks, service.drafts, ArtifactStore(service.artifacts.root)
    )
    barrier = Barrier(2)

    def save(instance, title):
        """从指定服务实例发起一次资料修改。"""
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
    """验证规格图同步并报告冲突。"""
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
    """验证视频来源不得存在歧义。"""
    service.capture(failure_state(), force=True)
    product = service.get("recover").product
    product.videos.main_video_url = "https://example.test/video.mp4"
    product.videos.main_video_local_path = "inputs/video.mp4"
    assert any("同时选择" in issue.message for issue in service._validate(product))


@pytest.mark.asyncio
async def test_multiple_failed_branches_join_review_without_running_publish(service, tmp_path):
    """验证多个分支失败时汇入审核且不发布。"""
    service.tasks.save(
        service.tasks.load("recover").model_copy(update={"state": TaskState.CONTEXT_READY}), 0
    )
    calls = []

    async def bad_title(_):
        """模拟标题分支异常。"""
        raise RuntimeError("同行链接获取失败")

    async def attributes(_):
        """模拟属性分支失败。"""
        calls.append("attributes")
        return AttributeCapabilityResult(
            execution_status=ExecutionStatus.FAILED,
            business_status=BusinessStatus.FAILED,
            publishable=False,
            failure_reason="聚水潭失败",
            partial_artifacts={"peer_evidence": {"peer_count": 2}},
        )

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
        review_handler=service.capture,
    )
    assert result["session_status"] == "REVIEW_REQUIRED"
    assert set(calls) == {"attributes"}
    assert (
        service.get("recover").candidates["attributes"]["partial_artifacts"]["peer_evidence"][
            "peer_count"
        ]
        == 2
    )


def test_api_saves_partial_materials_and_checks_media_ownership(service):
    """验证部分资料可保存且素材按任务隔离。"""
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
    """验证停止的任务不能重开。"""
    service.capture(failure_state(), force=True)
    task = service.tasks.load("recover")
    service.tasks.save(task.model_copy(update={"state": TaskState.WORKFLOW_STOPPED}), task.revision)
    with pytest.raises(PublishPreconditionError):
        service.save("recover", service.get("recover").revision, {"selected_title": "新标题"})


def test_manual_short_title_can_prepare_real_payload_and_edit_invalidates_it(service):
    """验证人工短标题可生成参数且再次修改使参数失效。"""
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
        """模拟商品审核使用的类目规则。"""
        def get_schema_for_category(self, category_id):
            """返回隔离测试用的指定类目规则。"""
            return CategorySelection(category_id=category_id, name="测试类目", scene="popular"), raw

        def get_sub_schema(self, *_):
            """模拟动态属性查询。"""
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
        """在动态属性查询中模拟用户停止任务。"""
        task = service.tasks.load("recover")
        service.tasks.save(
            task.model_copy(update={"state": TaskState.WORKFLOW_STOPPED}), task.revision
        )
        return {"data": {}}

    service.category_service.get_sub_schema = stop_during_schema
    stopped = service.prepare("recover", changed.revision)
    assert service.tasks.load("recover").state is TaskState.WORKFLOW_STOPPED
    assert stopped.prepared_revision is None


def test_measurement_photos_stay_in_task_and_block_when_sku_changes(service):
    """验证实测图不能跨任务或跨规格复用。"""
    service.capture(failure_state(), force=True)
    path = "/api/v2/tasks/recover/review"
    stream = BytesIO()
    Image.new("RGB", (40, 40), "blue").save(stream, format="PNG")
    with TestClient(create_app(task_repository=service.tasks, listing_review_service=service)) as client:
        uploaded = client.post(path + "/media", files={"file": ("actual.png", stream.getvalue(), "image/png")})
        name = uploaded.json()["preview_url"].split("/")[-1]
        review = client.get(path).json()
        photos = {"sku_key": "SKU-1", "weight": name, "dimensions": name}
        response = client.patch(path, json={"expected_revision": review["revision"], "changes": {
            "measurement": photos, "skus": [{"combination_key": "SKU-1", "sale_values": {}}],
        }})
        assert response.status_code == 200
        assert response.json()["product"]["measurement"] == photos
        assert not any(i["field"] == "measurement" for i in response.json()["issues"])
        assert "measurement" in response.json()["manual_fields"]
        response = client.patch(path, json={"expected_revision": response.json()["revision"], "changes": {
            "skus": [{"combination_key": "SKU-2", "sale_values": {}}],
        }})
        assert any(i["field"] == "measurement" for i in response.json()["issues"])
        revision = response.json()["revision"]
        photos["weight"] = "f" * 64 + ".jpg"
        assert client.patch(path, json={"expected_revision": revision, "changes": {"measurement": photos}}).status_code == 422
        assert client.get(path).json()["revision"] == revision


def test_title_selling_points_fill_custom_attribute_and_preserve_manual_edits(service):
    """验证标题卖点自动填充并保留人工修改。"""
    state = failure_state()
    state["title_result"] = TitleCapabilityResult(
        execution_status=ExecutionStatus.COMPLETED,
        business_status=BusinessStatus.SUCCESS, publishable=True,
        selected_title="测试标题", selling_points=["柔软回弹", "趣味互动"],
    )
    service.capture(state, force=True)
    review = service.get("recover")
    assert [(a.propName, a.text) for a in review.product.custom_attributes] == [
        ("核心卖点", "柔软回弹、趣味互动")]
    review = service.save("recover", review.revision, {
        "custom_attributes": [{"propName": "核心卖点", "text": "运营确认卖点"}],
    })
    state["title_result"].selling_points = ["自动更新的卖点"]
    service.capture(state, force=True)
    assert service.get("recover").product.custom_attributes[0].text == "运营确认卖点"


def test_custom_services_preflight_respects_current_category_and_manual_edits(service):
    """验证自动补选、手动覆盖、失效拦截、空类目及换类目重新匹配的完整审核过程。"""
    from types import SimpleNamespace
    from unittest.mock import Mock

    raw = {
        "global": {"systemParam": {"catIds": "1>2>1001"}},
        "data": {
            "title": {"type": "title", "fields": {"uiType": "input", "label": "标题"}},
            "supplyType": {"fields": {
                "uiType": "cbu_supply_type", "label": "供货方式", "value": [1],
                "dataSource": [{"value": 1, "text": "现货"}, {"value": 2, "text": "定制"}],
            }},
        },
        "hierarchy": {"root": "title", "structure": {"title": ["supplyType"]}},
    }
    props = [{"propId": -7, "type": "radio", "dataStr": [{"id": 11}, {"id": 12}]},
             {"propId": 9, "dataStr": [{"id": 13}, {"id": 14}]}]
    gateway = Mock()
    gateway.query_custom_services.return_value = {
        "result": {"success": True, "model": {"sellerCustomService": {"customServiceProps": props}}}
    }
    gateway.recent_category_offer_ids.return_value = []
    service.category_service = SimpleNamespace(
        gateway=gateway,
        get_schema_for_category=lambda cid: (
            CategorySelection(category_id=cid, name="模拟类目", scene="popular"), raw
        ),
        get_sub_schema=lambda *_: {"data": {}},
    )
    service.capture(failure_state(), force=True)
    review = service.select_category("recover", service.get("recover").revision, 1001)
    stream = BytesIO()
    Image.new("RGB", (80, 80), "blue").save(stream, format="PNG")
    media = service.upload_image("recover", stream.getvalue())
    saved = service.save("recover", review.revision, {
        "selected_title": "定制测试", "images": {"main_images": [media["url"]]},
        "skus": [DraftSku(combination_key="manual", sale_values={}, price="9.9", stock=10).model_dump(mode="json")],
    })
    auto = service.assemble("recover", saved.revision)
    assert auto.assembled_revision == auto.revision, auto.issues
    assert auto.product.customization.value_ids == [11, 13, 14]

    def assemble_with(revision, values):
        """通过人工资料入口保存选择并重新组装。"""
        changed = service.save("recover", revision, {"customization": {
            "enabled": bool(values),
            "selections": [{"prop_id": -7, "value_ids": values}] if values else [],
        }})
        return service.assemble("recover", changed.revision)

    for invalid in ([11, 12], [99]):
        auto = assemble_with(auto.revision, invalid)
        assert any("定制服务选择已失效" in i.message for i in auto.issues)
    manual = assemble_with(auto.revision, [12])
    assert manual.assembled_revision == manual.revision
    assert service.drafts.load("recover").customization.value_ids == [12]
    cleared = assemble_with(manual.revision, [])
    assert not cleared.product.customization.enabled
    assert cleared.product.trade["supplyType"] == [1, 2]
    raw["global"]["systemParam"]["catIds"] = "1>2>1002"
    changed = service.select_category("recover", cleared.revision, 1002)
    assert "customization" not in changed.manual_fields
    reselected = service.assemble("recover", changed.revision)
    assert reselected.product.customization.value_ids == [11, 13, 14]
    gateway.query_custom_services.assert_called_with(None, 1, 2, 1002)
    props.clear()
    empty = service.assemble("recover", reselected.revision)
    assert empty.assembled_revision == empty.revision
    assert not service.drafts.load("recover").customization.enabled
    assert empty.product.trade["supplyType"] == [1, 2]
