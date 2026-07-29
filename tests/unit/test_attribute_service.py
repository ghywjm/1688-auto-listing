"""验证标准化 Schema 可以生成无虚构值的属性工作流字段表。"""

import json
from pathlib import Path

from auto_listing.services.attribute_service import build_attribute_draft
from auto_listing.services.schema_service import parse_schema


FIXTURE_ROOT = Path(__file__).resolve().parents[1] / "fixtures"


def test_build_attribute_draft_contains_empty_required_fields() -> None:
    """验证属性草稿保留必填规则但不自动编造属性值。"""
    raw_schema = json.loads((FIXTURE_ROOT / "parsed_schema.json").read_text(encoding="utf-8"))
    normalized = parse_schema(raw_schema, category_id=125748004, scene="popular")

    draft = build_attribute_draft(normalized)

    material = draft["cat_prop"]["p-287"]
    assert material["label"] == "材质"
    assert material["required"] is True
    assert material["text"] == ""
    assert "value" not in material
    assert "options" not in material
    assert draft["sale_prop"]["p-1234"]["values"] == []
    assert draft["sku_table"] == []
