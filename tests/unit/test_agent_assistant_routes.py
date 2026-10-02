"""Session AI 助手 Web API 的持久化与降级测试。"""

from pathlib import Path

from fastapi.testclient import TestClient

from auto_listing.domain.assistant import AssistantIntent, AssistantTurnIntent
from auto_listing.services.session_assistant_service import SessionAssistantService
from auto_listing.storage.session_asset_store import SessionAssetStore
from auto_listing.storage.sqlite_agent_session_repository import (
    SQLiteAgentSessionRepository,
)
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository
from auto_listing.web.server import create_app


class FailingParser:
    """模拟始终超时的助手意图解析器。"""

    def parse(self, content, snapshot):
        """抛出超时以验证确定性降级。"""
        raise TimeoutError("assistant model timeout")


class CreateParser:
    """模拟返回创建任务意图的解析器。"""

    def parse(self, content, snapshot):
        """返回固定的创建任务意图。"""
        return AssistantTurnIntent(intent=AssistantIntent.CREATE_TASK)


class UpdateParser:
    """模拟返回草稿字段修改的解析器。"""

    def parse(self, content, snapshot):
        """返回包含商品事实的草稿修改意图。"""
        return AssistantTurnIntent(
            intent=AssistantIntent.UPDATE_DRAFT,
            arguments={
                "product_name": "贝雷帽",
                "category_intent": "成人帽",
                "sku_colors": ["黑色", "米色"],
            },
        )


def _client(tmp_path: Path, parser) -> tuple[TestClient, SQLiteAgentSessionRepository]:
    """组装使用临时 SQLite 与真实助手路由的测试客户端。"""
    repository = SQLiteAgentSessionRepository(tmp_path / "sessions.sqlite3")
    assets = SessionAssetStore(tmp_path / "assets")
    assistant = SessionAssistantService(
        session_repo=repository,
        asset_store=assets,
        intent_parser=parser,
    )
    client = TestClient(
        create_app(
            task_repository=SQLiteTaskRepository(tmp_path / "tasks.sqlite3"),
            agent_session_repository=repository,
            session_asset_store=assets,
            session_assistant_service=assistant,
        )
    )
    return client, repository


def test_assistant_turn_persists_user_and_assistant_messages(tmp_path: Path) -> None:
    """验证一轮对话会持久化用户与助手两条消息。"""
    client, _ = _client(tmp_path, FailingParser())
    client.post("/api/v2/agent/sessions", json={"session_id": "SESSION-1"})

    response = client.post(
        "/api/v2/agent/sessions/SESSION-1/assistant/turns",
        json={"content": "还缺什么？"},
    )

    assert response.status_code == 200
    assert response.json()["assistant_message"]["role"] == "assistant"
    messages = client.get("/api/v2/agent/sessions/SESSION-1/messages").json()
    assert [message["role"] for message in messages] == ["user", "assistant"]


def test_pending_assistant_actions_can_be_restored_after_refresh(tmp_path: Path) -> None:
    """验证刷新后可以读取仍待确认的助手动作。"""
    client, _ = _client(tmp_path, CreateParser())
    client.post("/api/v2/agent/sessions", json={"session_id": "SESSION-RESTORE"})
    turn = client.post(
        "/api/v2/agent/sessions/SESSION-RESTORE/assistant/turns",
        json={"content": "创建一个任务"},
    ).json()

    response = client.get(
        "/api/v2/agent/sessions/SESSION-RESTORE/assistant/actions"
    )

    assert response.status_code == 200
    assert [item["action_id"] for item in response.json()] == [
        turn["action"]["action_id"]
    ]
    assert response.json()[0]["status"] == "PENDING"


def test_assistant_model_failure_falls_back_without_breaking_turn(tmp_path: Path) -> None:
    """验证模型超时会降级而不会中断对话接口。"""
    client, _ = _client(tmp_path, FailingParser())
    client.post("/api/v2/agent/sessions", json={"session_id": "SESSION-FALLBACK"})

    response = client.post(
        "/api/v2/agent/sessions/SESSION-FALLBACK/assistant/turns",
        json={"content": "你好"},
    )

    assert response.status_code == 200
    assert response.json()["intent"] == "GENERAL_GUIDANCE"
    assert "assistant model timeout" not in response.text


def test_assistant_routes_report_missing_service(tmp_path: Path) -> None:
    """验证未装配助手服务时接口明确返回不可用。"""
    repository = SQLiteAgentSessionRepository(tmp_path / "sessions.sqlite3")
    client = TestClient(
        create_app(
            task_repository=SQLiteTaskRepository(tmp_path / "tasks.sqlite3"),
            agent_session_repository=repository,
        )
    )
    client.post("/api/v2/agent/sessions", json={"session_id": "SESSION-NO-AI"})

    response = client.post(
        "/api/v2/agent/sessions/SESSION-NO-AI/assistant/turns",
        json={"content": "你好"},
    )

    assert response.status_code == 503


def test_cancel_assistant_action_checks_session_ownership(tmp_path: Path) -> None:
    """验证取消动作时隐藏其他 Session 的动作。"""
    client, _ = _client(tmp_path, CreateParser())
    for session_id in ("SESSION-A", "SESSION-B"):
        client.post("/api/v2/agent/sessions", json={"session_id": session_id})
    turn = client.post(
        "/api/v2/agent/sessions/SESSION-A/assistant/turns",
        json={"content": "创建一个任务"},
    ).json()
    action_id = turn["action"]["action_id"]

    wrong = client.post(
        f"/api/v2/agent/sessions/SESSION-B/assistant/actions/{action_id}/cancel"
    )
    cancelled = client.post(
        f"/api/v2/agent/sessions/SESSION-A/assistant/actions/{action_id}/cancel"
    )

    assert wrong.status_code == 404
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"


def test_confirm_assistant_action_executes_shared_draft_command(tmp_path: Path) -> None:
    """验证确认动作会调用共享命令更新 Session 草稿。"""
    client, _ = _client(tmp_path, UpdateParser())
    client.post("/api/v2/agent/sessions", json={"session_id": "SESSION-UPDATE"})
    turn = client.post(
        "/api/v2/agent/sessions/SESSION-UPDATE/assistant/turns",
        json={"content": "商品是成人贝雷帽，颜色黑色和米色"},
    ).json()

    confirmed = client.post(
        "/api/v2/agent/sessions/SESSION-UPDATE/assistant/actions/"
        f"{turn['action']['action_id']}/confirm"
    )

    assert confirmed.status_code == 200
    assert confirmed.json()["status"] == "UPDATED"
    session = client.get("/api/v2/agent/sessions/SESSION-UPDATE").json()
    assert session["product_context"]["product_name"] == "贝雷帽"
    assert session["product_context"]["category_intent"] == "成人帽"
    assert session["product_context"]["sku_colors"] == ["黑色", "米色"]
