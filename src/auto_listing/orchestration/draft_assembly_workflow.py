"""编排标题、图片、属性和运营配置的 V2 草稿汇合。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Protocol

from auto_listing.application.ports import (
    AiWorkflowResultReader,
    ArtifactRepository,
    DraftRepository,
    TaskRepository,
)
from auto_listing.domain.attribute_workflows import AttributeWorkflowOutputV2
from auto_listing.domain.ai_workflows import ImageGroups
from auto_listing.domain.attribute_capability import AttributeCapabilityResult
from auto_listing.domain.title_capability import (
    TitleCapabilityResult,
    evaluate_title_result,
)
from auto_listing.domain.draft import DraftPricingMode, DraftVideos, IntelligentDetailPage, ProductDraft
from auto_listing.domain.errors import (
    DraftAlreadyExistsError,
    DraftNotFoundError,
    DraftValidationError,
    InvalidStateTransitionError,
)
from auto_listing.domain.operations import EffectiveOperationsProfile
from auto_listing.domain.marketplace import NormalizedSchema
from auto_listing.domain.task import ListingTask, TaskState, transition_task_state
from auto_listing.services.attribute_result_v2_assembler import (
    assemble_attribute_result_v2,
    build_partial_attribute_result_v2,
    build_preflight_data_body,
)
from auto_listing.services.operations_workbook_service import OperationsProfileResolver
from auto_listing.services.pricing_sku_compatibility import PricingSkuCompatibilityProtocol
from auto_listing.services.schema_service import merge_sub_schema, parse_schema

OPERATIONS_PROFILE_PATH = "operations/effective_profile.v1.json"
OPERATIONS_SOURCE_PATH = "operations/source_sha256.json"
OPERATIONS_MATCH_PATH = "operations/match_request.v1.json"
SCHEMA_BASE_RAW_PATH = "schema/base.raw.json"
SCHEMA_BASE_NORMALIZED_PATH = "schema/base.normalized.json"
SCHEMA_PREFLIGHT_RAW_PATH = "schema/preflight.raw.json"
SCHEMA_PREFLIGHT_NORMALIZED_PATH = "schema/preflight.normalized.json"
DRAFT_ISSUES_PATH = "draft/validation.v1.json"


class AttributeResultReader(Protocol):
    """声明草稿汇合所需的属性结果读取能力。"""

    def has_result(self, job_id: str) -> bool:
        """属性结果是否完成规范化。"""
        ...

    def load_result(self, job_id: str) -> AttributeWorkflowOutputV2:
        """读取规范化属性结果。"""
        ...


class DraftSchemaGateway(Protocol):
    """声明上传前 Schema 读取和动态预检能力。"""

    def get_schema(self, category_id: int, scene: str) -> dict[str, object]:
        """获取当前完整 Schema。"""
        ...

    def get_sub_schema(
        self,
        category_id: int,
        scene: str,
        data_body: dict[str, object],
    ) -> dict[str, object]:
        """用候选字段获取一次增量 Schema。"""
        ...

    def get_freight_templates(
        self,
        category_id: int,
        address_id: int | None = None,
    ) -> list[dict[str, object]]:
        """获取运费模板列表。"""
        ...


class OperationsResolver(Protocol):
    """声明运营 profile 的可替换解析接口。"""

    def resolve(
        self,
        workbook_path: Path,
        *,
        category_id: int,
        style_codes: set[str],
        explicit_profile_id: str | None,
        freight_templates: list[dict[str, object]],
    ) -> EffectiveOperationsProfile:
        """解析并匹配唯一运营 profile。"""
        ...


class DraftAssemblyWorkflow:
    """在三路结果屏障后锁定配置、预检 Schema 并保存草稿。"""

    def __init__(
        self,
        task_repository: TaskRepository,
        draft_repository: DraftRepository,
        artifact_repository: ArtifactRepository,
        attribute_reader: AttributeResultReader,
        ai_reader: AiWorkflowResultReader,
        schema_gateway: DraftSchemaGateway,
        operations_workbook: Path,
        *,
        operations_resolver: OperationsResolver | None = None,
    ) -> None:
        """保存汇合所需的仓储、结果读取器、Schema 和运营配置依赖。"""
        self.task_repository = task_repository
        self.draft_repository = draft_repository
        self.artifact_repository = artifact_repository
        self.attribute_reader = attribute_reader
        self.ai_reader = ai_reader
        self.schema_gateway = schema_gateway
        self.operations_workbook = operations_workbook
        self.operations_resolver = operations_resolver or OperationsProfileResolver()

    def assemble(
        self,
        job_id: str,
        *,
        operations_profile_id: str | None = None,
        title_capability: TitleCapabilityResult | None = None,
        attribute_capability: AttributeCapabilityResult | None = None,
        image_groups: ImageGroups | None = None,
    ) -> ProductDraft:
        """汇合全部分支；相同锁定输入可从任一中断点恢复。"""
        task = self.task_repository.load(job_id)
        if task.state is TaskState.DRAFT_READY:
            self._verify_locked_request(job_id, operations_profile_id)
            return self.draft_repository.load(job_id)
        if task.state not in {
            TaskState.CREATED,
            TaskState.CONTEXT_READY,
            TaskState.WORKFLOWS_RUNNING,
            TaskState.RESULTS_READY,
            TaskState.PUBLISH_REJECTED,
        }:
            raise InvalidStateTransitionError(f"任务处于 {task.state.value}，不能组装 V2 商品草稿")
        if task.state is TaskState.CREATED:
            task = self._advance(task, TaskState.CONTEXT_READY)
        if task.state is TaskState.CONTEXT_READY:
            task = self._advance(task, TaskState.WORKFLOWS_RUNNING)
        partial_context = None
        try:
            attribute, title, images = self._load_branch_results(
                job_id,
                title_capability=title_capability,
                attribute_capability=attribute_capability,
                image_groups=image_groups,
            )
            if task.state is TaskState.WORKFLOWS_RUNNING:
                task = self._advance(task, TaskState.RESULTS_READY)

            # 优先使用属性工作流保存的schema，避免schema漂移
            if self.artifact_repository.exists(job_id, SCHEMA_BASE_RAW_PATH):
                raw_schema = self.artifact_repository.read_json(job_id, SCHEMA_BASE_RAW_PATH)
                if not isinstance(raw_schema, dict):
                    raise DraftValidationError(["基础 Schema 快照损坏"])
            else:
                raw_schema = self.schema_gateway.get_schema(
                    attribute.category_id,
                    attribute.scene,
                )
                self._save_schema(job_id, SCHEMA_BASE_RAW_PATH, raw_schema)

            schema = parse_schema(
                raw_schema,
                category_id=attribute.category_id,
                scene=attribute.scene,
            )
            partial_context = (attribute, title, images, schema)
            self._save_schema(
                job_id,
                SCHEMA_BASE_NORMALIZED_PATH,
                schema.model_dump(mode="json"),
            )
            profile = self._load_or_resolve_profile(
                job_id,
                attribute,
                operations_profile_id,
            )
            videos = self._load_videos_config(job_id)
            intelligent_detail = self._load_intelligent_detail_config(job_id)
            existing_draft = self._load_existing_draft(job_id)
            draft = assemble_attribute_result_v2(
                attribute,
                schema,
                title,
                images,
                profile,
                job_id=job_id,
                videos=videos,
                intelligent_detail=intelligent_detail,
                existing_draft=existing_draft,
            )
            preflight_raw, preflight_schema = self._preflight(draft, raw_schema)
            # 数量报价模式下，先用规格报价形态再调一次预检，让 Schema 包含 SKU
            # 初始化字段；最后再切换到数量报价形态收敛到最终规则。
            if draft.pricing.mode is DraftPricingMode.QUANTITY:
                preflight_raw, preflight_schema = self._preflight(
                    draft, preflight_raw, force_specification=True
                )
                preflight_raw, preflight_schema = self._preflight(
                    draft, preflight_raw, force_specification=False
                )
            self._save_schema(job_id, SCHEMA_PREFLIGHT_RAW_PATH, preflight_raw)
            self._save_schema(
                job_id,
                SCHEMA_PREFLIGHT_NORMALIZED_PATH,
                preflight_schema.model_dump(mode="json"),
            )
            # getSubSchema 可能揭示 base schema 里不存在的属性（如根据面料名称联动出的
            # 主面料成分），必须用 preflight schema 重新汇合一次，否则这些属性会被静默丢弃。
            # 但第一次 preflight 可能只揭示二级级联属性，需要用新 schema 重新汇合后再次
            # preflight，才能揭示三级及更深的级联属性（如主面料成分含量）。
            draft = assemble_attribute_result_v2(
                attribute,
                preflight_schema,
                title,
                images,
                profile,
                job_id=job_id,
                videos=videos,
                intelligent_detail=intelligent_detail,
                existing_draft=existing_draft,
            )
            # 第二次 preflight：用包含二级属性的 draft 揭示三级及更深的级联属性
            preflight_raw, preflight_schema = self._preflight(draft, preflight_raw)
            # 用完整的 schema 做最终汇合
            final_draft = assemble_attribute_result_v2(
                attribute,
                preflight_schema,
                title,
                images,
                profile,
                job_id=job_id,
                videos=videos,
                intelligent_detail=intelligent_detail,
                existing_draft=existing_draft,
            )
            PricingSkuCompatibilityProtocol().validate(final_draft, require_skus=True)
            saved = self._create_or_verify(final_draft)
            self.artifact_repository.delete(job_id, DRAFT_ISSUES_PATH)
            self._advance(task, TaskState.DRAFT_READY)
            return saved
        except Exception as exc:
            if isinstance(exc, DraftValidationError) and partial_context is not None:
                self._save_partial_draft(job_id, *partial_context)
                issues = list(exc.issues)
                title_result = partial_context[1]
                if not title_result.all_candidates and not any(
                    str(issue) == "商品标题尚未填写" for issue in issues
                ):
                    issues.append("商品标题尚未填写")
                self.artifact_repository.write_json(
                    job_id,
                    DRAFT_ISSUES_PATH,
                    [
                        issue.model_dump(mode="json")
                        if hasattr(issue, "model_dump")
                        else {"code": "VALIDATION", "field": "", "message": str(issue)}
                        for issue in issues
                    ],
                )
            latest = self.task_repository.load(job_id)
            self.task_repository.save(
                latest.model_copy(update={"last_error": str(exc)}),
                expected_revision=latest.revision,
            )
            raise

    def _save_partial_draft(
        self,
        job_id: str,
        attribute: AttributeWorkflowOutputV2,
        title: TitleCapabilityResult,
        images: ImageGroups,
        schema: NormalizedSchema,
    ) -> None:
        """首次汇合校验失败时保存可编辑的部分草稿，不覆盖人工修改。"""
        try:
            self.draft_repository.load(job_id)
            return
        except DraftNotFoundError:
            pass
        partial = build_partial_attribute_result_v2(
            attribute,
            schema,
            title,
            images,
            job_id=job_id,
            videos=self._load_videos_config(job_id),
            intelligent_detail=self._load_intelligent_detail_config(job_id),
        )
        self.draft_repository.create(partial)

    def _load_branch_results(
        self,
        job_id: str,
        *,
        title_capability: TitleCapabilityResult | None,
        attribute_capability: AttributeCapabilityResult | None,
        image_groups: ImageGroups | None,
    ):
        """优先消费主 Agent typed 结果；无显式输入时兼容旧读取器。"""
        supplied = (title_capability, attribute_capability, image_groups)
        if any(item is not None for item in supplied):
            issues: list[str] = []
            if title_capability is None:
                issues.append("标题能力结果缺失")
            elif not title_capability.publishable or not title_capability.selected_title:
                issues.append("标题能力结果不可发布")
            if attribute_capability is None:
                issues.append("属性能力结果缺失")
            elif not attribute_capability.publishable or attribute_capability.output is None:
                issues.append("属性能力结果不可发布或缺少完整 V2 输出")
            if image_groups is None:
                issues.append("图片能力结果缺失")
            if issues:
                raise DraftValidationError(issues)
            assert title_capability is not None
            assert attribute_capability is not None
            assert attribute_capability.output is not None
            assert image_groups is not None
            return attribute_capability.output, title_capability, image_groups

        issues: list[str] = []
        if self.attribute_reader is None or not self.attribute_reader.has_result(job_id):
            issues.append("百炼属性工作流尚未完成")
        if self.ai_reader is None or not self.ai_reader.has_title_result(job_id):
            issues.append("百炼标题工作流尚未完成")
        if self.ai_reader is None or not self.ai_reader.has_image_groups(job_id):
            issues.append("Coze 图片工作流尚未完成")
        if issues:
            raise DraftValidationError(issues)
        assert self.attribute_reader is not None
        assert self.ai_reader is not None
        legacy_title = self.ai_reader.load_title_result(job_id)
        return (
            self.attribute_reader.load_result(job_id),
            evaluate_title_result(legacy_title.candidates),
            self.ai_reader.load_image_groups(job_id),
        )

    def _load_videos_config(self, job_id: str) -> DraftVideos | None:
        """从当前任务快照读取视频，并兼容旧标题工作流的输入引用。"""
        try:
            input_refs = [job_id]
            title_manifest_path = Path("output") / job_id / "title" / "input_manifest.json"
            if title_manifest_path.exists():
                manifest = json.loads(title_manifest_path.read_text(encoding="utf-8"))
                legacy_ref = manifest.get("input_ref") if isinstance(manifest, dict) else None
                if isinstance(legacy_ref, str) and legacy_ref and legacy_ref not in input_refs:
                    input_refs.append(legacy_ref)

            for input_ref in input_refs:
                input_dir = Path("inputs") / input_ref
                for snapshot_name in ("input_snapshot.v2.json", "input_snapshot.v1.json"):
                    snapshot_path = input_dir / snapshot_name
                    if not snapshot_path.exists():
                        continue
                    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
                    files = snapshot.get("files") if isinstance(snapshot, dict) else None
                    if not isinstance(files, list):
                        continue
                    paths = {
                        entry.get("slot"): entry.get("relative_path")
                        for entry in files
                        if isinstance(entry, dict)
                        and entry.get("slot") in {"main_video", "intro_video"}
                        and isinstance(entry.get("relative_path"), str)
                        and entry.get("relative_path")
                    }
                    if paths:
                        return DraftVideos(
                            main_video_local_path=paths.get("main_video"),
                            intro_video_local_path=paths.get("intro_video"),
                        )

                # 后向兼容：旧 workflow.json 仍可能携带 videos 段。
                workflow_path = input_dir / "workflow.json"
                if not workflow_path.exists():
                    continue
                workflow = json.loads(workflow_path.read_text(encoding="utf-8"))
                videos_config = workflow.get("videos") if isinstance(workflow, dict) else None
                if videos_config:
                    return DraftVideos(
                        main_video_local_path=videos_config.get("main_video_path"),
                        intro_video_local_path=videos_config.get("intro_video_path"),
                        main_video_url=videos_config.get("main_video_url"),
                        intro_video_url=videos_config.get("intro_video_url"),
                    )
            return None
        except Exception:
            # 如果读取失败，返回 None，不阻塞草稿组装
            return None

    def _load_intelligent_detail_config(self, job_id: str) -> IntelligentDetailPage | None:
        """从输入目录的 workflow.json 读取智能详情页配置。"""
        # 尝试从 title 工作流的 input_ref 获取输入目录
        title_manifest_path = Path("output") / job_id / "title" / "input_manifest.json"
        if not title_manifest_path.exists():
            return None

        try:
            with open(title_manifest_path) as f:
                manifest = json.load(f)
            input_ref = manifest.get("input_ref")
            if not input_ref:
                return None

            workflow_path = Path("inputs") / input_ref / "workflow.json"
            if not workflow_path.exists():
                return None

            with open(workflow_path) as f:
                workflow = json.load(f)

            intelligent_detail_config = workflow.get("intelligent_detail")
            if not intelligent_detail_config:
                return None

            # 如果配置了 enabled: true，返回空的智能详情页对象（后续可以初始化）
            if intelligent_detail_config.get("enabled"):
                return IntelligentDetailPage()

            return None
        except Exception:
            # 如果读取失败，返回 None，不阻塞草稿组装
            return None


    def _load_or_resolve_profile(
        self,
        job_id: str,
        attribute: AttributeWorkflowOutputV2,
        requested_profile_id: str | None,
    ) -> EffectiveOperationsProfile:
        """已锁定时只读快照；首次成功匹配时原子保存完整配置。"""
        if self.artifact_repository.exists(job_id, OPERATIONS_PROFILE_PATH):
            self._verify_locked_request(job_id, requested_profile_id)
            return EffectiveOperationsProfile.model_validate(
                self.artifact_repository.read_json(job_id, OPERATIONS_PROFILE_PATH)
            )
        raw_addr = attribute.component_values.get("cbuSendAddress")
        raw_address_value = raw_addr.get("value") if isinstance(raw_addr, dict) else None
        send_address_id = (
            int(raw_address_value)
            if isinstance(raw_address_value, (str, int))
            and not isinstance(raw_address_value, bool)
            else None
        )
        freight_templates = self.schema_gateway.get_freight_templates(
            attribute.category_id, send_address_id
        )
        profile = self.operations_resolver.resolve(
            self.operations_workbook,
            category_id=attribute.category_id,
            style_codes={sku.style_code for sku in attribute.sku_table},
            explicit_profile_id=requested_profile_id,
            freight_templates=freight_templates,
        )
        self.artifact_repository.write_json(
            job_id,
            OPERATIONS_PROFILE_PATH,
            profile.model_dump(mode="json"),
        )
        self.artifact_repository.write_json(
            job_id,
            OPERATIONS_SOURCE_PATH,
            {"sha256": profile.source_sha256},
        )
        self.artifact_repository.write_json(
            job_id,
            OPERATIONS_MATCH_PATH,
            {"operations_profile_id": requested_profile_id},
        )
        return profile

    def _verify_locked_request(
        self,
        job_id: str,
        requested_profile_id: str | None,
    ) -> None:
        """恢复时拒绝换入不同的显式 profile。"""
        if not self.artifact_repository.exists(job_id, OPERATIONS_MATCH_PATH):
            return
        value = self.artifact_repository.read_json(job_id, OPERATIONS_MATCH_PATH)
        if not isinstance(value, dict):
            raise DraftValidationError(["运营 profile 匹配请求快照损坏"])
        if value.get("operations_profile_id") != requested_profile_id:
            raise DraftValidationError(["运营 profile 已锁定，不能更换匹配请求"])

    def _preflight(
        self,
        draft: ProductDraft,
        base_raw: dict[str, object],
        *,
        force_specification: bool = False,
    ):
        """调用一次非资产 getSubSchema 并处理服务端完整重载要求。

        数量报价流水线需要在草稿层强制切换报价模式提交预检，借此让 Schema
        携带正确的 SKU 初始化或三档价规则。
        """
        sub_schema = self.schema_gateway.get_sub_schema(
            draft.category.category_id,
            draft.category.scene,
            build_preflight_data_body(
                draft, force_specification=force_specification
            ),
        )
        merged = merge_sub_schema(base_raw, sub_schema)
        if merged.requires_full_reload:
            resolved_raw = self.schema_gateway.get_schema(
                draft.category.category_id,
                draft.category.scene,
            )
        else:
            resolved_raw = merged.merged_schema
        resolved = parse_schema(
            resolved_raw,
            category_id=draft.category.category_id,
            scene=draft.category.scene,
        )
        return resolved_raw, resolved

    def _create_or_verify(self, draft: ProductDraft) -> ProductDraft:
        """恢复草稿创建和状态推进之间的中断。"""
        try:
            return self.draft_repository.create(draft)
        except DraftAlreadyExistsError:
            existing = self.draft_repository.load(draft.job_id)
            if not existing.confirmed:
                return self.draft_repository.save(draft, expected_revision=existing.revision)
            excluded = {"revision", "created_at", "updated_at"}
            if existing.model_dump(exclude=excluded) != draft.model_dump(exclude=excluded):
                raise DraftValidationError(["既有草稿与当前 V2 汇合结果不一致"])
            return existing

    def _load_existing_draft(self, job_id: str) -> ProductDraft | None:
        """读取尚未确认的部分草稿，用于保留人工修正。"""
        try:
            draft = self.draft_repository.load(job_id)
        except Exception:
            return None
        return draft if not draft.confirmed else None

    def _save_schema(self, job_id: str, path: str, value: object) -> None:
        """写入可恢复 Schema 快照。"""
        self.artifact_repository.write_json(job_id, path, value)

    def _advance(self, task: ListingTask, target: TaskState) -> ListingTask:
        """执行一次合法状态迁移并清除旧错误。"""
        updates: dict[str, object] = {
            "state": transition_task_state(task.state, target),
            "last_error": None,
        }
        if target is TaskState.DRAFT_READY:
            updates.update({"automation_failure_count": 0, "automation_halted": False})
        updated = task.model_copy(
            update=updates
        )
        return self.task_repository.save(updated, expected_revision=task.revision)
