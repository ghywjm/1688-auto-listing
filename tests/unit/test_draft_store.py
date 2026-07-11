"""验证内部商品草稿的原子存储、版本冲突和路径安全。"""

from pathlib import Path

import pytest

from auto_listing.domain.draft import DraftCategory, create_product_draft
from auto_listing.domain.errors import (
    DraftAlreadyExistsError,
    DraftNotFoundError,
    InvalidJobIdError,
    RevisionConflictError,
)
from auto_listing.storage.draft_store import DraftStore


def _draft(job_id: str = "JOB-1") -> object:
    """创建草稿存储测试使用的最小内部草稿。"""
    return create_product_draft(
        job_id,
        DraftCategory(
            category_id=1001,
            name="保温杯",
            scene="popular",
            schema_hash="A" * 64,
        ),
    )


def test_create_and_load_draft(tmp_path: Path) -> None:
    """验证草稿写入固定任务目录后可完整重新读取。"""
    store = DraftStore(tmp_path)
    created = store.create(_draft())

    loaded = store.load("JOB-1")

    assert loaded == created
    assert (tmp_path / "JOB-1" / "draft.json").is_file()


def test_create_never_overwrites_existing_draft(tmp_path: Path) -> None:
    """验证重复初始化不会覆盖已经人工修改的内部草稿。"""
    store = DraftStore(tmp_path)
    original = store.create(_draft())

    with pytest.raises(DraftAlreadyExistsError):
        store.create(original.model_copy(update={"selected_title": "人工标题"}))

    assert store.load("JOB-1").selected_title == ""


def test_save_increments_revision_and_rejects_stale_page(tmp_path: Path) -> None:
    """验证 revision 由存储层递增且旧页面保存会产生冲突。"""
    store = DraftStore(tmp_path)
    original = store.create(_draft())
    changed = original.model_copy(update={"selected_title": "人工标题"})

    saved = store.save(changed, expected_revision=0)

    assert saved.revision == 1
    assert saved.selected_title == "人工标题"
    assert saved.updated_at >= original.updated_at
    with pytest.raises(RevisionConflictError, match="实际 1"):
        store.save(original, expected_revision=0)


def test_load_reports_missing_and_unsafe_job_ids(tmp_path: Path) -> None:
    """验证缺少草稿和路径穿越任务标识会返回不同领域错误。"""
    store = DraftStore(tmp_path)

    with pytest.raises(DraftNotFoundError):
        store.load("MISSING")
    with pytest.raises(InvalidJobIdError):
        store.load("../escape")
