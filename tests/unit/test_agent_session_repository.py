"""Agent Session Repository 测试。"""

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest

from auto_listing.domain.assistant import (
    AssistantAction,
    AssistantActionStatus,
    AssistantIntent,
)
from auto_listing.domain.agent_run import AgentRun, AgentRunStatus
from auto_listing.domain.agent_session import (
    AgentMessage,
    AgentSession,
    AgentSessionStatus,
    ListingAction,
    ListingGoal,
    PendingInteraction,
    PendingInteractionStatus,
    PendingInteractionType,
    ProductContext,
    PublishPolicy,
)
from auto_listing.domain.errors import InvalidStateTransitionError
from auto_listing.storage.sqlite_agent_session_repository import (
    SQLiteAgentSessionRepository,
)


@pytest.fixture
def temp_db(tmp_path: Path) -> Path:
    """创建临时数据库路径。"""
    return tmp_path / "test_agent_sessions.sqlite3"


@pytest.fixture
def repository(temp_db: Path) -> SQLiteAgentSessionRepository:
    """创建 Repository 实例。"""
    return SQLiteAgentSessionRepository(temp_db)


def test_save_and_load_session(repository: SQLiteAgentSessionRepository):
    """测试保存和加载 Session。"""
    session = AgentSession(
        session_id="TEST-SESSION-001",
        status=AgentSessionStatus.ACTIVE,
        goal=ListingGoal(
            action=ListingAction.CREATE_LISTING,
            scope="新商品上架",
            publish_policy=PublishPolicy.CONFIRM_BEFORE_PUBLISH,
        ),
        product_context=ProductContext(
            product_name="测试商品",
            product_code="TEST-001",
        ),
    )

    # 保存
    repository.save(session)

    # 加载
    loaded = repository.load("TEST-SESSION-001")

    assert loaded.session_id == session.session_id
    assert loaded.status == session.status
    assert loaded.revision == session.revision
    assert loaded.goal is not None
    assert loaded.goal.action == ListingAction.CREATE_LISTING
    assert loaded.product_context.product_name == "测试商品"


def test_cas_revision_check(repository: SQLiteAgentSessionRepository):
    """测试 CAS revision 并发控制。"""
    session = AgentSession(
        session_id="TEST-CAS-001",
        status=AgentSessionStatus.ACTIVE,
    )

    # 首次保存
    repository.save(session)

    # 加载
    loaded = repository.load("TEST-CAS-001")
    assert loaded.revision == 0

    # 再次保存（revision 应该增加）
    repository.save(loaded)
    reloaded = repository.load("TEST-CAS-001")
    assert reloaded.revision == 1

    # 尝试用旧 revision 保存（应该失败）
    with pytest.raises(InvalidStateTransitionError):
        repository.save(loaded)  # loaded 的 revision 还是 0


def test_existing_sqlite_sessions_belong_to_jumiao(temp_db: Path) -> None:
    """原有单店数据升级后仍能加载，并保持为巨妙。"""
    with sqlite3.connect(temp_db) as db:
        db.execute(
            """CREATE TABLE agent_sessions (
                session_id TEXT PRIMARY KEY, status TEXT, revision INTEGER, goal_json TEXT,
                product_context_json TEXT, active_task_id TEXT, last_error TEXT,
                created_at TEXT, updated_at TEXT, metadata_json TEXT
            )"""
        )
        db.execute(
            """INSERT INTO agent_sessions VALUES (
                'old', 'ACTIVE', 0, NULL, '{}', NULL, NULL,
                '2026-12-01T00:00:00+00:00', '2026-12-01T00:00:00+00:00', '{}'
            )"""
        )
    repository = SQLiteAgentSessionRepository(temp_db)
    assert repository.load("old").shop_id == "jumiao"
    assert [row.session_id for row in repository.list_sessions(shop_id="jumiao")] == ["old"]


