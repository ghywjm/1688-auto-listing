"""验证正式发布必须确认、保存回执且不对不确定结果自动重试。"""

from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock

import pytest

from auto_listing.domain.customization import CustomizationDraft, CustomizationSelection
from auto_listing.domain.draft import DraftCategory, ProductDraft
from auto_listing.domain.errors import (
    AlibabaApiError,
    PublishPreconditionError,
    PublishRejectedError,
    PublishUnknownError,
)
from auto_listing.domain.payload import (
    PreparedPayloadManifest,
    PublishPayload,
    compute_payload_sha256,
)
from auto_listing.domain.task import TaskState
from auto_listing.orchestration.publish_workflow import PublishWorkflow
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.draft_store import DraftStore
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository


class FakePublisher:
    """模拟新版商品发布接口并记录调用次数。"""

    def __init__(self) -> None:
        """初始化调用计数和可配置返回。"""
        self.calls = 0

    def publish_product(self, payload: PublishPayload) -> dict[str, object]:
        """返回官方业务成功的最小发布结果。"""
        self.calls += 1
        return {"itemId": 123456, "offerStatus": "PUBLISHED", "qualityScore": 65}


class AttachCapablePublisher(FakePublisher):
    """在基础发布能力之上记录 attach_video 调用参数。"""

    def __init__(
        self, *, attach_result: bool = True, attach_error: Exception | None = None
    ) -> None:
        """保存 attach 调用的固定返回值或待抛出异常。"""
        super().__init__()
        self.attach_result = attach_result
        self.attach_error = attach_error
        self.attach_calls: list[tuple[str, int, str]] = []

    def attach_video(self, product_id: str, video_id: int, location: str) -> bool:
        """记录调用参数，按配置返回结果或抛出异常。"""
        self.attach_calls.append((product_id, video_id, location))
        if self.attach_error is not None:
            raise self.attach_error
        return self.attach_result


class CustomDeliveryPublisher(FakePublisher):
    """记录定制服务绑定和发货服务对齐的发布客户端。"""

    def __init__(self) -> None:
        """说明 __init__ 的职责。"""
        super().__init__()
        self.events: list[tuple[str, object]] = []

    def save_custom_services(
        self, offer_ids: list[int], value_ids: list[int], source: str = "ISV"
    ) -> bool:
        """说明 save_custom_services 的职责。"""
        self.events.append(("bind", (offer_ids, value_ids, source)))
        return True

    def align_custom_delivery_service(
        self,
        product_id: int,
        *,
        category_id: int,
        scene: str,
        service_code: str,
        fallback_description: dict[str, object] | None = None,
    ) -> dict[str, object]:
        """说明 align_custom_delivery_service 的职责。"""
        self.events.append(
            (
                "align",
                (
                    product_id,
                    category_id,
                    scene,
                    service_code,
                    fallback_description,
                ),
            )
        )
        return {
            "changed": True,
            "before": ["ssbxsfh", "sswtfh"],
            "after": ["ssbxsfh"],
        }


class EventuallyBoundCustomDeliveryPublisher(CustomDeliveryPublisher):
    """模拟保存响应异常但商品反查已经绑定成功。"""

    def save_custom_services(
        self, offer_ids: list[int], value_ids: list[int], source: str = "ISV"
    ) -> bool:
        """说明 save_custom_services 的职责。"""
        self.events.append(("bind", (offer_ids, value_ids, source)))
        raise AlibabaApiError("None 未知错误")

    def query_custom_services(
        self,
        offer_id: int,
        cate1_id: int,
        cate2_id: int,
        cate3_id: int,
    ) -> dict[str, object]:
        """说明 query_custom_services 的职责。"""
        self.events.append(("verify", (offer_id, cate1_id, cate2_id, cate3_id)))
        return {
            "result": {
                "success": True,
                "model": {"offerCustomServiceValueIds": [6257640]},
            }
        }


