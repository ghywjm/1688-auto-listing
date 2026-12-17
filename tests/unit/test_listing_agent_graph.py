"""父图原生子图汇流、一次确认及持久化发布推进的集成回归。"""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from auto_listing.agent.checkpoint_config import CheckpointConfig
from auto_listing.agent.listing_agent_graph import run_listing_agent
from auto_listing.domain.agent_session import (
    AgentSession,
    ListingAction,
    ListingGoal,
    PublishPolicy,
)
from auto_listing.domain.attribute_capability import AttributeCapabilityResult
from auto_listing.domain.errors import AssetPendingError, RevisionConflictError
from auto_listing.domain.title_capability import TitleCapabilityResult


def inputs(tmp_path, *, policy=PublishPolicy.AUTO):
    """装配隔离能力和记录推进的资料服务。"""
    session = AgentSession(
        session_id="native-parent",
        active_task_id="TASK",
        goal=ListingGoal(action=ListingAction.CREATE_LISTING, publish_policy=policy),
    )
    review = Mock()
    review.get.return_value = SimpleNamespace(
        manual_fields=[], product=SimpleNamespace(category=None)
    )
    review.assemble_confirmed.return_value = SimpleNamespace(assembled_revision=2, revision=2)
    review.prepare_confirmed.return_value = SimpleNamespace(
        prepared_revision=3,
        revision=3,
        payload_sha256="a" * 64,
    )
    review.publish_workflow.publish_reviewed.return_value = {"item_id": "123"}
    title = Mock(
        return_value=TitleCapabilityResult(
            execution_status="COMPLETED",
            business_status="SUCCESS",
            publishable=True,
            selected_title="可用标题",
        )
    )
    attributes = Mock(
        return_value=AttributeCapabilityResult(
            execution_status="COMPLETED",
            business_status="SUCCESS",
            publishable=True,
        )
    )
    args = dict(
        checkpoint_config=CheckpointConfig(tmp_path / "parent.sqlite3"),
        title_executor=title,
        attribute_executor=attributes,
        review_handler=Mock(),
        review_service=review,
    )
    return session, args


@pytest.mark.parametrize("slots", [
    [], ["measure_weight"], ["measure_dimensions"], ["measure_weight", "measure_dimensions"],
])
async def test_measurement_assets_control_attribute_subgraph_input(tmp_path, slots):
    """父图按两类实际素材设置验真开关，并持久化到属性子图。"""
    from io import BytesIO
    from PIL import Image
    from auto_listing.storage.session_asset_store import SessionAssetStore

    session, args = inputs(tmp_path)
    assets = SessionAssetStore(tmp_path / "assets")
    image = BytesIO()
    Image.new("RGB", (3, 3), "blue").save(image, format="PNG")
    for slot in slots:
        assets.add(session.session_id, slot=slot, filename="photo.png", content=image.getvalue())
    state = await run_listing_agent(
        session, "", asset_store=assets, image_urls=["https://example.test/main.jpg"], **args,
    )
    expected = len(slots) == 2
    assert state["measured_image_verify"] is expected
    assert args["attribute_executor"].call_args.args[0]["measured_image_verify"] is expected


@pytest.mark.parametrize(
    "policy", [PublishPolicy.AUTO, PublishPolicy.CONFIRM_BEFORE_PUBLISH, PublishPolicy.DRAFT_ONLY]
)
async def test_single_confirmation_resumes_parent_through_publish(tmp_path, policy):
    """两路结束先停资料确认，确认一次后沿父图完成全部后续步骤。"""
    session, args = inputs(tmp_path, policy=policy)
    first = await run_listing_agent(session, "执行", **args)
    assert first["session_status"] == "REVIEW_REQUIRED"
    args["review_service"].assemble_confirmed.assert_not_called()
    final = await run_listing_agent(session, "", confirm_revision=1, **args)
    assert final["session_status"] == "COMPLETED"
    args["review_service"].assemble_confirmed.assert_called_once_with("TASK", 1)
    args["review_service"].prepare_confirmed.assert_called_once_with("TASK", 2)
    args["title_executor"].assert_called_once()
    args["attribute_executor"].assert_called_once()
    publisher = args["review_service"].publish_workflow.publish_reviewed
    if policy == PublishPolicy.DRAFT_ONLY:
        publisher.assert_not_called()
        assert final["publish_decision"] == "DRAFT_ONLY"
    else:
        publisher.assert_called_once_with("TASK", 3, "a" * 64)
    await run_listing_agent(session, "", **args)
    assert publisher.call_count == (0 if policy == PublishPolicy.DRAFT_ONLY else 1)


