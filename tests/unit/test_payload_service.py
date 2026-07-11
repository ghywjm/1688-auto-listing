"""验证内部商品草稿到 1688 新版商品发布参数的映射。"""

from datetime import UTC, datetime

from auto_listing.domain.draft import (
    DraftAttribute,
    DraftCategory,
    DraftImages,
    DraftSaleProperty,
    DraftSaleValue,
    DraftSku,
    ProductDraft,
)
from auto_listing.domain.marketplace import NormalizedSchema
from auto_listing.domain.payload import ImageRole, UploadPlan, UploadPlanEntry, UploadedImageReference
from auto_listing.services.payload_service import build_publish_payload


def test_build_payload_maps_uploaded_main_detail_and_sku_images() -> None:
    """验证相册主图、详情图和 SKU 图按各自 1688 字段写入发布参数。"""
    now = datetime.now(UTC)
    draft = ProductDraft(
        job_id="JOB-1",
        category=DraftCategory(category_id=1001, name="杯子", scene="popular", schema_hash="a" * 64),
        selected_title="不锈钢保温杯",
        attributes={
            "p-1": DraftAttribute(name="p-1", property_id=1, label="材质", ui_type="select", field_type="string", required=True, value="steel", text="不锈钢")
        },
        sale_properties={
            "p-2": DraftSaleProperty(name="p-2", property_id=2, label="颜色", required=True, support_img=True, values=[DraftSaleValue(value="white", text="白色", image_url="https://source/sku.jpg")])
        },
        skus=[DraftSku(combination_key='p-2="white"', sale_values={"p-2": "white"}, price="20.00", stock=10, sku_code="CUP-W")],
        images=DraftImages(image_urls_id=["1", "1", "1"], main_images=["https://source/main.jpg"], detail_images=["https://source/detail.jpg"], sku_images=["https://source/sku.jpg"]),
        confirmed=True,
        created_at=now,
        updated_at=now,
    )
    schema = NormalizedSchema(category_id=1001, scene="popular", context_path="/popular", active_component_ids=[], components=[], item_properties=[], sale_properties=[], schema_hash="a" * 64)
    plan = UploadPlan(job_id="JOB-1", entries=[
        UploadPlanEntry(role=ImageRole.MAIN, position=0, source_url="https://source/main.jpg", sha256="a" * 64, size_bytes=1, media_type="image/jpeg"),
        UploadPlanEntry(role=ImageRole.DETAIL, position=0, source_url="https://source/detail.jpg", sha256="b" * 64, size_bytes=1, media_type="image/jpeg"),
        UploadPlanEntry(role=ImageRole.SKU, position=0, source_url="https://source/sku.jpg", sha256="c" * 64, size_bytes=1, media_type="image/jpeg"),
    ])
    references = {
        "a" * 64: UploadedImageReference(sha256="a" * 64, image_id="1", image_url="img/ibank/main.jpg"),
        "b" * 64: UploadedImageReference(sha256="b" * 64, image_id="2", image_url="img/ibank/detail.jpg"),
        "c" * 64: UploadedImageReference(sha256="c" * 64, image_id="3", image_url="img/ibank/sku.jpg"),
    }

    payload = build_publish_payload(draft, schema, plan, references)

    form_values = payload.data_body["formValues"]
    assert form_values["primaryPicture"]["imageList"] == [{"url": "img/ibank/main.jpg"}]
    assert "img/ibank/detail.jpg" in form_values["description"]["detailList"][0]["content"]
    assert form_values["saleProp"]["p-2"][0]["imgUrl"] == "img/ibank/sku.jpg"
    assert payload.data_body["global"]["systemParam"]["catId"] == 1001
