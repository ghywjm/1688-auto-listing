"""同行属性标准化边界测试。"""

from auto_listing.services.peer_attribute_normalizer import PeerAttributeNormalizer


def test_normalizer_handles_wrapper_and_json_string():
    """验证 wrapper 和 JSON 字符串输入都能解析。"""
    raw = '{"data": [{"offer_id": "p1", "attributes": [{"name": "材质", "value": "纯棉/涤纶"}]}]}'

    evidence = PeerAttributeNormalizer().normalize(raw)

    assert evidence.peer_count == 1
    assert [(item.property_name, item.value_text) for item in evidence.candidates] == [
        ("材质", "纯棉/涤纶"),
    ]
    assert evidence.candidates[0].source_peer_ids == ["peer_01"]


def test_normalizer_dedupes_within_peer_but_keeps_cross_peer_occurrence():
    """验证同行内去重、同行间计数和统计摘要。"""
    raw = {
        "items": [
            {
                "peer_id": "p1",
                "attributes": [
                    {"name": "材质", "value": "纯棉"},
                    {"name": "材质", "value": "纯棉"},
                ],
            },
            {"peer_id": "p2", "attrs": {"材质": "纯棉"}},
            {"peer_id": "p3", "attrs": {"材质": "涤纶"}},
        ]
    }

    evidence = PeerAttributeNormalizer().normalize(raw)
    cotton = next(item for item in evidence.candidates if item.value_text == "纯棉")

    assert cotton.occurrence_count == 2
    assert cotton.attribute_row_count == 2
    assert cotton.source_peer_ids == ["p1", "p2"]
    stat = evidence.statistics[0]
    assert stat.coverage == 1
    assert stat.missing_count == 0
    assert stat.distinct_count == 2
    assert stat.top_value == "纯棉"
    assert stat.value_counts == {"涤纶": 1, "纯棉": 2}


def test_normal_attributes_are_not_deleted_by_commercial_keywords():
    """附件要求只有结构边界截断；价格数字、正常包装和产地不能误删。"""
    raw = {
        "offer_id": "p1",
        "attributes": [
            {"name": "材质", "value": "304不锈钢"},
            {"name": "价格", "value": "9.90"},
            {"name": "颜色", "value": "黑色"},
            {"name": "包装方式", "value": "彩盒"},
            {"name": "产地", "value": "义乌"},
        ],
    }

    evidence = PeerAttributeNormalizer().normalize(raw)

    assert {(item.property_name, item.value_text) for item in evidence.candidates} == {
        ("材质", "304不锈钢"), ("价格", "9.90"), ("颜色", "黑色"),
        ("包装方式", "彩盒"), ("产地", "义乌"),
    }


def test_direct_attribute_fields_are_supported_and_placeholders_removed():
    """验证直接属性字段兼容和占位值过滤。"""
    raw = {
        "peer_id": "p1",
        "title": "同行商品",
        "材质": "塑料",
        "品牌": "暂无",
        "颜色": "红色, 蓝色",
    }

    evidence = PeerAttributeNormalizer().normalize(raw)

    assert {(item.property_name, item.value_text) for item in evidence.candidates} == {
        ("材质", "塑料"),
        ("颜色", "红色"),
        ("颜色", "蓝色"),
    }
