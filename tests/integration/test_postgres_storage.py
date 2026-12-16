"""在显式指定的本地 listing_test 库验证多店铺存储和跨连接恢复。"""

import asyncio
import os
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from typing import TypedDict
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from pydantic import SecretStr

from auto_listing import app as application
from auto_listing.agent.checkpoint_config import CheckpointConfig, create_checkpointed_graph
from auto_listing.config import Settings
from auto_listing.domain.agent_run import AgentRun, AgentRunStatus
from auto_listing.domain.agent_session import AgentMessage, AgentSession
from auto_listing.domain.assistant import AssistantAction, AssistantActionStatus, AssistantIntent
from auto_listing.domain.image_generation import (
    ImageGenerationInput,
    ImageGenerationRecord,
    ImageVariant,
)
from auto_listing.domain.listing_shop import ListingShop
from auto_listing.domain.shop_credential import ShopCredential
from auto_listing.domain.task import TaskState
from auto_listing.domain.video import UploadedVideoReference
from auto_listing.services.shop_credential_manager import ShopCredentialManager
from auto_listing.storage.database import Postgres, connect_repository
from auto_listing.storage.image_generation_repository import ImageGenerationRepository
from auto_listing.storage.listing_shops import ListingShopAlreadyExistsError, ListingShopRepository
from auto_listing.storage.postgres_schema import initialize_postgres
from auto_listing.storage.shop_credential_repository import ShopCredentialRepository
from auto_listing.storage.sqlite_agent_session_repository import SQLiteAgentSessionRepository
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository
from auto_listing.storage.upload_store import UploadStore


