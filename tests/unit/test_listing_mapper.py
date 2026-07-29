"""验证 1688 ListingMapper 与旧映射输出保持规范快照一致。"""

from datetime import UTC, datetime

from auto_listing.adapters.alibaba_listing_mapper import AlibabaListingMapper
from auto_listing.domain.draft import DraftCategory, DraftImages, ProductDraft
from auto_listing.domain.marketplace import NormalizedSchema
from auto_listing.domain.payload import (
    ImageRole,
    PublishPayload,
    UploadPlan,
    UploadPlanEntry,
    UploadedImageReference,
)
from auto_listing.services.payload_service import build_publish_payload
from auto_listing.services.payload_snapshot_service import compare_payload_snapshots


def _mapping_inputs() -> tuple[
    ProductDraft,
    NormalizedSchema,
    UploadPlan,
    dict[str, UploadedImageReference],
]:
    """构造包含一张主图的最小可映射输入。"""
    now = datetime.now(UTC)
    draft = ProductDraft(
        job_id="JOB-1",
        category=DraftCategory(
            category_id=1001,
            name="杯子",
            scene="popular",
            schema_hash="a" * 64,
        ),
        selected_title="保温杯",
        images=DraftImages(
            image_urls_id=["1", "0", "0"],
            main_images=["https://source/main.jpg"],
        ),
        confirmed=True,
        created_at=now,
        updated_at=now,
    )
    schema = NormalizedSchema(
        category_id=1001,
        scene="popular",
        context_path="/popular",
        active_component_ids=[],
        components=[],
        item_properties=[],
        sale_properties=[],
        schema_hash="a" * 64,
    )
    plan = UploadPlan(
        job_id="JOB-1",
        entries=[
            UploadPlanEntry(
                role=ImageRole.MAIN,
                position=0,
                source_url="https://source/main.jpg",
                sha256="a" * 64,
                size_bytes=1,
                media_type="image/jpeg",
            )
        ],
    )
    references = {
        "a" * 64: UploadedImageReference(
            sha256="a" * 64,
            image_id="1",
            image_url="img/ibank/main.jpg",
        )
    }
    return draft, schema, plan, references


def test_alibaba_listing_mapper_matches_legacy_payload_snapshot() -> None:
    """新端口适配器在切流前必须与现有映射生成完全相同的规范 JSON。"""
    draft, schema, plan, references = _mapping_inputs()

    legacy = build_publish_payload(draft, schema, plan, references)
    candidate = AlibabaListingMapper().map_listing(
        draft,
        schema,
        plan,
        references,
    )
    comparison = compare_payload_snapshots(legacy, candidate)

    assert comparison.matches is True
    assert comparison.differences == []
    assert comparison.primary_sha256 == comparison.candidate_sha256


def test_compare_payload_snapshots_reports_json_pointer_difference() -> None:
    """快照漂移应定位到稳定 JSON Pointer，便于影子阶段告警。"""
    primary = PublishPayload(
        cat_id=1001,
        scene="popular",
        data_body={"formValues": {"title": "旧标题"}},
    )
    candidate = primary.model_copy(update={"data_body": {"formValues": {"title": "新标题"}}})

    comparison = compare_payload_snapshots(primary, candidate)

    assert comparison.matches is False
    assert comparison.differences[0].path == "/data_body/formValues/title"
    assert comparison.differences[0].primary == "旧标题"
    assert comparison.differences[0].candidate == "新标题"