def _create_ready_workflow(
    tmp_path: Path,
    publisher: object,
    *,
    auto_publish: bool = False,
    form_values: dict | None = None,
) -> tuple[PublishWorkflow, SQLiteTaskRepository, DraftStore, ArtifactStore]:
    """创建状态、草稿、Payload 和清单彼此一致的可发布任务。"""
    tasks = SQLiteTaskRepository(tmp_path / ".state/tasks.sqlite3")
    task = tasks.create("JOB-1", auto_publish=auto_publish)
    for state in (
        TaskState.CONTEXT_READY,
        TaskState.WORKFLOWS_RUNNING,
        TaskState.RESULTS_READY,
        TaskState.DRAFT_READY,
        TaskState.ASSET_PREPARING,
        TaskState.READY_FOR_PUBLISH,
    ):
        task = tasks.save(
            task.model_copy(update={"state": state}),
            expected_revision=task.revision,
        )
    drafts = DraftStore(tmp_path)
    now = datetime.now(UTC)
    draft = drafts.create(
        ProductDraft(
            job_id="JOB-1",
            category=DraftCategory(
                category_id=1,
                name="测试类目",
                scene="popular",
                schema_hash="a" * 64,
            ),
            selected_title="测试商品",
            confirmed=True,
            created_at=now,
            updated_at=now,
        )
    )
    payload = PublishPayload(cat_id=1, scene="popular", data_body={"formValues": form_values} if form_values else {})
    artifacts = ArtifactStore(tmp_path)
    artifacts.write_json(
        "JOB-1",
        "publish_payload.json",
        payload.model_dump(mode="json"),
    )
    artifacts.write_json(
        "JOB-1",
        "publish_manifest.json",
        PreparedPayloadManifest(
            job_id="JOB-1",
            draft_revision=draft.revision,
            schema_hash=draft.category.schema_hash,
            payload_sha256=compute_payload_sha256(payload),
            prepared_at=now,
        ).model_dump(mode="json"),
    )
    return PublishWorkflow(tasks, drafts, artifacts, publisher), tasks, drafts, artifacts


@pytest.mark.parametrize("templates", [[], [{"id": 15, "name": "同名"}], AlibabaApiError("超时")])
def test_freight_precheck_failure_precedes_publish_intent(tmp_path, templates):
    """验证运费预检失败时不会写入发布意图。"""
    publisher = Mock()
    publisher.get_freight_templates.side_effect = [templates]
    workflow, tasks, _, artifacts = _create_ready_workflow(
        tmp_path, publisher, auto_publish=True,
        form_values={"cbuSendAddress": {"value": "32"}, "freight": {"freightId": 99}},
    )
    with pytest.raises(PublishPreconditionError, match="运费模板"):
        workflow.publish_automatically("JOB-1")
    publisher.get_freight_templates.assert_called_once_with(1, 32)
    publisher.publish_product.assert_not_called()
    assert tasks.load("JOB-1").state is TaskState.READY_FOR_PUBLISH
    assert not artifacts.exists("JOB-1", "publish_intent.json")


def test_freight_precheck_accepts_selected_id_from_current_address(tmp_path):
    """验证所选模板编号属于当前发货地址。"""
    publisher = FakePublisher()
    publisher.get_freight_templates = Mock(return_value=[{"id": "99"}])
    workflow, _, _, _ = _create_ready_workflow(
        tmp_path, publisher,
        form_values={"cbuSendAddress": {"value": 32}, "freight": {"freightId": 99}},
    )
    workflow.publish("JOB-1", "PUBLISH-JOB-1")
    publisher.get_freight_templates.assert_called_once_with(1, 32)
    assert publisher.calls == 1


def test_publish_requires_exact_confirmation_before_calling_remote(tmp_path: Path) -> None:
    """确认词不匹配时不得调用任何真实发布动作。"""
    tasks = SQLiteTaskRepository(tmp_path / ".state/tasks.sqlite3")
    tasks.create("JOB-1", auto_publish=False)
    drafts = DraftStore(tmp_path)
    artifacts = ArtifactStore(tmp_path)
    artifacts.write_json(
        "JOB-1", "publish_payload.json", {"cat_id": 1, "scene": "popular", "data_body": {}}
    )
    publisher = FakePublisher()
    workflow = PublishWorkflow(tasks, drafts, artifacts, publisher)

    with pytest.raises(PublishUnknownError, match="确认词"):
        workflow.publish("JOB-1", "wrong")

    assert publisher.calls == 0


