"""集中初始化 listing_agent PostgreSQL Schema 中全部业务表。"""

from importlib.resources import files

from langgraph.checkpoint.postgres import PostgresSaver

from auto_listing.domain.listing_shop import ListingShop
from auto_listing.storage.database import Postgres


_TABLES = (
    """
    CREATE TABLE IF NOT EXISTS shops (
        shop_id TEXT PRIMARY KEY,
        shop_name TEXT NOT NULL,
        feishu_app_id TEXT NOT NULL DEFAULT '',
        feishu_app_secret TEXT NOT NULL DEFAULT '',
        feishu_base_token TEXT NOT NULL DEFAULT '',
        feishu_table_id TEXT NOT NULL DEFAULT '',
        feishu_ready_field TEXT NOT NULL DEFAULT '复选框',
        auto_receive BOOLEAN NOT NULL DEFAULT FALSE,
        is_active BOOLEAN NOT NULL DEFAULT TRUE,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS listing_schema_version (
        version INTEGER PRIMARY KEY,
        applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS listing_tasks (
        task_id TEXT PRIMARY KEY,
        shop_id TEXT NOT NULL REFERENCES shops(shop_id),
        state TEXT NOT NULL,
        revision INTEGER NOT NULL CHECK (revision >= 0),
        created_at TIMESTAMPTZ NOT NULL,
        updated_at TIMESTAMPTZ NOT NULL,
        retention_until TIMESTAMPTZ,
        active_payload_sha256 TEXT,
        published_item_id TEXT,
        last_error TEXT,
        album_name TEXT,
        auto_publish BOOLEAN NOT NULL DEFAULT FALSE,
        automation_failure_count INTEGER NOT NULL DEFAULT 0
            CHECK (automation_failure_count >= 0),
        automation_halted BOOLEAN NOT NULL DEFAULT FALSE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS task_state_events (
        event_id BIGSERIAL PRIMARY KEY,
        task_id TEXT NOT NULL REFERENCES listing_tasks(task_id) ON DELETE CASCADE,
        from_state TEXT,
        to_state TEXT NOT NULL,
        revision INTEGER NOT NULL CHECK (revision >= 0),
        occurred_at TIMESTAMPTZ NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS agent_sessions (
        session_id TEXT PRIMARY KEY,
        shop_id TEXT NOT NULL REFERENCES shops(shop_id),
        status TEXT NOT NULL,
        revision INTEGER NOT NULL DEFAULT 0,
        goal_json JSONB,
        product_context_json JSONB,
        active_task_id TEXT,
        last_error TEXT,
        created_at TIMESTAMPTZ NOT NULL,
        updated_at TIMESTAMPTZ NOT NULL,
        metadata_json JSONB
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS agent_messages (
        message_id TEXT PRIMARY KEY,
        session_id TEXT NOT NULL REFERENCES agent_sessions(session_id),
        role TEXT NOT NULL,
        content TEXT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL,
        metadata_json JSONB
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS agent_interactions (
        interaction_id TEXT PRIMARY KEY,
        session_id TEXT NOT NULL REFERENCES agent_sessions(session_id),
        type TEXT NOT NULL,
        status TEXT NOT NULL,
        reason_code TEXT NOT NULL,
        message TEXT NOT NULL,
        options_json JSONB,
        answer_json JSONB,
        created_at TIMESTAMPTZ NOT NULL,
        resolved_at TIMESTAMPTZ
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS agent_session_tasks (
        session_id TEXT NOT NULL REFERENCES agent_sessions(session_id),
        task_id TEXT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL,
        PRIMARY KEY (session_id, task_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS agent_task_commit_intents (
        intent_id TEXT PRIMARY KEY,
        session_id TEXT NOT NULL REFERENCES agent_sessions(session_id),
        task_id TEXT NOT NULL,
        execution_input_sha256 TEXT NOT NULL,
        execution_input_json TEXT NOT NULL,
        album_name TEXT,
        status TEXT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL,
        completed_at TIMESTAMPTZ,
        last_error TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS agent_events (
        event_id BIGSERIAL PRIMARY KEY,
        session_id TEXT NOT NULL REFERENCES agent_sessions(session_id),
        event_type TEXT NOT NULL,
        payload_json JSONB NOT NULL,
        created_at TIMESTAMPTZ NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS agent_runs (
        run_id TEXT PRIMARY KEY,
        session_id TEXT NOT NULL REFERENCES agent_sessions(session_id),
        status TEXT NOT NULL,
        input_json JSONB NOT NULL,
        result_json JSONB,
        started_at TIMESTAMPTZ NOT NULL,
        completed_at TIMESTAMPTZ,
        error TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS agent_assistant_actions (
        action_id TEXT PRIMARY KEY,
        session_id TEXT NOT NULL REFERENCES agent_sessions(session_id),
        task_id TEXT,
        intent TEXT NOT NULL,
        capability TEXT,
        arguments_json JSONB NOT NULL,
        session_revision INTEGER NOT NULL,
        task_revision INTEGER,
        idempotency_key TEXT NOT NULL UNIQUE,
        status TEXT NOT NULL,
        expires_at TIMESTAMPTZ NOT NULL,
        created_at TIMESTAMPTZ NOT NULL,
        resolved_at TIMESTAMPTZ,
        result_json JSONB
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS listing_image_generations (
        task_id TEXT NOT NULL REFERENCES listing_tasks(task_id) ON DELETE CASCADE,
        revision INTEGER NOT NULL,
        selected BOOLEAN NOT NULL,
        data JSONB NOT NULL,
        PRIMARY KEY (task_id, revision)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS listing_image_commands (
        command_id TEXT PRIMARY KEY,
        command_order BIGSERIAL UNIQUE,
        task_id TEXT NOT NULL REFERENCES listing_tasks(task_id) ON DELETE CASCADE,
        revision INTEGER NOT NULL,
        operation TEXT NOT NULL,
        payload TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        error TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS shop_credentials (
        shop_id TEXT PRIMARY KEY REFERENCES shops(shop_id),
        shop_name TEXT NOT NULL,
        member_id TEXT NOT NULL,
        app_key TEXT NOT NULL,
        app_secret TEXT NOT NULL,
        access_token TEXT NOT NULL,
        refresh_token TEXT NOT NULL,
        access_token_expires_at TIMESTAMPTZ NOT NULL,
        refresh_token_expires_at TIMESTAMPTZ NOT NULL,
        is_active BOOLEAN NOT NULL DEFAULT TRUE,
        created_at TIMESTAMPTZ NOT NULL,
        updated_at TIMESTAMPTZ NOT NULL,
        last_refresh_at TIMESTAMPTZ
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS uploaded_video_references (
        cache_scope TEXT NOT NULL,
        source_sha256 TEXT NOT NULL,
        video_id BIGINT NOT NULL,
        source_task_id TEXT NOT NULL,
        video_name TEXT NOT NULL,
        updated_at TIMESTAMPTZ NOT NULL,
        PRIMARY KEY (cache_scope, source_sha256)
    )
    """,
)

