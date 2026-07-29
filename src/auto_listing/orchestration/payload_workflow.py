"""编排已确认草稿的图片相册上传、发布参数生成和可发布状态推进。"""

from __future__ import annotations

from contextlib import ExitStack
from datetime import UTC, datetime

import httpx

from auto_listing.application.ports import (
    ArtifactRepository,
    DraftWorkflowReader,
    ImageWorkspaceFactory,
    JobStateRepository,
    ListingMapper,
    SchemaAlbumGateway,
    UploadEventRepository,
    UploadRepository,
)
from auto_listing.domain.draft import DraftImages, ProductDraft
from auto_listing.domain.errors import PayloadValidationError
from auto_listing.domain.marketplace import NormalizedSchema
from auto_listing.domain.models import JobRecord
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
    build_upload_plan,
    upload_missing_images,
)
from auto_listing.services.payload_validation_service import validate_payload
from auto_listing.services.schema_service import merge_sub_schema, parse_schema


class PayloadWorkflow:
    """将确认草稿转换为已上传图片和最终发布参数，但绝不发布商品。"""

    def __init__(
        self,
        job_store: JobStateRepository,
        draft_workflow: DraftWorkflowReader,
        artifact_store: ArtifactRepository,
        upload_store: UploadRepository,
        upload_events: UploadEventRepository,
        listing_mapper: ListingMapper,
        image_workspace_factory: ImageWorkspaceFactory,
        album_client: SchemaAlbumGateway,
        http_client: httpx.Client,
        album_name: str,
    ) -> None:
        """保存任务、草稿、产物、相册和图片下载依赖。"""
        self.job_store = job_store
        self.draft_workflow = draft_workflow
        self.artifact_store = artifact_store
        self.upload_store = upload_store
        self.upload_events = upload_events
        self.listing_mapper = listing_mapper
        self.image_workspace_factory = image_workspace_factory
        self.album_client = album_client
        self.http_client = http_client
        self.album_name = album_name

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
        workspace_stack = ExitStack()
        try:
            workspace = workspace_stack.enter_context(self.image_workspace_factory())
            if self.artifact_store.exists(job_id, "images/local_groups.json"):
                local_images = DraftImages.model_validate(
                    self.artifact_store.read_json(job_id, "images/local_groups.json")
                )
                local_root = self.artifact_store.root / job_id
            else:
                local_images = workspace.localize(draft.images)
                local_root = workspace.root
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
            raw_schema: dict[str, object] | None = None
            if self.artifact_store.exists(job_id, "schema.raw.json"):
                raw_schema_value = self.artifact_store.read_json(job_id, "schema.raw.json")
                if not isinstance(raw_schema_value, dict):
                    raise PayloadValidationError(["schema.raw.json 必须是对象"])
                raw_schema = raw_schema_value
            if raw_schema is not None and callable(
                getattr(self.album_client, "get_sub_schema", None)
            ):
                raw_schema, schema = self._refresh_dynamic_schema(
                    draft, raw_schema, schema, plan, references
                )
            payload = self.listing_mapper.map_listing(
                draft,
                schema,
                plan,
                references,
                raw_schema,
            )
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
        finally:
            workspace_stack.close()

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
            preliminary = self.listing_mapper.map_listing(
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
        preliminary = self.listing_mapper.map_listing(
            draft,
            schema,
            plan,
            references,
            raw_schema,
        )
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

    def _save_job_state(
        self,
        record: JobRecord,
        target: JobState,
        branch: BranchState,
    ) -> None:
        """以统一状态机和 revision 原子保存资产、参数两个分支状态。"""
        target_state = (
            transition_job_state(record.state, target) if record.state != target else target
        )
        branches = {**record.branches, "assets": branch, "payload": branch}
        self.job_store.save(
            record.model_copy(
                update={"state": target_state, "branches": branches, "last_error": None}
            ),
            expected_revision=record.revision,
        )
