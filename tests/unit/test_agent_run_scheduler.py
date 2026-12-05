"""测试 AgentRunScheduler。"""

import asyncio
import pytest
from datetime import UTC, datetime

from auto_listing.services.agent_run_scheduler import (
    AgentRun,
    AgentRunAlreadyActiveError,
    AgentRunScheduler,
    AgentRunStatus,
)
from auto_listing.storage.sqlite_agent_session_repository import (
    SQLiteAgentSessionRepository,
)


@pytest.fixture
def session_repo(tmp_path):
    """创建 Session Repository fixture。"""
    db_path = tmp_path / "test_sessions.db"
    return SQLiteAgentSessionRepository(db_path=db_path)


@pytest.fixture
def test_session(session_repo):
    """创建测试 Session。"""
    from auto_listing.domain.agent_session import AgentSession, AgentSessionStatus

    session = AgentSession(
        session_id="test-session",
        status=AgentSessionStatus.ACTIVE,
        revision=0,
    )
    session_repo.save(session)
    return session


@pytest.fixture
def scheduler(session_repo, test_session):
    """创建 Scheduler fixture。"""
    return AgentRunScheduler(session_repo=session_repo)


@pytest.mark.asyncio
async def test_schedule_run(scheduler):
    """测试调度运行。"""

    async def mock_executor(input_data):
        """执行 mock_executor 对应的处理逻辑。"""
        """Mock graph executor。"""
        await asyncio.sleep(0.1)
        return {"result": "success", "data": input_data}

    run_id = await scheduler.schedule_run(
        session_id="test-session",
        graph_executor=mock_executor,
        input_data={"test": "data"},
    )

    assert run_id.startswith("run_test-session_")

    # 验证运行已创建
    run = await scheduler.get_run_status(run_id)
    assert run is not None
    assert run.session_id == "test-session"
    assert run.status in {AgentRunStatus.PENDING, AgentRunStatus.RUNNING}


@pytest.mark.asyncio
async def test_wait_for_run_success(scheduler):
    """测试等待运行完成（成功）。"""

    async def mock_executor(input_data):
        """执行 mock_executor 对应的处理逻辑。"""
        await asyncio.sleep(0.1)
        return {"result": "success"}

    run_id = await scheduler.schedule_run(
        session_id="test-session",
        graph_executor=mock_executor,
        input_data={},
    )

    # 等待完成
    run = await scheduler.wait_for_run(run_id, timeout=5.0)

    assert run.status == AgentRunStatus.COMPLETED
    assert run.result == {"result": "success"}
    assert run.completed_at is not None


@pytest.mark.asyncio
async def test_schedule_rejects_second_active_run_for_same_session(scheduler):
    """同一 Session 只能有一个会触发外部副作用的活跃 Run。"""
    started = asyncio.Event()
    release = asyncio.Event()

    async def blocking_executor(_input_data):
        started.set()
        await release.wait()
        return {"session_status": "REVIEW_REQUIRED"}

    first_run_id = await scheduler.schedule_run(
        "test-session", blocking_executor, {}
    )
    await asyncio.wait_for(started.wait(), timeout=1)

    with pytest.raises(AgentRunAlreadyActiveError) as error:
        await scheduler.schedule_run("test-session", blocking_executor, {})

    assert error.value.run_id == first_run_id
    release.set()
    await scheduler.wait_for_run(first_run_id, timeout=1)


@pytest.mark.asyncio
async def test_resume_replaces_waiting_external_run(session_repo, test_session):
    """能力恢复应接管等待 Run，并保留同一 Session 的 checkpoint 语义。"""
    waiting = asyncio.Event()

    async def waiting_executor(_input_data):
        """说明 waiting_executor 的职责。"""
        waiting.set()
        return {"session_status": "WAITING_EXTERNAL", "waiting_for": "EXTERNAL"}

    async def resumed_executor(input_data):
        """说明 resumed_executor 的职责。"""
        return {
            "session_status": "REVIEW_REQUIRED",
            "draft_ready": True,
            "resume_external": input_data["resume_external"],
        }

    scheduler = AgentRunScheduler(
        session_repo,
        default_graph_executor=waiting_executor,
        external_poll_interval_seconds=30,
    )
    waiting_run_id = await scheduler.schedule_run("test-session", input_data={})
    await asyncio.wait_for(waiting.wait(), timeout=1)
    for _ in range(100):
        waiting_run = await scheduler.get_run_status(waiting_run_id)
        if waiting_run.status is AgentRunStatus.WAITING_EXTERNAL:
            break
        await asyncio.sleep(0.01)

    resumed_run_id = await scheduler.schedule_resume_run(
        "test-session",
        {"resume_external": True},
        graph_executor=resumed_executor,
    )
    resumed = await scheduler.wait_for_run(resumed_run_id, timeout=1)

    assert resumed_run_id != waiting_run_id
    assert resumed.status is AgentRunStatus.COMPLETED
    assert resumed.result["resume_external"] is True
    assert session_repo.load_agent_run(waiting_run_id).status is AgentRunStatus.CANCELLED
    assert any(
        event.event_type == "AGENT_RUN_SUPERSEDED"
        for event in session_repo.list_events("test-session")
    )


