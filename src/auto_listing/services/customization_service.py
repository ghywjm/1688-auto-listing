"""解析 1688 定制服务响应并提取类目路径。"""

from __future__ import annotations
import hashlib
import json
from collections.abc import Mapping
from auto_listing.domain.customization import (
    MAX_CUSTOM_VALUES,
    CustomServiceProp,
    CustomServiceQueryResult,
    CustomServiceValue,
    CustomizationDraft,
    CustomizationSelection,
)
from auto_listing.domain.errors import AlibabaResponseError


def extract_category_path(schema: Mapping[str, object], category_id: int) -> list[int]:
    """从实时 Schema 提取一级、二级、三级类目 ID。"""
    global_value = schema.get("global")
    system = global_value.get("systemParam") if isinstance(global_value, Mapping) else None
    raw_ids = system.get("catIds") if isinstance(system, Mapping) else None
    if isinstance(raw_ids, str):
        try:
            path = [int(item) for item in raw_ids.split(">") if item.strip()]
        except ValueError:
            path = []
        if len(path) == 3 and path[-1] == category_id and all(item > 0 for item in path):
            return path
    raise AlibabaResponseError("Schema 缺少有效的一级、二级、三级类目 ID")


def normalize_custom_query(
    raw: Mapping[str, object], *, category_id: int, category_path: list[int]
) -> CustomServiceQueryResult:
    """将 1688 定制服务响应转换为稳定的工作流契约。"""
    result = raw.get("result") if isinstance(raw.get("result"), Mapping) else raw
    if result.get("success") in (False, "false"):
        raise AlibabaResponseError("1688 查询定制服务失败，请稍后重试")
    model = (
        result.get("model")
        if isinstance(result, Mapping) and isinstance(result.get("model"), Mapping)
        else {}
    )
    seller = (
        model.get("sellerCustomService")
        if isinstance(model, Mapping) and isinstance(model.get("sellerCustomService"), Mapping)
        else {}
    )
    props = seller.get("customServiceProps") if isinstance(seller, Mapping) else []
    if not isinstance(props, list):
        raise AlibabaResponseError("定制服务响应缺少 customServiceProps")
    services: list[CustomServiceProp] = []
    seen: set[int] = set()
    for prop in props:
        if not isinstance(prop, Mapping) or not int(prop.get("propId") or 0):
            continue
        values: list[CustomServiceValue] = []
        for item in prop.get("dataStr") or []:
            decoded = json.loads(item) if isinstance(item, str) else item
            # 平台也下发没有服务值 ID 的通用选项，不能用于商品绑定。
            value_id = int(decoded.get("id") or 0) if isinstance(decoded, Mapping) else 0
            if value_id <= 0 or value_id in seen:
                continue
            seen.add(value_id)
            values.append(
                CustomServiceValue(
                    value_id=value_id,
                    name=str(decoded.get("name") or value_id),
                    is_default=decoded.get("isDefault", False),
                    image_url=decoded.get("url"),
                )
            )
        if values:
            services.append(
                CustomServiceProp(
                    prop_id=int(prop["propId"]),
                    name=str(prop.get("name") or prop["propId"]),
                    type=str(prop.get("type") or ""),
                    values=values,
                )
            )
    canonical = json.dumps(
        {
            "category_id": category_id,
            "category_path": category_path,
            "services": [item.model_dump(mode="json") for item in services],
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return CustomServiceQueryResult(
        category_id=category_id,
        category_path=category_path,
        snapshot_id=hashlib.sha256(canonical.encode()).hexdigest(),
        services=services,
    )


def choose_customization(query: CustomServiceQueryResult, gateway) -> CustomizationDraft:
    """复用本店同类目仍有效的组合，否则优先默认项并分散到不同属性。"""
    choices = {v.value_id: p for p in query.services for v in p.values}
    preferred = []
    if len(choices) > 1:
        for offer in gateway.recent_category_offer_ids(query.category_id):
            response = gateway.query_custom_services(offer, *query.category_path)
            result = response["result"]
            if result.get("success") in (False, "false"):
                raise AlibabaResponseError("1688 查询同类目商品定制服务失败")
            ids = result["model"].get("offerCustomServiceValueIds") or []
            matched = [i for i in dict.fromkeys(map(int, ids)) if i in choices]
            if len(matched) > len(preferred):
                preferred = matched
            if len(preferred) >= 2:
                break

    if not preferred:
        # 各属性先取一个，再按轮次补充，避免把四个名额都给第一组。
        ranked = sorted(
            (not v.is_default, index, order, v.value_id)
            for order, prop in enumerate(query.services)
            for index, v in enumerate(sorted(prop.values, key=lambda item: not item.is_default))
        )
        preferred = [row[-1] for row in ranked]

    selected: dict[int, list[int]] = {}
    count = 0
    for value_id in preferred:
        prop = choices[value_id]
        if prop.type == "radio" and prop.prop_id in selected:
            continue
        selected.setdefault(prop.prop_id, []).append(value_id)
        count += 1
        if count == MAX_CUSTOM_VALUES:
            break
    return CustomizationDraft(
        enabled=bool(selected),
        snapshot_id=query.snapshot_id,
        selections=[CustomizationSelection(prop_id=k, value_ids=v) for k, v in selected.items()],
    )
