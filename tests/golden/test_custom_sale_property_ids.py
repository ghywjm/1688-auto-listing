"""Golden tests for Custom Sale Property IDs (G-004).

NON-NEGOTIABLE: 自定义销售属性值使用稳定负 ID，并在所有引用处保持一致。

自定义值的负 ID 必须在以下位置严格一致：
1. saleProp 的 value 字段
2. skuTable 中每个 SKU 的销售属性引用
3. officialLogistics 中每个 SKU 的销售属性引用

同一个自定义销售属性值的负 ID 在整个 payload 中必须完全相同，
不能在不同位置使用不同的 ID。

BLST-004020 示例：
    颜色 (p-3216) 的自定义值：
    - 灰色: -1
    - 咖色: -2
    - 白色: -3
    - 藏青色: -4
    - 米色: -5
    - 黑色: -6

    这些 ID 在 saleProp、skuTable、officialLogistics 中保持一致。
"""

import json
from pathlib import Path


FIXTURE_DIR = Path(__file__).parent / "fixtures" / "BLST-004020"


def test_g004_custom_sale_property_negative_ids():
    """G-004: 自定义销售属性必须使用稳定的负 ID.

    验证：
    1. 自定义值使用负整数 ID
    2. custom=true 标志存在
    3. ID 在 -1 到 -999999 范围内（稳定生成）
    """
    payload_path = FIXTURE_DIR / "publish_payload.json"

    with open(payload_path, encoding="utf-8") as f:
        payload = json.load(f)

    form_values = payload["data_body"]["formValues"]
    sale_prop = form_values.get("saleProp", {})

    # BLST-004020 uses p-3216 (颜色/color) as custom property
    color_prop = sale_prop.get("p-3216", [])
    assert len(color_prop) > 0, "Must have color property values"

    custom_values = [v for v in color_prop if v.get("custom") is True]
    assert len(custom_values) > 0, "Must have custom values"

    # Verify all custom values use negative IDs
    for value in custom_values:
        value_id = value["value"]
        assert isinstance(value_id, int), f"Value ID must be integer: {value_id}"
        assert value_id < 0, f"Custom value ID must be negative: {value_id}"
        assert value_id >= -999999, f"ID should be in stable range: {value_id}"
        assert value.get("custom") is True, "Custom flag must be set"
        assert value.get("text"), "Custom value must have text"

    # Verify BLST-004020 specific IDs
    expected_ids = {-1, -2, -3, -4, -5, -6}
    actual_ids = {v["value"] for v in custom_values}
    assert actual_ids == expected_ids, \
        f"BLST-004020 color IDs must be {expected_ids}"


def test_g004_negative_ids_consistent_in_skutable():
    """G-004: 自定义 ID 在 skuTable 中必须与 saleProp 一致.

    每个 SKU 引用销售属性值时，必须使用相同的 ID。
    """
    payload_path = FIXTURE_DIR / "publish_payload.json"

    with open(payload_path, encoding="utf-8") as f:
        payload = json.load(f)

    form_values = payload["data_body"]["formValues"]

    # Get custom IDs from saleProp
    sale_prop = form_values.get("saleProp", {})
    color_values = sale_prop.get("p-3216", [])
    custom_color_ids = {v["value"] for v in color_values if v.get("custom")}

    # Get IDs used in skuTable
    sku_table = form_values.get("skuTable", [])
    if isinstance(sku_table, dict):
        sku_table = sku_table.get("valueList", [])
    assert len(sku_table) > 0, "Must have SKU table"

    sku_color_ids = set()
    for sku in sku_table:
        # SKU properties are in sku_props
        sku_props = sku.get("sku_props", [])
        for prop in sku_props:
            # Check both 'name' and 'prop' fields for property name
            prop_name = prop.get("name") or prop.get("prop")
            if prop_name == "p-3216":
                color_id = prop.get("value")
                if color_id is not None:
                    sku_color_ids.add(color_id)

    # Verify consistency
    assert sku_color_ids <= custom_color_ids, \
        "All SKU color IDs must be defined in saleProp"

    # Verify all IDs are used
    assert sku_color_ids == custom_color_ids, \
        f"All custom color values should be used in SKU table. Found: {sku_color_ids}, Expected: {custom_color_ids}"

    # Verify they are negative
    for color_id in sku_color_ids:
        assert color_id < 0, f"SKU color ID must be negative: {color_id}"


