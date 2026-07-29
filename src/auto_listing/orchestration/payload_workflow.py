"""编排已确认草稿的图片相册上传、发布参数生成和可发布状态推进。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Protocol

import httpx

from auto_listing.domain.draft import DraftImages, ProductDraft
from auto_listing.domain.errors import PayloadValidationError
from auto_listing.domain.marketplace import NormalizedSchema
from auto_listing.domain.payload import (
    PayloadValidationIssue,
    PreparedPayloadManifest,
    PublishPayload,
    UploadPlan,
    UploadedImageReference,
    compute_payload_sha256,
)
from auto_listing.domain.states import BranchState, JobState
from auto_listing.orchestration.state_machine import transition_job_state
from auto_listing.services.asset_service import (
    AlbumClientProtocol,
    build_upload_plan,
    upload_missing_images,
)
from auto_listing.services.payload_service import build_publish_payload
from auto_listing.services.payload_validation_service import validate_payload
from auto_listing.services.schema_service import merge_sub_schema, parse_schema
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.job_store import JobStore
from auto_listing.storage.upload_store import UploadStore
from auto_listing.storage.upload_event_store import UploadEventStore


class DraftReaderProtocol(Protocol):
    """声明 Payload 编排读取已确认内部草稿所需的最小能力。"""

    def get(self, job_id: str) -> ProductDraft:
        """读取指定任务当前内部商品草稿。"""
        ...


class SchemaClientProtocol(AlbumClientProtocol, Protocol):
    """声明相册与新版商品动态 Schema 所需的网关能力。"""

    def get_schema(self, category_id: int, scene: str) -> dict[str, object]:
        """重新获取完整实时 Schema。"""
        ...

    def get_sub_schema(
        self, category_id: int, scene: str, data_body: dict[str, object]
    ) -> dict[str, object]:
        """按当前表单值获取增量 Schema。"""
        ...

    def get_freight_templates(
        self, category_id: int, address_id: int | None = None
    ) -> list[dict[str, object]]:
        """获取当前类目与发货地址可用的运费模板。"""
        ...


class PayloadWorkflow:
    """将确认草稿转换为已上传图片和最终发布参数，但绝不发布商品。"""

    def __init__(
        self,
        job_store: JobStore,
        draft_workflow: DraftReaderProtocol,
        artifact_store: ArtifactStore,
        upload_store: UploadStore,
        album_client: SchemaClientProtocol,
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
            local_images = None
            if self.artifact_store.exists(job_id, "images/local_groups.json"):
                local_images = DraftImages.model_validate(
                    self.artifact_store.read_json(job_id, "images/local_groups.json")
                )
            local_root = self.artifact_store.root / job_id
            plan = build_upload_plan(
                job_id,
                draft.images,
                self.http_client,
                local_images=local_images,
                local_root=local_root,
            )
            self.upload_store.save_plan(plan)
            references = self.upload_store.load_references(job_id)
            for entry in plan.entries:
                if entry.sha256 in references:
                    continue
                self.upload_events.append(
                    job_id,
                    event="album_upload_started",
                    role=entry.role.value,
                    index=entry.position + 1,
                    file_name=entry.file_name,
                )
                try:
                    updated = upload_missing_images(
                        type(plan)(job_id=plan.job_id, entries=[entry]),
                        self.album_name,
                        self.album_client,
                        references,
                        self.http_client,
                        local_root=local_root,
                    )
                except Exception as exc:
                    self.upload_events.append(
                        job_id,
                        event="album_upload_failed",
                        role=entry.role.value,
                        index=entry.position + 1,
                        file_name=entry.file_name,
                        reason=str(exc),
                    )
                    raise
                references = updated
                reference = references[entry.sha256]
                self.upload_store.save_references(job_id, references)
                self.upload_events.append(
                    job_id,
                    event="album_upload_succeeded",
                    role=entry.role.value,
                    index=entry.position + 1,
                    file_name=entry.file_name,
                    image_id=reference.image_id,
                    image_url=reference.image_url,
                )
            self.upload_store.save_references(job_id, references)
            schema = NormalizedSchema.model_validate(
                self.artifact_store.read_json(job_id, "schema.normalized.json")
            )
            raw_schema = (
                self.artifact_store.read_json(job_id, "schema.raw.json")
                if self.artifact_store.exists(job_id, "schema.raw.json")
                else None
            )
            if raw_schema is not None and callable(
                getattr(self.album_client, "get_sub_schema", None)
            ):
                raw_schema, schema = self._refresh_dynamic_schema(
                    draft, raw_schema, schema, plan, references
                )
            payload = build_publish_payload(draft, schema, plan, references, raw_schema)
            issues = validate_payload(payload, schema=schema, raw_schema=raw_schema)
            self.upload_store.save_validation(job_id, issues)
            if any(issue.severity == "error" for issue in issues):
                raise PayloadValidationError(issues)
            self.upload_store.save_payload(job_id, payload)
            self.upload_store.save_manifest(
                PreparedPayloadManifest(
                    job_id=job_id,
                    draft_revision=draft.revision,
                    schema_hash=draft.category.schema_hash,
                    payload_sha256=compute_payload_sha256(payload),
                    prepared_at=datetime.now(UTC),
                )
            )
            latest = self.job_store.load(job_id)
            self._save_job_state(latest, JobState.READY_FOR_PUBLISH, BranchState.SUCCEEDED)
            return payload
        except Exception:
            latest = self.job_store.load(job_id)
            if latest.state is JobState.ASSET_PREPARING:
                self._save_job_state(latest, JobState.ASSET_PREPARING, BranchState.FAILED)
            raise

    def _refresh_dynamic_schema(
        self,
        draft: ProductDraft,
        raw_schema: dict[str, object],
        schema: NormalizedSchema,
        plan: UploadPlan,
        references: dict[str, UploadedImageReference],
    ) -> tuple[dict[str, object], NormalizedSchema]:
        """把当前填写值提交给 getSubSchema，并以服务端返回为最终规则。"""
        current_raw = raw_schema
        current_schema = schema
        current_raw = self._enrich_freight_options(
            draft, current_raw, current_schema, plan, references
        )
        current_schema = parse_schema(
            current_raw,
            category_id=draft.category.category_id,
            scene=draft.category.scene,
        )
        for _ in range(3):
            preliminary = build_publish_payload(
                draft, current_schema, plan, references, current_raw
            )
            global_values = preliminary.data_body.get("global", {})
            form_values = preliminary.data_body.get("formValues", {})
            sub_schema = self.album_client.get_sub_schema(
                draft.category.category_id,
                draft.category.scene,
                {"global": global_values, "data": form_values},
            )
            merged = merge_sub_schema(current_raw, sub_schema)
            if merged.requires_full_reload:
                next_raw = self.album_client.get_schema(
                    draft.category.category_id, draft.category.scene
                )
            else:
                next_raw = merged.merged_schema
            next_schema = parse_schema(
                next_raw,
                category_id=draft.category.category_id,
                scene=draft.category.scene,
            )
            if next_schema.schema_hash == current_schema.schema_hash:
                current_raw, current_schema = next_raw, next_schema
                break
            current_raw, current_schema = next_raw, next_schema
        self.artifact_store.write_json(draft.job_id, "schema.resolved.raw.json", current_raw)
        self.artifact_store.write_json(
            draft.job_id,
            "schema.resolved.normalized.json",
            current_schema.model_dump(mode="json"),
        )
        return current_raw, current_schema

    def _enrich_freight_options(
        self,
        draft: ProductDraft,
        raw_schema: dict[str, object],
        schema: NormalizedSchema,
        plan: UploadPlan,
        references: dict[str, UploadedImageReference],
    ) -> dict[str, object]:
        """用官方运费模板接口补全 Schema 未携带的模板 ID/名称选项。"""
        loader = getattr(self.album_client, "get_freight_templates", None)
        if not callable(loader):
            return raw_schema
        preliminary = build_publish_payload(draft, schema, plan, references, raw_schema)
        form_values = preliminary.data_body.get("formValues", {})
        address = form_values.get("cbuSendAddress") if isinstance(form_values, dict) else None
        address_id = address.get("value") if isinstance(address, dict) else None
        templates = loader(
            draft.category.category_id,
            int(address_id)
            if isinstance(address_id, (int, str)) and str(address_id).isdigit()
            else None,
        )
        raw_data = raw_schema.get("data")
        freight = raw_data.get("freight") if isinstance(raw_data, dict) else None
        fields = freight.get("fields") if isinstance(freight, dict) else None
        if isinstance(fields, dict):
            fields["dataSource"] = [
                {"value": item["id"], "text": str(item.get("name") or item["id"]), "raw": item}
                for item in templates
                if item.get("id") not in (None, "")
            ]
        return raw_schema

    def get_payload(self, job_id: str) -> PublishPayload:
        """读取已经生成的最终发布参数，不触发上传或发布操作。"""
        self.job_store.load(job_id)
        return self.upload_store.load_payload(job_id)

    def get_validation(self, job_id: str) -> list[PayloadValidationIssue]:
        """读取最近一次最终参数校验结果。"""
        self.job_store.load(job_id)
        return self.upload_store.load_validation(job_id)

    def _save_job_state(self, record: object, target: JobState, branch: BranchState) -> None:
        """以统一状态机和 revision 原子保存资产、参数两个分支状态。"""
        current = record
        assert hasattr(current, "state") and hasattr(current, "branches")
        target_state = (
            transition_job_state(current.state, target) if current.state != target else target
        )
        branches = {**current.branches, "assets": branch, "payload": branch}
        self.job_store.save(
            current.model_copy(
                update={"state": target_state, "branches": branches, "last_error": None}
            ),
            expected_revision=current.revision,
        )
