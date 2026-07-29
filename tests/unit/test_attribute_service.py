"""验证标准化 Schema 可以生成无虚构值的人工属性草稿。"""

import json
from pathlib import Path

import yaml

from auto_listing.services.attribute_service import (
    build_attribute_draft,
    dump_attribute_draft,
)
from auto_listing.services.schema_service import parse_schema


FIXTURE_ROOT = Path(__file__).resolve().parents[1] / "fixtures"


def test_build_attribute_draft_contains_empty_required_fields() -> None:
    """验证属性草稿保留必填规则但不自动编造属性值。"""
    raw_schema = json.loads(
        (FIXTURE_ROOT / "parsed_schema.json").read_text(encoding="utf-8")
    )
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


def test_dump_attribute_draft_has_chinese_header_and_valid_yaml() -> None:
    """验证属性草稿 YAML 含中文来源说明且可以被安全重新读取。"""
    raw_schema = json.loads(
        (FIXTURE_ROOT / "parsed_schema.json").read_text(encoding="utf-8")
    )
    normalized = parse_schema(raw_schema, category_id=125748004, scene="popular")
    draft = build_attribute_draft(normalized)

    text = dump_attribute_draft(draft)

    assert text.startswith("# 本文件根据实时 1688 Schema 生成")
    assert "自动反查并写入官方 value" in text
    assert yaml.safe_load(text)["schema_hash"] == normalized.schema_hash
