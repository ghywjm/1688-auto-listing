"""将属性脚本拆为本地确定性填写、SKU 组装和动态请求生成。"""

from __future__ import annotations

from copy import deepcopy
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
import re
import unicodedata

from auto_listing.domain.attribute_workflows import AttributeWorkflowOutputV2
from auto_listing.services.schema_service import category_property_visibility, parse_schema
from auto_listing.services.attribute_service import build_attribute_draft
from auto_listing.services.listing_policy import load_listing_policy
from auto_listing.services.scheduled_sale_contract import normalize_cbu_shelf_time


def canonical(value):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(value or ""))).lower()


def writable(rules):
    return rules.get("visible", True) is not False and not any(
        rules.get(k) is True for k in ("hidden", "readonly", "readOnly", "disabled")
    )


def options(rules):
    return [
        o
        for o in rules.get("dataSource", [])
        if isinstance(o, dict)
        and "value" in o
        and writable(o)
        and o.get("selectable", True) is not False
    ]


def match_entry(entries, prop, policy=None):
    aliases = field_aliases(prop, policy or {})
    for identity in (*aliases, str(prop.property_id)):
        if identity in entries:
            return entries[identity]
    alias_keys = {canonical(alias) for alias in aliases}
    return next((v for k, v in entries.items() if canonical(v.get("label", k)) in alias_keys), {})


def field_aliases(prop, policy):
    """返回 Schema 字段及其同行字段别名，保持官方字段名优先。"""
    aliases = [prop.name, prop.label]
    configured = (policy.get("attribute_aliases", {}) if isinstance(policy, dict) else {}).get(
        prop.label, []
    )
    for alias in configured:
        if alias not in aliases:
            aliases.append(alias)
    return tuple(alias for alias in aliases if alias)


def legal_values(prop, texts, *, sale=False, limit=None, official_only=False):
    result, seen = [], set()
    if not writable(prop.rules):
        return []
    for value in texts:
        option = next(
            (o for o in options(prop.rules) if canonical(o.get("text")) == canonical(value)), None
        )
        if option:
            pair = {"text": str(option["text"]), "value": option["value"]}
        elif not official_only and (
            prop.customizable or prop.ui_type.lower() in {"input", "cbuinput"}
        ):
            pair = {"text": str(value).strip(), "value": str(value).strip()}
        else:
            continue
        if not pair["text"] or canonical(pair["text"]) in seen:
            continue
        seen.add(canonical(pair["text"]))
        result.append(pair)
    multi = sale or is_multi(prop)
    count = prop.max_items if prop.max_items and prop.max_items > 0 else None
    if not multi:
        count = 1
    if limit is not None:
        count = min(count, limit) if count else limit
    return result[:count] if count else result


def is_multi(prop):
    if prop.max_items == 1:
        return False
    return (
        any(
            s in prop.ui_type.lower()
            for s in ("checkbox", "multiselect", "multi_select", "multiple")
        )
        or (prop.max_items or 0) > 1
        or any(prop.rules.get(k) is True for k in ("multiple", "multi", "isMulti", "isMultiple"))
    )


_SPEC = r"(?:\d+(?:\.\d+)?(?:[x×*]\d+(?:\.\d+)?){1,2}\s*(?:cm|厘米|mm|毫米|m|米)?|\d+(?:\.\d+)?\s*(?:cm|厘米|mm|毫米|m|米|寸|英寸|码|号)|均码|通用|小号|中号|大号|加大号|特大号|xxxl|xxl|xl|s|m|l)"


def split_sku(value):
    value = str(value or "").strip()
    parts = [p.strip() for p in re.split(r"[/|,，;；_\-]+", value) if p.strip()]
    for index in range(len(parts) - 1, -1, -1):
        if len(parts) > 1 and re.fullmatch(_SPEC, parts[index], re.I):
            return " ".join(parts[:index] + parts[index + 1 :]), parts[index]
    matched = re.search(f"({_SPEC})$", value, re.I)
    if matched and matched.start() > 0:
        return value[: matched.start()].strip(" -_/|,，+"), matched.group()
    return value, ""