async def test_invalid_confirmation_does_not_consume_review_interrupt(tmp_path):
    """旧版本确认失败后，仍可对同一父图确认正确版本。"""
    session, args = inputs(tmp_path)
    await run_listing_agent(session, "", **args)
    args["review_service"].confirm.side_effect = RevisionConflictError("版本已改变")
    with pytest.raises(RevisionConflictError):
        await run_listing_agent(session, "", confirm_revision=1, **args)
    args["review_service"].confirm.side_effect = None
    final = await run_listing_agent(session, "", confirm_revision=2, **args)
    assert final["session_status"] == "COMPLETED"
    args["title_executor"].assert_called_once()


@pytest.mark.parametrize("completed_draft", [False, True])
async def test_explicit_publish_updates_checkpoint_policy_without_rerunning_capabilities(
    tmp_path, completed_draft
):
    """明确发布可恢复旧草稿或资料确认点，并保留已经完成的能力成果。"""
    session, args = inputs(tmp_path, policy=PublishPolicy.DRAFT_ONLY)
    await run_listing_agent(session, "", **args)
    if completed_draft:
        draft = await run_listing_agent(session, "", confirm_revision=1, **args)
        assert draft["publish_decision"] == "DRAFT_ONLY"
    session.goal.publish_policy = PublishPolicy.CONFIRM_BEFORE_PUBLISH
    final = await run_listing_agent(
        session,
        "",
        confirm_revision=3 if completed_draft else 1,
        publish_confirmed=True,
        command_id="RUN-PUBLISH",
        **args,
    )
    assert final["publish_decision"] == "PUBLISHED"
    assert final["publish_policy"] == "CONFIRM_BEFORE_PUBLISH"
    assert final["goal"].publish_policy is PublishPolicy.CONFIRM_BEFORE_PUBLISH
    assert final["handled_command_id"] == "RUN-PUBLISH"
    args["title_executor"].assert_called_once()
    args["attribute_executor"].assert_called_once()
    args["review_service"].publish_workflow.publish_reviewed.assert_called_once()
    assemble_calls = args["review_service"].assemble_confirmed.call_count
    await run_listing_agent(
        session,
        "",
        confirm_revision=3 if completed_draft else 1,
        publish_confirmed=True,
        command_id="RUN-PUBLISH",
        **args,
    )
    assert args["review_service"].assemble_confirmed.call_count == assemble_calls
    args["review_service"].publish_workflow.publish_reviewed.assert_called_once()


async def test_completed_draft_still_requires_explicit_publish_authorization(tmp_path):
    """完成的草稿只有明确发布命令可以恢复，普通资料确认不会升级策略。"""
    session, args = inputs(tmp_path, policy=PublishPolicy.DRAFT_ONLY)
    await run_listing_agent(session, "", **args)
    await run_listing_agent(session, "", confirm_revision=1, **args)
    with pytest.raises(ValueError, match="暂不能"):
        await run_listing_agent(session, "", confirm_revision=3, **args)
    args["review_service"].publish_workflow.publish_reviewed.assert_not_called()


async def test_completed_draft_publish_recovery_continues_waiting_assets(tmp_path):
    """草稿发布命令重放时继续等待资产，保留原组装与发布授权。"""
    session, args = inputs(tmp_path, policy=PublishPolicy.DRAFT_ONLY)
    await run_listing_agent(session, "", **args)
    await run_listing_agent(session, "", confirm_revision=1, **args)
    review = args["review_service"]
    prepared = review.prepare_confirmed.return_value
    review.prepare_confirmed.side_effect = [
        AssetPendingError("资产处理中", retry_after_seconds=1),
        prepared,
    ]
    session.goal.publish_policy = PublishPolicy.CONFIRM_BEFORE_PUBLISH
    waiting = await run_listing_agent(
        session,
        "",
        confirm_revision=3,
        publish_confirmed=True,
        command_id="RUN-PUBLISH",
        **args,
    )
    assert waiting["session_status"] == "WAITING_EXTERNAL"
    final = await run_listing_agent(
        session,
        "",
        confirm_revision=3,
        publish_confirmed=True,
        command_id="RUN-PUBLISH",
        resume_external=True,
        **args,
    )
    assert final["publish_decision"] == "PUBLISHED"
    assert review.assemble_confirmed.call_count == 2
    review.publish_workflow.publish_reviewed.assert_called_once()
    args["title_executor"].assert_called_once()
    args["attribute_executor"].assert_called_once()


