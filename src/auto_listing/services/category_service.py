"""提供类目候选过滤、场景映射和选择业务规则。"""

from collections.abc import Mapping
from typing import Protocol

from auto_listing.domain.errors import (
    CategorySelectionError,
    UnsupportedCategoryTypeError,
)
from auto_listing.domain.marketplace import (
    CategoryCandidate,
    CategoryInfo,
    CategorySelection,
)
from auto_listing.services.schema_service import (
    collect_child_property_queries,
    merge_child_property_schema,
)


CATEGORY_SCENES = {1: "cbu", 2: "industry", 3: "popular"}


def scene_for_category_type(category_type: int) -> str:
    """把官方类目类型映射为新版商品发布 scene。"""
    try:
        return CATEGORY_SCENES[category_type]
    except KeyError as exc:
        raise UnsupportedCategoryTypeError(f"不支持的 1688 类目类型：{category_type}") from exc


class CategoryGateway(Protocol):
    """声明类目服务所需的 1688 只读查询能力。"""

    def search_categories(self, keyword: str) -> list[CategoryCandidate]:
        """按关键词返回官方类目候选。"""
        ...

    def get_category(self, category_id: int) -> CategoryInfo:
        """返回指定类目的完整官方信息。"""
        ...

    def get_schema(self, category_id: int, scene: str) -> dict[str, object]:
        """返回指定类目和场景的实时发布 Schema。"""
        ...

    def get_sub_schema(
        self,
        category_id: int,
        scene: str,
        data_body: dict[str, object],
    ) -> dict[str, object]:
        """返回当前填写值触发的原始增量 Schema。"""
        ...

    def query_async_info(
        self,
        opt_type: str,
        data_json: Mapping[str, object],
    ) -> dict[str, object]:
        """按 Schema 中的异步选项类型查询下一层属性定义。"""
        ...


class CategoryService:
    """过滤类目搜索结果并验证调用方的类目选择。"""

    def __init__(self, gateway: CategoryGateway) -> None:
        """保存只读类目网关依赖。"""
        self.gateway = gateway

    def search(self, keyword: str) -> list[CategoryCandidate]:
        """查询并按首次出现顺序保留有效且唯一的叶子类目。"""
        normalized_keyword = keyword.strip()
        if not normalized_keyword:
            raise ValueError("类目搜索关键词不能为空")

        candidates = self.gateway.search_categories(normalized_keyword)
        filtered: list[CategoryCandidate] = []
        seen_ids: set[int] = set()
        for candidate in candidates:
            if (
                not candidate.is_leaf
                or not candidate.name.strip()
                or candidate.category_id in seen_ids
            ):
                continue
            seen_ids.add(candidate.category_id)
            filtered.append(candidate)
        return filtered

    def select(
        self,
        category_id: int,
        candidates: list[CategoryCandidate],
    ) -> tuple[CategorySelection, dict[str, object]]:
        """验证候选选择、确定 scene 并获取该类目的实时 Schema。"""
        candidate_ids = {candidate.category_id for candidate in candidates}
        if category_id not in candidate_ids:
            raise CategorySelectionError("选择的类目不在当前候选列表中")

        return self.get_schema_for_category(category_id)

    def get_schema_for_category(
        self,
        category_id: int,
    ) -> tuple[CategorySelection, dict[str, object]]:
        """直接验证已匹配的类目并获取实时发布 Schema。"""

        selection = self.resolve_leaf(category_id)
        return selection, self.get_leaf_schema(selection)

    def get_leaf_schema(self, selection: CategorySelection) -> dict[str, object]:
        return self.gateway.get_schema(selection.category_id, selection.scene)

    def resolve_leaf(self, category_id: int) -> CategorySelection:
        """从平台核实可发布的叶子类目和场景。"""
        category_info = self.gateway.get_category(category_id)
        if not category_info.is_leaf:
            raise CategorySelectionError(f"类目 {category_id} 不是可发布的叶子类目")
        scene = scene_for_category_type(category_info.category_type)
        return CategorySelection(
            category_id=category_id,
            name=category_info.name,
            scene=scene,
        )

    def get_sub_schema(
        self,
        category_id: int,
        scene: str,
        data_body: dict[str, object],
    ) -> dict[str, object]:
        """返回动态 Schema，并补入本轮已填写父属性的下一层子属性定义。"""
        result = self.gateway.get_sub_schema(category_id, scene, data_body)
        for opt_type in collect_child_property_queries(result, data_body):
            async_result = self.gateway.query_async_info(opt_type, data_body)
            result = merge_child_property_schema(result, async_result)
        return result
