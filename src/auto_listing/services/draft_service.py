"""从类目、Schema、标题和图片任务产物初始化平台无关商品草稿。"""

from __future__ import annotations

from collections.abc import Mapping

from auto_listing.domain.ai_workflows import ImageGroups, TitleResult
from auto_listing.domain.draft import (
    DraftAttribute,
    DraftCategory,
    DraftImages,
    DraftSaleProperty,
    DraftSaleValue,
    ProductDraft,
    create_product_draft,
)
from auto_listing.domain.marketplace import CategorySelection, NormalizedSchema
from auto_listing.domain.errors import WorkflowOutputError
from auto_listing.storage.artifact_store import ArtifactStore


def build_initial_draft(job_id: str, artifact_store: ArtifactStore) -> ProductDraft:
    """基于已保存事实构造一次草稿，缺少 AI 结果时保留空白等待区域。"""
    selection = CategorySelection.model_validate(
        artifact_store.read_json(job_id, "selected_category.json")
    )
    schema = NormalizedSchema.model_validate(
        artifact_store.read_json(job_id, "schema.normalized.json")
    )
    raw_attributes = artifact_store.read_yaml(job_id, "attributes.yaml")
    if not isinstance(raw_attributes, Mapping):
        raise WorkflowOutputError("属性 YAML 必须是对象")
    if raw_attributes.get("schema_hash") != schema.schema_hash:
        raise WorkflowOutputError("属性 YAML 与当前实时 Schema 版本不一致")

    title_result = _load_optional_title(job_id, artifact_store)
    image_groups = _load_optional_images(job_id, artifact_store)
    category = DraftCategory(
        category_id=selection.category_id,
        name=selection.name,
        scene=selection.scene,
        schema_hash=schema.schema_hash,
    )
    return create_product_draft(
        job_id,
        category,
        title_candidates=title_result.candidates if title_result else [],
        selected_title=title_result.candidates[0] if title_result else "",
        attributes=_build_attributes(schema, raw_attributes),
        sale_properties=_build_sale_properties(schema, raw_attributes),
        images=_build_images(image_groups),
    )


def _build_attributes(
    schema: NormalizedSchema,
    raw_draft: Mapping[object, object],
) -> dict[str, DraftAttribute]:
    """把普通属性规则和已有人工值组合为页面可编辑模型。"""
    raw_values = raw_draft.get("cat_prop", {})
    if not isinstance(raw_values, Mapping):
        raise WorkflowOutputError("attributes.yaml 的 cat_prop 必须是对象")
    result: dict[str, DraftAttribute] = {}
    for prop in schema.item_properties:
        current = raw_values.get(prop.name, {})
        current_map = current if isinstance(current, Mapping) else {}
        result[prop.name] = DraftAttribute(
            name=prop.name,
            property_id=prop.property_id,
            label=prop.label,
            ui_type=prop.ui_type,
            field_type=prop.field_type,
            required=prop.required,
            options=prop.options,
            value=current_map.get("value"),
            text=current_map.get("text"),
        )
    return result


def _build_sale_properties(
    schema: NormalizedSchema,
    raw_draft: Mapping[object, object],
) -> dict[str, DraftSaleProperty]:
    """把销售属性规则和已有选择组合为 SKU 生成前的草稿模型。"""
    raw_values = raw_draft.get("sale_prop", {})
    if not isinstance(raw_values, Mapping):
        raise WorkflowOutputError("attributes.yaml 的 sale_prop 必须是对象")
    result: dict[str, DraftSaleProperty] = {}
    for prop in schema.sale_properties:
        current = raw_values.get(prop.name, {})
        current_map = current if isinstance(current, Mapping) else {}
        values = current_map.get("values", [])
        if not isinstance(values, list):
            raise WorkflowOutputError(f"销售属性 {prop.name} 的 values 必须是数组")
        result[prop.name] = DraftSaleProperty(
            name=prop.name,
            property_id=prop.property_id,
            label=prop.label,
            required=prop.required,
            support_img=prop.support_img,
            options=prop.options,
            values=[DraftSaleValue.model_validate(value) for value in values],
        )
    return result


def _load_optional_title(
    job_id: str,
    artifact_store: ArtifactStore,
) -> TitleResult | None:
    """读取可选标题结果，远程任务未完成时返回空标记。"""
    path = "title/normalized.json"
    if not artifact_store.exists(job_id, path):
        return None
    result = TitleResult.model_validate(artifact_store.read_json(job_id, path))
    return result if result.candidates else None


def _load_optional_images(
    job_id: str,
    artifact_store: ArtifactStore,
) -> ImageGroups | None:
    """读取可选图片分组，Coze 尚未完成时返回空标记。"""
    path = "images/groups.json"
    if not artifact_store.exists(job_id, path):
        return None
    return ImageGroups.model_validate(artifact_store.read_json(job_id, path))


def _build_images(groups: ImageGroups | None) -> DraftImages:
    """把可选 Coze 图片分组转换为内部草稿图片模型。"""
    if groups is None:
        return DraftImages()
    return DraftImages(
        image_urls_id=groups.image_urls_id,
        main_images=groups.main_images,
        detail_images=groups.detail_images,
        sku_images=groups.sku_images,
    )