def test_automatic_publish_uses_task_policy_without_manual_confirmation(tmp_path: Path) -> None:
    """开启自动发布的任务必须通过独立入口完成正式发布。"""
    publisher = FakePublisher()
    workflow, tasks, _, _ = _create_ready_workflow(
        tmp_path,
        publisher,
        auto_publish=True,
    )

    result = workflow.publish_automatically("JOB-1")

    assert result["item_id"] == "123456"
    assert tasks.load("JOB-1").state is TaskState.PUBLISHED
    assert publisher.calls == 1


def test_manual_publish_is_rejected_for_automatic_task(tmp_path: Path) -> None:
    """自动任务不得与人工发布入口竞争远程写入。"""
    publisher = FakePublisher()
    workflow, _, _, _ = _create_ready_workflow(
        tmp_path,
        publisher,
        auto_publish=True,
    )

    with pytest.raises(PublishPreconditionError, match="自动发布"):
        workflow.publish("JOB-1", "PUBLISH-JOB-1")

    assert publisher.calls == 0


def test_publish_rejects_job_that_is_not_ready(tmp_path: Path) -> None:
    """任务未完成发布准备时，即使确认词正确也不得调用远程发布。"""
    publisher = FakePublisher()
    workflow, tasks, _, _ = _create_ready_workflow(tmp_path, publisher)
    current = tasks.load("JOB-1")
    tasks.save(
        current.model_copy(update={"state": TaskState.DRAFT_READY}),
        current.revision,
    )

    with pytest.raises(PublishPreconditionError, match="READY_FOR_PUBLISH"):
        workflow.publish("JOB-1", "PUBLISH-JOB-1")

    assert publisher.calls == 0


def test_publish_rejects_changed_draft_revision(tmp_path: Path) -> None:
    """准备 Payload 后草稿发生变化时，旧发布清单必须立即失效。"""
    publisher = FakePublisher()
    workflow, _, drafts, _ = _create_ready_workflow(tmp_path, publisher)
    current = drafts.load("JOB-1")
    drafts.save(
        current.model_copy(update={"selected_title": "已经修改", "confirmed": True}),
        current.revision,
    )

    with pytest.raises(PublishPreconditionError, match="revision"):
        workflow.publish("JOB-1", "PUBLISH-JOB-1")

    assert publisher.calls == 0


def test_publish_rejects_changed_schema_hash(tmp_path: Path) -> None:
    """当前草稿 Schema 与准备清单不一致时不得发布。"""
    publisher = FakePublisher()
    workflow, _, drafts, artifacts = _create_ready_workflow(tmp_path, publisher)
    current = drafts.load("JOB-1")
    changed = drafts.save(
        current.model_copy(
            update={
                "category": current.category.model_copy(update={"schema_hash": "b" * 64}),
                "confirmed": True,
            }
        ),
        current.revision,
    )
    manifest = artifacts.read_json("JOB-1", "publish_manifest.json")
    manifest["draft_revision"] = changed.revision
    artifacts.write_json("JOB-1", "publish_manifest.json", manifest)

    with pytest.raises(PublishPreconditionError, match="Schema"):
        workflow.publish("JOB-1", "PUBLISH-JOB-1")

    assert publisher.calls == 0


def test_publish_rejects_changed_operations_hash(tmp_path: Path) -> None:
    """草稿运营摘要与清单不一致时不得调用远程发布。"""
    publisher = FakePublisher()
    workflow, _, drafts, artifacts = _create_ready_workflow(tmp_path, publisher)
    current = drafts.load("JOB-1")
    changed = drafts.save(
        current.model_copy(update={"operations_sha256": "a" * 64}),
        current.revision,
    )
    manifest = artifacts.read_json("JOB-1", "publish_manifest.json")
    manifest["draft_revision"] = changed.revision
    manifest["operations_sha256"] = "b" * 64
    artifacts.write_json("JOB-1", "publish_manifest.json", manifest)

    with pytest.raises(PublishPreconditionError, match="运营配置"):
        workflow.publish("JOB-1", "PUBLISH-JOB-1")

    assert publisher.calls == 0


