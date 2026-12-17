"""统一 Session 命令执行器的幂等和 revision 测试。"""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from auto_listing.domain.agent_run import AgentRun, AgentRunStatus
from auto_listing.domain.agent_session import (
    AgentSession,
    AgentSessionStatus,
    ListingAction,
    ListingGoal,
    ProductContext,
    PublishPolicy,
)
from auto_listing.domain.errors import RevisionConflictError
from auto_listing.domain.assistant import (
    AssistantAction,
    AssistantActionStatus,
    AssistantIntent,
)
from auto_listing.services.agent_session_command_service import (
    AgentSessionCommandService,
)
from auto_listing.storage.sqlite_agent_session_repository import (
    SQLiteAgentSessionRepository,
)


class CommitService:
    """记录 Commit 调用并模拟任务落库。"""

    def __init__(self, repository) -> None:
        """保存 Session 仓储和调用计数。"""
        self.repository = repository
        self.prepare_calls = 0
        self.commit_calls = 0

    async def prepare_commit_intent(self, session, execution_input, **kwargs):
        """记录准备提交并返回固定意图 ID。"""
        self.prepare_calls += 1
        return "intent-1"

    async def commit_to_task(self, session, intent_id):
        """记录提交并把固定任务关联到 Session。"""
        self.commit_calls += 1
        self.repository.save(
            session.model_copy(
                update={
                    "active_task_id": "TASK-1",
                    "status": AgentSessionStatus.COMPLETED,
                }
            )
        )
        return SimpleNamespace(task_id="TASK-1", updated_at=datetime.now(UTC))


class Scheduler:
    """记录主 Run 启动与恢复请求。"""

    def __init__(self, repository) -> None:
        """保存仓储和两类调度调用。"""
        self.repository = repository
        self.schedule_calls = []

    async def schedule_run(self, session_id, input_data):
        """创建固定待运行记录并返回 Run ID。"""
        self.schedule_calls.append((session_id, input_data))
        run = AgentRun(
            run_id="RUN-1",
            session_id=session_id,
            status=AgentRunStatus.PENDING,
            started_at=datetime.now(UTC),
            input_data=input_data,
        )
        self.repository.save_agent_run(run)
        return run.run_id


class StopService:
    """记录停止任务时使用的 revision。"""

    def __init__(self) -> None:
        """初始化停止调用列表。"""
        self.calls = []

    def stop(self, task_id, *, expected_revision):
        """记录停止请求并返回递增后的任务状态。"""
        self.calls.append((task_id, expected_revision))
        return SimpleNamespace(
            task_id=task_id,
            revision=expected_revision + 1,
            state=SimpleNamespace(value="WORKFLOW_STOPPED"),
        )


def _command_service(tmp_path: Path):
    """组装命令服务及其可观察测试依赖。"""
    repository = SQLiteAgentSessionRepository(tmp_path / "sessions.sqlite3")
    commit = CommitService(repository)
    scheduler = Scheduler(repository)
    stop = StopService()
    service = AgentSessionCommandService(
        session_repo=repository,
        task_commit_service=commit,
        agent_run_scheduler=scheduler,
        task_stop_service=stop,
    )
    return service, repository, commit, scheduler, stop


@pytest.mark.asyncio
async def test_confirm_create_is_idempotent(tmp_path: Path) -> None:
    """验证重复确认创建动作只提交和调度一次。"""
    service, repository, commit, scheduler, _ = _command_service(tmp_path)
    repository.save(
        AgentSession(
            session_id="SESSION-1",
            product_context=ProductContext(
                product_name="贝雷帽",
                category_intent="成人帽",
                sku_colors=["黑色"],
            ),
        )
    )
    repository.save_assistant_action(
        AssistantAction(
            action_id="ACTION-CREATE",
            session_id="SESSION-1",
            intent=AssistantIntent.CREATE_TASK,
            idempotency_key="SESSION-1:create:0",
            session_revision=0,
            expires_at=datetime.now(UTC) + timedelta(minutes=10),
        )
    )

    first = await service.confirm_assistant_action("ACTION-CREATE")
    second = await service.confirm_assistant_action("ACTION-CREATE")

    assert first == second
    assert first.task_id == "TASK-1"
    assert first.run_id == "RUN-1"
    assert commit.prepare_calls == 1
    assert commit.commit_calls == 1
    assert len(scheduler.schedule_calls) == 1
    assert (
        repository.load_assistant_action("ACTION-CREATE").status is AssistantActionStatus.EXECUTED
    )


