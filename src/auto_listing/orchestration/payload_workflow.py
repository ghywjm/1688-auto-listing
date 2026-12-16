"""编排已确认草稿的图片相册上传、发布参数生成和可发布状态推进。"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path

import httpx

from auto_listing.application.ports import (
    ArtifactRepository,
    DraftReaderRepository,
    ImageWorkspaceFactory,
    ListingMapper,
    SchemaAlbumGateway,
    TaskRepository,
    UploadEventRepository,
    UploadRepository,
)
from auto_listing.domain.draft import DraftImages, ProductDraft
from auto_listing.domain.errors import AssetPendingError, PayloadValidationError
from auto_listing.domain.marketplace import NormalizedSchema
from auto_listing.domain.payload import (
    PayloadValidationIssue,
    PreparedPayloadManifest,
    PublishPayload,
    UploadPlan,
    UploadedImageReference,
    compute_payload_sha256,
)
from auto_listing.domain.task import ListingTask, TaskState, transition_task_state
from auto_listing.domain.video import UploadedVideoReference
from auto_listing.services.listing_policy import DETAIL_PREFIXES
from auto_listing.services.asset_service import (
    build_upload_plan,
    upload_missing_images,
)
from auto_listing.services.buyer_protection_service import (
    select_buyer_protection_service_codes,
)
from auto_listing.services.input_image_service import InputDirectoryResolver, read_local_video
from auto_listing.services.payload_validation_service import validate_payload
from auto_listing.services.pricing_sku_compatibility import (
    PricingSkuCompatibilityProtocol,
)
from auto_listing.services.schema_service import merge_sub_schema, parse_schema


class PayloadWorkflow:
    """将确认草稿转换为已上传图片和最终发布参数，但绝不发布商品。"""

    def __init__(
        self,
        task_repository: TaskRepository,
        draft_reader: DraftReaderRepository,
        artifact_store: ArtifactRepository,
        upload_store: UploadRepository,
        upload_events: UploadEventRepository,
        listing_mapper: ListingMapper,
        image_workspace_factory: ImageWorkspaceFactory,
        album_client: SchemaAlbumGateway,
        http_client: httpx.Client,
        album_name: str,
        buyer_protection_required_group_service_codes: dict[str, str] | None = None,
        input_root: Path | None = None,
        video_cache_scope: str = "default",
        shop_detail_urls: Callable[[str, str], tuple[str, ...]] | None = None,
    ) -> None:
        """保存任务、草稿、产物、相册和图片下载依赖。"""
        self.task_repository = task_repository
        self.draft_reader = draft_reader
        self.artifact_store = artifact_store
        self.upload_store = upload_store
        self.upload_events = upload_events
        self.listing_mapper = listing_mapper
        self.image_workspace_factory = image_workspace_factory
        self.album_client = album_client
        self.http_client = http_client
        self.album_name = album_name
        self.buyer_protection_required_group_service_codes = (
            buyer_protection_required_group_service_codes or {}
        )
        self.input_resolver = InputDirectoryResolver(input_root) if input_root else None
        self.video_cache_scope = video_cache_scope
        self.shop_detail_urls = shop_detail_urls

    def prepare(self, job_id: str) -> PublishPayload:
        """在任务锁内生成发布参数与校验结果。"""
        with self.artifact_store.task_lock(job_id):
            return self.prepare_unlocked(job_id)

    def prepare_unlocked(self, job_id: str) -> PublishPayload:
        """上传缺失图片、生成最终参数并在零错误时推进到可发布准备状态。"""
        draft = self.draft_reader.load(job_id)
        PricingSkuCompatibilityProtocol().validate(draft, require_skus=True)
        if not draft.confirmed:
            raise PayloadValidationError(
                [
                    PayloadValidationIssue(
                        code="DRAFT_NOT_CONFIRMED",
                        field="confirmed",
                        message="草稿尚未通过自动流水线确认",
                    )
                ]
            )
        task = self.task_repository.load(job_id)

        # 使用任务级别的 album_name，为空时回退到全局配置
        album_name = task.album_name or self.album_name

        if task.state is TaskState.READY_FOR_PUBLISH:
            return self.upload_store.load_payload(job_id)
        if task.state is TaskState.DRAFT_READY:
            task = self._save_task_state(task, TaskState.ASSET_PREPARING)
        elif task.state is not TaskState.ASSET_PREPARING:
            raise PayloadValidationError([f"任务处于 {task.state.value}，不能准备发布参数"])
        workspace_stack = ExitStack()
        try:
            workspace = workspace_stack.enter_context(self.image_workspace_factory())
            if self.artifact_store.exists(job_id, "images/local_groups.json"):
                local_images = DraftImages.model_validate(
                    self.artifact_store.read_json(job_id, "images/local_groups.json")
                )
                local_root = self.artifact_store.root / job_id
            else:
                local_images = self._localize_recoverable(job_id, draft.images, workspace)
                local_root = self.artifact_store.root / job_id
            plan = build_upload_plan(
                job_id,
                draft.images,
                self.http_client,
                local_images=local_images,
                measurement=draft.measurement,
                local_root=local_root,
            )
            shared = self.shop_detail_urls(task.shop_id, album_name) if self.shop_detail_urls else ()
            plan.detail_prefix_urls = shared or DETAIL_PREFIXES.get(task.shop_id, ())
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
                        album_name,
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
            main_video_id, intro_video_id = self._prepare_video(job_id, draft)
            normalized_path = (
                "schema/preflight.normalized.json"
                if self.artifact_store.exists(job_id, "schema/preflight.normalized.json")
                else "schema.normalized.json"
            )
            schema = NormalizedSchema.model_validate(
                self.artifact_store.read_json(job_id, normalized_path)
            )
            raw_schema: dict[str, object] | None = None
            raw_path = (
                "schema/preflight.raw.json"
                if self.artifact_store.exists(job_id, "schema/preflight.raw.json")
                else "schema.raw.json"
            )
            if self.artifact_store.exists(job_id, raw_path):
                raw_schema_value = self.artifact_store.read_json(job_id, raw_path)
                if not isinstance(raw_schema_value, dict):
                    raise PayloadValidationError([f"{raw_path} 必须是对象"])
                raw_schema = raw_schema_value
            if raw_schema is not None and callable(
                getattr(self.album_client, "get_sub_schema", None)
            ):
                raw_schema, schema = self._refresh_dynamic_schema(
                    draft, raw_schema, schema, plan, references
                )
            else:
                self.artifact_store.write_json(
                    job_id,
                    "schema/final.normalized.json",
                    schema.model_dump(mode="json"),
                )
            buyer_protection_codes = self._select_buyer_protection_codes(job_id, draft)
            payload = self.listing_mapper.map_listing(
                draft,
                schema,
                plan,
                references,
                raw_schema,
                buyer_protection_codes,
                self.buyer_protection_required_group_service_codes.get("FHBZ"),
                main_video_id,
                intro_video_id,
            )
            issues = validate_payload(payload, schema=schema, raw_schema=raw_schema)
            self.upload_store.save_validation(job_id, issues)
            if any(issue.severity == "error" for issue in issues):
                raise PayloadValidationError(issues)
            self.upload_store.save_payload(job_id, payload)
            digest = compute_payload_sha256(payload)
            self.upload_store.save_manifest(
                PreparedPayloadManifest(
                    job_id=job_id,
                    draft_revision=draft.revision,
                    schema_hash=schema.schema_hash,
                    operations_sha256=draft.operations_sha256,
                    payload_sha256=digest,
                    prepared_at=datetime.now(UTC),
                )
            )
            latest = self.task_repository.load(job_id)
            self._save_task_state(
                latest,
                TaskState.READY_FOR_PUBLISH,
                payload_sha256=digest,
            )
            return payload
        except AssetPendingError:
            latest = self.task_repository.load(job_id)
            if latest.state is TaskState.ASSET_PREPARING and latest.last_error is not None:
                self._save_task_state(
                    latest,
                    TaskState.ASSET_PREPARING,
                    last_error=None,
                )
            raise
        except Exception as exc:
            latest = self.task_repository.load(job_id)
            if latest.state is TaskState.ASSET_PREPARING:
                self._save_task_state(
                    latest,
                    TaskState.ASSET_PREPARING,
                    last_error=str(exc),
                )
            raise
        finally:
            workspace_stack.close()

    def _localize_recoverable(self, job_id, images, workspace):
        """每张图片独立落盘，后续图片失败不丢弃已下载的成果。"""
        from hashlib import sha256
        from pathlib import Path
        groups = {}
        cache_path = "images/download_cache.json"
        cache = self.artifact_store.read_json(job_id, cache_path) if self.artifact_store.exists(job_id, cache_path) else {}
        for role in ("main_images", "detail_images", "sku_images"):
            paths = []
            for url in getattr(images, role):
                local = Path(url)
                if local.is_absolute():
                    root = (self.artifact_store.root / job_id).resolve()
                    if not local.resolve().is_relative_to(root) or not local.is_file():
                        raise ValueError("人工图片必须来自当前任务的素材上传")
                    relative = str(local.resolve().relative_to(root))
                elif url in cache and self.artifact_store.exists(job_id, cache[url]):
                    relative = cache[url]
                else:
                    localized = workspace.localize(DraftImages(main_images=[url]))
                    source = workspace.root / localized.main_images[0]
                    content = source.read_bytes()
                    relative = f"images/recovered/{sha256(content).hexdigest()}{source.suffix}"
                    self.artifact_store.write_bytes(job_id, relative, content)
                    cache[url] = relative
                    self.artifact_store.write_json(job_id, cache_path, cache)
                paths.append(relative)
            groups[role] = paths
        result = DraftImages.model_validate(groups)
        self.artifact_store.write_json(job_id, "images/local_groups.json", result.model_dump(mode="json"))
        return result

    def _refresh_dynamic_schema(
        self,
        draft: ProductDraft,
        raw_schema: dict[str, object],
        schema: NormalizedSchema,
        plan: UploadPlan,
        references: dict[str, UploadedImageReference],
    ) -> tuple[dict[str, object], NormalizedSchema]:
        """用正式相册 URL 至少调用一次 getSubSchema 并收敛最终规则。"""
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
        trace: list[dict[str, object]] = [
            {
                "phase": "preflight",
                "round": 0,
                "schema_hash": schema.schema_hash,
            }
        ]
        for round_number in range(1, 4):
            candidate = self.listing_mapper.map_listing(
                draft, current_schema, plan, references, current_raw
            )
            self._assert_asset_bound(candidate, plan)
            global_values = candidate.data_body.get("global", {})
            form_values = candidate.data_body.get("formValues", {})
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
            trace.append(
                {
                    "phase": "asset_bound_final",
                    "round": round_number,
                    "before_hash": current_schema.schema_hash,
                    "after_hash": next_schema.schema_hash,
                    "reload": merged.requires_full_reload,
                }
            )
            if next_schema.schema_hash == current_schema.schema_hash:
                current_raw, current_schema = next_raw, next_schema
                break
            current_raw, current_schema = next_raw, next_schema
        else:
            self.artifact_store.write_json(
                draft.job_id,
                "schema/resolution_trace.json",
                trace,
            )
            raise PayloadValidationError(["最终动态 Schema 三轮后仍未稳定"])
        self.artifact_store.write_json(draft.job_id, "schema/final.raw.json", current_raw)
        self.artifact_store.write_json(
            draft.job_id,
            "schema/final.normalized.json",
            current_schema.model_dump(mode="json"),
        )
        self.artifact_store.write_json(
            draft.job_id,
            "schema/resolution_trace.json",
            trace,
        )
        # 保留旧产物名，供尚未迁移的只读诊断工具使用。
        self.artifact_store.write_json(draft.job_id, "schema.resolved.raw.json", current_raw)
        self.artifact_store.write_json(
            draft.job_id,
            "schema.resolved.normalized.json",
            current_schema.model_dump(mode="json"),
        )
        return current_raw, current_schema

    def _assert_asset_bound(
        self,
        candidate: PublishPayload,
        plan: UploadPlan,
    ) -> None:
        """阻止源站图片地址进入资产绑定后的最终 Schema 请求。"""
        serialized = json.dumps(
            candidate.model_dump(mode="json"),
            ensure_ascii=False,
            sort_keys=True,
        )
        leaked = [entry.source_url for entry in plan.entries if entry.source_url in serialized]
        if leaked:
            raise PayloadValidationError(["最终 getSubSchema 候选仍包含源站图片 URL"])
        image_issues = [
            issue for issue in validate_payload(candidate) if issue.code == "IMAGE_URL_INVALID"
        ]
        if image_issues:
            raise PayloadValidationError(image_issues)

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

    def _select_buyer_protection_codes(
        self,
        job_id: str,
        draft: ProductDraft,
    ) -> list[str] | None:
        """只读查询账号已开通的买家保障服务并选定要提交的服务码。"""
        loader = getattr(self.album_client, "query_pts_tags", None)
        if not callable(loader):
            return None
        query_result = loader(draft.category.category_id)
        codes = select_buyer_protection_service_codes(
            query_result,
            required_group_service_codes=self.buyer_protection_required_group_service_codes,
        )
        self.artifact_store.write_json(
            job_id,
            "buyer_protection/query_result.json",
            query_result.model_dump(mode="json", by_alias=True),
        )
        self.artifact_store.write_json(
            job_id,
            "buyer_protection/selected_service_codes.json",
            {"service_codes": codes},
        )
        return codes

    def _prepare_video(self, job_id: str, draft: ProductDraft) -> tuple[int | None, int | None]:
        """按草稿视频来源上传主图视频和介绍视频，转码未完成前阻断并等待下次重试。"""
        main_video_id = self._upload_single_video(
            job_id,
            draft.videos.main_video_url,
            draft.videos.main_video_local_path,
            "main_video.mp4",
            "video/main_video_id.json"
        )
        intro_video_id = self._upload_single_video(
            job_id,
            draft.videos.intro_video_url,
            draft.videos.intro_video_local_path,
            "intro_video.mp4",
            "video/intro_video_id.json"
        )
        return main_video_id, intro_video_id

    def _upload_single_video(
        self,
        job_id: str,
        video_url: str | None,
        video_local_path: str | None,
        filename: str,
        cache_path: str
    ) -> int | None:
        """上传单个视频并检查转码状态，使用两阶段缓存避免重复上传。"""
        if not video_url and not video_local_path:
            return None

        # 阶段1：检查缓存，如果已上传则复用video_id
        cached_data = None
        source_sha256: str | None = None
        if self.artifact_store.exists(job_id, cache_path):
            cached = self.artifact_store.read_json(job_id, cache_path)
            if not isinstance(cached, dict) or "video_id" not in cached:
                raise PayloadValidationError([f"{cache_path} 结构不合法"])
            cached_data = cached
            video_id = int(cached["video_id"])
            cached_sha256 = cached.get("source_sha256")
            if isinstance(cached_sha256, str):
                source_sha256 = cached_sha256
        else:
            # 首次上传视频
            upload_video = getattr(self.album_client, "upload_video", None)
            if not callable(upload_video):
                raise PayloadValidationError(["1688 客户端未配置视频上传能力"])
            if video_url:
                video_id = upload_video(filename, file_url=video_url)
            else:
                if self.input_resolver is None:
                    raise PayloadValidationError(["本地视频输入根目录尚未配置"])
                assert video_local_path is not None
                path = self.input_resolver.resolve_file(
                    str(Path(job_id) / video_local_path)
                )
                file_data, _ = read_local_video(path)
                source_sha256 = hashlib.sha256(file_data).hexdigest()
                reusable = self.upload_store.load_video_reference(
                    self.video_cache_scope,
                    source_sha256,
                )
                if reusable is not None:
                    get_video = getattr(self.album_client, "get_video", None)
                    if not callable(get_video):
                        raise PayloadValidationError(["1688 客户端未配置视频查询能力"])
                    reusable_result = get_video(reusable.video_id)
                    if reusable_result.is_ready:
                        self.artifact_store.write_json(
                            job_id,
                            cache_path,
                            {
                                "video_id": reusable.video_id,
                                "status": "ready",
                                "source_sha256": source_sha256,
                                "reused_from_task_id": reusable.source_task_id,
                            },
                        )
                        return reusable.video_id
                video_id = upload_video(path.name, file_data=file_data)

            # 上传成功后立即缓存，状态为uploading
            from datetime import datetime, UTC
            cached_data = {
                "video_id": video_id,
                "status": "uploading",
                "uploaded_at": datetime.now(UTC).isoformat(),
            }
            if source_sha256 is not None:
                cached_data["source_sha256"] = source_sha256
            self.artifact_store.write_json(job_id, cache_path, cached_data)

        # 阶段2：查询转码状态
        get_video = getattr(self.album_client, "get_video", None)
        if not callable(get_video):
            raise PayloadValidationError(["1688 客户端未配置视频查询能力"])

        try:
            result = get_video(video_id)
            if not result.is_ready:
                # 更新状态为transcoding
                if cached_data:
                    cached_data["status"] = "transcoding"
                    self.artifact_store.write_json(job_id, cache_path, cached_data)
                raise AssetPendingError(
                    f"视频 {filename} 正在转码",
                    retry_after_seconds=10,
                )

            # 转码完成，更新状态为ready
            if cached_data:
                cached_data["status"] = "ready"
                self.artifact_store.write_json(job_id, cache_path, cached_data)
            if source_sha256 is not None:
                self.upload_store.save_video_reference(
                    self.video_cache_scope,
                    UploadedVideoReference(
                        source_sha256=source_sha256,
                        video_id=video_id,
                        source_task_id=job_id,
                        video_name=filename,
                    ),
                )
            return video_id
        except Exception as e:
            # API查询失败，但video_id已缓存，提示用户稍后重试
            if "1688 接口失败" in str(e) or "未知错误" in str(e):
                raise PayloadValidationError([f"视频 {filename} 转码状态查询失败，请稍后重试 prepare-payload（video_id: {video_id}）"])
            raise

    def get_payload(self, job_id: str) -> PublishPayload:
        """读取已经生成的最终发布参数，不触发上传或发布操作。"""
        self.task_repository.load(job_id)
        return self.upload_store.load_payload(job_id)

    def get_validation(self, job_id: str) -> list[PayloadValidationIssue]:
        """读取最近一次最终参数校验结果。"""
        self.task_repository.load(job_id)
        return self.upload_store.load_validation(job_id)

    def _save_task_state(
        self,
        task: ListingTask,
        target: TaskState,
        *,
        payload_sha256: str | None = None,
        last_error: str | None = None,
    ) -> ListingTask:
        """以新状态机和 revision 原子保存资产准备进度。"""
        target_state = transition_task_state(task.state, target) if task.state != target else target
        return self.task_repository.save(
            task.model_copy(
                update={
                    "state": target_state,
                    "active_payload_sha256": payload_sha256
                    if payload_sha256 is not None
                    else task.active_payload_sha256,
                    "last_error": last_error,
                }
            ),
            expected_revision=task.revision,
        )