def test_publish_rejects_tampered_final_schema_snapshot(tmp_path: Path) -> None:
    """最终 Schema 快照摘要变化时旧 Manifest 必须失效。"""
    publisher = FakePublisher()
    workflow, _, _, artifacts = _create_ready_workflow(tmp_path, publisher)
    artifacts.write_json(
        "JOB-1",
        "schema/final.normalized.json",
        {
            "category_id": 1,
            "scene": "popular",
            "context_path": "/popular",
            "active_component_ids": [],
            "components": [],
            "item_properties": [],
            "sale_properties": [],
            "schema_hash": "b" * 64,
        },
    )

    with pytest.raises(PublishPreconditionError, match="最终 Schema"):
        workflow.publish("JOB-1", "PUBLISH-JOB-1")

    assert publisher.calls == 0


def test_publish_rejects_tampered_payload(tmp_path: Path) -> None:
    """磁盘 Payload 内容被替换后，SHA 校验必须在远程调用前阻断。"""
    publisher = FakePublisher()
    workflow, _, _, artifacts = _create_ready_workflow(tmp_path, publisher)
    artifacts.write_json(
        "JOB-1",
        "publish_payload.json",
        {"cat_id": 1, "scene": "popular", "data_body": {"title": "被篡改"}},
    )

    with pytest.raises(PublishPreconditionError, match="SHA"):
        workflow.publish("JOB-1", "PUBLISH-JOB-1")

    assert publisher.calls == 0


class FailingPublisher:
    """模拟远程发布抛出带具体消息的异常。"""

    def publish_product(self, payload: PublishPayload) -> dict[str, object]:
        """始终抛出携带 1688 业务错误细节的异常。"""
        raise RuntimeError("新版商品发布业务失败：INVALID_PARAM 缺少必填属性")


class RejectedPublisher:
    """模拟 1688 明确返回的业务拒绝。"""

    def publish_product(self, payload: PublishPayload) -> dict[str, object]:
        """始终返回可确定的 1688 业务拒绝。"""
        raise AlibabaApiError("CHK_BASIC_REQUIRED 供货方式为必填项")


class MissingItemIdPublisher:
    """模拟远程请求已返回但缺少可确认发布成功的商品 ID。"""

    def publish_product(self, payload: PublishPayload) -> dict[str, object]:
        """返回缺少 itemId 的不完整响应。"""
        return {"offerStatus": "PUBLISHED"}


class StateCheckingPublisher(FakePublisher):
    """验证真正调用远程接口前任务已经进入 PUBLISHING。"""

    def __init__(self, tasks: SQLiteTaskRepository) -> None:
        """保存待检查的任务存储。"""
        super().__init__()
        self.tasks = tasks

    def publish_product(self, payload: PublishPayload) -> dict[str, object]:
        """在模拟远程写入前检查已持久化发布中状态。"""
        assert self.tasks.load("JOB-1").state is TaskState.PUBLISHING
        return super().publish_product(payload)


def test_publish_records_underlying_error_message_when_remote_fails(tmp_path: Path) -> None:
    """远程失败时必须把真实错误消息保存进 publish_unknown.json 并附在异常上。"""
    workflow, tasks, _, artifacts = _create_ready_workflow(
        tmp_path,
        FailingPublisher(),
    )

    with pytest.raises(PublishUnknownError, match="缺少必填属性"):
        workflow.publish("JOB-1", "PUBLISH-JOB-1")

    unknown = artifacts.read_json("JOB-1", "publish_unknown.json")
    assert unknown["reason"] == "RuntimeError"
    assert "缺少必填属性" in unknown["message"]
    assert tasks.load("JOB-1").state is TaskState.PUBLISH_UNKNOWN


def test_definitive_business_rejection_does_not_lock_retry(tmp_path: Path) -> None:
    """明确业务拒绝必须形成可修正但不可直接重发的终止状态。"""
    workflow, tasks, _, artifacts = _create_ready_workflow(
        tmp_path,
        RejectedPublisher(),
    )

    with pytest.raises(PublishRejectedError, match="CHK_BASIC_REQUIRED"):
        workflow.publish("JOB-1", "PUBLISH-JOB-1")
    assert artifacts.read_json("JOB-1", "publish_intent.json")["status"] == "REJECTED"
    assert tasks.load("JOB-1").state is TaskState.PUBLISH_REJECTED

    workflow.publisher = FakePublisher()
    with pytest.raises(PublishPreconditionError, match="READY_FOR_PUBLISH"):
        workflow.publish("JOB-1", "PUBLISH-JOB-1")