@pytest.mark.asyncio
async def test_confirm_rejects_session_revision_drift(tmp_path: Path) -> None:
    """验证 Session revision 漂移时拒绝确认动作。"""
    service, repository, commit, _, _ = _command_service(tmp_path)
    session = AgentSession(session_id="SESSION-DRIFT")
    repository.save(session)
    repository.save_assistant_action(
        AssistantAction(
            action_id="ACTION-DRIFT",
            session_id="SESSION-DRIFT",
            intent=AssistantIntent.CREATE_TASK,
            idempotency_key="SESSION-DRIFT:create:0",
            session_revision=0,
            expires_at=datetime.now(UTC) + timedelta(minutes=10),
        )
    )
    repository.save(repository.load("SESSION-DRIFT"))

    result = await service.confirm_assistant_action("ACTION-DRIFT")

    assert result.status == "REJECTED"
    assert "revision" in result.detail
    assert commit.commit_calls == 0


@pytest.mark.asyncio
async def test_retry_schedules_only_parent_command_without_peer_id_or_sibling_results(tmp_path):
    """重试命令只选择目标能力，原任务 ID 和兄弟成果由父子图断点持有。"""
    from unittest.mock import Mock

    service, repo, _, scheduler, _ = _command_service(tmp_path)
    repo.save(AgentSession(session_id="retry", active_task_id="TASK"))
    service.available_actions_provider = lambda *_: {"resume"}
    service.listing_review_service = Mock()
    result = await service.resume_capability("retry", "attributes")
    assert result.run_id == "RUN-1"
    assert scheduler.schedule_calls == [
        (
            "retry",
            {
                "session_id": "retry",
                "user_instruction": "",
                "resume_capability": "attributes",
            },
        )
    ]
    service.listing_review_service.begin_retry.assert_called_once_with("TASK", "attributes")


@pytest.mark.asyncio
async def test_category_retry_verifies_shop_leaf_before_consuming_attempt(tmp_path):
    from unittest.mock import Mock
    from auto_listing.domain.errors import CategorySelectionError
    from auto_listing.domain.marketplace import CategorySelection

    service, repo, _, scheduler, _ = _command_service(tmp_path)
    repo.save(AgentSession(session_id="retry", active_task_id="TASK"))
    service.available_actions_provider = lambda *_: {"resume"}
    service.listing_review_service = Mock()
    begin = service.listing_review_service.begin_retry
    begin.return_value.product.category.category_id = 3
    category = Mock()
    category.resolve_leaf.side_effect = [CategorySelectionError("非叶子"), CategorySelection(category_id=4, name="灯笼", scene="popular")]
    args = dict(expected_revision=7, category_id=4, category_service=category)
    with pytest.raises(CategorySelectionError):
        await service.resume_capability("retry", "attributes", **args)
    begin.assert_not_called()
    assert not scheduler.schedule_calls
    await service.resume_capability("retry", "attributes", **args)
    begin.assert_called_once_with("TASK", "attributes", expected_revision=7, category_id=4)
    assert scheduler.schedule_calls[0][1]["replacement_category"] == {
        "category_id": 4, "name": "灯笼", "scene": "popular", "previous_id": 3,
    }


@pytest.mark.asyncio
async def test_schedule_failure_releases_retry_flag_and_budget(tmp_path):
    """没有启动执行的调度失败不能永久占用重试标记与人工次数。"""
    from unittest.mock import Mock, AsyncMock

    service, repo, _, scheduler, _ = _command_service(tmp_path)
    repo.save(AgentSession(session_id="retry", active_task_id="TASK"))
    service.available_actions_provider = lambda *_: {"resume"}
    service.listing_review_service = Mock()
    scheduler.schedule_run = AsyncMock(side_effect=RuntimeError("调度未配置"))
    with pytest.raises(RuntimeError):
        await service.resume_capability("retry", "title")
    assert service.listing_review_service.finish_retry.call_args.kwargs == {"started": False}