@pytest.fixture(scope="module")
def database() -> Postgres:
    """使用显式配置的临时库，禁止将本组写入测试指向业务库。"""
    dsn = os.environ.get("LISTING_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("未指定本地 PostgreSQL 测试库 LISTING_TEST_DATABASE_URL")
    params = conninfo_to_dict(dsn)
    if (
        params.get("host") not in {"localhost", "127.0.0.1", "::1"}
        or params.get("hostaddr") not in {None, "127.0.0.1", "::1"}
        or params.get("dbname") != "listing_test"
    ):
        pytest.fail("仅允许连接本机的 listing_test 测试库")
    db = Postgres(dsn)
    initialize_postgres(db)
    return db


@pytest.fixture
def shop(database: Postgres) -> ListingShop:
    """每项测试使用独立店铺和独立来源。"""
    unique_id = uuid4().hex
    return ListingShopRepository(database).create(
        ListingShop(
            shop_id=f"test-{unique_id}",
            shop_name="测试店铺",
            feishu_base_token=SecretStr(f"base-{unique_id}"),
            feishu_table_id="test-table",
        )
    )


def test_schema_and_shop_registration(database: Postgres, shop: ListingShop) -> None:
    """验证幂等初始化、专属命名空间与来源唯一性。"""
    initialize_postgres(database)
    with database.connect() as connection:
        assert connection.execute("SELECT current_schema()").fetchone() == ("listing_agent",)
        types = connection.execute(
            "SELECT column_name, udt_name FROM information_schema.columns "
            "WHERE table_schema='listing_agent' AND table_name IN ('listing_tasks','agent_sessions')"
        ).fetchall()
        assert {
            ("updated_at", "timestamptz"),
            ("auto_publish", "bool"),
            ("metadata_json", "jsonb"),
        } <= set(types)
        tables = connection.execute(
            "SELECT schemaname, tablename FROM pg_tables WHERE schemaname IN ('listing_agent', 'public')"
        ).fetchall()
    expected = {
        "checkpoint_migrations",
        "checkpoint_blobs",
        "checkpoint_writes",
        "checkpoints",
        "shops",
        "listing_schema_version",
        "listing_tasks",
        "task_state_events",
        "agent_sessions",
        "agent_messages",
        "agent_interactions",
        "agent_session_tasks",
        "agent_task_commit_intents",
        "agent_events",
        "agent_runs",
        "agent_assistant_actions",
        "listing_image_generations",
        "listing_image_commands",
        "shop_credentials",
        "uploaded_video_references",
    }
    assert expected <= {name for schema, name in tables if schema == "listing_agent"}
    assert expected.isdisjoint(name for schema, name in tables if schema == "public")
    shops = ListingShopRepository(database)
    assert shops.load("jumiao").shop_name == "巨妙"
    assert shops.load(shop.shop_id) == shop
    with pytest.raises(ListingShopAlreadyExistsError):
        shops.create(shop.model_copy(update={"shop_id": f"another-{uuid4().hex}"}))


def test_chinese_database_comments(database: Postgres) -> None:
    """从 PostgreSQL 目录逐项核对上架业务表和检查点表的中文说明。"""
    with database.connect() as connection:
        missing = connection.execute(
            """
            SELECT c.relname, a.attname
            FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid
            WHERE c.relnamespace = 'listing_agent'::regnamespace AND c.relkind IN ('r', 'p')
              AND a.attnum > 0 AND NOT a.attisdropped
              AND (coalesce(obj_description(c.oid, 'pg_class'), '') !~ '[一-鿿]'
                   OR coalesce(col_description(c.oid, a.attnum), '') !~ '[一-鿿]')
            ORDER BY c.relname, a.attnum
            """
        ).fetchall()
        assert not missing, missing
        assert (
            connection.execute("SELECT max(version) FROM listing_schema_version").fetchone()[0] >= 2
        )


@pytest.mark.asyncio
async def test_initialized_database_requires_no_ddl_on_restart(
    database: Postgres, monkeypatch
) -> None:
    """只读连接也能完成已初始化库的版本检查和检查点读取。"""
    dsn = make_conninfo(
        database.connection_dsn,
        options="-c search_path=listing_agent -c default_transaction_read_only=on",
    )
    monkeypatch.setattr(Postgres, "connection_dsn", property(lambda self: dsn))
    initialize_postgres(database)
    config = CheckpointConfig(database)
    async with config.open_checkpoint_saver() as saver:
        assert await saver.aget_tuple(config.get_checkpoint_config(uuid4().hex)) is None


def test_repository_pool_reuses_connections_and_discards_broken_ones(database, shop):
    """关闭未提交事务后复用连接，断线后能重新借到可用连接。"""
    settings = Settings(_env_file=None, database_url=database.dsn)
    pg = settings.resolved_postgres_database
    assert settings.resolved_agent_session_database is pg
    with pg.pool:
        pg.pool.wait()
        pids = set()
        for _ in range(5):
            with connect_repository(pg) as db:
                pids.add(db.execute("SELECT pg_backend_pid() AS pid").fetchone()["pid"])
        assert len(pids) <= 2
        db = connect_repository(pg)
        db.execute("UPDATE shops SET is_active=FALSE WHERE shop_id=?", (shop.shop_id,))
        db.close()
        assert ListingShopRepository(pg).load(shop.shop_id).is_active
        with pytest.raises(ValueError):
            with connect_repository(pg) as db:
                db.execute("UPDATE shops SET is_active=FALSE WHERE shop_id=?", (shop.shop_id,))
                raise ValueError("撤回写入")
        assert ListingShopRepository(pg).load(shop.shop_id).is_active
        db = connect_repository(pg)
        db.raw.close()
        db.close()
        pg.pool.wait()
        assert ListingShopRepository(pg).load(shop.shop_id).is_active
        assert pg.pool.get_stats()["pool_available"] == 2


def test_tasks_sessions_and_events(database: Postgres, shop: ListingShop) -> None:
    """验证同一任务的归属、状态变更与事件序列。"""
    tasks = SQLiteTaskRepository(database)
    task = tasks.create(f"TASK_{uuid4().hex}", shop_id=shop.shop_id, auto_publish=False)
    saved = tasks.save(
        task.model_copy(update={"state": TaskState.CONTEXT_READY}), expected_revision=0
    )
    assert tasks.load(task.task_id) == saved
    assert tasks.list_tasks(shop_id=shop.shop_id, task_id_query=task.task_id.lower()) == (
        [saved],
        1,
    )
    assert tasks.list_tasks(shop_id="jumiao", task_id_query=task.task_id) == ([], 0)
    assert [event.to_state for event in tasks.list_state_events(task.task_id)] == [
        TaskState.CREATED,
        TaskState.CONTEXT_READY,
    ]

    sessions = SQLiteAgentSessionRepository(database)
    session = AgentSession(
        session_id=uuid4().hex, shop_id=shop.shop_id, metadata={"source": "feishu"}
    )
    sessions.save(session)
    sessions.save(session.model_copy(update={"active_task_id": task.task_id}))
    loaded = sessions.load(session.session_id)
    assert loaded.revision == 1 and loaded.shop_id == shop.shop_id
    assert sessions.list_unstarted_source_sessions("feishu", shop_id=shop.shop_id) == [loaded]
    assert sessions.find_session_by_task_id(task.task_id, shop_id="jumiao") is None
    first = sessions.append_event(session.session_id, "created", {"店铺": shop.shop_name})
    second = sessions.append_event(session.session_id, "ready")
    assert sessions.list_events(session.session_id) == [first, second]
    assert sessions.list_events(session.session_id, after_event_id=first.event_id) == [second]


def test_messages_runs_and_assistant_action(database: Postgres, shop: ListingShop) -> None:
    """跨连接保留消息、运行结果、待确认参数以及动作的到期时间。"""
    sessions = SQLiteAgentSessionRepository(database)
    session_id = uuid4().hex
    sessions.save(AgentSession(session_id=session_id, shop_id=shop.shop_id))
    message = AgentMessage(
        message_id=uuid4().hex,
        session_id=session_id,
        role="user",
        content="确认",
        metadata={"shop": shop.shop_id},
    )
    sessions.save_message(message)
    assert sessions.list_messages(session_id) == [message]
    now = datetime.now(UTC)
    run = AgentRun(
        run_id=uuid4().hex,
        session_id=session_id,
        status=AgentRunStatus.COMPLETED,
        started_at=now,
        completed_at=now,
        input_data={"选项": [1, 2]},
        result={"完成": True},
    )
    sessions.save_agent_run(run)
    assert sessions.load_agent_run(run.run_id) == run
    action = AssistantAction(
        action_id=uuid4().hex,
        session_id=session_id,
        session_revision=0,
        intent=AssistantIntent.CREATE_TASK,
        idempotency_key=uuid4().hex,
        arguments={"颜色": "蓝色"},
        expires_at=now + timedelta(minutes=5),
    )
    sessions.save_assistant_action(action)
    claimed = sessions.claim_assistant_action(action.action_id)
    assert claimed.status == AssistantActionStatus.EXECUTING
    assert claimed.arguments == action.arguments and claimed.expires_at == action.expires_at


def test_image_versions_and_commands(database: Postgres, shop: ListingShop) -> None:
    """验证生成版本切换以及图片命令的提交顺序。"""
    task = SQLiteTaskRepository(database).create(uuid4().hex, shop_id=shop.shop_id)
    images = ImageGenerationRepository(database)
    record = ImageGenerationRecord(
        task_id=task.task_id,
        session_id=uuid4().hex,
        generation_revision=1,
        client_request_id=uuid4().hex,
        input=ImageGenerationInput(
            product_name="测试商品",
            product_asset_ids=["asset-1"],
            front_asset_id="asset-1",
            variants=[
                ImageVariant(
                    client_variant_id="v1",
                    color_name="默认",
                    reference_asset_id="asset-1",
                    is_main=True,
                )
            ],
        ),
        materials={},
    )
    images.add(record)
    images.add(record.model_copy(update={"generation_revision": 2, "phase": "creating"}))
    assert images.image_scope(shop.shop_id, task.task_id, 2) == {
        "is_active": True, "task_state": "CREATED", "remote_task_id": None, "run_no": None,
    }
    assert images.image_scope("jumiao", task.task_id, 2) is None
    assert images.image_scope(shop.shop_id, task.task_id, 3) is None
    assert not images.get(task.task_id, 1).selected
    assert images.get(task.task_id).generation_revision == 2
    assert images.selected_statuses([task.task_id]) == {task.task_id: "creating"}
    shops = ListingShopRepository(database)
    assert [entry.selected for entry in images.list(task.task_id, active_shops_only=True)] == [
        False,
        True,
    ]
    shops.update(shop.model_copy(update={"is_active": False}))
    assert not images.image_scope(shop.shop_id, task.task_id, 2)["is_active"]
    assert images.list(task.task_id, active_shops_only=True) == []
    assert len(images.list(task.task_id)) == 2
    shops.update(shop)
    assert len(images.list(task.task_id, active_shops_only=True)) == 2
    commands = [f"z-{uuid4().hex}", f"a-{uuid4().hex}"]
    for command_id in commands:
        images.accept_command(task.task_id, 2, "retry", {"command_id": command_id})
    images.finish_command(commands[0], "sent")
    saved = images.commands(task.task_id, 2)
    assert [entry["command_id"] for entry in saved] == commands
    assert [entry["status"] for entry in saved] == ["sent", "pending"]


def test_video_cache_is_scoped(database: Postgres, shop: ListingShop, tmp_path: Path) -> None:
    """同一份视频内容不能跨店复用平台引用。"""
    store = UploadStore(tmp_path, database=database)
    reference = UploadedVideoReference(
        source_sha256=uuid4().hex * 2,
        video_id=2**35,
        source_task_id=uuid4().hex,
        video_name="商品视频",
        updated_at=datetime.now(UTC),
    )
    store.save_video_reference(shop.shop_id, reference)
    assert store.load_video_reference(shop.shop_id, reference.source_sha256) == reference
    assert store.load_video_reference("jumiao", reference.source_sha256) is None


def test_credential_activation_survives_reconnect(database: Postgres, shop: ListingShop) -> None:
    """验证凭证启用状态在短连接事务后持久化。"""
    now = datetime.now(UTC)
    credential = ShopCredential(
        shop_id=shop.shop_id,
        shop_name=shop.shop_name,
        member_id=uuid4().hex,
        app_key="test",
        app_secret=SecretStr("test-secret"),
        access_token=SecretStr("test-access"),
        refresh_token=SecretStr("test-refresh"),
        access_token_expires_at=now + timedelta(hours=10),
        refresh_token_expires_at=now + timedelta(days=180),
        created_at=now,
        updated_at=now,
    )
    credentials = ShopCredentialRepository(database)
    credentials.save(credential)
    assert credentials.load(shop.shop_id) == credential
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: pytest.fail("未到期不应刷新"))
    ) as client:
        assert (
            ShopCredentialManager(credentials, client).get_valid_token(shop.shop_id)
            == "test-access"
        )
    credentials.set_active(shop.shop_id, False)
    assert not credentials.load(shop.shop_id).is_active
    credentials.set_active(shop.shop_id, True)
    assert credentials.load_by_member_id(credential.member_id).is_active


