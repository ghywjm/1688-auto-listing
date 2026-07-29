"""编排具有人工确认和持久化回执的 1688 商品正式发布。"""

from __future__ import annotations

import hashlib
from typing import Protocol

from auto_listing.domain.errors import AlibabaApiError, PublishRejectedError, PublishUnknownError
from auto_listing.domain.payload import PublishPayload
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.job_store import JobStore


class PublisherProtocol(Protocol):
    """声明发布编排调用新版商品发布接口的最小能力。"""

    def publish_product(self, payload: PublishPayload) -> dict[str, object]:
        """提交最终发布参数并返回已解码的官方业务结果。"""
        ...


class PublishWorkflow:
    """确保发布前确认、发布中保留意图、发布后保存可恢复结果。"""

    def __init__(self, job_store: JobStore, artifacts: ArtifactStore, publisher: PublisherProtocol) -> None:
        """保存任务、产物和可替换的远程发布客户端。"""
        self.job_store = job_store
        self.artifacts = artifacts
        self.publisher = publisher

    def publish(self, job_id: str, confirmation: str) -> dict[str, object]:
        """在确认词精确匹配后提交一次发布，绝不为不确定结果重试。"""
        if confirmation.strip() != f"PUBLISH-{job_id}":
            raise PublishUnknownError(f"确认词错误，应输入 PUBLISH-{job_id}")
        if self.artifacts.exists(job_id, "publish_intent.json"):
            intent = self.artifacts.read_json(job_id, "publish_intent.json")
            if intent.get("status") in {"SUBMISSION_STARTED", "UNKNOWN"}:
                raise PublishUnknownError("该任务已有未确认发布意图，已拒绝自动重发")
        payload = PublishPayload.model_validate(self.artifacts.read_json(job_id, "publish_payload.json"))
        self.job_store.load(job_id)
        digest = hashlib.sha256(payload.model_dump_json().encode("utf-8")).hexdigest()
        self.artifacts.write_json(job_id, "publish_intent.json", {"job_id": job_id, "payload_sha256": digest, "status": "SUBMISSION_STARTED"})
        self.artifacts.write_json(job_id, "publish_request.json", {"cat_id": payload.cat_id, "scene": payload.scene, "payload_sha256": digest})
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
            raise PublishRejectedError(f"1688 已明确拒绝发布，修正后可重试：{exc}") from exc
        except Exception as exc:
            self.artifacts.write_json(job_id, "publish_intent.json", {
                "job_id": job_id,
                "payload_sha256": digest,
                "status": "UNKNOWN",
            })
            self.artifacts.write_json(
                job_id,
                "publish_unknown.json",
                {"reason": type(exc).__name__, "message": str(exc)},
            )
            raise PublishUnknownError(f"发布请求结果不确定，已保存意图且禁止自动重发：{exc}") from exc
        item_id = response.get("itemId")
        if item_id in (None, ""):
            self.artifacts.write_json(job_id, "publish_response.json", response)
            raise PublishUnknownError("发布响应缺少 itemId，已停止自动重发")
        result = {"item_id": str(item_id), "offer_status": response.get("offerStatus"), "quality_score": response.get("qualityScore"), "product_url": f"https://detail.1688.com/offer/{item_id}.html"}
        self.artifacts.write_json(job_id, "publish_response.json", response)
        self.artifacts.write_json(job_id, "publish_result.json", result)
        return result