@pytest.mark.asyncio
async def test_attribute_resume_result_is_persisted_across_external_poll_ticks(
    session_repo,
    test_session,
):
    """属性恢复只执行一次，等待图片期间由持久输入携带恢复结果。"""
    from auto_listing.domain.attribute_capability import AttributeCapabilityResult
    from auto_listing.domain.title_capability import BusinessStatus, ExecutionStatus

    calls = []

    async def executor(input_data):
        calls.append(dict(input_data))
        if len(calls) == 1:
            return {
                "session_status": "WAITING_EXTERNAL",
                "waiting_for": "EXTERNAL",
                "attribute_result": AttributeCapabilityResult(
                    execution_status=ExecutionStatus.COMPLETED,
                    business_status=BusinessStatus.SUCCESS,
                    publishable=True,
                    selected_attributes={"p-364": 29572},
                    valid_count=1,
                    final_schema_stable=True,
                ),
            }
        assert "resume_capability" not in input_data
        assert input_data["recovered_attribute_result"]["publishable"] is True
        return {"session_status": "REVIEW_REQUIRED", "draft_ready": True}

    scheduler = AgentRunScheduler(
        session_repo,
        default_graph_executor=executor,
        external_poll_interval_seconds=0.01,
    )
    run_id = await scheduler.schedule_run(
        "test-session",
        input_data={
            "session_id": "test-session",
            "resume_external": True,
            "resume_capability": "attributes",
        },
    )
    completed = await scheduler.wait_for_run(run_id, timeout=1)

    assert completed.status is AgentRunStatus.COMPLETED
    assert len(calls) == 2
    persisted = session_repo.load_agent_run(run_id)
    assert "resume_capability" not in persisted.input_data
    assert persisted.input_data["recovered_attribute_result"]["publishable"] is True


@pytest.mark.asyncio
async def test_image_resume_result_is_persisted_across_external_poll_ticks(
    session_repo,
    test_session,
):
    """图片恢复完成后，后续外部等待 tick 不得再次执行图片能力。"""
    calls = []

    async def executor(input_data):
        calls.append(dict(input_data))
        if len(calls) == 1:
            return {
                "session_status": "WAITING_EXTERNAL",
                "waiting_for": "EXTERNAL",
                "image_result": {
                    "image_urls": ["https://img/main.jpg"],
                    "image_urls_id": ["主图1"],
                    "main_images": ["https://img/main.jpg"],
                    "detail_images": [],
                    "sku_images": [],
                    "sku_image_bindings": {},
                },
            }
        assert "resume_capability" not in input_data
        assert input_data["recovered_image_result"]["main_images"] == [
            "https://img/main.jpg"
        ]
        return {"session_status": "REVIEW_REQUIRED", "draft_ready": True}

    scheduler = AgentRunScheduler(
        session_repo,
        default_graph_executor=executor,
        external_poll_interval_seconds=0.01,
    )
    run_id = await scheduler.schedule_run(
        "test-session",
        input_data={
            "session_id": "test-session",
            "resume_external": True,
            "resume_capability": "images",
        },
    )
    completed = await scheduler.wait_for_run(run_id, timeout=1)

    assert completed.status is AgentRunStatus.COMPLETED
    assert len(calls) == 2
    persisted = session_repo.load_agent_run(run_id)
    assert "resume_capability" not in persisted.input_data
    assert persisted.input_data["recovered_image_result"]["main_images"] == [
        "https://img/main.jpg"
    ]


