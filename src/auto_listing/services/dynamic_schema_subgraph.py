"""基于 1688 CategoryService 的动态 Schema 收敛子图。"""

from __future__ import annotations

from collections.abc import Sequence
from copy import deepcopy

from auto_listing.domain.dynamic_schema import DynamicSchemaResolution
from auto_listing.services.category_service import CategoryService
from auto_listing.services.schema_service import merge_sub_schema, parse_schema


class DynamicSchemaSubgraph:
    """执行增量 Schema 合并、reload 恢复和稳定哈希收敛。"""

    def __init__(self, category_service: CategoryService, *, max_iterations: int = 3) -> None:
        """保存类目服务并限制单次动态探测预算。"""
        if max_iterations < 1:
            raise ValueError("max_iterations 必须大于零")
        self.category_service = category_service
        self.max_iterations = max_iterations

    def resolve(
        self,
        category_id: int,
        scene: str,
        base_schema: dict[str, object],
        data_bodies: Sequence[dict[str, object]],
    ) -> DynamicSchemaResolution:
        """按提交值逐轮获取 SubSchema，直到哈希稳定或达到预算。"""
        if not data_bodies:
            raise ValueError("动态 Schema 至少需要一个 data body")
        current = dict(base_schema)
        history: list[str] = []
        reload_count = 0

        bodies = [deepcopy(body) for body in data_bodies[: self.max_iterations]]
        iteration = 0
        while iteration < len(bodies) and iteration < self.max_iterations:
            data_body = bodies[iteration]
            iteration += 1
            sub_schema = self.category_service.get_sub_schema(
                category_id,
                scene,
                data_body,
            )
            merged = merge_sub_schema(current, sub_schema)
            if merged.requires_full_reload:
                current = self.category_service.gateway.get_schema(category_id, scene)
                reload_count += 1
                # The full reload invalidates the partial response. If the caller
                # supplied no later probe, repeat the same body once so the newly
                # loaded schema is confirmed against the submitted values.
                if len(bodies) < self.max_iterations and iteration == len(bodies):
                    bodies.append(deepcopy(data_body))
            else:
                current = merged.merged_schema

            normalized = parse_schema(current, category_id=category_id, scene=scene)
            history.append(normalized.schema_hash)
            if len(history) > 1 and history[-1] == history[-2]:
                return DynamicSchemaResolution(
                    raw_schema=current,
                    normalized_schema=normalized,
                    iterations=iteration,
                    stable=True,
                    reload_count=reload_count,
                    schema_hash_history=history,
                )

        normalized = parse_schema(current, category_id=category_id, scene=scene)
        return DynamicSchemaResolution(
            raw_schema=current,
            normalized_schema=normalized,
            iterations=len(history),
            stable=False,
            reload_count=reload_count,
            schema_hash_history=history,
        )
