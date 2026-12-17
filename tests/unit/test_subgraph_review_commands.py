"""验证子图重试、候选采用及组装前一次确认的资料门禁。"""

import pytest

from auto_listing.domain.errors import PublishPreconditionError
from auto_listing.domain.title_capability import TitleCapabilityResult
from tests.unit import test_listing_review_service as review_fixtures
from tests.unit.test_listing_review_service import failure_state

service = review_fixtures.service


def test_retry_allows_editing_and_requires_explicit_candidate_adoption(service):
    """人工重试后的新标题即使成功，也不能覆盖当前资料。"""
    service.capture(failure_state(), force=True)
    review = service.get("recover")
    service.begin_retry("recover", "title")
    edited = service.save("recover", review.revision + 1, {"selected_title": "运营标题"})
    with pytest.raises(PublishPreconditionError, match="重试"):
        service.confirm("recover", edited.revision)
    state = failure_state()
    state["title_retry_count"] = 1
    state["title_result"] = TitleCapabilityResult(
        execution_status="COMPLETED",
        business_status="SUCCESS",
        publishable=True,
        selected_title="新的候选标题",
    )
    service.capture(state, force=True)
    finished = service.get("recover")
    assert finished.product.selected_title == "运营标题"
    assert finished.retrying_capabilities == []
    assert finished.pending_candidates == ["title"]
    adopted = service.adopt_capability("recover", finished.revision, "title")
    assert adopted.product.selected_title == "新的候选标题"
    with pytest.raises(PublishPreconditionError, match="一次"):
        service.begin_retry("recover", "title")


def test_retry_does_not_replace_even_unedited_automatic_title(service):
    """采用权属于运营，新结果不能因字段未被手改就自动写入。"""
    service.capture(failure_state(), force=True)
    review = service._load("recover")
    review.product.selected_title = "原来选择的标题"
    service._write(review)
    service.begin_retry("recover", "title")
    state = failure_state()
    state["title_retry_count"] = 1
    state["title_result"] = TitleCapabilityResult(
        execution_status="COMPLETED",
        business_status="SUCCESS",
        publishable=True,
        selected_title="重试标题",
    )
    service.capture(state, force=True)
    assert service.get("recover").product.selected_title == "原来选择的标题"


@pytest.fixture
def complete_service(service):
    """使用真实资料、参数和发布服务，隔离官方类目、相册与发布网关。"""
    from io import BytesIO
    import httpx
    from PIL import Image
    from auto_listing.adapters.alibaba_listing_mapper import AlibabaListingMapper
    from auto_listing.domain.marketplace import CategorySelection
    from auto_listing.orchestration.payload_workflow import PayloadWorkflow
    from auto_listing.orchestration.publish_workflow import PublishWorkflow
    from auto_listing.services.temporary_image_workspace import TemporaryImageWorkspace
    from auto_listing.storage.upload_store import UploadStore
    from auto_listing.storage.upload_event_store import UploadEventStore
    from tests.unit.test_payload_workflow import FakeAlbumClient
    from tests.unit.test_publish_workflow import FakePublisher

    class Category:
        """提供平台标题字段，保持动态 Schema 稳定。"""

        def get_schema_for_category(self, category_id):
            """返回隔离类目和官方格式的最小 Schema。"""
            return CategorySelection(category_id=category_id, name="测试类目", scene="popular"), {
                "data": {
                    "title": {
                        "type": "title",
                        "fields": {
                            "uiType": "input",
                            "label": "标题",
                            "required": True,
                        },
                    }
                },
                "hierarchy": {"root": "title", "structure": {"title": []}},
            }

        def get_sub_schema(self, *_):
            """本轮不新增动态字段。"""
            return {"data": {}}

    service.category_service = Category()
    service.capture(failure_state(), force=True)
    review = service.select_category("recover", service.get("recover").revision, 1001)
    stream = BytesIO()
    Image.new("RGB", (80, 80), "blue").save(stream, format="PNG")
    media = service.upload_image("recover", stream.getvalue())
    service.save(
        "recover",
        review.revision,
        {
            "selected_title": "人工补全标题",
            "images": {"main_images": [media["url"]]},
            "skus": [{"combination_key": "manual", "sale_values": {}, "price": "9.9", "stock": 10}],
        },
    )
    publisher = FakePublisher()
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda _: pytest.fail("本地素材不得访问远程网络"),
        )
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
        service.publish_workflow = PublishWorkflow(
            service.tasks,
            service.drafts,
            service.artifacts,
            publisher,
        )
        yield service, publisher