def test_missing_item_id_is_persisted_as_publish_unknown(tmp_path: Path) -> None:
    """发布响应缺少 itemId 时必须留下未知意图和不可自动重发状态。"""
    workflow, tasks, _, artifacts = _create_ready_workflow(
        tmp_path,
        MissingItemIdPublisher(),
    )

    with pytest.raises(PublishUnknownError, match="缺少 itemId"):
        workflow.publish("JOB-1", "PUBLISH-JOB-1")

    assert tasks.load("JOB-1").state is TaskState.PUBLISH_UNKNOWN
    assert artifacts.read_json("JOB-1", "publish_intent.json")["status"] == "UNKNOWN"


def test_remote_call_observes_publishing_state(tmp_path: Path) -> None:
    """副作用发生之前必须已经保存发布意图并进入 PUBLISHING。"""
    bootstrap = FakePublisher()
    workflow, tasks, _, _ = _create_ready_workflow(tmp_path, bootstrap)
    workflow.publisher = StateCheckingPublisher(tasks)

    workflow.publish("JOB-1", "PUBLISH-JOB-1")


def test_publish_saves_item_id_result_after_success(tmp_path: Path) -> None:
    """发布成功后应保存 itemId、状态和可点击的商品地址。"""
    publisher = FakePublisher()
    workflow, tasks, _, artifacts = _create_ready_workflow(
        tmp_path,
        publisher,
    )

    result = workflow.publish("JOB-1", "PUBLISH-JOB-1")

    assert result["item_id"] == "123456"
    assert result["product_url"] == "https://detail.1688.com/offer/123456.html"
    assert artifacts.read_json("JOB-1", "publish_result.json") == result
    assert artifacts.read_json("JOB-1", "publish_intent.json")["status"] == "PUBLISHED"
    assert tasks.load("JOB-1").state is TaskState.PUBLISHED

    assert workflow.publish("JOB-1", "PUBLISH-JOB-1") == result
    assert publisher.calls == 1


def test_reconcile_finishes_persisted_success_without_republishing(tmp_path: Path) -> None:
    """重启后发现已落盘成功回执时只恢复状态，不得再调用 1688。"""
    publisher = FakePublisher()
    workflow, tasks, _, artifacts = _create_ready_workflow(
        tmp_path,
        publisher,
        auto_publish=True,
    )
    current = tasks.load("JOB-1")
    digest = str(artifacts.read_json("JOB-1", "publish_manifest.json")["payload_sha256"])
    tasks.save(
        current.model_copy(
            update={
                "state": TaskState.PUBLISHING,
                "active_payload_sha256": digest,
            }
        ),
        expected_revision=current.revision,
    )
    result = {
        "item_id": "987654",
        "offer_status": "PUBLISHED",
        "quality_score": 80,
        "product_url": "https://detail.1688.com/offer/987654.html",
    }
    artifacts.write_json("JOB-1", "publish_result.json", result)
    artifacts.write_json(
        "JOB-1",
        "publish_intent.json",
        {
            "job_id": "JOB-1",
            "payload_sha256": digest,
            "status": "PUBLISHED",
            "item_id": "987654",
        },
    )

    assert workflow.reconcile("JOB-1") == result
    assert tasks.load("JOB-1").state is TaskState.PUBLISHED
    assert tasks.load("JOB-1").published_item_id == "987654"
    assert publisher.calls == 0


