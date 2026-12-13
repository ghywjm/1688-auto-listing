"""验证重新准备资料会更新旧错误并保留其他失败项。"""

from datetime import UTC, datetime
from unittest.mock import Mock

import pytest

from auto_listing.domain.draft import DraftCategory, DraftValidationIssue
from auto_listing.domain.listing_review import ListingReview, WorkingProduct
from auto_listing.domain.marketplace import CategorySelection
from auto_listing.services.listing_review_service import ListingReviewService, REVIEW_PATH
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.draft_store import DraftStore
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository


@pytest.mark.parametrize("schema_error", [None, "新的 Schema 授权错误"])
def test_new_preparation_replaces_previous_error_with_current_result(tmp_path, schema_error):
    """新准备结果替换旧错误，同时保留图片人工处理问题。"""
    tasks = SQLiteTaskRepository(tmp_path / "tasks.db")
    tasks.create("recover", auto_publish=False)
    artifacts = ArtifactStore(tmp_path)
    category = Mock()
    raw = {
        "data": {
            "title": {
                "type": "title",
                "fields": {"uiType": "input", "label": "标题", "required": True},
            }
        },
        "hierarchy": {"root": "title", "structure": {"title": []}},
    }
    category.get_schema_for_category.return_value = (
        CategorySelection(category_id=1001, name="测试类目", scene="popular"),
        raw,
    )
    category.get_sub_schema.return_value = {"data": {}}
    if schema_error:
        category.get_schema_for_category.side_effect = RuntimeError(schema_error)
    service = ListingReviewService(tasks, DraftStore(tmp_path), artifacts, category)
    now = datetime.now(UTC)
    review = ListingReview(
        task_id="recover",
        collection_complete=True,
        product=WorkingProduct(
            job_id="recover",
            category=DraftCategory(
                category_id=1001, name="测试类目", scene="popular", schema_hash="old"
            ),
            created_at=now,
            updated_at=now,
        ),
        failures={"preparation": "旧的 HTTP 401", "images": "图片待人工处理"},
        issues=[
            DraftValidationIssue(
                code="PREPARATION_FAILED", field="preparation", message="旧的 HTTP 401"
            )
        ],
    )
    artifacts.write_json("recover", REVIEW_PATH, review.model_dump(mode="json"))

    result = service.assemble("recover", review.revision)

    assert result.failures.get("preparation") == schema_error
    assert result.failures["images"] == "图片待人工处理"
    assert all("旧的 HTTP 401" not in issue.message for issue in result.issues)
    if schema_error:
        assert [issue.message for issue in result.issues] == [schema_error]
    else:
        assert any(issue.field == "selected_title" for issue in result.issues)