def sku_text(sku, prop):
    for name in (prop.name, str(prop.property_id), prop.label):
        if sku.attributes.get(name):
            return sku.attributes[name]
    color, spec = split_sku(sku.properties_value)
    if prop.property_id == 3216 or prop.label in {"颜色", "颜色分类", "色号"}:
        return color
    if prop.property_id in {450, 1234} or prop.label in {"规格", "尺寸", "尺码"}:
        return spec
    return ""


def number(value):
    return format(Decimal(value).normalize(), "f")


class AttributeFormResolver:
    def __init__(self, policy=None, *, today=None, manual_quantity_pricing=False, manual_sku_prices=None):
        self.policy = deepcopy(policy) if policy is not None else load_listing_policy()
        self.today = today or date.today()
        self.manual_quantity_pricing = manual_quantity_pricing
        self.manual_sku_prices = manual_sku_prices or {}

    def _item_facts(self, prop, facts):
        if facts is None:
            return []
        label = prop.label
        if prop.property_id == 1398 or label == "货号":
            return [facts.product_code] if facts.product_code else []
        if prop.property_id == 1835 or label in {"类别", "商品名称", "品名"}:
            return [facts.product_name]
        if prop.property_id in {3572, 1661} or label in {
            "重量",
            "商品重量",
            "净重",
            "商品净重",
            "单品净重",
            "件重",
        }:
            weights = [s.weight_g for s in facts.skus if s.weight_g is not None and s.weight_g > 0]
            return [number(max(weights))] if weights else []
        if prop.property_id == 446 or label in {"尺寸", "商品尺寸", "单品尺寸", "长宽高"}:
            sizes = [(s.length_cm, s.width_cm, s.height_cm) for s in facts.skus]
            return (
                ["×".join(map(number, sizes[0]))]
                if sizes and len(set(sizes)) == 1 and all(v is not None and v > 0 for v in sizes[0])
                else []
            )
        values = {
            s.attributes[k]
            for s in facts.skus
            for k in (prop.name, str(prop.property_id), label)
            if s.attributes.get(k)
        }
        if not values and facts.attributes.get(label):
            values.add(facts.attributes[label])
        if label == "贸易属性":
            values = {
                "内贸+外贸"
                if ("内贸" in v and "外贸" in v)
                else "内贸"
                if "内贸" in v
                else "外贸"
                if "外贸" in v
                else ""
                for v in values
            }
        return list(values) if len(values) == 1 else []

    def _latest_season(self, prop):
        values = []
        for opt in options(prop.rules):
            t = str(opt.get("text", ""))
            m = re.search(r"(20\d{2})", t)
            if not m:
                continue
            month = next((v for k, v in {"春": 3, "夏": 6, "秋": 9, "冬": 12}.items() if k in t), 1)
            d = date(int(m.group(1)), month, 1)
            if d <= self.today:
                values.append((d, t))
        return [max(values)[1]] if values else []

    def resolve(self, raw_schema, category_id, scene, facts, candidates, *, all_candidates=None):
        schema = parse_schema(raw_schema, category_id=category_id, scene=scene)
        form = build_attribute_draft(schema)
        for prop in schema.item_properties:
            entry = match_entry(self.policy["cat_prop_values"], prop, self.policy)
            fixed = [entry["value_text"]] if entry.get("value_text") else []
            source = self._item_facts(prop, facts)
            aliases = {canonical(alias) for alias in field_aliases(prop, self.policy)}
            peers = [c.value_text for c in candidates if canonical(c.property_name) in aliases]
            if prop.label in {"上市年份/季节", "上市年份季节"}:
                accepted = legal_values(prop, self._latest_season(prop), official_only=True)
            elif entry.get("priority") == "fixed_first" and fixed:
                accepted = legal_values(prop, fixed)
            elif prop.label in self.policy["dynamic_field_rules"]["主要销售地区"]["aliases"]:
                accepted = legal_values(
                    prop, [o["text"] for o in options(prop.rules)], official_only=True
                )
            elif prop.label in {"主要下游平台", "下游平台", "主要销售平台"}:
                full = [
                    c
                    for c in (all_candidates if all_candidates is not None else candidates)
                    if canonical(c.property_name) in aliases
                ]
                full.sort(key=lambda c: (-c.occurrence_count, c.value_text))
                accepted = []
                for pair in legal_values(prop, [c.value_text for c in full], official_only=True):
                    joined = ",".join([p["text"] for p in accepted] + [pair["text"]])
                    if sum(1 if ord(c) <= 255 else 2 for c in joined) <= 50:
                        accepted.append(pair)
            elif source or fixed:
                accepted = legal_values(prop, source or fixed)
            elif prop.property_id == 446 or prop.label in {
                "尺寸",
                "商品尺寸",
                "单品尺寸",
                "长宽高",
            }:
                accepted = []
            else:
                peer_limit = None if prop.label == "风格" else (2 if prop.label == "功能" else 1)
                accepted = legal_values(prop, peers, limit=peer_limit)
            form["cat_prop"][prop.name].update(
                text=",".join(p["text"] for p in accepted),
                value=([p["value"] for p in accepted] if is_multi(prop) else accepted[0]["value"])
                if accepted
                else None,
                readonly=not writable(prop.rules),
                max_items=prop.max_items or 0,
            )
        for prop in schema.sale_properties:
            texts = [sku_text(s, prop) for s in facts.skus] if facts else []
            texts = [t for t in texts if t]
            if not texts:
                entry = match_entry(self.policy["sale_prop_values"], prop, self.policy)
                texts = [entry["value_text"]] if entry.get("value_text") else []
            form["sale_prop"][prop.name].update(
                values=legal_values(prop, texts, sale=True),
                ui_type=prop.ui_type,
                readonly=not writable(prop.rules),
                max_items=prop.max_items or 0,
            )
        visible = category_property_visibility(
            schema, {name: value["text"] for name, value in form["cat_prop"].items()}
        )
        for name, is_visible in visible.items():
            if not is_visible:
                form["cat_prop"][name].update(required=False, readonly=True, value=None, text="")
        return form

    def component_values(self, raw, facts=None):
        schema_data = raw.get("data", {})
        from auto_listing.services.schema_service import collect_active_component_ids

        active = set(collect_active_component_ids(raw))
        result = {}
        unit = facts.attributes.get("计量单位") if facts is not None else None
        if unit and "cbuUnit" in active and writable(schema_data["cbuUnit"].get("fields", {})):
            result["cbuUnit"] = {"unit": unit}
        # 未被业务策略覆盖的组件可沿用实时 Schema 已给出的合法默认值。
        # 标题、图片、报价、物流仍由各自的事实/后端分支生成。
        excluded = {
            "catProp",
            "saleProp",
            "skuTable",
            "priceRange",
            "quotationType",
            "title",
            "primaryPicture",
            "description",
            "freight",
        }
        for cid in active - excluded - self.policy["component_values"].keys() - result.keys():
            fields = schema_data[cid].get("fields", {})
            value = fields.get("value")
            if value in (None, "", [], {}) or not writable(fields):
                continue
            selected = value.get("value") if isinstance(value, dict) else value
            allowed = options(fields)
            if allowed and not any(o["value"] == selected for o in allowed):
                continue
            if str(fields.get("uiType") or "").lower() == "cbushelftime":
                result[cid] = normalize_cbu_shelf_time(value, fields)
            else:
                result[cid] = (
                    deepcopy(value) if isinstance(value, dict) else {"value": deepcopy(value)}
                )
        for preferred, policy in self.policy["component_values"].items():
            identities = (
                [preferred]
                if preferred in active
                else [
                    cid
                    for cid in active
                    if schema_data[cid].get("fields", {}).get("label")
                    in [policy["label"], *policy.get("aliases", [])]
                ]
            )
            if len(identities) != 1:
                continue
            cid = identities[0]
            fields = schema_data[cid].get("fields", {})
            if not writable(fields):
                continue
            if preferred == "supplyType" and fields.get("uiType") == "cbu_supply_type":
                choices = {o["text"]: o["value"] for o in options(fields)}
                selected = [choices[t] for t in policy["option_texts"] if t in choices]
                if selected:
                    result[cid] = selected
                continue
            if preferred == "operateChannel":
                # 新建时渠道异步加载，首轮候选可能只有闪购，按渠道代码联动。
                if fields.get("uiType") == "cbu_operate_channel":
                    result[cid] = {"selectedChannels": [policy["channel"]]}
                continue
            if preferred == "officialLogistics":
                value = deepcopy(fields.get("value") or {})
                if fields.get("showLogistics", True) and "measuredImageVerify" in value:
                    value["measuredImageVerify"] = policy["measuredImageVerify"]
                if value:
                    result[cid] = value
                continue
            if cid == "cbuUnit" and policy.get("unit"):
                result[cid] = {"unit": policy["unit"]}
                continue
            opt = next(
                (
                    o
                    for o in options(fields)
                    if canonical(o.get("text")) == canonical(policy["option_text"])
                ),
                None,
            )
            if opt:
                if str(fields.get("uiType") or "").lower() == "cbushelftime":
                    result[cid] = normalize_cbu_shelf_time(opt, fields)
                else:
                    result[cid] = {"value": opt["value"], "text": opt["text"]}
        channel = result.get("operateChannel") or {}
        if "cross_border" in channel.get("selectedChannels", []):
            fields = schema_data.get("crossBorderInfo", {}).get("fields", {})
            if fields.get("uiType") == "cbu_cross_border_Info" and not fields.get("readonly"):
                value = deepcopy(fields.get("value") or {})
                service = value.setdefault("valueAddedService", {})
                service.update(
                    isForeignLanguageInstructionAvailable=True,
                    isForeignLanguagePackageAvailable=True,
                    isFbaLabelAvailable=True, isBoxMarkAvailable=True,
                )
                result["crossBorderInfo"] = value
        return result

    def sale_attributes(self, sku, properties, form, *, partial=False):
        """审核回收与正式组装使用相同的匹配规则，回收时保留已匹配的维度。"""
        attrs = []
        for prop in properties:
            values = form["sale_prop"][prop.name]["values"]
            requested = sku_text(sku, prop)
            if not requested:
                fallback = match_entry(self.policy["sale_prop_values"], prop, self.policy)
                requested = fallback.get("value_text", "")
            accepted = next(
                (v for v in values if canonical(v["text"]) == canonical(requested)), None
            )
            if accepted:
                attrs.append({
                    "name": prop.name, "property_id": prop.property_id,
                    "label": prop.label, **accepted,
                })
            elif not partial and (prop.required or values):
                raise ValueError(
                    f"真实 SKU {sku.sku_id} 的销售属性 {prop.label} 无法匹配最新 Schema"
                )
        return attrs

    def assemble_output(self, form, raw, facts, category_name, customization=None):
        schema = parse_schema(raw, category_id=form["category_id"], scene=form["scene"])
        if not facts or not facts.skus:
            raise ValueError("缺少聚水潭真实 SKU")
        costs = facts.pricing_costs
        manual = self.manual_quantity_pricing or bool(self.manual_sku_prices)
        if not manual and any(
            v is None or not v.is_finite() or v <= 0 for v in costs
        ):
            raise ValueError("真实 SKU 采购价或备用成本价缺失或非法")
        distinct = {
            v.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP) for v in costs if v is not None
        }
        quantity = self.manual_quantity_pricing or (not manual and len(distinct) == 1)
        decision_source = "operations" if manual else "jushuitan"
        stock = self.policy["sku_defaults"]["stock"]
        rows = []
        for sku, cost in zip(facts.skus, costs, strict=True):
            attrs = self.sale_attributes(sku, schema.sale_properties, form)
            if not attrs:
                raise ValueError(f"真实 SKU {sku.sku_id} 没有可确认的销售属性，不能猜测组合")
            price = self.manual_sku_prices.get(sku.sku_code, sku.sale_price)
            if not quantity and (price is None or not price.is_finite() or price <= 0):
                if self.manual_sku_prices:
                    raise ValueError(f"商品编码 {sku.sku_code} 未填手动单价且聚水潭基本售价缺失或非法")
                raise ValueError(f"真实 SKU {sku.sku_id} 基本售价缺失或非法")
            rows.append(
                {
                    "sku_id": sku.sku_id,
                    "sku_code": sku.sku_code,
                    "barcode": sku.barcode,
                    "style_code": facts.product_code or facts.product_name,
                    "image_binding_key": sku.properties_value or sku.sku_code,
                    "source_pic": sku.source_pic,
                    "properties_value": sku.properties_value,
                    "source": "jushuitan",
                    "cost_price": cost,
                    "reference_price": sku.sale_price,
                    "price": None if quantity else price,
                    "publish_price": None if quantity else price,
                    "price_source": "operations" if sku.sku_code in self.manual_sku_prices
                    else "jushuitan_basic_sale_price",
                    "price_usage": "reference_only_waiting_quantity_ranges"
                    if quantity
                    else "publish_price",
                    "stock": stock,
                    "sale_attributes": attrs,
                    "weight": sku.weight_g,
                    "length": sku.length_cm,
                    "width": sku.width_cm,
                    "height": sku.height_cm,
                    "volume": sku.volume,
                }
            )
        components = self.component_values(raw, facts)
        mode, value = ("quantity", 2) if quantity else ("specification", 1)
        label = "按产品数量报价" if quantity else "按产品规格报价"
        quotation_fields = raw.get("data", {}).get("quotationType", {}).get("fields", {})
        selected = next((o for o in options(quotation_fields) if o.get("text") == label), None)
        if not selected or selected["value"] != value or not writable(quotation_fields):
            raise ValueError("最新 Schema 未允许对应报价方式")
        components["quotationType"] = {"value": selected["value"], "text": label}
        return AttributeWorkflowOutputV2.model_validate(
            {
                **form,
                "category_name": category_name,
                "images": {},
                "sku_table": rows,
                "component_values": components,
                "customization": customization,
                "inventory_values": {
                    "mode": "fixed_per_real_sku",
                    "stock_per_sku": stock,
                    "sku_inventory": [{"sku_id": s.sku_id, "stock": stock} for s in facts.skus],
                    "inventory_reduce": components.get("invReduce", {}),
                },
                "pricing_values": {
                    "mode": mode,
                    "cost_price_analysis": {"distinct_count": len(distinct)},
                    "decision_source": decision_source,
                    "sku_price_source": "operations" if self.manual_sku_prices else "jushuitan_basic_sale_price",
                    "quantity_quotation": {
                        "source": "backend_operations",
                        "status": "pending_backend" if quantity else "not_applicable",
                        "blocking_in_base_workflow": False,
                    },
                    "quotation_type": {
                        "mode": mode,
                        "text": label,
                        "value": value,
                        "component_id": "quotationType",
                        "decision_source": decision_source,
                    },
                },
            }
        )

    @staticmethod
    def request_body(form, raw, output):
        schema = parse_schema(raw, category_id=output.category_id, scene=output.scene)
        visible = category_property_visibility(
            schema, {name: value["text"] for name, value in form["cat_prop"].items()}
        )
        values = {
            "catProp": {
                name: {"value": v["value"], "text": v["text"]}
                for name, v in form["cat_prop"].items()
                if v.get("value") is not None and visible.get(name, True)
            },
            "saleProp": {name: v["values"] for name, v in form["sale_prop"].items() if v["values"]},
            **output.component_values,
        }
        if "skuTable" in schema.active_component_ids:
            values["skuTable"] = [
                {
                    "sku_cargoNumber": s.sku_code,
                    "sku_amountOnSale": s.stock,
                    **({"sku_price": str(s.price)} if s.price is not None else {}),
                    **{a.name: a.value for a in s.sale_attributes},
                }
                for s in output.sku_table
            ]
        return {"global": deepcopy(raw.get("global", {})), "data": values}
