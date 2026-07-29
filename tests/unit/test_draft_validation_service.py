"""验证内部草稿普通属性严格服从当前实时 Schema。"""

from auto_listing.domain.draft import DraftAttribute
from auto_listing.domain.marketplace import NormalizedSchema, SchemaOption, SchemaProperty
from auto_listing.services.draft_validation_service import validate_attribute_values


def _schema() -> NormalizedSchema:
    """创建包含必填枚举和可选文本属性的最小 Schema。"""
    return NormalizedSchema(
        category_id=1001,
        scene="popular",
        context_path="/popular",
        active_component_ids=[],
        components=[],
        item_properties=[
            SchemaProperty(
                name="p-1",
                property_id=1,
                label="材质",
                ui_type="select",
                field_type="string",
                prop_type="normal",
                required=True,
                options=[SchemaOption(value="steel", text="不锈钢")],
            ),
            SchemaProperty(
                name="p-2",
                property_id=2,
                label="用途",
                ui_type="input",
                field_type="string",
                prop_type="normal",
            ),
            SchemaProperty(
                name="p-3",
                property_id=3,
                label="功能",
                ui_type="checkbox",
                field_type="enum",
                prop_type="normal",
                options=[
                    SchemaOption(value=1, text="遮阳"),
                    SchemaOption(value=2, text="透气"),
                ],
            ),
        ],
        sale_properties=[],
        schema_hash="A" * 64,
    )


def _attribute(name: str, value: object, text: str | None) -> DraftAttribute:
    """创建测试用普通属性值。"""
    prop = next(prop for prop in _schema().item_properties if prop.name == name)
    return DraftAttribute(
        name=prop.name,
        property_id=prop.property_id,
        label=prop.label,
        ui_type=prop.ui_type,
        field_type=prop.field_type,
        required=prop.required,
        options=prop.options,
        value=value,
        text=text,
    )


def test_valid_attribute_values_have_no_issues() -> None:
    """验证合法枚举值与匹配文本可以通过当前 Schema 校验。"""
    attributes = {
        "p-1": _attribute("p-1", "steel", "不锈钢"),
        "p-2": _attribute("p-2", "保温", "保温"),
    }

    assert validate_attribute_values(attributes, _schema()) == []


def test_required_and_unknown_attributes_are_reported() -> None:
    """验证必填空值和 Schema 外字段都会形成可定位错误。"""
    attributes = {
        "p-1": _attribute("p-1", None, None),
        "p-2": _attribute("p-2", None, None),
        "p-999": DraftAttribute(
            name="p-999",
            property_id=999,
            label="未知",
            ui_type="input",
            field_type="string",
            required=False,
        ),
    }

    issues = validate_attribute_values(attributes, _schema())

    assert [(issue.code, issue.field) for issue in issues] == [
        ("ATTRIBUTE_REQUIRED", "attributes.p-1"),
        ("ATTRIBUTE_UNKNOWN", "attributes.p-999"),
    ]


def test_invalid_option_and_mismatched_text_are_reported() -> None:
    """验证枚举值与展示文本必须同时来自 Schema 同一选项。"""
    invalid_value = {"p-1": _attribute("p-1", "plastic", "塑料")}
    invalid_text = {"p-1": _attribute("p-1", "steel", "塑料")}

    value_issues = validate_attribute_values(invalid_value, _schema())
    text_issues = validate_attribute_values(invalid_text, _schema())

    assert value_issues[0].code == "ATTRIBUTE_OPTION_INVALID"
    assert text_issues[0].code == "ATTRIBUTE_TEXT_MISMATCH"


def test_checkbox_attribute_accepts_multiple_schema_values() -> None:
    """验证多选属性的逗号分隔值按每一项与实时 Schema 对应。"""
    attributes = {
        "p-1": _attribute("p-1", "steel", "不锈钢"),
        "p-3": _attribute("p-3", "1,2", "遮阳,透气"),
    }

    assert validate_attribute_values(attributes, _schema()) == []
