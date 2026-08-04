"""验证类目标准模型、成功夹具和 1688 场景映射规则。"""

import hashlib
from copy import deepcopy
from pathlib import Path

import pytest

from auto_listing.domain.errors import (
    CategorySelectionError,
    UnsupportedCategoryTypeError,
)
from auto_listing.domain.marketplace import CategoryCandidate, CategoryInfo
from auto_listing.services.category_service import CategoryService, scene_for_category_type


FIXTURE_ROOT = Path(__file__).resolve().parents[1] / "fixtures"


class FakeCategoryGateway:
    """为类目服务测试提供无网络的候选、详情和 Schema。"""

    def __init__(
        self,
        candidates: list[CategoryCandidate],
        category_info: CategoryInfo | None = None,
        sub_schema_result: dict[str, object] | None = None,
        async_result: dict[str, object] | None = None,
    ) -> None:
        """保存测试需要返回的类目数据和调用记录。"""
        self.candidates = candidates
        self.category_info = category_info
        self.sub_schema_result = sub_schema_result or {
            "reload": False,
            "data": {"skuTable": {"fields": {}}},
        }
        self.async_result = async_result or {}
        self.schema_calls: list[tuple[int, str]] = []
        self.subschema_calls: list[tuple[int, str, dict[str, object]]] = []
        self.async_calls: list[tuple[str, dict[str, object]]] = []

    def search_categories(self, keyword: str) -> list[CategoryCandidate]:
        """返回预设候选列表。"""
        return self.candidates

    def get_category(self, category_id: int) -> CategoryInfo:
        """返回预设类目详情。"""
        if self.category_info is None:
            raise AssertionError("测试未配置类目详情")
        return self.category_info

    def get_schema(self, category_id: int, scene: str) -> dict[str, object]:
        """记录参数并返回最小 Schema。"""
        self.schema_calls.append((category_id, scene))
        return {"global": {"systemParam": {"catId": category_id}}, "data": {}}

    def get_sub_schema(
        self,
        category_id: int,
        scene: str,
        data_body: dict[str, object],
    ) -> dict[str, object]:
        """记录增量 Schema 参数并返回预设业务结果。"""
        self.subschema_calls.append((category_id, scene, data_body))
        return deepcopy(self.sub_schema_result)

    def query_async_info(
        self,
        opt_type: str,
        data_json: dict[str, object],
    ) -> dict[str, object]:
        """记录异步子属性查询参数并返回预设子属性定义。"""
        self.async_calls.append((opt_type, data_json))
        return deepcopy(self.async_result)


def _sha256(path: Path) -> str:
    """计算测试夹具的 SHA-256，防止成功结果被静默替换。"""
    return hashlib.sha256(path.read_bytes()).hexdigest().upper()


def test_success_fixtures_match_verified_hashes() -> None:
    """验证 getSchema 和 getSubSchema 成功夹具保持原始内容。"""
    assert _sha256(FIXTURE_ROOT / "parsed_schema.json") == (
        "27D82CE8447244816F4B46AB2E72FEBE576866F671577AFCB76E209427F4DF2B"
    )
    assert _sha256(FIXTURE_ROOT / "sub_schema.json") == (
        "2250BD031923EC2760FC83811E4CAAA4A3FF8096DFB08287ED6B41C874E4CEFA"
    )


def test_category_candidate_accepts_official_aliases() -> None:
    """验证官方 categoryID 和 isLeaf 字段可以转换为标准字段。"""
    candidate = CategoryCandidate.model_validate(
        {"categoryID": 125748004, "name": "烘焙用纸", "isLeaf": True}
    )

    assert candidate.category_id == 125748004
    assert candidate.is_leaf is True


@pytest.mark.parametrize(
    ("category_type", "scene"),
    [(1, "cbu"), (2, "industry"), (3, "popular")],
)
def test_scene_for_category_type(category_type: int, scene: str) -> None:
    """验证官方三种类目类型映射到正确发布场景。"""
    assert scene_for_category_type(category_type) == scene


def test_scene_for_category_type_rejects_unknown_value() -> None:
    """验证未知类目类型不会被猜测为任意发布场景。"""
    with pytest.raises(UnsupportedCategoryTypeError, match="99"):
        scene_for_category_type(99)