@pytest.mark.asyncio
async def test_waiting_user_graph_result_updates_session_and_stays_structured(
    scheduler,
    session_repo,
):
    """主图等待确认时，Run/Session 状态和结构化能力结果必须一致持久化。"""
    from auto_listing.domain.agent_session import AgentSessionStatus
    from auto_listing.domain.title_capability import (
        BusinessStatus,
        ExecutionStatus,
        TitleCapabilityResult,
    )

    async def executor(_input_data):
        return {
            "session_status": AgentSessionStatus.WAITING_FOR_USER.value,
            "waiting_for": "USER",
            "title_result": TitleCapabilityResult(
                execution_status=ExecutionStatus.COMPLETED,
                business_status=BusinessStatus.SUCCESS,
                publishable=True,
                selected_title="贝雷帽测试标题",
                all_candidates=["贝雷帽测试标题"],
                valid_count=1,
            ),
        }

    run_id = await scheduler.schedule_run("test-session", executor, {})
    run = await scheduler.wait_for_run(run_id, timeout=5)
    persisted = session_repo.load_agent_run(run_id)

    assert run.status is AgentRunStatus.WAITING_USER
    assert session_repo.load("test-session").status is AgentSessionStatus.WAITING_FOR_USER
    assert persisted is not None
    assert persisted.result["title_result"]["selected_title"] == "贝雷帽测试标题"


@pytest.mark.asyncio
async def test_browser_wait_persists_human_action_across_scheduler_restart(
    scheduler, session_repo,
):
    from auto_listing.domain.agent_session import AgentSessionStatus, PendingInteractionType

    async def executor(_input_data):
        return {"session_status": AgentSessionStatus.WAITING_FOR_USER.value,
            "pending_interaction": {"type": "HUMAN_ACTION", "peer_task_id": "browser-task-1",
                "message": "完成浏览器登录"}}

    first = await scheduler.schedule_run("test-session", executor, {})
    await scheduler.wait_for_run(first, timeout=5)
    pending = session_repo.get_pending_interactions("test-session")
    assert len(pending) == 1
    assert pending[0].type is PendingInteractionType.HUMAN_ACTION
    assert pending[0].options == [{"peer_task_id": "browser-task-1"}]
    restarted = AgentRunScheduler(session_repo)
    assert len(session_repo.get_pending_interactions("test-session")) == 1
    assert await restarted.get_run_status(first) is not None

    second = await scheduler.schedule_run("test-session", executor, {})
    await scheduler.wait_for_run(second, timeout=5)
    assert len(session_repo.get_pending_interactions("test-session")) == 1


@pytest.mark.asyncio
async def test_wait_for_run_failure(scheduler):
    """测试等待运行完成（失败）。"""

    async def mock_executor(input_data):
        """执行 mock_executor 对应的处理逻辑。"""
        await asyncio.sleep(0.1)
        raise ValueError("Test error")

    run_id = await scheduler.schedule_run(
        session_id="test-session",
        graph_executor=mock_executor,
        input_data={},
    )

    # 等待完成
    run = await scheduler.wait_for_run(run_id, timeout=5.0)

    assert run.status == AgentRunStatus.FAILED
    assert run.error == "Test error"
    assert run.completed_at is not None


@pytest.mark.asyncio
async def test_graph_error_status_maps_run_to_failed(scheduler, session_repo):
    """Graph 的业务 ERROR 必须作为失败 Run 暴露，不能伪装成完成。"""

    async def executor(_input_data):
        """说明 executor 的职责。"""
        return {
            "session_status": "ERROR",
            "error": "草稿汇合失败",
            "draft_issues": ["草稿汇合失败"],
        }

    run_id = await scheduler.schedule_run("test-session", executor, {})
    run = await scheduler.wait_for_run(run_id, timeout=1)

    assert run.status is AgentRunStatus.FAILED
    assert run.error == "草稿汇合失败"
    assert session_repo.list_events("test-session")[-1].event_type == "AGENT_RUN_FAILED"


@pytest.mark.asyncio
async def test_cancel_run(scheduler):
    """测试取消运行。"""

    async def slow_executor(input_data):
        """执行 slow_executor 对应的处理逻辑。"""
        await asyncio.sleep(10.0)  # 长时间运行
        return {"result": "success"}

    run_id = await scheduler.schedule_run(
        session_id="test-session",
        graph_executor=slow_executor,
        input_data={},
    )

    # 等待一小段时间让任务开始
    await asyncio.sleep(0.1)

    # 取消
    cancelled = await scheduler.cancel_run(run_id)
    assert cancelled is True

    # 验证状态
    run = await scheduler.get_run_status(run_id)
    assert run.status == AgentRunStatus.CANCELLED


