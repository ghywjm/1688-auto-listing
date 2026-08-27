"""验证定制服务查询结果和类目路径解析。"""

from auto_listing.services.customization_service import extract_category_path, normalize_custom_query


def test_extract_category_path_from_schema_cat_ids() -> None:
    """应从 Schema 的 catIds 字符串提取三级类目。"""
    schema = {"global": {"systemParam": {"catIds": "15>1556>1031796"}}}
    assert extract_category_path(schema, 1031796) == [15, 1556, 1031796]


def test_normalize_custom_query_decodes_data_str() -> None:
    """应解析定制服务中的嵌套 dataStr JSON。"""
    raw = {
        "result": {
            "success": True,
            "model": {
                "sellerCustomService": {
                    "customServiceProps": [
                        {
                            "propId": 100571,
                            "name": "包装定制",
                            "type": "text",
                            "dataStr": ['{"id":300001,"name":"贴标"}'],
                        }
                    ]
                }
            },
        }
    }
    result = normalize_custom_query(raw, category_id=1031796, category_path=[15, 1556, 1031796])
    assert result.services[0].values[0].value_id == 300001