@pytest.mark.asyncio
async def test_confirm_review_queues_version_without_direct_publish(tmp_path):
    """确认商品资料只投递版本命令，正式发布由父图负责。"""
    from unittest.mock import Mock

    service, repo, _, scheduler, _ = _command_service(tmp_path)
    repo.save(
        AgentSession(
            session_id="confirm",
            active_task_id="TASK",
            goal=ListingGoal(
                action=ListingAction.CREATE_LISTING,
                publish_policy=PublishPolicy.DRAFT_ONLY,
            ),
        )
    )
    service.listing_review_service = Mock()
    result = await service.confirm_review("confirm", 8)
    assert result.run_id == "RUN-1"
    service.listing_review_service.confirm.assert_called_once_with("TASK", 8)
    assert scheduler.schedule_calls == [
        (
            "confirm",
            {
                "session_id": "confirm",
                "user_instruction": "",
                "confirm_revision": 8,
            },
        )
    ]
    assert repo.load("confirm").goal.publish_policy is PublishPolicy.DRAFT_ONLY
    service.listing_review_service.publish_workflow.publish_reviewed.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("policy", list(PublishPolicy))
async def test_publish_confirmation_persists_policy_and_queues_authorization(tmp_path, policy):
    """明确发布命令保留既有策略，仅将草稿策略升级并投递发布授权。"""
    from unittest.mock import Mock

    service, repo, _, scheduler, _ = _command_service(tmp_path)
    repo.save(
        AgentSession(
            session_id="publish",
            active_task_id="TASK",
            goal=ListingGoal(
                action=ListingAction.CREATE_LISTING,
                publish_policy=policy,
                instruction="保留原任务说明",
            ),
        )
    )
    service.listing_review_service = Mock()

    def confirm(*args, **kwargs):
        """确认调度前仍保留原发布策略。"""
        assert repo.load("publish").goal.publish_policy is policy

    service.listing_review_service.confirm.side_effect = confirm

    result = await service.confirm_review("publish", 8, publish=True)

    assert result.run_id == "RUN-1"
    service.listing_review_service.confirm.assert_called_once_with(
        "TASK", 8, authorize_publish=True
    )
    goal = repo.load("publish").goal
    assert goal.publish_policy is (
        PublishPolicy.CONFIRM_BEFORE_PUBLISH if policy is PublishPolicy.DRAFT_ONLY else policy
    )
    assert goal.instruction == "保留原任务说明"
    assert scheduler.schedule_calls == [
        (
            "publish",
            {
                "session_id": "publish",
                "user_instruction": "",
                "confirm_revision": 8,
                "publish_confirmed": True,
            },
        )
    ]
    service.listing_review_service.publish_workflow.publish_reviewed.assert_not_called()


@pytest.mark.asyncio
async def test_publish_confirmation_fills_missing_session_goal(tmp_path):
    """旧会话缺少目标时按既有发布前确认默认值补齐后调度。"""
    from unittest.mock import Mock

    service, repo, _, scheduler, _ = _command_service(tmp_path)
    repo.save(AgentSession(session_id="publish", active_task_id="TASK"))
    service.listing_review_service = Mock()

    await service.confirm_review("publish", 8, publish=True)

    service.listing_review_service.confirm.assert_called_once_with(
        "TASK", 8, authorize_publish=True
    )
    goal = repo.load("publish").goal
    assert goal is not None
    assert goal.action is ListingAction.CREATE_LISTING
    assert goal.publish_policy is PublishPolicy.CONFIRM_BEFORE_PUBLISH
    assert scheduler.schedule_calls[0][1]["publish_confirmed"] is True


@pytest.mark.asyncio
async def test_stale_publish_confirmation_preserves_draft_policy_and_does_not_queue(tmp_path):
    """资料版本过期时不能改变草稿策略，也不能投递发布命令。"""
    from unittest.mock import Mock

    service, repo, _, scheduler, _ = _command_service(tmp_path)
    repo.save(
        AgentSession(
            session_id="publish",
            active_task_id="TASK",
            goal=ListingGoal(
                action=ListingAction.CREATE_LISTING,
                publish_policy=PublishPolicy.DRAFT_ONLY,
            ),
        )
    )
    service.listing_review_service = Mock()
    service.listing_review_service.confirm.side_effect = RevisionConflictError("资料版本过期")

    with pytest.raises(RevisionConflictError):
        await service.confirm_review("publish", 8, publish=True)

    assert repo.load("publish").goal.publish_policy is PublishPolicy.DRAFT_ONLY
    assert scheduler.schedule_calls == []


def test_stop_task_uses_expected_task_revision(tmp_path: Path) -> None:
    """验证停止任务使用动作中记录的任务 revision。"""
    service, repository, _, _, stop = _command_service(tmp_path)
    repository.save(AgentSession(session_id="SESSION-STOP", active_task_id="TASK-STOP"))

    result = service.stop_task("SESSION-STOP", expected_task_revision=7)

    assert stop.calls == [("TASK-STOP", 7)]
    assert result.status == "WORKFLOW_STOPPED"