def test_reconcile_marks_started_publish_as_unknown_without_republishing(tmp_path: Path) -> None:
    """重启后只有已开始提交意图时必须转未知状态并禁止重发。"""
    publisher = FakePublisher()
    workflow, tasks, _, artifacts = _create_ready_workflow(
        tmp_path,
        publisher,
        auto_publish=True,
    )
    current = tasks.load("JOB-1")
    digest = str(artifacts.read_json("JOB-1", "publish_manifest.json")["payload_sha256"])
    tasks.save(
        current.model_copy(
            update={
                "state": TaskState.PUBLISHING,
                "active_payload_sha256": digest,
            }
        ),
        expected_revision=current.revision,
    )
    artifacts.write_json(
        "JOB-1",
        "publish_intent.json",
        {"job_id": "JOB-1", "payload_sha256": digest, "status": "SUBMISSION_STARTED"},
    )

    assert workflow.reconcile("JOB-1") is None
    assert tasks.load("JOB-1").state is TaskState.PUBLISH_UNKNOWN
    assert publisher.calls == 0


def test_publish_skips_attach_when_no_intro_video_cached(tmp_path: Path) -> None:
    """没有 intro_video 缓存文件时不得调用 attach，也不得报错。"""
    publisher = AttachCapablePublisher()
    workflow, tasks, _, artifacts = _create_ready_workflow(tmp_path, publisher)

    result = workflow.publish("JOB-1", "PUBLISH-JOB-1")

    assert result["item_id"] == "123456"
    assert publisher.attach_calls == []
    assert tasks.load("JOB-1").state is TaskState.PUBLISHED


def test_publish_attaches_intro_video_when_cached(tmp_path: Path) -> None:
    """有 intro_video 缓存时，发布成功后必须调用 attach 并写入成功标记。"""
    publisher = AttachCapablePublisher(attach_result=True)
    workflow, tasks, _, artifacts = _create_ready_workflow(tmp_path, publisher)
    artifacts.write_json(
        "JOB-1",
        "video/intro_video_id.json",
        {"video_id": 987654, "status": "ready", "uploaded_at": "2026-08-19T00:00:00Z"},
    )

    result = workflow.publish("JOB-1", "PUBLISH-JOB-1")

    assert result["item_id"] == "123456"
    assert publisher.attach_calls == [("123456", 987654, "detailVideo")]
    attach_marker = artifacts.read_json("JOB-1", "video/intro_video_attach.json")
    assert attach_marker["video_id"] == 987654
    assert attach_marker["product_id"] == "123456"
    assert "attached_at" in attach_marker


def test_publish_aligns_custom_delivery_after_binding_customization(tmp_path: Path) -> None:
    """定制服务绑定完成后必须把定制发货阶梯对齐为48小时并保存证据。"""
    publisher = CustomDeliveryPublisher()
    workflow, _, drafts, artifacts = _create_ready_workflow(tmp_path, publisher)
    current = drafts.load("JOB-1")
    changed = drafts.save(
        current.model_copy(
            update={
                "customization": CustomizationDraft(
                    enabled=True,
                    snapshot_id="custom-snapshot",
                    selections=[CustomizationSelection(prop_id=1, value_ids=[6257640])],
                )
            }
        ),
        current.revision,
    )
    description = {
        "detailList": [
            {
                "id": "0",
                "title": "图文详情",
                "content": '<p><img src="https://cbu01.alicdn.com/detail.jpg" /></p>',
                "isRequired": True,
            }
        ]
    }
    payload = PublishPayload(
        cat_id=1,
        scene="popular",
        data_body={"formValues": {"description": description}},
    )
    artifacts.write_json("JOB-1", "publish_payload.json", payload.model_dump(mode="json"))
    manifest = artifacts.read_json("JOB-1", "publish_manifest.json")
    manifest["draft_revision"] = changed.revision
    manifest["payload_sha256"] = compute_payload_sha256(payload)
    artifacts.write_json("JOB-1", "publish_manifest.json", manifest)

    workflow.publish("JOB-1", "PUBLISH-JOB-1")

    assert publisher.events == [
        ("bind", ([123456], [6257640], "ISV")),
        ("align", (123456, 1, "popular", "ssbxsfh", description)),
    ]
    marker = artifacts.read_json("JOB-1", "buyer_protection/custom_delivery_alignment.json")
    assert marker["status"] == "ALIGNED"
    assert marker["before"] == ["ssbxsfh", "sswtfh"]
    assert marker["after"] == ["ssbxsfh"]


