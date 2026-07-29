"""原子保存每个任务的图片上传计划、相册图片引用和最终发布参数。"""

from pathlib import Path

from auto_listing.domain.payload import (
    PayloadValidationIssue,
    PreparedPayloadManifest,
    PublishPayload,
    UploadPlan,
    UploadedImageReference,
)
from auto_listing.storage.artifact_store import ArtifactStore


class UploadStore:
    """封装图片与 Payload 产物的固定文件名和 Pydantic 序列化。"""

    def __init__(self, root: Path) -> None:
        """初始化复用 ArtifactStore 的安全路径和原子写入能力。"""
        self.artifacts = ArtifactStore(root)

    def save_plan(self, plan: UploadPlan) -> None:
        """将图片上传计划写入对应任务的固定 JSON 文件。"""
        self.artifacts.write_json(
            plan.job_id,
            "image_upload_plan.json",
            plan.model_dump(mode="json"),
        )

    def load_plan(self, job_id: str) -> UploadPlan:
        """读取并校验指定任务当前图片上传计划。"""
        return UploadPlan.model_validate(self.artifacts.read_json(job_id, "image_upload_plan.json"))

    def save_references(self, job_id: str, references: dict[str, UploadedImageReference]) -> None:
        """保存以 SHA-256 为键的已上传相册图片引用。"""
        self.artifacts.write_json(
            job_id,
            "image_uploads.json",
            {key: value.model_dump(mode="json") for key, value in references.items()},
        )

    def load_references(self, job_id: str) -> dict[str, UploadedImageReference]:
        """读取已上传相册引用；产物不存在时返回空缓存。"""
        if not self.artifacts.exists(job_id, "image_uploads.json"):
            return {}
        value = self.artifacts.read_json(job_id, "image_uploads.json")
        if not isinstance(value, dict):
            raise ValueError("图片上传引用文件必须是对象")
        return {key: UploadedImageReference.model_validate(item) for key, item in value.items()}

    def save_payload(self, job_id: str, payload: PublishPayload) -> None:
        """保存不含凭证和签名的最终发布参数文件。"""
        self.artifacts.write_json(
            job_id,
            "publish_payload.json",
            payload.model_dump(mode="json"),
        )

    def load_payload(self, job_id: str) -> PublishPayload:
        """读取并校验指定任务已经生成的发布参数文件。"""
        return PublishPayload.model_validate(
            self.artifacts.read_json(job_id, "publish_payload.json")
        )

    def save_manifest(self, manifest: PreparedPayloadManifest) -> None:
        """保存绑定草稿、最终 Schema、运营配置和 Payload 的清单。"""
        self.artifacts.write_json(
            manifest.job_id,
            "publish_manifest.json",
            manifest.model_dump(mode="json"),
        )

    def load_manifest(self, job_id: str) -> PreparedPayloadManifest:
        """读取并严格校验指定任务的发布清单。"""
        return PreparedPayloadManifest.model_validate(
            self.artifacts.read_json(job_id, "publish_manifest.json")
        )

    def save_validation(self, job_id: str, issues: list[PayloadValidationIssue]) -> None:
        """保存最后一次 Payload 校验的全部结构化问题。"""
        self.artifacts.write_json(
            job_id,
            "validation.json",
            [issue.model_dump(mode="json") for issue in issues],
        )

    def load_validation(self, job_id: str) -> list[PayloadValidationIssue]:
        """读取最近一次最终校验结果，不存在时返回空问题列表。"""
        if not self.artifacts.exists(job_id, "validation.json"):
            return []
        value = self.artifacts.read_json(job_id, "validation.json")
        if not isinstance(value, list):
            raise ValueError("最终校验文件必须是数组")
        return [PayloadValidationIssue.model_validate(item) for item in value]
