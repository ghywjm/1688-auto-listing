"""编排具有显式确认词和持久化回执的 1688 商品正式发布。"""

from __future__ import annotations

import time
from contextlib import nullcontext
from collections.abc import Mapping
from datetime import UTC, datetime

from auto_listing.application.ports import (
    ArtifactRepository,
    DraftReaderRepository,
    PublisherGateway,
    TaskRepository,
)
from auto_listing.domain.errors import (
    AlibabaApiError,
    AutoListingError,
    PublishPreconditionError,
    PublishRejectedError,
    PublishUnknownError,
)
from auto_listing.domain.payload import (
    PreparedPayloadManifest,
    PublishPayload,
    compute_payload_sha256,
)
from auto_listing.domain.marketplace import NormalizedSchema
from auto_listing.domain.operations import EffectiveOperationsProfile
from auto_listing.domain.task import TaskState, transition_task_state


class PublishWorkflow:
    """确保发布前确认、发布中保留意图、发布后保存可恢复结果。"""

    def __init__(
        self,
        task_repository: TaskRepository,
        draft_reader: DraftReaderRepository,
        artifacts: ArtifactRepository,
        publisher: PublisherGateway,
        custom_delivery_service_code: str = "ssbxsfh",
    ) -> None:
        """保存任务、产物和可替换的远程发布客户端。"""
        self.task_repository = task_repository
        self.draft_reader = draft_reader
        self.artifacts = artifacts
        self.publisher = publisher
        self.custom_delivery_service_code = custom_delivery_service_code

    def publish(self, job_id: str, confirmation: str) -> dict[str, object]:
        """在确认词精确匹配后提交一次发布，绝不为不确定结果重试。"""
        with self._task_lock(job_id):
            self._assert_legacy_entry_allowed(job_id)
            return self._publish_manual(job_id, confirmation)

    def _publish_manual(self, job_id, confirmation):
        """按人工确认信息提交未开启自动发布的任务。"""
        task = self.task_repository.load(job_id)
        if task.auto_publish:
            raise PublishPreconditionError("任务已开启自动发布，禁止人工发布入口并发提交")
        if confirmation.strip() != f"PUBLISH-{job_id}":
            raise PublishUnknownError(f"确认词错误，应输入 PUBLISH-{job_id}")
        return self._publish_once(job_id)

    def publish_automatically(self, job_id: str) -> dict[str, object]:
        """根据已持久化的任务策略发布，不伪造人工确认词。"""
        with self._task_lock(job_id):
            self._assert_legacy_entry_allowed(job_id)
            task = self.task_repository.load(job_id)
            if not task.auto_publish:
                raise PublishPreconditionError("任务未开启自动发布")
            return self._publish_once(job_id)

    def _task_lock(self, job_id):
        """获取当前任务的发布互斥锁。"""
        lock = getattr(self.artifacts, "task_lock", None)
        return lock(job_id) if lock else nullcontext()

    def _assert_legacy_entry_allowed(self, job_id):
        """防止旧入口绕过商品资料审核。"""
        from auto_listing.services.listing_review_service import REVIEW_PATH

        if self.artifacts.exists(job_id, REVIEW_PATH):
            review = self.artifacts.read_json(job_id, REVIEW_PATH)
            if review.get("publish_policy") == "DRAFT_ONLY":
                raise PublishPreconditionError("本任务仅生成草稿，不能发布")
            raise PublishPreconditionError("请在商品资料审阅中确认已校验的当前版本")

    def publish_reviewed(self, job_id, expected_revision, payload_sha256):
        """在同一任务锁中验证审阅版本和参数摘要，再提交一次。"""
        from auto_listing.services.listing_review_service import REVIEW_PATH

        with self._task_lock(job_id):
            review = self.artifacts.read_json(job_id, REVIEW_PATH)
            if review.get("publish_policy") == "DRAFT_ONLY":
                raise PublishPreconditionError("本任务仅生成草稿，不能发布")
            if (
                review.get("revision") != expected_revision
                or review.get("prepared_revision") != expected_revision
                or review.get("confirmed_revision") != expected_revision
                or not payload_sha256
                or review.get("payload_sha256") != payload_sha256
            ):
                raise PublishPreconditionError("确认版本已过期，请重新保存、校验和审阅")
            existing = self._load_existing_success(job_id)
            if existing is not None:
                return existing
            _, manifest = self._load_verified_payload(job_id)
            if manifest.payload_sha256 != payload_sha256:
                raise PublishPreconditionError("发布参数已变化，请重新校验")
            return self._publish_once(job_id)

    def _publish_once(self, job_id: str) -> dict[str, object]:
        """执行一次共享发布核心，由上层入口决定授权方式。"""
        existing = self._load_existing_success(job_id)
        if existing is not None:
            return existing
        payload, manifest = self._load_verified_payload(job_id)
        if self.artifacts.exists(job_id, "publish_intent.json"):
            intent = self.artifacts.read_json(job_id, "publish_intent.json")
            if isinstance(intent, dict) and intent.get("status") in {
                "SUBMISSION_STARTED",
                "UNKNOWN",
            }:
                raise PublishUnknownError("该任务已有未确认发布意图，已拒绝自动重发")
        self._check_freight(payload)
        digest = manifest.payload_sha256
        self.artifacts.write_json(
            job_id,
            "publish_intent.json",
            {"job_id": job_id, "payload_sha256": digest, "status": "SUBMISSION_STARTED"},
        )
        self.artifacts.write_json(
            job_id,
            "publish_request.json",
            {"cat_id": payload.cat_id, "scene": payload.scene, "payload_sha256": digest},
        )
        self._save_publish_state(
            job_id,
            TaskState.PUBLISHING,
            payload_sha256=digest,
        )
        try:
            response = self.publisher.publish_product(payload)
        except AlibabaApiError as exc:
            rejection = {
                "job_id": job_id,
                "payload_sha256": digest,
                "status": "REJECTED",
                "reason": type(exc).__name__,
                "message": str(exc),
            }
            self.artifacts.write_json(job_id, "publish_intent.json", rejection)
            self.artifacts.write_json(job_id, "publish_rejected.json", rejection)
            self._save_publish_state(
                job_id,
                TaskState.PUBLISH_REJECTED,
                payload_sha256=digest,
                last_error=str(exc),
            )
            raise PublishRejectedError(f"1688 已明确拒绝发布，修正后可重试：{exc}") from exc
        except Exception as exc:
            self._record_unknown(job_id, digest, type(exc).__name__, str(exc))
            raise PublishUnknownError(
                f"发布请求结果不确定，已保存意图且禁止自动重发：{exc}"
            ) from exc
        item_id = response.get("itemId")
        if item_id in (None, ""):
            self.artifacts.write_json(job_id, "publish_response.json", response)
            self._record_unknown(
                job_id,
                digest,
                "MissingItemId",
                "发布响应缺少 itemId",
            )
            raise PublishUnknownError("发布响应缺少 itemId，已停止自动重发")
        result = {
            "item_id": str(item_id),
            "offer_status": response.get("offerStatus"),
            "quality_score": response.get("qualityScore"),
            "product_url": f"https://detail.1688.com/offer/{item_id}.html",
        }
        self.artifacts.write_json(job_id, "publish_response.json", response)
        self.artifacts.write_json(job_id, "publish_result.json", result)
        self.artifacts.write_json(
            job_id,
            "publish_intent.json",
            {
                "job_id": job_id,
                "payload_sha256": digest,
                "status": "PUBLISHED",
                "item_id": str(item_id),
            },
        )
        self._save_publish_state(
            job_id,
            TaskState.PUBLISHED,
            payload_sha256=digest,
            published_item_id=str(item_id),
        )
        self._attach_intro_video(job_id, str(item_id))
        self._attach_customization(job_id, str(item_id))
        self._align_custom_delivery_service(job_id, str(item_id))
        return result

    def reconcile(self, job_id: str) -> dict[str, object] | None:
        """核对重启后的发布中任务，只依据已落盘事实恢复或转未知。"""
        task = self.task_repository.load(job_id)
        existing = self._load_existing_success(job_id)
        if existing is not None:
            return existing
        if task.state is not TaskState.PUBLISHING:
            raise PublishPreconditionError("只能核对 PUBLISHING 状态的任务")
        digest = task.active_payload_sha256 or ""
        intent: object = None
        if self.artifacts.exists(job_id, "publish_intent.json"):
            intent = self.artifacts.read_json(job_id, "publish_intent.json")
        if isinstance(intent, dict):
            digest = str(intent.get("payload_sha256") or digest)
            item_id = intent.get("item_id")
            if intent.get("status") == "PUBLISHED" and item_id not in (None, ""):
                if self.artifacts.exists(job_id, "publish_result.json"):
                    result = self.artifacts.read_json(job_id, "publish_result.json")
                    if (
                        isinstance(result, dict)
                        and str(result.get("item_id")) == str(item_id)
                        and digest
                    ):
                        self._save_publish_state(
                            job_id,
                            TaskState.PUBLISHED,
                            payload_sha256=digest,
                            published_item_id=str(item_id),
                        )
                        self._attach_intro_video(job_id, str(item_id))
                        self._attach_customization(job_id, str(item_id))
                        self._align_custom_delivery_service(job_id, str(item_id))
                        return result
        message = "服务重启后无法确认已开始的发布请求结果"
        self._record_unknown(
            job_id,
            digest,
            "PublishRecoveryUnknown",
            message,
        )
        return None

    def _load_existing_success(self, job_id: str) -> dict[str, object] | None:
        """已成功发布时返回本地回执，保证重复调用不会再次触发远程写入。"""
        task = self.task_repository.load(job_id)
        if task.state is not TaskState.PUBLISHED:
            return None
        if not self.artifacts.exists(job_id, "publish_result.json"):
            raise PublishPreconditionError("已发布任务缺少 publish_result.json")
        result = self.artifacts.read_json(job_id, "publish_result.json")
        if not isinstance(result, dict) or result.get("item_id") in (None, ""):
            raise PublishPreconditionError("已发布任务的本地发布回执不合法")
        return result

    def _check_freight(self, payload: PublishPayload) -> None:
        """已审核的参数可能隔天才发布，提交意图落盘前再核对最终运费选择。"""
        values = payload.data_body.get("formValues")
        if not isinstance(values, Mapping) or not isinstance(values.get("freight"), Mapping):
            return
        freight = values["freight"]
        selected = freight.get("freightId")
        if selected in (None, ""):
            if freight.get("freightType") == "T":
                raise PublishPreconditionError("请先选择本店运费模板，再重新准备发布参数")
            return
        address = values.get("cbuSendAddress")
        address_id = address.get("value") if isinstance(address, Mapping) else None
        if not str(address_id).isdigit() or int(address_id) <= 0:
            raise PublishPreconditionError("请先选择发货地址，再重新准备发布参数")
        try:
            templates = self.publisher.get_freight_templates(payload.cat_id, int(address_id))
        except AutoListingError as exc:
            raise PublishPreconditionError("本店运费模板查询失败，尚未提交发布，请稍后重试") from exc
        if not any(str(item.get("id")) == str(selected) for item in templates):
            raise PublishPreconditionError(
                f"运费模板 ID {selected} 不适用于本店当前类目和发货地址，请重新选择并准备发布参数"
            )

    def _record_unknown(
        self,
        job_id: str,
        digest: str,
        reason: str,
        message: str,
    ) -> None:
        """保存未知发布结果，并阻止任何普通自动重试。"""
        self.artifacts.write_json(
            job_id,
            "publish_intent.json",
            {
                "job_id": job_id,
                "payload_sha256": digest,
                "status": "UNKNOWN",
            },
        )
        self.artifacts.write_json(
            job_id,
            "publish_unknown.json",
            {"reason": reason, "message": message},
        )
        self._save_publish_state(
            job_id,
            TaskState.PUBLISH_UNKNOWN,
            payload_sha256=digest,
            last_error=message,
        )

    def _save_publish_state(
        self,
        job_id: str,
        target: TaskState,
        *,
        payload_sha256: str,
        last_error: str | None = None,
        published_item_id: str | None = None,
    ) -> None:
        """用 revision CAS 推进顶层状态并同步发布分支和摘要字段。"""
        current = self.task_repository.load(job_id)
        updated = current.model_copy(
            update={
                "state": transition_task_state(current.state, target),
                "active_payload_sha256": payload_sha256,
                "published_item_id": published_item_id,
                "last_error": last_error,
            }
        )
        self.task_repository.save(updated, expected_revision=current.revision)

    def _load_verified_payload(
        self,
        job_id: str,
    ) -> tuple[PublishPayload, PreparedPayloadManifest]:
        """验证任务状态、当前草稿和发布清单均指向同一不可变版本。"""
        task = self.task_repository.load(job_id)
        if task.state is not TaskState.READY_FOR_PUBLISH:
            raise PublishPreconditionError("任务必须处于 READY_FOR_PUBLISH 状态才能正式发布")
        draft = self.draft_reader.load(job_id)
        if not draft.confirmed:
            raise PublishPreconditionError("当前商品草稿尚未确认，禁止正式发布")
        if not self.artifacts.exists(job_id, "publish_manifest.json"):
            raise PublishPreconditionError("缺少 publish_manifest.json，请重新准备发布参数")
        try:
            payload = PublishPayload.model_validate(
                self.artifacts.read_json(job_id, "publish_payload.json")
            )
            manifest = PreparedPayloadManifest.model_validate(
                self.artifacts.read_json(job_id, "publish_manifest.json")
            )
        except (OSError, ValueError) as exc:
            raise PublishPreconditionError(f"发布参数或清单不合法：{exc}") from exc
        if manifest.job_id != job_id:
            raise PublishPreconditionError("发布清单 job_id 与当前任务不一致")
        if manifest.draft_revision != draft.revision:
            raise PublishPreconditionError("发布清单 draft revision 已过期，请重新准备发布参数")
        if manifest.operations_sha256 != draft.operations_sha256:
            raise PublishPreconditionError("发布清单运营配置摘要已过期，请重新准备发布参数")
        if self.artifacts.exists(job_id, "schema/final.normalized.json"):
            final_schema = NormalizedSchema.model_validate(
                self.artifacts.read_json(job_id, "schema/final.normalized.json")
            )
            current_schema_hash = final_schema.schema_hash
        else:
            current_schema_hash = draft.category.schema_hash
        if manifest.schema_hash != current_schema_hash:
            raise PublishPreconditionError("发布清单最终 Schema hash 已过期，请重新准备发布参数")
        if draft.operations_sha256:
            if not self.artifacts.exists(job_id, "operations/effective_profile.v1.json"):
                raise PublishPreconditionError("缺少已锁定运营配置快照，请重新组装草稿")
            profile = EffectiveOperationsProfile.model_validate(
                self.artifacts.read_json(
                    job_id,
                    "operations/effective_profile.v1.json",
                )
            )
            if profile.source_sha256 != manifest.operations_sha256:
                raise PublishPreconditionError("运营配置快照摘要与发布清单不一致")
            if not self.artifacts.exists(job_id, "operations/source_sha256.json"):
                raise PublishPreconditionError("缺少运营配置源文件摘要")
            source = self.artifacts.read_json(job_id, "operations/source_sha256.json")
            if not isinstance(source, dict) or source.get("sha256") != manifest.operations_sha256:
                raise PublishPreconditionError("运营配置源文件摘要与发布清单不一致")
        if compute_payload_sha256(payload) != manifest.payload_sha256:
            raise PublishPreconditionError("发布参数 SHA 与发布清单不一致，请重新准备发布参数")
        return payload, manifest

    def _attach_intro_video(self, job_id: str, item_id: str) -> None:
        """把已缓存的介绍视频关联到商品详情视频位，失败仅记录不影响发布结果。"""
        cache_path = "video/intro_video_id.json"
        if not self.artifacts.exists(job_id, cache_path):
            return
        marker_path = "video/intro_video_attach.json"
        if self.artifacts.exists(job_id, marker_path):
            marker = self.artifacts.read_json(job_id, marker_path)
            if isinstance(marker, dict) and marker.get("product_id") == item_id:
                return
        cached = self.artifacts.read_json(job_id, cache_path)
        if not isinstance(cached, dict) or "video_id" not in cached:
            return
        video_id = int(cached["video_id"])
        time.sleep(5)
        try:
            success = self.publisher.attach_video(item_id, video_id, "detailVideo")
        except Exception as exc:
            self.artifacts.write_json(
                job_id,
                "video/intro_video_attach_error.json",
                {
                    "video_id": video_id,
                    "product_id": item_id,
                    "error": str(exc),
                    "failed_at": datetime.now(UTC).isoformat(),
                },
            )
            return
        if not success:
            self.artifacts.write_json(
                job_id,
                "video/intro_video_attach_error.json",
                {
                    "video_id": video_id,
                    "product_id": item_id,
                    "error": "1688 返回绑定失败（result=false）",
                    "failed_at": datetime.now(UTC).isoformat(),
                },
            )
            return
        self.artifacts.write_json(
            job_id,
            marker_path,
            {
                "video_id": video_id,
                "product_id": item_id,
                "attached_at": datetime.now(UTC).isoformat(),
            },
        )

    def _attach_customization(self, job_id: str, item_id: str) -> None:
        """发布成功后绑定定制服务，失败只记录不影响发布结果。"""
        draft = self.draft_reader.load(job_id)
        customization = draft.customization
        if customization is None or not customization.enabled or not customization.value_ids:
            return
        marker_path = "customization/bind_result.json"
        if self.artifacts.exists(job_id, marker_path):
            marker = self.artifacts.read_json(job_id, marker_path)
            if (
                isinstance(marker, dict)
                and marker.get("product_id") == item_id
                and marker.get("value_ids") == customization.value_ids
            ):
                return
        self.artifacts.write_json(
            job_id,
            "customization/bind_intent.json",
            {
                "product_id": item_id,
                "value_ids": customization.value_ids,
                "status": "SUBMISSION_STARTED",
            },
        )
        bind_error: str | None = None
        try:
            success = self.publisher.save_custom_services([int(item_id)], customization.value_ids)
        except Exception as exc:
            success = False
            bind_error = str(exc)
        if not success:
            try:
                success = self._customization_is_bound(
                    job_id,
                    item_id,
                    customization.value_ids,
                )
            except Exception as exc:
                verification_error = str(exc)
                bind_error = (
                    f"{bind_error}; 反查失败：{verification_error}"
                    if bind_error
                    else f"反查失败：{verification_error}"
                )
        if not success:
            self.artifacts.write_json(
                job_id,
                "customization/bind_error.json",
                {
                    "product_id": item_id,
                    "value_ids": customization.value_ids,
                    "error": bind_error or "1688 返回绑定失败",
                    "failed_at": datetime.now(UTC).isoformat(),
                },
            )
            return
        self.artifacts.delete(job_id, "customization/bind_error.json")
        self.artifacts.write_json(
            job_id,
            marker_path,
            {
                "product_id": item_id,
                "value_ids": customization.value_ids,
                "status": "BOUND",
                "evidence_source": "custom.query.byCate(offerId)"
                if bind_error
                else "custom.offerV.save",
                "bound_at": datetime.now(UTC).isoformat(),
            },
        )

    def _customization_is_bound(
        self,
        job_id: str,
        item_id: str,
        expected_value_ids: list[int],
    ) -> bool:
        """通过商品定制查询确认 save 接口的未知响应是否实际生效。"""
        query = getattr(self.publisher, "query_custom_services", None)
        if not callable(query):
            return False
        category_ids: list[int] = []
        for path in (
            "schema/final.raw.json",
            "schema/preflight.raw.json",
            "schema/base.raw.json",
            "schema.raw.json",
        ):
            if not self.artifacts.exists(job_id, path):
                continue
            raw = self.artifacts.read_json(job_id, path)
            global_data = raw.get("global") if isinstance(raw, Mapping) else None
            system_param = (
                global_data.get("systemParam") if isinstance(global_data, Mapping) else None
            )
            raw_ids = system_param.get("catIds") if isinstance(system_param, Mapping) else None
            if isinstance(raw_ids, str):
                try:
                    category_ids = [int(value) for value in raw_ids.split(">")]
                except ValueError:
                    category_ids = []
            if len(category_ids) >= 3:
                break
        if len(category_ids) < 3:
            return False
        response = query(
            int(item_id),
            category_ids[-3],
            category_ids[-2],
            category_ids[-1],
        )
        result = response.get("result") if isinstance(response, Mapping) else None
        model = result.get("model") if isinstance(result, Mapping) else None
        if not isinstance(model, Mapping):
            model = response.get("model") if isinstance(response, Mapping) else None
        bound_ids = model.get("offerCustomServiceValueIds") if isinstance(model, Mapping) else None
        if not isinstance(bound_ids, list):
            return False
        normalized_bound_ids = {int(value) for value in bound_ids}
        return set(expected_value_ids).issubset(normalized_bound_ids)

    def _align_custom_delivery_service(self, job_id: str, item_id: str) -> None:
        """定制绑定后，把定制订单交期对齐到配置的现货发货服务。"""
        draft = self.draft_reader.load(job_id)
        customization = draft.customization
        if customization is None or not customization.enabled:
            return
        marker_path = "buyer_protection/custom_delivery_alignment.json"
        if self.artifacts.exists(job_id, marker_path):
            marker = self.artifacts.read_json(job_id, marker_path)
            if (
                isinstance(marker, dict)
                and marker.get("product_id") == item_id
                and marker.get("service_code") == self.custom_delivery_service_code
                and marker.get("status") == "ALIGNED"
            ):
                return
        try:
            fallback_description: Mapping[str, object] | None = None
            payload_artifact = self.artifacts.read_json(job_id, "publish_payload.json")
            data_body = (
                payload_artifact.get("data_body") if isinstance(payload_artifact, Mapping) else None
            )
            form_values = data_body.get("formValues") if isinstance(data_body, Mapping) else None
            description = (
                form_values.get("description") if isinstance(form_values, Mapping) else None
            )
            if isinstance(description, Mapping):
                fallback_description = description
            result = self.publisher.align_custom_delivery_service(
                int(item_id),
                category_id=draft.category.category_id,
                scene=draft.category.scene,
                service_code=self.custom_delivery_service_code,
                fallback_description=fallback_description,
            )
        except Exception as exc:
            self.artifacts.write_json(
                job_id,
                "buyer_protection/custom_delivery_alignment_error.json",
                {
                    "product_id": item_id,
                    "service_code": self.custom_delivery_service_code,
                    "error": str(exc),
                    "failed_at": datetime.now(UTC).isoformat(),
                },
            )
            return
        self.artifacts.write_json(
            job_id,
            marker_path,
            {
                "product_id": item_id,
                "service_code": self.custom_delivery_service_code,
                "status": "ALIGNED",
                "changed": bool(result.get("changed")),
                "before": result.get("before"),
                "after": result.get("after"),
                "description_restored": bool(result.get("description_restored")),
                "aligned_at": datetime.now(UTC).isoformat(),
            },
        )