_INDEXES = (
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_shops_source ON shops(feishu_base_token, feishu_table_id) "
    "WHERE feishu_base_token <> '' AND feishu_table_id <> ''",
    "CREATE INDEX IF NOT EXISTS idx_listing_tasks_shop_updated ON listing_tasks(shop_id, updated_at DESC, task_id)",
    "CREATE INDEX IF NOT EXISTS idx_agent_sessions_shop_updated ON agent_sessions(shop_id, updated_at)",
    "CREATE INDEX IF NOT EXISTS idx_listing_tasks_shop_state ON listing_tasks(shop_id, state)",
    "CREATE INDEX IF NOT EXISTS idx_listing_tasks_retention ON listing_tasks(retention_until, state)",
    "CREATE INDEX IF NOT EXISTS idx_task_state_events_task ON task_state_events(task_id, event_id)",
    "CREATE INDEX IF NOT EXISTS idx_agent_sessions_status ON agent_sessions(status)",
    "CREATE INDEX IF NOT EXISTS idx_agent_sessions_active_task ON agent_sessions(active_task_id)",
    "CREATE INDEX IF NOT EXISTS idx_agent_sessions_updated_at ON agent_sessions(updated_at)",
    "CREATE INDEX IF NOT EXISTS idx_agent_messages_session ON agent_messages(session_id, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_agent_interactions_session ON agent_interactions(session_id, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_agent_interactions_status ON agent_interactions(status)",
    "CREATE INDEX IF NOT EXISTS idx_agent_session_tasks_session ON agent_session_tasks(session_id)",
    "CREATE INDEX IF NOT EXISTS idx_agent_session_tasks_task ON agent_session_tasks(task_id)",
    "CREATE INDEX IF NOT EXISTS idx_commit_intents_session ON agent_task_commit_intents(session_id)",
    "CREATE INDEX IF NOT EXISTS idx_commit_intents_status ON agent_task_commit_intents(status)",
    "CREATE INDEX IF NOT EXISTS idx_agent_events_session ON agent_events(session_id, event_id)",
    "CREATE INDEX IF NOT EXISTS idx_agent_runs_status ON agent_runs(status)",
    "CREATE INDEX IF NOT EXISTS idx_agent_runs_session ON agent_runs(session_id, started_at)",
    "CREATE INDEX IF NOT EXISTS idx_agent_assistant_actions_session ON agent_assistant_actions(session_id, created_at, action_id)",
    "CREATE INDEX IF NOT EXISTS idx_agent_assistant_actions_status ON agent_assistant_actions(status, expires_at)",
    "CREATE UNIQUE INDEX IF NOT EXISTS selected_image_generation ON listing_image_generations(task_id) WHERE selected",
    "CREATE INDEX IF NOT EXISTS idx_listing_image_commands_task_order ON listing_image_commands(task_id, revision, command_order)",
    "CREATE INDEX IF NOT EXISTS idx_shop_credentials_member_id ON shop_credentials(member_id)",
    "CREATE INDEX IF NOT EXISTS idx_shop_credentials_is_active ON shop_credentials(is_active)",
)