@pytest.mark.asyncio
async def test_list_active_runs(scheduler, session_repo):
    """测试列出活跃运行。"""
    from auto_listing.domain.agent_session import AgentSession, AgentSessionStatus

    # 创建额外的 sessions
    for i in [1, 2]:
        session = AgentSession(
            session_id=f"session-{i}",
            status=AgentSessionStatus.ACTIVE,
            revision=0,
        )
        session_repo.save(session)

    async def mock_executor(input_data):
        """执行 mock_executor 对应的处理逻辑。"""
        await asyncio.sleep(0.5)
        return {"result": "success"}

    # 调度多个运行
    run_id_1 = await scheduler.schedule_run(
        session_id="session-1",
        graph_executor=mock_executor,
        input_data={},
    )
    run_id_2 = await scheduler.schedule_run(
        session_id="session-2",
        graph_executor=mock_executor,
        input_data={},
    )

    # 等待一小段时间
    await asyncio.sleep(0.1)

    # 列出活跃运行
    active_runs = await scheduler.list_active_runs()
    assert len(active_runs) >= 2

    # 等待完成
    await scheduler.wait_for_run(run_id_1, timeout=5.0)
    await scheduler.wait_for_run(run_id_2, timeout=5.0)

    # 再次列出，应该为空
    active_runs = await scheduler.list_active_runs()
    assert len(active_runs) == 0


@pytest.mark.asyncio
async def test_cleanup_completed_runs(scheduler):
    """测试清理已完成运行。"""

    async def mock_executor(input_data):
        """执行 mock_executor 对应的处理逻辑。"""
        await asyncio.sleep(0.1)
        return {"result": "success"}

    # 调度并完成一个运行
    run_id = await scheduler.schedule_run(
        session_id="test-session",
        graph_executor=mock_executor,
        input_data={},
    )

    await scheduler.wait_for_run(run_id, timeout=5.0)

    # 清理（max_age=0 表示立即清理）
    cleaned = await scheduler.cleanup_completed_runs(max_age_seconds=0)
    assert cleaned == 1

    # 验证已清理
    run = await scheduler.get_run_status(run_id)
    assert run is None


@pytest.mark.asyncio
async def test_restart_recovers_persisted_running_run(session_repo, test_session):
    """进程中断留下的 RUNNING 记录应由新 Scheduler 自动续跑。"""
    persisted = AgentRun(
        run_id="run_test-session_persisted",
        session_id="test-session",
        status=AgentRunStatus.RUNNING,
        started_at=datetime.now(UTC),
        input_data={"resume": True},
    )
    session_repo.save_agent_run(persisted)
    calls = []

    async def resumed_executor(input_data):
        """执行 resumed_executor 对应的处理逻辑。"""
        calls.append(input_data)
        return {"resumed": True}

    restarted = AgentRunScheduler(
        session_repo=session_repo,
        default_graph_executor=resumed_executor,
    )
    recovered_ids = await restarted.recover_runs()
    recovered = await restarted.wait_for_run(recovered_ids[0], timeout=5)

    assert recovered.status is AgentRunStatus.COMPLETED
    assert recovered.result == {"resumed": True}
    assert calls == [{"resume": True}]
    assert session_repo.load_agent_run(persisted.run_id).status is AgentRunStatus.COMPLETED


@pytest.mark.asyncio
async def test_waiting_external_is_reinvoked_by_scheduler_tick(session_repo, test_session):
    """外部等待由 Scheduler 重新唤醒同一 run，不依赖旧三路 Coordinator。"""
    calls = 0
    received_inputs = []

    async def executor(input_data):
        """说明 executor 的职责。"""
        nonlocal calls
        calls += 1
        received_inputs.append(dict(input_data))
        if calls == 1:
            return {
                "session_status": "WAITING_EXTERNAL",
                "waiting_for": "EXTERNAL",
            }
        return {
            "session_status": "REVIEW_REQUIRED",
            "waiting_for": None,
            "draft_ready": True,
        }

    scheduler = AgentRunScheduler(
        session_repo,
        default_graph_executor=executor,
        external_poll_interval_seconds=0,
    )
    run_id = await scheduler.schedule_run("test-session", input_data={})
    run = await scheduler.wait_for_run(run_id, timeout=5)

    assert calls == 2
    assert received_inputs == [{}, {"resume_external": True}]
    assert run.status is AgentRunStatus.COMPLETED
    assert run.result["draft_ready"] is True


@pytest.mark.asyncio
async def test_new_scheduler_reads_completed_run_from_database(
    scheduler, session_repo
):
    """验证 test_new_scheduler_reads_completed_run_from_database 对应的业务约束。"""
    async def executor(input_data):
        """执行 executor 对应的处理逻辑。"""
        return {"value": input_data["value"]}

    run_id = await scheduler.schedule_run(
        "test-session", executor, {"value": 3}
    )
    await scheduler.wait_for_run(run_id, timeout=5)

    restarted = AgentRunScheduler(session_repo=session_repo)
    loaded = await restarted.get_run_status(run_id)

    assert loaded is not None
    assert loaded.status is AgentRunStatus.COMPLETED
    assert loaded.result == {"value": 3}
