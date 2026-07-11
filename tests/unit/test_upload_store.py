"""验证图片上传计划、相册引用和发布参数产物的原子存储。"""

from pathlib import Path

from auto_listing.domain.payload import ImageRole, UploadPlan, UploadPlanEntry
from auto_listing.storage.upload_store import UploadStore


def test_upload_store_round_trips_upload_plan(tmp_path: Path) -> None:
    """验证上传计划写入任务目录后可完整读取。"""
    store = UploadStore(tmp_path)
    plan = UploadPlan(
        job_id="JOB-1",
        entries=[
            UploadPlanEntry(
                role=ImageRole.MAIN,
                position=0,
                source_url="https://example.com/main.jpg",
                sha256="a" * 64,
                size_bytes=10,
                media_type="image/jpeg",
            )
        ],
    )

    store.save_plan(plan)

    assert store.load_plan("JOB-1") == plan
