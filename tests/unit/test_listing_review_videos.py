"""验证飞书任务视频从不可变输入快照进入商品资料。"""

from pathlib import Path

import pytest

from auto_listing.domain.agent_session import ListingExecutionInput, PublishPolicy
from auto_listing.domain.draft import DraftCategory, DraftPricing, create_product_draft
from auto_listing.domain.task_input import TaskInputFile, build_task_input_snapshot_v2
from auto_listing.services.listing_review_service import ListingReviewService
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.draft_store import DraftStore
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository


@pytest.fixture
def video_review(tmp_path):
    """建立带有主图视频和详情视频快照的审核服务。"""
    tasks = SQLiteTaskRepository(tmp_path / "tasks.db")
    tasks.create("video-task", auto_publish=False)
    input_dir = tmp_path / "inputs"
    snapshot = build_task_input_snapshot_v2(
        task_id="video-task",
        execution_input=ListingExecutionInput(
            product_name="测试商品",
            product_code="TEST",
            category_intent="玩具",
            pricing_intent="quantity",
            publish_policy=PublishPolicy.CONFIRM_BEFORE_PUBLISH,
        ),
        files=[
            TaskInputFile(
                slot=slot,
                relative_path=f"videos/{name}.mp4",
                original_name=f"{name}.mp4",
                media_type="video/mp4",
                size_bytes=12,
                sha256="a" * 64,
            )
            for slot, name in (("main_video", "main"), ("intro_video", "intro"))
        ],
    )
    snapshot_dir = input_dir / "video-task"
    snapshot_dir.mkdir(parents=True)
    (snapshot_dir / "input_snapshot.v2.json").write_text(
        snapshot.model_dump_json(), encoding="utf-8"
    )
    return ListingReviewService(
        tasks,
        DraftStore(tmp_path / "drafts"),
        ArtifactStore(tmp_path / "artifacts"),
        input_dir=input_dir,
    )


def test_capture_imports_both_videos_from_committed_snapshot(video_review):
    """审核首次采集从已提交快照导入两个视频槽位。"""
    video_review.capture({"task_id": "video-task"}, force=True)

    review = video_review.get("video-task")
    assert review.product.videos.main_video_local_path == "videos/main.mp4"
    assert review.product.videos.intro_video_local_path == "videos/intro.mp4"
    assert review.product.videos.main_video_url is None
    assert review.product.videos.intro_video_url is None


@pytest.mark.parametrize("serialized", [False, True])
@pytest.mark.parametrize("pricing_mode", ["quantity", "specification"])
def test_capture_existing_draft_keeps_pricing_and_imports_videos(
    video_review, serialized, pricing_mode
):
    """存在旧草稿时保留报价模式并继续导入视频。"""
    draft = create_product_draft(
        "video-task",
        DraftCategory(category_id=1, name="玩具", scene="popular", schema_hash="a" * 64),
        pricing=DraftPricing(mode=pricing_mode),
    )

    video_review.capture(
        {
            "task_id": "video-task",
            "draft": draft.model_dump(mode="json") if serialized else draft,
        }
    )

    review = video_review._load("video-task")
    assert review.product.pricing.mode == pricing_mode
    assert review.sources["pricing"] == (
        "operations" if pricing_mode == "quantity" else "automatic"
    )
    assert review.product.videos.main_video_local_path == "videos/main.mp4"
    assert review.product.videos.intro_video_local_path == "videos/intro.mp4"


def test_automatic_capture_preserves_manually_changed_videos(video_review):
    """后续自动采集不覆盖已经人工修改的视频资料。"""
    video_review.capture({"task_id": "video-task"}, force=True)
    review = video_review.get("video-task")
    changed = {
        "main_video_url": "https://example.com/replacement.mp4",
        "intro_video_url": "https://example.com/detail.mp4",
    }
    video_review.save("video-task", review.revision, {"videos": changed})

    video_review.capture({"task_id": "video-task"}, force=True)

    result = video_review.get("video-task")
    assert result.product.videos.main_video_url == changed["main_video_url"]
    assert result.product.videos.intro_video_url == changed["intro_video_url"]
    assert result.product.videos.main_video_local_path is None
    assert result.product.videos.intro_video_local_path is None
    assert result.sources["videos"] == "manual"


def test_task_without_snapshot_keeps_video_fields_empty(video_review):
    """缺少固定输入快照时视频字段保持为空。"""
    snapshot = Path(video_review.input_dir) / "video-task" / "input_snapshot.v2.json"
    snapshot.unlink()

    video_review.capture({"task_id": "video-task"}, force=True)

    assert not any(video_review.get("video-task").product.videos.model_dump().values())
