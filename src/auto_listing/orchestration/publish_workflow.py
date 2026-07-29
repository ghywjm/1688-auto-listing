"""编排具有人工确认和持久化回执的 1688 商品正式发布。"""

from __future__ import annotations

from typing import Protocol

from auto_listing.domain.draft import ProductDraft
from auto_listing.domain.errors import (
    AlibabaApiError,
    PublishPreconditionError,
    PublishRejectedError,
    PublishUnknownError,
)
from auto_listing.domain.payload import (
    PreparedPayloadManifest,
    PublishPayload,
    compute_payload_sha256,
)
from auto_listing.domain.states import BranchState, JobState
from auto_listing.orchestration.state_machine import transition_job_state
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.job_store import JobStore


class PublisherProtocol(Protocol):
    """声明发布编排调用新版商品发布接口的最小能力。"""

    def publish_product(self, payload: PublishPayload) -> dict[str, object]:
        """提交最终发布参数并返回已解码的官方业务结果。"""
        ...


class DraftReaderProtocol(Protocol):
    """声明发布前读取当前唯一草稿所需的最小能力。"""

    def load(self, job_id: str) -> ProductDraft:
        """读取指定任务当前草稿。"""
        ...


class PublishWorkflow:
    """确保发布前确认、发布中保留意图、发布后保存可恢复结果。"""

    def __init__(
        self,
        job_store: JobStore,
        draft_reader: DraftReaderProtocol,
        artifacts: ArtifactStore,
        publisher: PublisherProtocol,
    ) -> None:
        """保存任务、产物和可替换的远程发布客户端。"""
        self.job_store = job_store
        self.draft_reader = draft_reader
        self.artifacts = artifacts
        self.publisher = publisher

    def publish(self, job_id: str, confirmation: str) -> dict[str, object]:
        """在确认词精确匹配后提交一次发布，绝不为不确定结果重试。"""
        if confirmation.strip() != f"PUBLISH-{job_id}":
            raise PublishUnknownError(f"确认词错误，应输入 PUBLISH-{job_id}")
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
            JobState.PUBLISHING,
            BranchState.RUNNING,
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
                JobState.PUBLISH_REJECTED,
                BranchState.FAILED,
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
            JobState.PUBLISHED,
            BranchState.SUCCEEDED,
            payload_sha256=digest,
            published_item_id=str(item_id),
        )
        return result

    def _load_existing_success(self, job_id: str) -> dict[str, object] | None:
        """已成功发布时返回本地回执，保证重复调用不会再次触发远程写入。"""
        record = self.job_store.load(job_id)
        if record.state is not JobState.PUBLISHED:
            return None
        if not self.artifacts.exists(job_id, "publish_result.json"):
            raise PublishPreconditionError("已发布任务缺少 publish_result.json")
        result = self.artifacts.read_json(job_id, "publish_result.json")
        if not isinstance(result, dict) or result.get("item_id") in (None, ""):
            raise PublishPreconditionError("已发布任务的本地发布回执不合法")
        return result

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
            JobState.PUBLISH_UNKNOWN,
            BranchState.FAILED,
            payload_sha256=digest,
            last_error=message,
        )

    def _save_publish_state(
        self,
        job_id: str,
        target: JobState,
        branch_state: BranchState,
        *,
        payload_sha256: str,
        last_error: str | None = None,
        published_item_id: str | None = None,
    ) -> None:
        """用 revision CAS 推进顶层状态并同步发布分支和摘要字段。"""
        current = self.job_store.load(job_id)
        branches = {**current.branches, "publish": branch_state}
        updated = current.model_copy(
            update={
                "state": transition_job_state(current.state, target),
                "branches": branches,
                "active_payload_sha256": payload_sha256,
                "published_item_id": published_item_id,
                "last_error": last_error,
            }
        )
        self.job_store.save(updated, expected_revision=current.revision)

    def _load_verified_payload(
        self,
        job_id: str,
    ) -> tuple[PublishPayload, PreparedPayloadManifest]:
        """验证任务状态、当前草稿和发布清单均指向同一不可变版本。"""
        record = self.job_store.load(job_id)
        if record.state is not JobState.READY_FOR_PUBLISH:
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
        if manifest.schema_hash != draft.category.schema_hash:
            raise PublishPreconditionError("发布清单 Schema hash 已过期，请重新准备发布参数")
        if compute_payload_sha256(payload) != manifest.payload_sha256:
            raise PublishPreconditionError("发布参数 SHA 与发布清单不一致，请重新准备发布参数")
        return payload, manifest
