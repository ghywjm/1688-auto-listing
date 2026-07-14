"""编排已确认草稿的图片相册上传、发布参数生成和可发布状态推进。"""

from __future__ import annotations

from typing import Protocol

import httpx

from auto_listing.domain.draft import ProductDraft
from auto_listing.domain.errors import PayloadValidationError
from auto_listing.domain.marketplace import NormalizedSchema
from auto_listing.domain.payload import PayloadValidationIssue, PublishPayload
from auto_listing.domain.states import BranchState, JobState
from auto_listing.orchestration.state_machine import transition_job_state
from auto_listing.services.asset_service import AlbumClientProtocol, build_upload_plan, upload_missing_images
from auto_listing.services.payload_service import build_publish_payload
from auto_listing.services.payload_validation_service import validate_payload
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.job_store import JobStore
from auto_listing.storage.upload_store import UploadStore
from auto_listing.storage.upload_event_store import UploadEventStore


class DraftReaderProtocol(Protocol):
    """声明 Payload 编排读取已确认内部草稿所需的最小能力。"""

    def get(self, job_id: str) -> ProductDraft:
        """读取指定任务当前内部商品草稿。"""
        ...


class PayloadWorkflow:
    """将确认草稿转换为已上传图片和最终发布参数，但绝不发布商品。"""

    def __init__(
        self,
        job_store: JobStore,
        draft_workflow: DraftReaderProtocol,
        artifact_store: ArtifactStore,
        upload_store: UploadStore,
        album_client: AlbumClientProtocol,
        http_client: httpx.Client,
        album_name: str,
    ) -> None:
        """保存任务、草稿、产物、相册和图片下载依赖。"""
        self.job_store = job_store
        self.draft_workflow = draft_workflow
        self.artifact_store = artifact_store
        self.upload_store = upload_store
        self.album_client = album_client
        self.http_client = http_client
        self.album_name = album_name
        self.upload_events = UploadEventStore(artifact_store.root)

    def prepare(self, job_id: str) -> PublishPayload:
        """上传缺失图片、生成最终参数并在零错误时推进到可发布准备状态。"""
        draft = self.draft_workflow.get(job_id)
        if not draft.confirmed:
            raise PayloadValidationError(
                [
                    PayloadValidationIssue(
                        code="DRAFT_NOT_CONFIRMED",
                        field="confirmed",
                        message="请先在本地审核页确认商品内容",
                    )
                ]
            )
        record = self.job_store.load(job_id)
        if record.state is JobState.DRAFT_REVIEW:
            self._save_job_state(record, JobState.ASSET_PREPARING, BranchState.RUNNING)
        try:
            plan = build_upload_plan(job_id, draft.images, self.http_client)
            self.upload_store.save_plan(plan)
            references = self.upload_store.load_references(job_id)
            for entry in plan.entries:
                if entry.sha256 in references:
                    continue
                self.upload_events.append(job_id, event="album_upload_started", role=entry.role.value, index=entry.position + 1, file_name=entry.file_name)
                try:
                    updated = upload_missing_images(
                        type(plan)(job_id=plan.job_id, entries=[entry]),
                        self.album_name, self.album_client, references, self.http_client,
                    )
                except Exception as exc:
                    self.upload_events.append(job_id, event="album_upload_failed", role=entry.role.value, index=entry.position + 1, file_name=entry.file_name, reason=str(exc))
                    raise
                references = updated
                reference = references[entry.sha256]
                self.upload_store.save_references(job_id, references)
                self.upload_events.append(job_id, event="album_upload_succeeded", role=entry.role.value, index=entry.position + 1, file_name=entry.file_name, image_id=reference.image_id, image_url=reference.image_url)
            self.upload_store.save_references(job_id, references)
            schema = NormalizedSchema.model_validate(
                self.artifact_store.read_json(job_id, "schema.normalized.json")
            )
            payload = build_publish_payload(draft, schema, plan, references)
            issues = validate_payload(payload)
            self.upload_store.save_validation(job_id, issues)
            if any(issue.severity == "error" for issue in issues):
                raise PayloadValidationError(issues)
            self.upload_store.save_payload(job_id, payload)
            latest = self.job_store.load(job_id)
            self._save_job_state(latest, JobState.READY_FOR_PUBLISH, BranchState.SUCCEEDED)
            return payload
        except Exception:
            latest = self.job_store.load(job_id)
            if latest.state is JobState.ASSET_PREPARING:
                self._save_job_state(latest, JobState.ASSET_PREPARING, BranchState.FAILED)
            raise

    def get_payload(self, job_id: str) -> PublishPayload:
        """读取已经生成的最终发布参数，不触发上传或发布操作。"""
        self.job_store.load(job_id)
        return self.upload_store.load_payload(job_id)

    def get_validation(self, job_id: str) -> list[PayloadValidationIssue]:
        """读取最近一次最终参数校验结果。"""
        self.job_store.load(job_id)
        return self.upload_store.load_validation(job_id)

    def _save_job_state(
        self, record: object, target: JobState, branch: BranchState
    ) -> None:
        """以统一状态机和 revision 原子保存资产、参数两个分支状态。"""
        current = record
        assert hasattr(current, "state") and hasattr(current, "branches")
        target_state = transition_job_state(current.state, target) if current.state != target else target
        branches = {**current.branches, "assets": branch, "payload": branch}
        self.job_store.save(
            current.model_copy(update={"state": target_state, "branches": branches, "last_error": None}),
            expected_revision=current.revision,
        )