def test_session_store_cannot_change_and_queries_are_scoped(repository) -> None:
    """会话一旦保存，查询和后台恢复只使用固定店铺字段。"""
    for owner in ("jumiao", "shop-b"):
        repository.save(
            AgentSession(
                session_id=owner,
                shop_id=owner,
                metadata={"source": "feishu"},
                active_task_id=f"task-{owner}",
            )
        )
    saved = repository.load("shop-b")
    assert saved.shop_id == "shop-b"
    with pytest.raises(InvalidStateTransitionError, match="店铺"):
        repository.save(saved.model_copy(update={"shop_id": "jumiao"}))
    assert repository.load("shop-b") == saved
    assert repository.list_sessions(shop_id="shop-b") == [saved]
    assert repository.list_active_sessions(shop_id="shop-b") == [saved]
    assert repository.list_unstarted_source_sessions("feishu", shop_id="shop-b") == [saved]
    assert repository.find_session_by_task_id("task-shop-b", shop_id="jumiao") is None
    assert repository.find_session_by_task_id("task-shop-b", shop_id="shop-b") == saved
    for owner in ("jumiao", "shop-b"):
        repository.save_agent_run(
            AgentRun(
                run_id=f"run-{owner}",
                session_id=owner,
                status=AgentRunStatus.RUNNING,
                started_at=datetime.now(UTC),
            )
        )
    assert [run.session_id for run in repository.list_runnable_agent_runs(shop_id="shop-b")] == [
        "shop-b"
    ]
    assert repository.list_unstarted_source_sessions("feishu", shop_id="shop-b") == []


def test_exists_check(repository: SQLiteAgentSessionRepository):
    """测试 Session 存在性检查。"""
    assert not repository.exists("NONEXISTENT")

    session = AgentSession(session_id="TEST-EXISTS-001")
    repository.save(session)

    assert repository.exists("TEST-EXISTS-001")


def test_list_active_sessions(repository: SQLiteAgentSessionRepository):
    """测试列出活跃 Sessions。"""
    # 创建几个不同状态的 Sessions
    active = AgentSession(
        session_id="ACTIVE-001",
        status=AgentSessionStatus.ACTIVE,
    )
    waiting = AgentSession(
        session_id="WAITING-001",
        status=AgentSessionStatus.WAITING_FOR_USER,
    )
    completed = AgentSession(
        session_id="COMPLETED-001",
        status=AgentSessionStatus.COMPLETED,
    )

    repository.save(active)
    repository.save(waiting)
    repository.save(completed)

    # 列出活跃的
    active_sessions = repository.list_active_sessions()

    assert len(active_sessions) == 2
    session_ids = {s.session_id for s in active_sessions}
    assert "ACTIVE-001" in session_ids
    assert "WAITING-001" in session_ids
    assert "COMPLETED-001" not in session_ids


def test_save_and_list_messages(repository: SQLiteAgentSessionRepository):
    """测试保存和列出消息。"""
    session = AgentSession(session_id="TEST-MSG-001")
    repository.save(session)

    # 保存消息
    msg1 = AgentMessage(
        message_id=str(uuid4()),
        session_id="TEST-MSG-001",
        role="user",
        content="你好",
    )
    msg2 = AgentMessage(
        message_id=str(uuid4()),
        session_id="TEST-MSG-001",
        role="assistant",
        content="你好！我可以帮你上架商品",
    )

    repository.save_message(msg1)
    repository.save_message(msg2)

    # 列出消息
    messages = repository.list_messages("TEST-MSG-001")

    assert len(messages) == 2
    assert messages[0].role == "user"
    assert messages[1].role == "assistant"


def test_save_and_get_interactions(repository: SQLiteAgentSessionRepository):
    """测试保存和获取 Interactions。"""
    session = AgentSession(session_id="TEST-INT-001")
    repository.save(session)

    # 创建 Interaction
    interaction = PendingInteraction(
        interaction_id="INT-001",
        session_id="TEST-INT-001",
        type=PendingInteractionType.SELECTION,
        status=PendingInteractionStatus.PENDING,
        reason_code="category_ambiguous",
        message="请选择商品类目",
        options=[
            {"value": "1234", "label": "帽子"},
            {"value": "5678", "label": "手套"},
        ],
    )

    repository.save_interaction(interaction)

    # 获取待处理的
    pending = repository.get_pending_interactions("TEST-INT-001")

    assert len(pending) == 1
    assert pending[0].interaction_id == "INT-001"
    assert pending[0].type == PendingInteractionType.SELECTION
    assert len(pending[0].options) == 2


