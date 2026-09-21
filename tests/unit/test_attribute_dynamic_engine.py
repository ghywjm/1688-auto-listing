"""验证动态 Schema 收敛以及定时开售字段缺失时的阻断行为。"""

from copy import deepcopy
from tests.unit.test_phase3_form_and_graph import schema, facts
from auto_listing.services.peer_attribute_normalizer import PeerAttributeNormalizer


def test_reload_requires_another_subschema_and_null_echo_keeps_values():
    from auto_listing.services.attribute_dynamic_engine import AttributeDynamicEngine
    class Category:
        def __init__(self):
            self.calls = []
            self.gateway = self
        def get_sub_schema(self, category_id, scene, body):
            self.calls.append(deepcopy(body))
            return {"reload": True} if len(self.calls) == 1 else {"data": {}}
        def get_schema(self, *args):
            return schema()
    category = Category()
    peers = PeerAttributeNormalizer().normalize({"products": [{"attributes": {"材质": "棉"}}]})
    result = AttributeDynamicEngine(category).resolve(schema(), 3, "popular", "类目", facts(), peers.candidates)
    assert result["is_converged"] is True
    assert len(category.calls) == 2
    assert category.calls[1]["data"]["catProp"]["p-2176"]["text"] == "物岛"
    assert result["rounds"][0]["reload"] is True


def test_missing_required_field_does_not_become_publishable_when_hash_stable():
    from auto_listing.services.attribute_dynamic_engine import AttributeDynamicEngine
    class Category:
        def get_sub_schema(self, *args):
            return {"data": {}}
    result = AttributeDynamicEngine(Category(), max_iterations=2).resolve(schema(), 3, "popular", "类目", facts(), [])
    assert result["is_converged"] is False
    assert "p-10" in result["unresolved_fields"]


def test_scheduled_sale_without_time_fields_uses_enum_contract():
    """平台只返回定时开售选项时按已验证的 value=2 契约收敛。"""
    from auto_listing.services.attribute_dynamic_engine import AttributeDynamicEngine

    raw = schema()
    raw["hierarchy"]["structure"]["root"].append("upshelfTime")
    raw["data"]["upshelfTime"] = {
        "fields": {
            "uiType": "cbushelftime",
            "required": True,
            "dataSource": [
                {"value": 1, "text": "立即上架"},
                {"value": 2, "text": "定时开售"},
            ],
            "value": {"value": 2, "extValue": None, "subText": None},
        }
    }

    class Category:
        """返回空增量，模拟实时接口没有声明时间格式。"""

        def get_sub_schema(self, *args):
            """返回没有时间字段的空增量。"""
            return {"data": {}}

    peers = PeerAttributeNormalizer().normalize(
        {"products": [{"attributes": {"材质": "棉"}}]}
    )
    result = AttributeDynamicEngine(Category(), max_iterations=2).resolve(
        raw, 1829, "popular", "成人帽", facts(), peers.candidates
    )

    assert result["is_converged"] is True
    assert "scheduled_sale_time_window" not in result["unresolved_fields"]
    assert result["rounds"][-1]["request"]["data"]["upshelfTime"] == {"value": 2}


def test_multiple_levels_use_newly_filled_parent_in_next_round():
    from auto_listing.services.attribute_dynamic_engine import AttributeDynamicEngine
    raw = schema()
    class Category:
        def __init__(self): self.calls = 0
        def get_sub_schema(self, category_id, scene, body):
            self.calls += 1
            if self.calls == 1:
                props = deepcopy(raw["data"]["catProp"])
                props["fields"]["dataSource"].append({"name": "p-20", "propertyId": 20, "label": "新增字段", "uiType": "input", "customizable": True, "required": True})
                return {"data": {"catProp": props}}
            assert body["data"]["catProp"]["p-20"]["value"] == "真实同行值"
            return {"data": {}}
    peers = PeerAttributeNormalizer().normalize({"products": [{"attributes": {"材质": "棉", "新增字段": "真实同行值"}}]})
    category = Category()
    result = AttributeDynamicEngine(category).resolve(raw, 3, "popular", "类目", facts(), peers.candidates)
    assert result["is_converged"] is True
    assert category.calls == 2