async def test_pending_assets_resume_prepare_without_reassembling(tmp_path):
    """资产等待只恢复准备节点，不重跑能力、组装或发布。"""
    session, args = inputs(tmp_path)
    review = args["review_service"]
    prepared = review.prepare_confirmed.return_value
    review.prepare_confirmed.side_effect = [
        AssetPendingError("视频处理中", retry_after_seconds=1),
        AssetPendingError("视频仍在处理", retry_after_seconds=1),
        prepared,
    ]
    await run_listing_agent(session, "", **args)
    waiting = await run_listing_agent(session, "", confirm_revision=1, **args)
    assert waiting["session_status"] == "WAITING_EXTERNAL"
    waiting = await run_listing_agent(session, "", resume_external=True, **args)
    assert waiting["session_status"] == "WAITING_EXTERNAL"
    final = await run_listing_agent(session, "", resume_external=True, **args)
    assert final["session_status"] == "COMPLETED"
    assert review.prepare_confirmed.call_count == 3
    review.assemble_confirmed.assert_called_once()
    review.publish_workflow.publish_reviewed.assert_called_once()


async def test_confirm_command_recovery_does_not_require_another_review_interrupt(tmp_path):
    """确认命令已写入父图、Run 尚未落盘时重启，应继续原准备节点。"""
    session, args = inputs(tmp_path)
    review = args["review_service"]
    prepared = review.prepare_confirmed.return_value
    review.prepare_confirmed.side_effect = [
        AssetPendingError("资产处理中", retry_after_seconds=1),
        prepared,
    ]
    await run_listing_agent(session, "", **args)
    waiting = await run_listing_agent(
        session,
        "",
        confirm_revision=1,
        command_id="RUN-CONFIRM",
        **args,
    )
    assert waiting["session_status"] == "WAITING_EXTERNAL"
    final = await run_listing_agent(
        session,
        "",
        confirm_revision=1,
        command_id="RUN-CONFIRM",
        resume_external=True,
        **args,
    )
    assert final["session_status"] == "COMPLETED"
    review.confirm.assert_called_once()
    review.assemble_confirmed.assert_called_once()
    review.publish_workflow.publish_reviewed.assert_called_once()


@pytest.mark.parametrize("failure", ["assemble", "prepare", "publish"])
async def test_downstream_errors_return_to_same_review(tmp_path, failure):
    """资料与下游执行问题回到同一确认点，保留已经成功的能力成果。"""
    session, args = inputs(tmp_path)
    review = args["review_service"]
    target = {
        "assemble": review.assemble_confirmed,
        "prepare": review.prepare_confirmed,
        "publish": review.publish_workflow.publish_reviewed,
    }[failure]
    target.side_effect = RuntimeError("可定位的失败原因")
    await run_listing_agent(session, "", **args)
    result = await run_listing_agent(session, "", confirm_revision=1, **args)
    assert result["session_status"] == "REVIEW_REQUIRED"
    assert result["error"] == "可定位的失败原因"
    target.side_effect = None
    result = await run_listing_agent(session, "", confirm_revision=2, **args)
    assert result["session_status"] == "COMPLETED"
    args["title_executor"].assert_called_once()
    args["attribute_executor"].assert_called_once()


async def test_two_failed_branches_still_join_and_retry_once_each(tmp_path):
    """两路都失败也汇合；各自的一次重试不会重跑兄弟或丢失原因。"""
    session, args = inputs(tmp_path)
    args["title_executor"].side_effect = RuntimeError("标题失败")
    args["attribute_executor"].side_effect = RuntimeError("属性失败")
    first = await run_listing_agent(session, "", **args)
    assert first["session_status"] == "REVIEW_REQUIRED"
    assert first["title_result"].failure_reason == "标题失败"
    assert first["attribute_result"].failure_reason == "属性失败"
    for capability in ("title", "attributes"):
        result = await run_listing_agent(session, "", resume_capability=capability, **args)
        assert result["session_status"] == "REVIEW_REQUIRED"
        captured = args["review_handler"].call_args.args[0]
        assert ("attribute_result" if capability == "title" else "title_result") not in captured
        with pytest.raises(ValueError, match="一次"):
            await run_listing_agent(session, "", resume_capability=capability, **args)
    assert args["title_executor"].call_count == 2
    assert args["attribute_executor"].call_count == 2
