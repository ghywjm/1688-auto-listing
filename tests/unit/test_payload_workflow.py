"""验证相册上传、Payload 生成和任务状态推进的编排。"""

from datetime import UTC, datetime
from pathlib import Path

import httpx

from auto_listing.domain.draft import DraftCategory, DraftImages, ProductDraft
from auto_listing.domain.states import JobState
from auto_listing.orchestration.payload_workflow import PayloadWorkflow
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.job_store import JobStore
from auto_listing.storage.upload_store import UploadStore


class FakeDraftWorkflow:
    """提供一份已经人工确认且拥有主图的最小草稿。"""

    def get(self, job_id: str) -> ProductDraft:
        """返回可用于发布参数准备的内部草稿。"""
        now = datetime.now(UTC)
        return ProductDraft(
            job_id=job_id,
            category=DraftCategory(category_id=1001, name="杯子", scene="popular", schema_hash="a" * 64),
            selected_title="保温杯",
            images=DraftImages(image_urls_id=["1", "0", "0"], main_images=["https://source/main.jpg"]),
            confirmed=True,
            created_at=now,
            updated_at=now,
        )


class FakeAlbumClient:
    """模拟 1688 相册上传，避免单元测试写入真实店铺。"""

    def upload_photo(self, album_name: str, file_name: str, image_bytes: bytes) -> tuple[str, str]:
        """返回固定相册图片 ID 和发布可用 URL。"""
        return "1", "img/ibank/main.jpg"


def test_prepare_uploads_images_writes_payload_and_reaches_ready_state(tmp_path: Path) -> None:
    """验证内容确认后上传图片并生成参数，但不会调用商品发布接口。"""
    jobs = JobStore(tmp_path)
    record = jobs.create("JOB-1")
    jobs.save(record.model_copy(update={"state": JobState.DRAFT_REVIEW}), record.revision)
    artifacts = ArtifactStore(tmp_path)
    artifacts.write_json(
        "JOB-1",
        "schema.normalized.json",
        {"category_id": 1001, "scene": "popular", "context_path": "/popular", "active_component_ids": [], "components": [], "item_properties": [], "sale_properties": [], "schema_hash": "a" * 64},
    )
    workflow = PayloadWorkflow(
        jobs,
        FakeDraftWorkflow(),
        artifacts,
        UploadStore(tmp_path),
        FakeAlbumClient(),
        httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, content=b"image", headers={"content-type": "image/jpeg"}))),
        "自动上架",
    )

    payload = workflow.prepare("JOB-1")

    assert payload.data_body["formValues"]["primaryPicture"]["imageList"] == [{"url": "img/ibank/main.jpg"}]
    assert jobs.load("JOB-1").state is JobState.READY_FOR_PUBLISH