def test_g004_negative_ids_consistent_in_logistics():
    """G-004: 自定义 ID 在 officialLogistics 中必须与 saleProp 一致.

    物流信息引用销售属性时，必须使用相同的负 ID。
    """
    payload_path = FIXTURE_DIR / "publish_payload.json"

    with open(payload_path, encoding="utf-8") as f:
        payload = json.load(f)

    form_values = payload["data_body"]["formValues"]

    # Get custom IDs from saleProp
    sale_prop = form_values.get("saleProp", {})
    color_values = sale_prop.get("p-3216", [])
    custom_color_ids = {v["value"] for v in color_values if v.get("custom")}

    # officialLogistics 按 SKU 保存销售属性引用，结构与 skuTable 一致。
    logistics = form_values["officialLogistics"]
    logistics_list = logistics["skuInfo"]
    assert logistics_list, "officialLogistics.skuInfo must contain every SKU"

    logistics_color_ids = {
        prop["value"]
        for item in logistics_list
        for prop in item["sku_props"]
        if prop["name"] == "p-3216"
    }
    sku_table_color_ids = {
        prop["value"]
        for item in form_values["skuTable"]
        for prop in item["sku_props"]
        if prop["name"] == "p-3216"
    }

    # Verify consistency
    assert logistics_color_ids == custom_color_ids
    assert logistics_color_ids == sku_table_color_ids

    # Verify they are negative
    for color_id in logistics_color_ids:
        assert color_id < 0, f"Logistics color ID must be negative: {color_id}"


def test_g004_no_duplicate_negative_ids_for_different_values():
    """G-004: 不同的自定义值不能共享同一个负 ID.

    每个自定义值必须有唯一的负 ID。
    """
    payload_path = FIXTURE_DIR / "publish_payload.json"

    with open(payload_path, encoding="utf-8") as f:
        payload = json.load(f)

    form_values = payload["data_body"]["formValues"]
    sale_prop = form_values.get("saleProp", {})

    # Check all custom sale properties
    for prop_name, prop_values in sale_prop.items():
        if not isinstance(prop_values, list):
            continue

        custom_values = [v for v in prop_values if v.get("custom") is True]
        if not custom_values:
            continue

        # Build ID -> text mapping
        id_to_text = {}
        for value in custom_values:
            value_id = value["value"]
            value_text = value["text"]

            if value_id in id_to_text:
                # Same ID used for different text - ERROR
                assert id_to_text[value_id] == value_text, \
                    f"ID {value_id} used for both '{id_to_text[value_id]}' and '{value_text}'"
            else:
                id_to_text[value_id] = value_text

        # All IDs should be unique
        assert len(id_to_text) == len(custom_values), \
            f"Duplicate IDs found in {prop_name}"


def test_g004_custom_id_stability_requirement():
    """G-004: 自定义 ID 生成的稳定性要求.

    记录 ID 生成的约束：
    1. 同一个 text 在同一次生成中必须得到相同的 ID
    2. 跨 saleProp / skuTable / officialLogistics 必须一致
    3. 负 ID 应该按顺序分配（-1, -2, -3, ...）以便于调试
    """
    # This is a documentation test for ID generation requirements

    requirements = {
        "stability": "Same text → same ID within one payload generation",
        "consistency": "Same ID across saleProp, skuTable, officialLogistics",
        "range": "Negative integers, typically -1 to -999999",
        "ordering": "Sequential allocation (-1, -2, -3, ...) preferred for debugging",
        "uniqueness": "One ID per unique text value within a property",
    }

    assert set(requirements) == {
        "stability",
        "consistency",
        "range",
        "ordering",
        "uniqueness",
    }

    # Example: If we have colors ["红色", "蓝色", "绿色"]
    # They should get IDs like [-1, -2, -3]
    # Not random like [-8372, -1, -9234]

    example_generation = {
        "红色": -1,
        "蓝色": -2,
        "绿色": -3,
    }

    # Verify sequential allocation
    ids = sorted(example_generation.values(), reverse=True)
    for i, expected_id in enumerate([-1, -2, -3]):
        assert ids[i] == expected_id, "IDs should be sequential"

    # This pattern makes debugging easier when checking payloads


def test_g004_mixed_official_and_custom_values():
    """G-004: 销售属性可以同时包含官方枚举值和自定义值.

    BLST-004020 的尺码属性 (p-450) 使用官方值 28383 (均码)
    颜色属性 (p-3216) 使用自定义负 ID 值

    这两种类型可以共存。
    """
    payload_path = FIXTURE_DIR / "publish_payload.json"

    with open(payload_path, encoding="utf-8") as f:
        payload = json.load(f)

    form_values = payload["data_body"]["formValues"]
    sale_prop = form_values.get("saleProp", {})

    # p-3216 (color) has custom values
    color_prop = sale_prop.get("p-3216", [])
    has_custom_colors = any(v.get("custom") for v in color_prop)
    assert has_custom_colors, "Color should have custom values"

    # p-450 (size) has official value
    size_prop = sale_prop.get("p-450", [])
    assert len(size_prop) > 0, "Must have size values"

    # Official values have positive IDs and custom=False or missing
    for value in size_prop:
        value_id = value["value"]
        assert value_id > 0, f"Official value ID must be positive: {value_id}"
        assert value.get("custom") is not True, "Official value should not be custom"

    # Verify the specific BLST-004020 size value
    assert size_prop[0]["value"] == 28383, "BLST-004020 size is 均码 (28383)"
    assert size_prop[0]["text"] == "均码"
