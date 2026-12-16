"""在会话数据库内保存生图意图、关联与待发送命令。"""

import json
import sqlite3
from pathlib import Path

from auto_listing.domain.image_generation import ImageGenerationRecord
from auto_listing.storage.database import Database, connect_repository, is_postgres


class ImageGenerationRepository:
    """按任务和版本管理生图关联与命令。"""

    def __init__(self, path: Database):
        """增量建立生图关联、当前版本及命令表。"""
        self.database = path if is_postgres(path) else Path(path).resolve()
        self.path = None if is_postgres(self.database) else self.database
        if is_postgres(self.database):
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.path) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS listing_image_generations (
                    task_id TEXT NOT NULL, revision INTEGER NOT NULL, selected INTEGER NOT NULL,
                    data TEXT NOT NULL, PRIMARY KEY(task_id, revision)
                );
                CREATE UNIQUE INDEX IF NOT EXISTS selected_image_generation
                    ON listing_image_generations(task_id) WHERE selected=1;
                CREATE TABLE IF NOT EXISTS listing_image_commands (
                    command_id TEXT PRIMARY KEY, task_id TEXT NOT NULL, revision INTEGER NOT NULL,
                    operation TEXT NOT NULL, payload TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending', error TEXT
                );
            """)

    def connect(self):
        """在事务结束后提交或回滚，并关闭数据库连接。"""
        return connect_repository(self.database)

    def save(self, value: ImageGenerationRecord):
        """保存同一生成版本的最新关联与导入结果。"""
        with self.connect() as db:
            db.execute(
                "INSERT INTO listing_image_generations VALUES(?,?,?,?) ON CONFLICT(task_id,revision) DO UPDATE SET selected=excluded.selected,data=excluded.data",
                (
                    value.task_id,
                    value.generation_revision,
                    value.selected,
                    value.model_dump_json(),
                ),
            )

    def add(self, value):
        """原子选定新版本并保留旧版本记录。"""
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "UPDATE listing_image_generations SET selected=FALSE WHERE task_id=?",
                (value.task_id,),
            )
            db.execute(
                "INSERT INTO listing_image_generations VALUES(?,?,TRUE,?)",
                (value.task_id, value.generation_revision, value.model_dump_json()),
            )

    def get(self, task_id, revision=None):
        """读取指定或当前生成版本，采用数据库中的选择状态。"""
        with self.connect() as db:
            row = db.execute(
                "SELECT data,selected FROM listing_image_generations WHERE task_id=? AND "
                + ("selected" if revision is None else "revision=?"),
                (task_id,) if revision is None else (task_id, revision),
            ).fetchone()
        return self._from_row(row) if row is not None else None

    def image_scope(self, shop_id, task_id, revision):
        """在同一快照内检查店铺、商品归属与指定生成版本。"""
        with self.connect() as db:
            return db.execute(
                "SELECT is_active, task_state, remote_task_id, run_no FROM listing_image_scope "
                "WHERE shop_id=? AND task_id=? AND revision=?",
                (shop_id, task_id, revision),
            ).fetchone()

    @staticmethod
    def _from_row(row) -> ImageGenerationRecord:
        """版本切换只更新选择列，加载时以该列覆盖快照内的旧状态。"""
        value = ImageGenerationRecord.model_validate_json(row["data"])
        value.selected = bool(row["selected"])
        return value

    def selected_statuses(self, task_ids: list[str]) -> dict[str, str]:
        """按页读取当前选中版本的生图状态，尚无远端快照时显示本地阶段。"""
        if not task_ids:
            return {}
        placeholders = ",".join("?" for _ in task_ids)
        status_expression = (
            "COALESCE(data #>> '{remote,status}', data ->> 'phase')"
            if is_postgres(self.database)
            else "COALESCE(json_extract(data, '$.remote.status'), json_extract(data, '$.phase'))"
        )
        with self.connect() as db:
            rows = db.execute(
                f"""SELECT task_id, {status_expression} AS status
                    FROM listing_image_generations
                    WHERE selected AND task_id IN ({placeholders})""",
                task_ids,
            )
            return {row["task_id"]: row["status"] for row in rows}

    def list(self, task_id=None, *, active_shops_only=False):
        """列出持久生成版本，供后台恢复及历史查看。"""
        query = "SELECT g.data, g.selected FROM listing_image_generations g"
        if active_shops_only and is_postgres(self.database):
            query += " JOIN listing_tasks t ON t.task_id=g.task_id JOIN shops s ON s.shop_id=t.shop_id AND s.is_active"
        if task_id:
            query += " WHERE g.task_id=?"
        with self.connect() as db:
            rows = db.execute(
                query + " ORDER BY g.revision",
                (task_id,) if task_id else (),
            ).fetchall()
        return [self._from_row(row) for row in rows]

    def accept_command(self, task_id, revision, operation, payload):
        """先保存命令身份与内容，同键异内容拒绝接受。"""
        text = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute(
                "SELECT * FROM listing_image_commands WHERE command_id=?", (payload["command_id"],)
            ).fetchone()
            if old:
                if (old["task_id"], old["revision"], old["operation"], old["payload"]) != (
                    task_id,
                    revision,
                    operation,
                    text,
                ):
                    raise ValueError("命令键已经用于其他内容")
                return dict(old)
            db.execute(
                "INSERT INTO listing_image_commands(command_id,task_id,revision,operation,payload) VALUES(?,?,?,?,?)",
                (payload["command_id"], task_id, revision, operation, text),
            )
        return {"command_id": payload["command_id"], "status": "pending"}

    def commands(self, task_id, revision):
        """按接受顺序读取一个生成版本的命令。"""
        with self.connect() as db:
            return [
                dict(row)
                for row in db.execute(
                    "SELECT * FROM listing_image_commands WHERE task_id=? AND revision=? ORDER BY "
                    + ("command_order" if is_postgres(self.database) else "rowid"),
                    (task_id, revision),
                ).fetchall()
            ]

    def finish_command(self, command_id, status, error=None):
        """记录发送结果，响应未知时保留待发送状态。"""
        with self.connect() as db:
            db.execute(
                "UPDATE listing_image_commands SET status=?,error=? WHERE command_id=?",
                (status, error, command_id),
            )

    def delete(self, task_id):
        """任务清理时删除本地关联及命令记录。"""
        with self.connect() as db:
            db.execute("DELETE FROM listing_image_commands WHERE task_id=?", (task_id,))
            db.execute("DELETE FROM listing_image_generations WHERE task_id=?", (task_id,))