def initialize_postgres(database: Postgres, *, default_shop: ListingShop | None = None) -> None:
    """首次建表和登记巨妙，日常启动只检查版本，无需建库或建表权限。"""
    with database.connect() as connection:
        schema, business, checkpoints = connection.execute(
            "SELECT to_regnamespace('listing_agent'), to_regclass('listing_schema_version'), "
            "to_regclass('checkpoint_migrations')"
        ).fetchone()
        if schema is None:
            connection.execute("CREATE SCHEMA listing_agent")
        if business is None:
            _create_business_tables(
                connection, default_shop or ListingShop(shop_id="jumiao", shop_name="巨妙")
            )
        business_version = connection.execute(
            "SELECT max(version) FROM listing_schema_version"
        ).fetchone()[0]
        checkpoint_version = None
        if checkpoints is not None:
            checkpoint_version = connection.execute(
                "SELECT max(v) FROM checkpoint_migrations"
            ).fetchone()[0]

    # LangGraph 的检查点索引需要在独立的自动提交连接上创建。
    if checkpoint_version is None or checkpoint_version < len(PostgresSaver.MIGRATIONS) - 1:
        with PostgresSaver.from_conn_string(database.connection_dsn) as saver:
            saver.setup()

    # 版本 2 包含检查点表的说明，等两组表都就绪后再一次性写入。
    if business_version < 2:
        with database.connect() as connection:
            connection.execute(
                files(__package__).joinpath("postgres_comments.sql").read_text("utf-8")
            )
            connection.execute(
                "INSERT INTO listing_schema_version(version) VALUES (2) ON CONFLICT DO NOTHING"
            )

    if business_version < 3:
        with database.connect() as connection:
            connection.execute("""
                CREATE OR REPLACE VIEW listing_image_scope WITH (security_invoker = true) AS
                SELECT t.shop_id, s.is_active, t.task_id, t.state AS task_state,
                       g.revision, g.selected, g.data #>> '{remote,task_id}' AS remote_task_id,
                       g.data #>> '{remote,run_no}' AS run_no,
                       COALESCE(g.data #>> '{remote,status}', g.data ->> 'phase') AS image_status
                FROM listing_tasks t JOIN shops s USING (shop_id)
                JOIN listing_image_generations g USING (task_id)
            """)
            connection.execute(
                "COMMENT ON VIEW listing_image_scope IS '生图审核的店铺、商品和生成版本归属及实时状态'"
            )
            connection.execute(
                "INSERT INTO listing_schema_version(version) VALUES (3) ON CONFLICT DO NOTHING"
            )


def _create_business_tables(connection, shop: ListingShop) -> None:
    """将初始表、索引和首店登记写入同一个事务。"""
    for statement in _TABLES:
        connection.execute(statement)
    for statement in _INDEXES:
        connection.execute(statement)
    connection.execute(
        """
            INSERT INTO shops (shop_id, shop_name, feishu_app_id, feishu_app_secret,
                               feishu_base_token, feishu_table_id, feishu_ready_field, auto_receive)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (shop_id) DO NOTHING
            """,
        (
            shop.shop_id,
            shop.shop_name,
            shop.feishu_app_id,
            shop.feishu_app_secret.get_secret_value(),
            shop.base_token,
            shop.table_id,
            shop.feishu_ready_field,
            shop.auto_receive,
        ),
    )
    connection.execute(
        "INSERT INTO listing_schema_version(version) VALUES (%s) ON CONFLICT (version) DO NOTHING",
        (1,),
    )
