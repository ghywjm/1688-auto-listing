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


def test_explicit_measurement_section_does_not_drop_later_business_attributes():
    """复合件重尺行只删除自身，后续正常属性必须继续参与统计。"""
    raw = {
        "products": [
            {
                "offer_id": "p1",
                "attributes": [
                    {"name": "材质", "value": "毛呢", "order": 1},
                    {
                        "name": "商品件重尺",
                        "value": "颜色 尺码 长(cm) 宽(cm) 高(cm) 重量(g) 黑色 均码 10 10 2 100",
                        "order": 2,
                    },
                    {"name": "是否可调节", "value": "可调节", "order": 3},
                    {"name": "是否可折叠", "value": "可折叠", "order": 4},
                ],
            }
        ]
    }

    evidence = PeerAttributeNormalizer().normalize(raw)
    values = {(item.property_name, item.value_text) for item in evidence.candidates}

    assert ("商品件重尺", "颜色 尺码 长(cm) 宽(cm) 高(cm) 重量(g) 黑色 均码 10 10 2 100") not in values
    assert ("是否可调节", "可调节") in values
    assert ("是否可折叠", "可折叠") in values
    assert evidence.products[0]["cleaning_meta"]["table_boundary_detected"] is True
    assert evidence.products[0]["cleaning_meta"]["discarded_after_boundary_count"] == 0


def test_page_review_rows_are_removed_without_dropping_later_attributes():
    """商品详情页评价区不是属性，但评价后的真实属性仍必须保留。"""
    raw = {
        "products": [
            {
                "offer_id": "1085299049199",
                "attributes": [
                    {
                        "name": "商品成交趋势情况 商品图片下载 AI主图优化",
                        "value": "请将所有插件插入此位置，方便用户使用，感谢",
                        "order": 1,
                    },
                    {
                        "name": "商品评价",
                        "value": "5.0 10+条评价 好评率 100%",
                        "order": 2,
                    },
                    {
                        "name": "1件 t**7",
                        "value": "手套戴上非常舒服，内里毛茸茸的，暖和又舒适",
                        "order": 3,
                    },
                    {
                        "name": "官方验货报告",
                        "value": "1688平台通过实物验样等方式核验商品信息",
                        "order": 4,
                    },
                    {"name": "功能", "value": "触屏,保暖", "order": 5},
                    {"name": "款式", "value": "分指手套", "order": 6},
                    {"name": "面料名称", "value": "腈纶", "order": 7},
                ],
            }
        ]
    }

    evidence = PeerAttributeNormalizer().normalize(raw)
    values = {(item.property_name, item.value_text) for item in evidence.candidates}

    assert values == {
        ("功能", "触屏"),
        ("功能", "保暖"),
        ("款式", "分指手套"),
        ("面料名称", "腈纶"),
    }
    assert evidence.products[0]["cleaning_meta"]["page_noise_removed_count"] == 4