@pytest.mark.asyncio
async def test_checkpoint_resume_after_reconnect(database: Postgres) -> None:
    """关闭连接后能够从同一应用命名空间恢复父图。"""

    class State(TypedDict):
        """记录中断后返回的人工选择。"""

        answer: str

    def approve(state: State) -> State:
        """触发一次可恢复中断。"""
        return {"answer": interrupt("确认继续？")}

    builder = StateGraph(State)
    builder.add_node("approve", approve)
    builder.add_edge(START, "approve")
    builder.add_edge("approve", END)
    session_id = uuid4().hex
    async with create_checkpointed_graph(
        builder, session_id, checkpoint_config=CheckpointConfig(database)
    ) as (graph, config):
        result = await graph.ainvoke({"answer": ""}, config)
        assert result["__interrupt__"][0].value == "确认继续？"
    async with create_checkpointed_graph(
        builder, session_id, checkpoint_config=CheckpointConfig(database)
    ) as (graph, config):
        assert (await graph.aget_state(config)).next == ("approve",)
        result = await graph.ainvoke(Command(resume="继续"), config)
        assert result["answer"] == "继续"
        assert not (await graph.aget_state(config)).next
    with database.connect() as connection:
        tables = connection.execute(
            "SELECT schemaname, tablename FROM pg_tables WHERE tablename LIKE 'checkpoint%'"
        ).fetchall()
    assert {"checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations"} <= {
        name for schema, name in tables if schema == "listing_agent"
    }
    assert not any(schema == "public" for schema, _ in tables)