async def test_parent_confirmation_reaches_real_services_and_preserves_version_authorization(
    complete_service, tmp_path
):
    """真实资料服务连续组装、准备与发布，确认版本跟随内部产物递增。"""
    from auto_listing.agent.checkpoint_config import CheckpointConfig
    from auto_listing.agent.listing_agent_graph import run_listing_agent
    from auto_listing.domain.agent_session import AgentSession
    from auto_listing.domain.attribute_capability import AttributeCapabilityResult
    from auto_listing.domain.task import TaskState

    service, publisher = complete_service
    session = AgentSession(session_id="real-services", active_task_id="recover")
    args = dict(
        checkpoint_config=CheckpointConfig(tmp_path / "parent.sqlite3"),
        title_executor=lambda _: failure_state()["title_result"],
        attribute_executor=lambda _: AttributeCapabilityResult(
            execution_status="FAILED",
            business_status="FAILED",
            publishable=False,
            failure_reason="已转人工填写",
        ),
        review_handler=service.capture,
        review_service=service,
    )
    first = await run_listing_agent(session, "", **args)
    assert first["session_status"] == "REVIEW_REQUIRED"
    assert publisher.calls == 0
    revision = service.get("recover").revision
    final = await run_listing_agent(session, "", confirm_revision=revision, **args)
    assert final["session_status"] == "COMPLETED", final.get("error")
    assert service.tasks.load("recover").state == TaskState.PUBLISHED
    review = service.get("recover")
    assert review.confirmed_revision == review.prepared_revision == review.revision
    assert review.product.selected_title == "人工补全标题"
    assert publisher.calls == 1
    await run_listing_agent(session, "", **args)
    assert publisher.calls == 1


async def test_completed_draft_can_be_explicitly_published_through_real_services(
    complete_service, tmp_path
):
    """草稿完成后明确发布，父图复用资料和能力成果继续正式发布服务。"""
    from unittest.mock import Mock

    from auto_listing.agent.checkpoint_config import CheckpointConfig
    from auto_listing.agent.listing_agent_graph import run_listing_agent
    from auto_listing.domain.agent_session import (
        AgentSession,
        ListingAction,
        ListingGoal,
        PublishPolicy,
    )
    from auto_listing.domain.attribute_capability import AttributeCapabilityResult
    from auto_listing.domain.task import TaskState

    service, publisher = complete_service
    session = AgentSession(
        session_id="completed-draft",
        active_task_id="recover",
        goal=ListingGoal(
            action=ListingAction.CREATE_LISTING,
            publish_policy=PublishPolicy.DRAFT_ONLY,
        ),
    )
    title_executor = Mock(return_value=failure_state()["title_result"])
    attribute_executor = Mock(
        return_value=AttributeCapabilityResult(
            execution_status="FAILED",
            business_status="FAILED",
            publishable=False,
            failure_reason="已转人工填写",
        )
    )
    args = dict(
        checkpoint_config=CheckpointConfig(tmp_path / "completed-draft.sqlite3"),
        title_executor=title_executor,
        attribute_executor=attribute_executor,
        review_handler=service.capture,
        review_service=service,
    )
    await run_listing_agent(session, "", **args)
    revision = service.get("recover").revision
    draft_result = await run_listing_agent(session, "", confirm_revision=revision, **args)
    assert draft_result["session_status"] == "COMPLETED"
    assert draft_result["publish_decision"] == "DRAFT_ONLY"
    assert service.tasks.load("recover").state is TaskState.READY_FOR_PUBLISH
    assert service.get("recover").publish_policy == "DRAFT_ONLY"
    assert publisher.calls == 0
    title_calls = title_executor.call_count
    attribute_calls = attribute_executor.call_count
    session = session.model_copy(
        update={
            "goal": session.goal.model_copy(
                update={"publish_policy": PublishPolicy.CONFIRM_BEFORE_PUBLISH}
            )
        }
    )

    final = await run_listing_agent(
        session,
        "",
        confirm_revision=service.get("recover").revision,
        publish_confirmed=True,
        **args,
    )

    assert final["session_status"] == "COMPLETED", final.get("error")
    assert service.tasks.load("recover").state is TaskState.PUBLISHED
    review = service.get("recover")
    assert review.publish_policy == "CONFIRM_BEFORE_PUBLISH"
    assert review.confirmed_revision == review.prepared_revision == review.revision
    assert title_executor.call_count == title_calls
    assert attribute_executor.call_count == attribute_calls
    assert publisher.calls == 1


