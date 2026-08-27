"""处理结果汇合失败后的可编辑部分草稿。"""

from __future__ import annotations

from auto_listing.domain.draft import ProductDraft


def apply_partial_draft_edits(
    draft: ProductDraft,
    *,
    selected_title: str,
    attributes: dict[str, str],
) -> ProductDraft:
    """把详情页人工输入写入未确认草稿，最终值交由 Schema 校验解析。"""
    if draft.confirmed:
        raise ValueError("已确认草稿不能作为部分草稿编辑")
    updated_attributes = dict(draft.attributes)
    for name, text in attributes.items():
        attribute = updated_attributes.get(name)
        if attribute is None:
            raise ValueError(f"属性不存在：{name}")
        updated_attributes[name] = attribute.model_copy(
            update={"text": text.strip() or None, "value": None}
        )
    return draft.model_copy(
        update={
            "selected_title": selected_title.strip(),
            "title_candidates": ([selected_title.strip()] if selected_title.strip() else []),
            "attributes": updated_attributes,
            "confirmed": False,
        }
    )