@pytest.fixture
def workbench(database: Postgres, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """用正式服务入口装配各仓储，不监听端口或启动真实轮询。"""
    # 与 start_backend.sh 一致，避免将系统的 IPv6 地址误解析成代理端口。
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    settings = Settings(
        project_root=tmp_path,
        _env_file=None,
        api_key="local-api-test",
        database_url=database.dsn,
        feishu_enabled=True,
        feishu_app_id="shared-app",
        feishu_app_secret="shared-app-secret",
        alibaba_app_key="shared-key",
        alibaba_app_secret="local-secret",
        alibaba_access_token="jumiao-test-token",
        alibaba_member_id="jumiao-account",
        token_auto_refresh_enabled=False,
    )
    captured = []
    monkeypatch.setattr(application, "configure_model_runtime_environment", lambda settings: None)
    monkeypatch.setattr(application, "AssistantIntentParser", lambda: object())
    monkeypatch.setattr(application.uvicorn, "run", lambda app, **kwargs: captured.append(app))
    application.run_server(settings, host=None, port=None)
    return TestClient(captured[0], headers={"X-API-Key": "local-api-test"})


def test_workbench_tasks_and_session_commit(
    workbench: TestClient, shop: ListingShop, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """通过 FastAPI 提交真实素材，验证任务、会话、后台重入和审核归属。"""
    selected = {"shop_id": shop.shop_id}
    tasks = "/api/v2/tasks"
    sessions = "/api/v2/agent/sessions"
    task_id = f"T-{uuid4().hex}"
    created = workbench.post(tasks, json={"task_id": task_id, "auto_publish": False})
    assert created.status_code == 201 and created.json()["shop_id"] == "jumiao"
    assert workbench.get(tasks, params={**selected, "task_id": task_id}).json()["total"] == 0
    assert workbench.get(f"{tasks}/{task_id}", params=selected).status_code == 404
    response = workbench.post(
        sessions,
        params=selected,
        json={"product_name": "测试商品", "category_intent": "日用品", "sku_colors": ["蓝色"]},
    )
    assert response.status_code == 201 and response.json()["shop_id"] == shop.shop_id
    session_id = response.json()["session_id"]
    path = f"{sessions}/{session_id}"
    assert workbench.get(path).status_code == 404
    for slot, color in (("main", "blue"), ("sku", "red")):
        image = BytesIO()
        Image.new("RGB", (2, 2), color).save(image, format="PNG")
        asset = workbench.post(
            f"{path}/assets",
            params=selected,
            data={"slot": slot},
            files={"file": (f"{slot}.png", image.getvalue(), "image/png")},
        )
        assert asset.status_code == 201
        content = f"{path}/assets/{asset.json()['asset_id']}/content"
        assert workbench.get(content).status_code == 404
        assert workbench.get(content, params=selected).content == image.getvalue()
    conflict = workbench.post(f"{path}/commit", params=selected, json={"task_id": task_id})
    assert conflict.status_code == 409
    committed = workbench.post(f"{path}/commit", params=selected, json={})
    assert committed.status_code == 201, committed.text
    own_task = committed.json()["task_id"]
    assert (tmp_path / "inputs" / "listing_agent" / own_task / "input_snapshot.v2.json").is_file()
    assert workbench.get(tasks, params=selected).json()["items"][0]["task_id"] == own_task
    detail = f"{tasks}/{own_task}"
    assert workbench.get(detail, params=selected).json()["shop_id"] == shop.shop_id
    for suffix in ("", "/review", "/events", "/image-generations", "/review/media/cover.png"):
        assert workbench.get(detail + suffix).status_code == 404
    assert workbench.post(f"{detail}/stop", json={}).status_code == 404
    assert workbench.request("DELETE", detail, json={"confirmation": own_task}).status_code == 404

    async def inspect_run(session, instruction, **kwargs):
        """未授权的新店在后台恢复时不能借用巨妙的任意平台能力。"""
        assert session.shop_id == shop.shop_id
        assert kwargs["attribute_dependencies"].customization_gateway is None
        reviews = kwargs["review_service"]
        assert reviews.publish_workflow is None
        assert (
            reviews.operations_workbook
            == tmp_path / "config" / "shops" / shop.shop_id / "operations.xlsx"
        )
        return {"verified": True}

    monkeypatch.setattr(application, "run_listing_agent", inspect_run)
    execute = workbench.app.state.agent_run_scheduler.default_graph_executor
    assert asyncio.run(execute({"session_id": session_id, "shop_id": "jumiao"}))["verified"]
    assert not list(tmp_path.rglob("*.sqlite3"))


def test_workbench_intake_and_account_routing(workbench: TestClient, database: Postgres) -> None:
    """登记店铺后动态分配飞书来源和 1688 账号，暂停授权后立即停止接收。"""
    directory = "/api/v2/listing-shops"
    shop_id = f"api-{uuid4().hex}"
    path = f"{directory}/{shop_id}"
    assert workbench.get(f"{directory}/jumiao").json()["member_id"] == "jumiao-account"
    credentials = {
        "shop_id": shop_id,
        "shop_name": "测试分店",
        "app_key": "shared-key",
        "app_secret": "test-app-secret",
        "oauth_response": {
            "access_token": "second-token",
            "refresh_token": "second-refresh",
            "expires_in": "86400",
            "memberId": f"account-{shop_id}",
        },
    }
    assert workbench.post("/api/v2/shops", json=credentials).status_code == 404
    result = workbench.post(
        directory,
        json={
            "shop_id": shop_id,
            "shop_name": "测试分店",
            "feishu_table_id": "test-table",
            "feishu_base_token": f"test-base-{shop_id}",
            "feishu_ready_field": "已接收",
        },
    )
    assert result.status_code == 201 and not result.json()["auto_receive"]
    assert result.json()["has_source"] and not result.json()["account_bound"]
    assert workbench.patch(path, json={"auto_receive": True}).status_code == 422
    state = workbench.app.state
    assert state.publish_workflow is None and state.workflow_logistics_service is None
    assert state.shop_runtime_factory("jumiao").publish_workflow is not None
    assert state.shop_runtime_factory(shop_id).publish_workflow is None
    assert workbench.post("/api/v2/shops", json=credentials).status_code == 201
    assert workbench.patch(path, json={"auto_receive": True}).status_code == 200
    intake = state.feishu_intake_service
    selected = next(entry for entry in intake.list_shops() if entry.shop_id == shop_id)
    source = intake.source_factory(selected)
    assert (source.app_id, source.base_token, source.table_id) == (
        "shared-app",
        f"test-base-{shop_id}",
        "test-table",
    )
    assert selected.feishu_ready_field == "已接收"
    asyncio.run(source.aclose())
    runtime = state.shop_runtime_factory(shop_id)
    assert runtime.workflow_logistics_service._access_token_provider() == "second-token"
    assert runtime.payload_workflow.upload_store.database == database
    assert (
        runtime.payload_workflow.video_cache_scope
        != state.shop_runtime_factory("jumiao").payload_workflow.video_cache_scope
    )
    assert workbench.patch(f"/api/v2/shops/{shop_id}/active?is_active=false").status_code == 200
    assert all(entry.shop_id != shop_id for entry in intake.list_shops())
    assert state.shop_runtime_factory(shop_id).publish_workflow is None
    assert workbench.get(path).json()["account_bound"] is False
