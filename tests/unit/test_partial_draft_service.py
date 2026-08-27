from auto_listing.domain.draft import DraftAttribute, DraftCategory, create_product_draft
from auto_listing.services.partial_draft_service import apply_partial_draft_edits


def test_apply_partial_draft_edits_updates_title_and_attribute_text() -> None:
    draft = create_product_draft(
        "TASK-1",
        DraftCategory(category_id=1, name="类目", scene="popular", schema_hash="a" * 64),
        attributes={
            "p-1": DraftAttribute(
                name="p-1",
                property_id=1,
                label="材质",
                ui_type="select",
                field_type="string",
                required=True,
            )
        },
        confirmed=False,
    )

    updated = apply_partial_draft_edits(
        draft,
        selected_title="人工标题",
        attributes={"p-1": "棉"},
    )

    assert updated.selected_title == "人工标题"
    assert updated.attributes["p-1"].text == "棉"
    assert updated.attributes["p-1"].value is None
    assert updated.confirmed is False
