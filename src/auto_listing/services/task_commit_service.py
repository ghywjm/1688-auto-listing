"""把 AgentSession 以可恢复、幂等的方式提交为 ListingTask。"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from auto_listing.application.ports import (
    AgentSessionRepository,
    ArtifactRepository,
    SessionAssetRepository,
    TaskRepository,
)
from auto_listing.domain.agent_session import (
    AgentSession,
    AgentSessionStatus,
    ListingExecutionInput,
    PublishPolicy,
    TaskCommitIntent,
)
from auto_listing.domain.errors import (
    InputSnapshotConflictError,
    TaskNotFoundError,
)
from auto_listing.domain.task import ListingTask, TaskState
from auto_listing.domain.task_input import (
    INPUT_IMAGE_SLOTS,
    MEASUREMENT_SLOTS,
    build_task_input_snapshot_v2,
)
from auto_listing.services.input_upload_service import (
    InputUploadService,
    UploadedInputImage,
    UploadedInputVideo,
)

logger = logging.getLogger(__name__)
_TASK_ID_PART = re.compile(r"[^A-Za-z0-9_-]+")
_V2_SNAPSHOT_NAME = "input_snapshot.v2.json"


class TaskCommitError(Exception):
    """提交意图不存在、归属错误或内容冲突。"""


class TaskCommitService:
    """用持久化 intent 协调 Session DB、输入目录与 Task DB。"""

    def __init__(
        self,
        session_repo: AgentSessionRepository,
        task_repo: TaskRepository,
        artifact_store: ArtifactRepository,
        asset_store: SessionAssetRepository,
        input_upload_service: InputUploadService,
    ) -> None:
        """初始化当前对象所需的依赖和状态。"""
        self.session_repo = session_repo
        self.task_repo = task_repo
        self.artifact_store = artifact_store
        self.asset_store = asset_store
        self.input_upload_service = input_upload_service

    async def prepare_commit_intent(
        self,
        session: AgentSession,
        execution_input: ListingExecutionInput,
        *,
        task_id: str | None = None,
        album_name: str | None = None,
    ) -> str:
        """先持久化完整执行输入，使后续步骤可跨进程恢复。"""
        execution_input_json = _canonical_json(
            execution_input.model_dump(mode="json")
        )
        input_sha256 = hashlib.sha256(
            execution_input_json.encode("utf-8")
        ).hexdigest()
        resolved_task_id = task_id or self._generate_task_id(
            execution_input, input_sha256, session.shop_id
        )
        if task_id is not None:
            self._load_shop_task(task_id, session.shop_id)
        asset_fingerprint = ",".join(
            asset.asset_id for asset in self.asset_store.list(session.session_id)
        )
        intent_digest = hashlib.sha256(
            "|".join(
                (
                    session.session_id,
                    resolved_task_id,
                    input_sha256,
                    asset_fingerprint,
                )
            ).encode("utf-8")
        ).hexdigest()
        intent_id = f"intent_{intent_digest[:24]}"
        intent = TaskCommitIntent(
            intent_id=intent_id,
            session_id=session.session_id,
            task_id=resolved_task_id,
            execution_input_sha256=input_sha256,
            execution_input_json=execution_input_json,
            album_name=album_name,
            status="PENDING",
        )
        existing = self.session_repo.load_commit_intent(intent_id)
        if existing is not None:
            if (
                existing.session_id != intent.session_id
                or existing.task_id != intent.task_id
                or existing.execution_input_sha256 != intent.execution_input_sha256
            ):
                raise TaskCommitError(f"提交意图内容冲突：{intent_id}")
            return intent_id

        self.session_repo.save_commit_intent(intent)
        self.artifact_store.write_json(
            session.session_id,
            f"intents/{intent_id}.json",
            intent.model_dump(mode="json"),
        )
        return intent_id

    async def commit_to_task(
        self,
        session: AgentSession,
        intent_id: str,
        task_id: str | None = None,
    ) -> ListingTask:
        """从 intent 继续执行；已完成的每个步骤都可以安全重放。"""
        intent = self.session_repo.load_commit_intent(intent_id)
        if intent is None:
            raise TaskCommitError(f"提交意图不存在：{intent_id}")
        if intent.session_id != session.session_id:
            raise TaskCommitError(
                f"提交意图 {intent_id} 属于 Session {intent.session_id}"
            )
        if task_id is not None and task_id != intent.task_id:
            raise TaskCommitError(
                f"提交意图绑定任务 {intent.task_id}，不能改为 {task_id}"
            )
        persisted_session = self.session_repo.load(intent.session_id)
        if session.shop_id != persisted_session.shop_id:
            raise TaskCommitError(f"提交意图 {intent_id} 与会话的所属店铺不一致")
        task = self._load_shop_task(intent.task_id, persisted_session.shop_id)
        if intent.status == "COMPLETED":
            if task is None:
                raise TaskNotFoundError(f"任务 {intent.task_id} 不存在")
            return task
        execution_input = ListingExecutionInput.model_validate_json(
            intent.execution_input_json
        )

        try:
            materialized = self._materialize_inputs(intent, execution_input)
            self._write_v2_snapshot(intent, execution_input, materialized.snapshot.files)
            for entry in materialized.snapshot.files:
                if entry.slot in MEASUREMENT_SLOTS:
                    source = self.input_upload_service.root / intent.task_id / entry.relative_path
                    self.artifact_store.write_bytes(
                        intent.task_id, f"review/media/{entry.sha256}{source.suffix}", source.read_bytes()
                    )
            task = self._create_or_resume_task(
                intent, execution_input.publish_policy, persisted_session.shop_id, task
            )
            self.session_repo.link_session_task(intent.session_id, intent.task_id)
            self._complete_session(persisted_session, intent.task_id)
            completed = intent.model_copy(
                update={
                    "status": "COMPLETED",
                    "completed_at": datetime.now(UTC),
                    "last_error": None,
                }
            )
            self.session_repo.update_commit_intent(completed)
            self.session_repo.append_event(
                intent.session_id,
                "TASK_COMMITTED",
                {"task_id": intent.task_id, "intent_id": intent.intent_id},
            )
            return task
        except Exception as exc:
            self.session_repo.update_commit_intent(
                intent.model_copy(update={"status": "PENDING", "last_error": str(exc)})
            )
            raise

    async def commit_session_to_task(
        self,
        session: AgentSession,
        execution_input: ListingExecutionInput,
        task_id: str | None = None,
        *,
        album_name: str | None = None,
    ) -> ListingTask:
        """创建或复用 intent，并执行完整提交。"""
        intent_id = await self.prepare_commit_intent(
            session,
            execution_input,
            task_id=task_id,
            album_name=album_name,
        )
        return await self.commit_to_task(session, intent_id)

    async def recover_pending_intents(self) -> list[ListingTask]:
        """扫描并恢复所有未完成提交；单个失败不会阻塞其他 intent。"""
        recovered: list[ListingTask] = []
        for intent in self.session_repo.list_pending_commit_intents():
            try:
                session = self.session_repo.load(intent.session_id)
                recovered.append(await self.commit_to_task(session, intent.intent_id))
            except Exception:
                logger.exception("恢复提交意图失败：%s", intent.intent_id)
        return recovered

    def _materialize_inputs(
        self,
        intent: TaskCommitIntent,
        execution_input: ListingExecutionInput,
    ):
        """执行 _materialize_inputs 对应的处理逻辑。"""
        assets = self.asset_store.list(intent.session_id)
        images = [
            UploadedInputImage(
                slot=asset.slot,
                filename=asset.original_name,
                content=self.asset_store.read(asset),
            )
            for asset in assets
            if asset.slot in INPUT_IMAGE_SLOTS
        ]
        videos = [
            UploadedInputVideo(
                slot=asset.slot,
                filename=asset.original_name,
                content=self.asset_store.read(asset),
            )
            for asset in assets
            if asset.slot in {"main_video", "intro_video"}
        ]
        return self.input_upload_service.materialize(
            intent.task_id,
            images,
            {"agent_execution_input": execution_input.model_dump(mode="json")},
            album_name=intent.album_name,
            videos=videos,
        )

    def _write_v2_snapshot(
        self,
        intent: TaskCommitIntent,
        execution_input: ListingExecutionInput,
        files,
    ) -> None:
        """执行 _write_v2_snapshot 对应的处理逻辑。"""
        snapshot = build_task_input_snapshot_v2(
            task_id=intent.task_id,
            album_name=intent.album_name,
            execution_input=execution_input,
            files=list(files),
        )
        path = self.input_upload_service.root / intent.task_id / _V2_SNAPSHOT_NAME
        if path.is_file():
            current = json.loads(path.read_text(encoding="utf-8"))
            if current.get("snapshot_sha256") != snapshot.snapshot_sha256:
                raise InputSnapshotConflictError(
                    f"任务 {intent.task_id} 的 V2 输入快照不一致，禁止覆盖"
                )
            return
        _atomic_write(path, snapshot.model_dump_json(indent=2).encode("utf-8"))

    def _load_shop_task(self, task_id: str, shop_id: str) -> ListingTask | None:
        """在写入文件前确认目标编号未被其他店铺使用。"""
        try:
            task = self.task_repo.load(task_id)
        except TaskNotFoundError:
            return None
        if task.shop_id != shop_id:
            raise TaskCommitError(f"任务 {task_id} 已属于其他店铺")
        return task

    def _create_or_resume_task(
        self,
        intent: TaskCommitIntent,
        publish_policy: PublishPolicy,
        shop_id: str,
        task: ListingTask | None,
    ) -> ListingTask:
        """执行 _create_or_resume_task 对应的处理逻辑。"""
        auto_publish = publish_policy is PublishPolicy.AUTO
        if task is None:
            task = self.task_repo.create(
                intent.task_id,
                auto_publish=auto_publish,
                shop_id=shop_id,
            )
        if task.auto_publish != auto_publish:
            raise TaskCommitError(f"任务 {intent.task_id} 的发布策略与提交意图不一致")
        if task.state is TaskState.CREATED:
            task = self.task_repo.save(
                task.model_copy(
                    update={
                        "state": TaskState.CONTEXT_READY,
                        "album_name": intent.album_name,
                    }
                ),
                expected_revision=task.revision,
            )
        return task

    def _complete_session(self, session: AgentSession, task_id: str) -> None:
        """执行 _complete_session 对应的处理逻辑。"""
        if (
            session.status is AgentSessionStatus.COMPLETED
            and session.active_task_id == task_id
        ):
            return
        self.session_repo.save(
            session.model_copy(
                update={
                    "status": AgentSessionStatus.COMPLETED,
                    "active_task_id": task_id,
                    "last_error": None,
                }
            )
        )

    @staticmethod
    def _generate_task_id(
        execution_input: ListingExecutionInput,
        input_sha256: str | None = None,
        shop_id: str = "jumiao",
    ) -> str:
        """默认店保留原编号，其他店铺用所属店铺与输入共同生成稳定摘要。"""
        digest = input_sha256 or hashlib.sha256(
            _canonical_json(execution_input.model_dump(mode="json")).encode("utf-8")
        ).hexdigest()
        if shop_id != "jumiao":
            digest = hashlib.sha256(f"{shop_id}:{digest}".encode()).hexdigest()
        raw_code = execution_input.product_code.strip().upper() or "TASK"
        code = _TASK_ID_PART.sub("-", raw_code).strip("-_") or "TASK"
        return f"{code}-{digest[:12]}"


def _canonical_json(value: object) -> str:
    """执行 _canonical_json 对应的处理逻辑。"""
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _atomic_write(path: Path, content: bytes) -> None:
    """执行 _atomic_write 对应的处理逻辑。"""
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