def test_peer_history_uses_linked_task_and_only_returns_public_fields(service):
    from unittest.mock import Mock
    from fastapi.testclient import TestClient
    from auto_listing.web.server import create_app

    review = service._load("recover")
    review.candidates["attributes"] = {"peer_task_id": "bound"}
    service._write(review)
    service.peer_collector = Mock()
    service.peer_collector.poll.return_value = {"result": {
        "products": [{"search_rank": 3, "offer_id": "212", "category": {"observed_leaf_category": "灯笼"}}],
        "skipped_products": [
            {"search_rank": 2, "offer_id": "111", "message": "内部错误", "sales_display_text": "月销10件",
             "category": {"observed_leaf_category": "对联/春联", "category_path": "节庆 > 对联/春联"}},
            {"search_rank": 1, "offer_id": "legacy", "detail_url": "https://example.test"},
        ],
    }}
    app = create_app(task_repository=service.tasks, listing_review_service=service)
    with TestClient(app) as client:
        response = client.get("/api/v2/tasks/recover/review/peers?peer_task_id=other")
    assert response.status_code == 200
    rows = response.json()
    assert [row["category"] for row in rows] == [None, "对联/春联", "灯笼"]
    assert rows[0]["url"] is None
    assert rows[1]["url"] == "https://detail.1688.com/offer/111.html"
    assert rows[1]["sales"] == "月销10件"
    assert "message" not in rows[1]
    service.peer_collector.poll.assert_called_once_with("bound")
    service.peer_collector.submit.assert_not_called()


def test_review_confirm_api_queues_parent_and_candidate_adoption(service, tmp_path):
    """确认接口要求明确授权，复用父图调度；候选采用沿资料版本保存。"""
    from unittest.mock import AsyncMock
    from fastapi.testclient import TestClient
    from auto_listing.domain.agent_session import (
        AgentSession,
        ListingAction,
        ListingGoal,
        PublishPolicy,
    )
    from auto_listing.storage.sqlite_agent_session_repository import SQLiteAgentSessionRepository
    from auto_listing.web.server import create_app

    service.capture(failure_state(), force=True)
    review = service._load("recover")
    review.publish_policy = "DRAFT_ONLY"
    service._write(review)
    repo = SQLiteAgentSessionRepository(tmp_path / "sessions.sqlite3")
    repo.save(
        AgentSession(
            session_id="api",
            active_task_id="recover",
            goal=ListingGoal(
                action=ListingAction.CREATE_LISTING,
                publish_policy=PublishPolicy.DRAFT_ONLY,
            ),
        )
    )
    scheduler = AsyncMock()
    scheduler.schedule_run.return_value = "RUN-CONFIRM"
    app = create_app(
        task_repository=service.tasks,
        listing_review_service=service,
        agent_session_repository=repo,
        agent_run_scheduler=scheduler,
    )
    with TestClient(app) as client:
        revision = service.get("recover").revision
        path = "/api/v2/tasks/recover/review"
        for suffix in ("/confirm", "/publish"):
            rejected = client.post(
                path + suffix, json={"expected_revision": revision, "confirmed": False}
            )
            assert rejected.status_code == 422
            stale = client.post(
                path + suffix, json={"expected_revision": revision - 1, "confirmed": True}
            )
            assert stale.status_code == 409
            assert repo.load("api").goal.publish_policy is PublishPolicy.DRAFT_ONLY
            assert service.get("recover").publish_policy == "DRAFT_ONLY"
        scheduler.schedule_run.assert_not_called()
        for suffix in ("/confirm", "/publish"):
            accepted = client.post(
                path + suffix, json={"expected_revision": revision, "confirmed": True}
            )
            assert accepted.status_code == 202
            assert accepted.json()["run_id"] == "RUN-CONFIRM"
            assert (
                scheduler.schedule_run.call_args.kwargs["input_data"]["confirm_revision"]
                == revision
            )
            input_data = scheduler.schedule_run.call_args.kwargs["input_data"]
            if suffix == "/publish":
                assert input_data["publish_confirmed"] is True
                assert repo.load("api").goal.publish_policy is PublishPolicy.CONFIRM_BEFORE_PUBLISH
                assert service.get("recover").publish_policy == "CONFIRM_BEFORE_PUBLISH"
            else:
                assert "publish_confirmed" not in input_data
                assert repo.load("api").goal.publish_policy is PublishPolicy.DRAFT_ONLY
                assert service.get("recover").publish_policy == "DRAFT_ONLY"
        service.begin_retry("recover", "title")
        state = failure_state()
        state["title_retry_count"] = 1
        state["title_result"] = TitleCapabilityResult(
            execution_status="COMPLETED",
            business_status="SUCCESS",
            publishable=True,
            selected_title="接口采用候选",
        )
        service.capture(state, force=True)
        revision = service.get("recover").revision
        response = client.post(
            path + "/candidates/title/adopt", json={"expected_revision": revision}
        )
        assert response.status_code == 200
        assert response.json()["product"]["selected_title"] == "接口采用候选"
        assert response.json()["confirmed_revision"] is None