def test_publish_verifies_customization_when_save_response_is_unknown(tmp_path: Path) -> None:
    """save 响应异常但 offer 反查已绑定时应记录成功并清除误报错误。"""
    publisher = EventuallyBoundCustomDeliveryPublisher()
    workflow, _, drafts, artifacts = _create_ready_workflow(tmp_path, publisher)
    current = drafts.load("JOB-1")
    changed = drafts.save(
        current.model_copy(
            update={
                "customization": CustomizationDraft(
                    enabled=True,
                    snapshot_id="custom-snapshot",
                    selections=[CustomizationSelection(prop_id=1, value_ids=[6257640])],
                )
            }
        ),
        current.revision,
    )
    manifest = artifacts.read_json("JOB-1", "publish_manifest.json")
    manifest["draft_revision"] = changed.revision
    artifacts.write_json("JOB-1", "publish_manifest.json", manifest)
    artifacts.write_json(
        "JOB-1",
        "schema/final.raw.json",
        {"global": {"systemParam": {"catIds": "54>127484008>1034419"}}},
    )

    workflow.publish("JOB-1", "PUBLISH-JOB-1")

    assert publisher.events == [
        ("bind", ([123456], [6257640], "ISV")),
        ("verify", (123456, 54, 127484008, 1034419)),
        ("align", (123456, 1, "popular", "ssbxsfh", None)),
    ]
    marker = artifacts.read_json("JOB-1", "customization/bind_result.json")
    assert marker["status"] == "BOUND"
    assert marker["evidence_source"] == "custom.query.byCate(offerId)"
    assert not artifacts.exists("JOB-1", "customization/bind_error.json")


def test_publish_succeeds_even_when_attach_raises(tmp_path: Path) -> None:
    """attach 调用抛异常时必须写错误文件，但 publish 仍返回发布成功结果。"""
    publisher = AttachCapablePublisher(attach_error=RuntimeError("网络超时"))
    workflow, tasks, _, artifacts = _create_ready_workflow(tmp_path, publisher)
    artifacts.write_json(
        "JOB-1",
        "video/intro_video_id.json",
        {"video_id": 987654, "status": "ready", "uploaded_at": "2026-08-19T00:00:00Z"},
    )

    result = workflow.publish("JOB-1", "PUBLISH-JOB-1")

    assert result["item_id"] == "123456"
    assert tasks.load("JOB-1").state is TaskState.PUBLISHED
    error = artifacts.read_json("JOB-1", "video/intro_video_attach_error.json")
    assert error["video_id"] == 987654
    assert "网络超时" in error["error"]
    assert not artifacts.exists("JOB-1", "video/intro_video_attach.json")


def test_publish_succeeds_even_when_attach_returns_false(tmp_path: Path) -> None:
    """1688 明确返回绑定失败时必须写错误文件，但 publish 仍返回发布成功结果。"""
    publisher = AttachCapablePublisher(attach_result=False)
    workflow, tasks, _, artifacts = _create_ready_workflow(tmp_path, publisher)
    artifacts.write_json(
        "JOB-1",
        "video/intro_video_id.json",
        {"video_id": 987654, "status": "ready", "uploaded_at": "2026-08-19T00:00:00Z"},
    )

    result = workflow.publish("JOB-1", "PUBLISH-JOB-1")

    assert result["item_id"] == "123456"
    assert tasks.load("JOB-1").state is TaskState.PUBLISHED
    error = artifacts.read_json("JOB-1", "video/intro_video_attach_error.json")
    assert "result=false" in error["error"]
    assert not artifacts.exists("JOB-1", "video/intro_video_attach.json")


def test_publish_does_not_reattach_when_marker_already_matches(tmp_path: Path) -> None:
    """已存在匹配的成功标记时，重新触发 attach 逻辑不得再次调用远程接口。"""
    publisher = AttachCapablePublisher(attach_result=True)
    workflow, tasks, _, artifacts = _create_ready_workflow(tmp_path, publisher)
    artifacts.write_json(
        "JOB-1",
        "video/intro_video_id.json",
        {"video_id": 987654, "status": "ready", "uploaded_at": "2026-08-19T00:00:00Z"},
    )

    workflow.publish("JOB-1", "PUBLISH-JOB-1")
    assert len(publisher.attach_calls) == 1

    workflow._attach_intro_video("JOB-1", "123456")

    assert len(publisher.attach_calls) == 1