def test_search_filters_non_leaf_blank_and_duplicate_candidates() -> None:
    """验证搜索结果只保留首次出现的有效叶子类目。"""
    gateway = FakeCategoryGateway(
        [
            CategoryCandidate(category_id=1, name="父类目", is_leaf=False),
            CategoryCandidate(category_id=2, name="烘焙用纸", is_leaf=True),
            CategoryCandidate(category_id=2, name="重复名称", is_leaf=True),
            CategoryCandidate(category_id=3, name="   ", is_leaf=True),
            CategoryCandidate(category_id=4, name="厨房用纸", is_leaf=True),
        ]
    )

    candidates = CategoryService(gateway).search(" 空气炸锅纸 ")

    assert [item.category_id for item in candidates] == [2, 4]
    assert candidates[0].name == "烘焙用纸"


def test_select_rejects_category_outside_current_candidates() -> None:
    """验证人工选择不能提交本次候选列表以外的类目。"""
    gateway = FakeCategoryGateway([])
    service = CategoryService(gateway)

    with pytest.raises(CategorySelectionError, match="候选"):
        service.select(999, [CategoryCandidate(category_id=2, name="烘焙用纸", is_leaf=True)])


def test_select_verifies_leaf_and_loads_schema() -> None:
    """验证选中类目会再次查询详情、映射 scene 并获取实时 Schema。"""
    candidate = CategoryCandidate(category_id=125748004, name="烘焙用纸", is_leaf=True)
    gateway = FakeCategoryGateway(
        [candidate],
        CategoryInfo(
            category_id=125748004,
            name="烘焙用纸",
            is_leaf=True,
            category_type=3,
        ),
    )

    selection, schema = CategoryService(gateway).select(125748004, [candidate])

    assert selection.scene == "popular"
    assert selection.name == "烘焙用纸"
    assert schema["global"]["systemParam"]["catId"] == 125748004
    assert gateway.schema_calls == [(125748004, "popular")]


def test_get_sub_schema_without_child_properties_forwards_result() -> None:
    """无 childPropUrl 触发时，动态 Schema 保持原样且不发起异步查询。"""
    gateway = FakeCategoryGateway([])
    data_body = {
        "global": {"systemParam": {"catId": 1829}},
        "data": {"quotationType": {"value": 1}},
    }

    result = CategoryService(gateway).get_sub_schema(
        1829,
        "popular",
        data_body,
    )

    assert result == {"reload": False, "data": {"skuTable": {"fields": {}}}}
    assert gateway.subschema_calls == [(1829, "popular", data_body)]
    assert gateway.async_calls == []


def _sub_schema_with_parent() -> dict[str, object]:
    """构造带 async.childPropUrl 父属性的动态 Schema。"""
    return {
        "reload": False,
        "data": {
            "catProp": {
                "fields": {
                    "dataSource": [
                        {
                            "name": "p-2176",
                            "propertyId": 2176,
                            "label": "品牌",
                            "async": {
                                "childPropUrl": (
                                    "/popular/simpleAsyncRender.htm"
                                    "?optType=cbuRender&catId=125748004"
                                )
                            },
                        }
                    ]
                }
            }
        },
    }


def _async_child_result() -> dict[str, object]:
    """构造异步查询返回的下一层子属性定义。"""
    return {
        "data": {
            "catProp": {
                "fields": {
                    "dataSource": [
                        {
                            "name": "p-9999",
                            "propertyId": 9999,
                            "label": "系列",
                        }
                    ]
                }
            }
        }
    }


def test_get_sub_schema_expands_filled_child_property() -> None:
    """已填写且带 childPropUrl 的父属性触发异步查询并合并子属性。"""
    gateway = FakeCategoryGateway(
        [],
        sub_schema_result=_sub_schema_with_parent(),
        async_result=_async_child_result(),
    )
    data_body = {
        "global": {"systemParam": {"catId": 125748004}},
        "data": {"catProp": {"p-2176": {"value": 4363356}}},
    }

    result = CategoryService(gateway).get_sub_schema(125748004, "popular", data_body)

    assert gateway.async_calls == [("cbuRender", data_body)]
    data_source = result["data"]["catProp"]["fields"]["dataSource"]
    names = [prop["name"] for prop in data_source]
    assert names == ["p-2176", "p-9999"]


def test_get_sub_schema_skips_unfilled_child_property() -> None:
    """父属性未填写时不发起异步查询，动态 Schema 保持原样。"""
    gateway = FakeCategoryGateway(
        [],
        sub_schema_result=_sub_schema_with_parent(),
        async_result=_async_child_result(),
    )
    data_body = {
        "global": {"systemParam": {"catId": 125748004}},
        "data": {"catProp": {"p-2176": {"value": ""}}},
    }

    result = CategoryService(gateway).get_sub_schema(125748004, "popular", data_body)

    assert gateway.async_calls == []
    data_source = result["data"]["catProp"]["fields"]["dataSource"]
    assert [prop["name"] for prop in data_source] == ["p-2176"]
