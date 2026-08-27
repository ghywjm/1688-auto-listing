"""解析 1688 定制服务响应并提取类目路径。"""
from __future__ import annotations
import hashlib
import json
from collections.abc import Mapping
from auto_listing.domain.customization import CustomServiceProp, CustomServiceQueryResult, CustomServiceValue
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

def normalize_custom_query(raw: Mapping[str, object], *, category_id: int, category_path: list[int]) -> CustomServiceQueryResult:
    """将 1688 定制服务响应转换为稳定的工作流契约。"""
    result = raw.get("result") if isinstance(raw.get("result"), Mapping) else raw
    model = result.get("model") if isinstance(result, Mapping) and isinstance(result.get("model"), Mapping) else {}
    seller = model.get("sellerCustomService") if isinstance(model, Mapping) and isinstance(model.get("sellerCustomService"), Mapping) else {}
    props = seller.get("customServiceProps") if isinstance(seller, Mapping) else []
    if not isinstance(props, list):
        raise AlibabaResponseError("定制服务响应缺少 customServiceProps")
    services: list[CustomServiceProp] = []
    for prop in props:
        if not isinstance(prop, Mapping) or prop.get("propId") in (None, ""):
            continue
        values: list[CustomServiceValue] = []
        for item in prop.get("dataStr") or []:
            decoded = json.loads(item) if isinstance(item, str) else item
            if isinstance(decoded, Mapping) and decoded.get("id") not in (None, ""):
                values.append(CustomServiceValue(value_id=int(decoded["id"]), name=str(decoded.get("name") or decoded["id"]), is_default=bool(decoded.get("isDefault", False)), image_url=decoded.get("url")))
        services.append(CustomServiceProp(prop_id=int(prop["propId"]), name=str(prop.get("name") or prop["propId"]), type=str(prop.get("type") or ""), values=values))
    canonical = json.dumps({"category_id": category_id, "category_path": category_path, "services": [item.model_dump(mode="json") for item in services]}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return CustomServiceQueryResult(category_id=category_id, category_path=category_path, snapshot_id=hashlib.sha256(canonical.encode()).hexdigest(), services=services)
