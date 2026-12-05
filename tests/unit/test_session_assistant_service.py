"""Session AI 助手的事实约束和确定性降级测试。"""

from datetime import UTC, datetime
from pathlib import Path

from auto_listing.domain.agent_run import AgentRun, AgentRunStatus
from auto_listing.domain.agent_session import AgentSession, ProductContext
from auto_listing.domain.assistant import (
    AssistantActionStatus,
    AssistantIntent,
    AssistantTurnIntent,
)
from auto_listing.services.session_assistant_service import SessionAssistantService
from auto_listing.storage.session_asset_store import SessionAssetStore
from auto_listing.storage.sqlite_agent_session_repository import (
    SQLiteAgentSessionRepository,
)


class FailingIntentParser:
    """任何调用都失败，用于证明确定性查询不依赖模型。"""

    def __init__(self) -> None:
        """初始化解析调用次数。"""
        self.calls = 0

    def parse(self, content, snapshot):
        """记录调用并模拟模型不可用。"""
        self.calls += 1
        raise RuntimeError("model unavailable")


class StaticIntentParser:
    """返回测试指定的结构化意图。"""

    def __init__(self, intent: AssistantTurnIntent) -> None:
        """保存每次都返回的受控意图。"""
        self.intent = intent

    def parse(self, content, snapshot):
        """返回预设意图。"""
        return self.intent


class DraftUpdateParser:
    """把消息内容映射为不同草稿修改，用于验证动作幂等边界。"""

    def parse(self, content, snapshot):
        """把消息正文作为待修改的商品名称。"""
        return AssistantTurnIntent(
            intent=AssistantIntent.UPDATE_DRAFT,
            arguments={"product_name": content},
        )


def _service(
    tmp_path: Path,
    *,
    parser,
) -> tuple[SessionAssistantService, SQLiteAgentSessionRepository]:
    """组装使用临时持久化仓储的助手服务。"""
    repository = SQLiteAgentSessionRepository(tmp_path / "sessions.sqlite3")
    service = SessionAssistantService(
        session_repo=repository,
        asset_store=SessionAssetStore(tmp_path / "assets"),
        intent_parser=parser,
    )
    return service, repository


def test_query_input_status_does_not_need_model(tmp_path: Path) -> None:
    """验证输入缺口查询不调用模型。"""
    parser = FailingIntentParser()
    service, repository = _service(tmp_path, parser=parser)
    repository.save(
        AgentSession(
            session_id="SESSION-INPUT",
            product_context=ProductContext(product_name="贝雷帽"),
        )
    )

    result = service.handle_turn("SESSION-INPUT", "还缺什么？")

    assert result.intent is AssistantIntent.QUERY_INPUT_STATUS
    assert parser.calls == 0
    assert result.action is None
    assert "目标类目" in result.assistant_message.content
    assert "SKU 颜色" in result.assistant_message.content
    assert "主图" in result.assistant_message.content
    assert "SKU 图" not in result.assistant_message.content


def test_explain_error_uses_persisted_run_error(tmp_path: Path) -> None:
    """验证失败解释读取持久化 Run 错误。"""
    service, repository = _service(tmp_path, parser=FailingIntentParser())
    repository.save(AgentSession(session_id="SESSION-ERROR"))
    repository.save_agent_run(
        AgentRun(
            run_id="RUN-ERROR",
            session_id="SESSION-ERROR",
            status=AgentRunStatus.FAILED,
            started_at=datetime.now(UTC),
            completed_at=datetime.now(UTC),
            error="标题模型连续三次超时",
        )
    )

    result = service.handle_turn("SESSION-ERROR", "为什么失败了？")

    assert result.intent is AssistantIntent.EXPLAIN_ERROR
    assert "标题模型连续三次超时" in result.assistant_message.content
    assert result.facts["run_status"] == "FAILED"


def test_side_effect_intent_creates_pending_action_without_execution(
    tmp_path: Path,
) -> None:
    """验证副作用意图只创建待确认动作。"""
    service, repository = _service(
        tmp_path,
        parser=StaticIntentParser(
            AssistantTurnIntent(intent=AssistantIntent.CREATE_TASK)
        ),
    )
    repository.save(
        AgentSession(
            session_id="SESSION-CREATE",
            product_context=ProductContext(
                product_name="贝雷帽",
                category_intent="成人帽",
                sku_colors=["黑色"],
            ),
        )
    )

    result = service.handle_turn("SESSION-CREATE", "请创建任务")

    assert result.intent is AssistantIntent.CREATE_TASK
    assert result.action is not None
    assert result.action.status is AssistantActionStatus.PENDING
    assert repository.list_assistant_actions("SESSION-CREATE") == [result.action]
    assert repository.list_session_tasks("SESSION-CREATE") == []


def test_different_action_arguments_do_not_share_idempotency_key(tmp_path: Path) -> None:
    """验证不同动作参数不会共用同一幂等键。"""
    service, repository = _service(tmp_path, parser=DraftUpdateParser())
    repository.save(AgentSession(session_id="SESSION-UPDATES"))

    first = service.handle_turn("SESSION-UPDATES", "贝雷帽")
    repeated = service.handle_turn("SESSION-UPDATES", "贝雷帽")
    second = service.handle_turn("SESSION-UPDATES", "礼帽")

    assert first.action is not None
    assert repeated.action is not None
    assert second.action is not None
    assert repeated.action.action_id == first.action.action_id
    assert second.action.action_id != first.action.action_id
    assert second.action.idempotency_key != first.action.idempotency_key