def test_link_session_task(repository: SQLiteAgentSessionRepository):
    """测试关联 Session 和 Task。"""
    session = AgentSession(session_id="TEST-LINK-001")
    repository.save(session)

    # 关联 Task
    repository.link_session_task("TEST-LINK-001", "TASK-001")
    repository.link_session_task("TEST-LINK-001", "TASK-002")

    # 重复关联应该被忽略（INSERT OR IGNORE）
    repository.link_session_task("TEST-LINK-001", "TASK-001")

    # TODO: 添加查询关联的方法和测试


def test_assistant_action_claim_is_atomic_and_idempotent(
    repository: SQLiteAgentSessionRepository,
):
    """验证待确认动作只能原子抢占且重复抢占幂等。"""
    repository.save(AgentSession(session_id="SESSION-ACTION-001"))
    action = AssistantAction(
        action_id="ACTION-001",
        session_id="SESSION-ACTION-001",
        intent=AssistantIntent.CREATE_TASK,
        idempotency_key="SESSION-ACTION-001:create:0",
        session_revision=0,
        expires_at=datetime.now(UTC) + timedelta(minutes=10),
    )
    repository.save_assistant_action(action)

    first = repository.claim_assistant_action("ACTION-001")
    second = repository.claim_assistant_action("ACTION-001")

    assert first.status is AssistantActionStatus.EXECUTING
    assert second.status is AssistantActionStatus.EXECUTING
    assert repository.load_assistant_action("ACTION-001") == second


def test_expired_assistant_action_cannot_be_claimed(
    repository: SQLiteAgentSessionRepository,
):
    """验证过期动作不能进入执行状态。"""
    repository.save(AgentSession(session_id="SESSION-ACTION-EXPIRED"))
    repository.save_assistant_action(
        AssistantAction(
            action_id="ACTION-EXPIRED",
            session_id="SESSION-ACTION-EXPIRED",
            intent=AssistantIntent.RETRY_CAPABILITY,
            capability="attributes",
            idempotency_key="SESSION-ACTION-EXPIRED:retry:attributes:0",
            session_revision=0,
            expires_at=datetime.now(UTC) - timedelta(seconds=1),
        )
    )

    claimed = repository.claim_assistant_action("ACTION-EXPIRED")

    assert claimed.status is AssistantActionStatus.EXPIRED
    assert claimed.resolved_at is not None


def test_assistant_action_terminal_result_is_persisted_and_listed(
    repository: SQLiteAgentSessionRepository,
):
    """验证动作终态结果可以持久化并稳定读取。"""
    repository.save(AgentSession(session_id="SESSION-ACTION-RESULT"))
    repository.save_assistant_action(
        AssistantAction(
            action_id="ACTION-RESULT",
            session_id="SESSION-ACTION-RESULT",
            task_id="TASK-001",
            intent=AssistantIntent.STOP_TASK,
            task_revision=3,
            idempotency_key="SESSION-ACTION-RESULT:stop:TASK-001:3",
            session_revision=0,
            expires_at=datetime.now(UTC) + timedelta(minutes=10),
        )
    )
    claimed = repository.claim_assistant_action("ACTION-RESULT")
    completed = claimed.model_copy(
        update={
            "status": AssistantActionStatus.EXECUTED,
            "resolved_at": datetime.now(UTC),
            "result": {"task_id": "TASK-001", "state": "STOPPED"},
        }
    )

    repository.update_assistant_action(completed)

    listed = repository.list_assistant_actions("SESSION-ACTION-RESULT")
    assert listed == [completed]
    assert repository.claim_assistant_action("ACTION-RESULT") == completed
