"""同行结构清洗；只有表格边界会截断，正常颜色、尺寸和包装属性保留。"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from auto_listing.domain.attribute_facts import NormalizedPeerEvidence, PeerAttributeCandidate, PeerAttributeStat


def text(value):
    if value is None or isinstance(value, (dict, list)):
        return ""
    return re.sub(r"\s+", " ", str(value).replace("\u200b", "").replace("\ufeff", "")).strip()


def key(value):
    return re.sub(r"\s+", "", text(value)).lower()


def decode(value):
    for _ in range(10):
        if not isinstance(value, str):
            break
        try:
            value = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", value.strip()))
        except ValueError:
            break
    return value


def split_values(value):
    parts = value if isinstance(value, list) else re.split(r"[、，,；;\n]+", text(value))
    result, seen = [], set()
    for part in parts:
        value = text(part)
        if value and value not in {"·", "-", "--", "—", "暂无", "null", "undefined"} and key(value) not in seen:
            result.append(value)
            seen.add(key(value))
    return result


class PeerAttributeNormalizer:
    _WRAPPERS = ("result", "data", "output", "payload", "response", "content", "items", "products", "results", "list")
    _ATTRS = ("attributes", "attrs", "attribute_values", "property_values", "properties", "attribute_rows", "specs", "specifications")
    _RESERVED = {"title", "raw_text", "price", "sales", "sales_num", "shop_name", "url", "detail_url", "source_url", "offer_id", "peer_id", "id", "rank", "search_rank", "main_image_url", "image_url", "capture_status", "comment", "category"}
    _SECTIONS = {"包装信息", "商品件重尺", "件重尺", "包装参数", "包装规格", "包装尺寸", "物流包装", "商品包装", "物流信息", "装箱信息", "外箱信息"}
    _MEASURE = re.compile(r"^(重量|毛重|净重|克重|单重|件重|长|长度|宽|宽度|高|高度|厚度|直径|体积|容量|外箱长|外箱宽|外箱高|装箱数|箱规|包装数量|包装尺寸|包装长|包装宽|包装高|包装重量)(?:[（(]?(?:cm|mm|m|g|kg|ml|l|克|千克|厘米|毫米|米|毫升|升|立方厘米|m³|cm³)?[）)]?)?$", re.I)
    _NUMERIC = re.compile(r"^-?\d+(?:\.\d+)?(?:(?:[×x*]\d+(?:\.\d+)?){1,2})?(?:g|kg|cm|mm|m|ml|l|克|千克|厘米|毫米|米|毫升|升|件|个|支|只|套|盒|包)?$", re.I)
    _COMMERCIAL = re.compile(r"活动价|非活动价|平台价|发布价|批发价|零售价|参考价|采购价|供货价|销售价|价格|全网销量|销量|成交量|起订量|采购量|交易量")
    _PAGE_NOISE_NAMES = {"商品评价", "官方验货报告"}
    _MASKED_REVIEWER = re.compile(r"^\d+\s*(?:件|双|个|只|套|副|对)\s+\S*\*{2}\S*$", re.I)

    @classmethod
    def _is_page_noise(cls, name):
        """说明 _is_page_noise 的职责。"""
        normalized = text(name)
        compact = key(normalized)
        return (
            normalized in cls._PAGE_NOISE_NAMES
            or cls._MASKED_REVIEWER.fullmatch(normalized) is not None
            or (
                "商品成交趋势情况" in compact
                and "商品图片下载" in compact
                and "ai主图优化" in compact
            )
        )

    def _is_peer(self, value):
        return isinstance(value, dict) and any(k in value for k in (*self._ATTRS, "peer_id", "offer_id"))

    def _products(self, value, depth=0):
        if depth > 10:
            return []
        value = decode(value)
        if isinstance(value, list):
            return self._products(value[0], depth + 1) if len(value) == 1 and not self._is_peer(value[0]) else value
        if not isinstance(value, dict):
            return []
        if self._is_peer(value):
            return [value]
        for wrapper in self._WRAPPERS:
            if wrapper in value:
                found = self._products(value[wrapper], depth + 1)
                if found:
                    return found
        return []

    @staticmethod
    def _number(value, default=0):
        try:
            return float(value or default)
        except (TypeError, ValueError):
            return default

    def _rows(self, peer):
        attrs = next((decode(peer[k]) for k in self._ATTRS if k in peer), None)
        if attrs is None:
            attrs = {k: v for k, v in peer.items() if k not in self._RESERVED}
        if isinstance(attrs, dict):
            attrs = [{"name": k, "value": v} for k, v in attrs.items()]
        if not isinstance(attrs, list):
            return []
        rows = []
        for row in attrs:
            if isinstance(row, dict):
                rows.append({**row, "name": next((row[k] for k in ("name", "property_name", "label", "key") if k in row), ""),
                             "value": next((row[k] for k in ("value", "value_text", "text", "values") if k in row), "")})
        return sorted(rows, key=lambda r: self._number(r.get("order")))

    def _boundary(self, rows, index, seen):
        name, value = key(rows[index]["name"]), key(rows[index]["value"])
        following, left = rows[index + 1:index + 6], seen.get(name, set())
        if name in seen and name != value and sum(key(r["name"]) in left for r in following) >= 2:
            return True
        if self._MEASURE.fullmatch(value) and (name in seen or sum(bool(self._NUMERIC.fullmatch(key(r["value"]))) for r in following) >= 2):
            return True
        if name in seen and value in seen:
            right = seen[value]
            return sum(key(r["name"]) in left and key(r["value"]) in right for r in following) >= 2 or sum(key(r["value"]) in right for r in following) >= 3
        return False

    def normalize(self, raw: object) -> NormalizedPeerEvidence:
        products = sorted(self._products(raw), key=lambda p: self._number(p.get("search_rank"), 999999) if isinstance(p, dict) else 999999)
        kept, summary = [], defaultdict(int)
        for peer in products:
            if not isinstance(peer, dict) or peer.get("capture_status") not in (None, "", "success"):
                summary["skipped_capture_failed_count"] += 1
                continue
            rows, cleaned = self._rows(peer), []
            duplicates, seen = set(), defaultdict(set)
            meta = {"original_attribute_count": len(rows), "empty_removed_count": 0, "intra_product_duplicate_removed_count": 0,
                    "invalid_removed_count": 0, "explicit_section_removed_count": 0,
                    "page_noise_removed_count": 0,
                    "table_boundary_detected": False, "discarded_after_boundary_count": 0}
            for index, row in enumerate(rows):
                name, values = text(row["name"]), split_values(row["value"])
                if name and values and self._is_page_noise(name):
                    meta["page_noise_removed_count"] += 1
                    continue
                if name and values and key(name) in self._SECTIONS:
                    meta.update(
                        explicit_section_removed_count=meta["explicit_section_removed_count"] + 1,
                        table_boundary_detected=True,
                        table_boundary_name=name,
                        table_boundary_value=text(row["value"]),
                    )
                    continue
                if name and values and self._boundary(rows, index, seen):
                    meta.update(table_boundary_detected=True, table_boundary_name=name, table_boundary_value=text(row["value"]),
                                discarded_after_boundary_count=len(rows) - index)
                    break
                if not name or not values or row.get("is_empty") is True:
                    meta["empty_removed_count"] += 1
                    continue
                if len(name) <= 24 and len(text(row["value"])) <= 24 and self._COMMERCIAL.search(name) and self._COMMERCIAL.search(text(row["value"])):
                    meta["invalid_removed_count"] += 1
                    continue
                duplicate = (key(name), tuple(sorted(values)))
                if duplicate in duplicates:
                    meta["intra_product_duplicate_removed_count"] += 1
                    continue
                duplicates.add(duplicate)
                seen[key(name)].update(map(key, values))
                cleaned.append({"name": name, "raw_value": text(row["value"]), "values": values, "source_order": row.get("order") or index + 1})
            if not cleaned:
                summary["skipped_empty_attribute_count"] += 1
                continue
            meta["cleaned_attribute_count"] = len(cleaned)
            for k, v in meta.items():
                if isinstance(v, (int, bool)):
                    summary[k] += int(v)
            kept.append({**peer, "peer_id": text(peer.get("peer_id")) or f"peer_{len(kept) + 1:02}", "attributes": cleaned, "cleaning_meta": meta})
        stats = {}
        for peer in kept:
            for row in peer["attributes"]:
                stat = stats.setdefault(key(row["name"]), {"name": row["name"], "ids": set(), "values": {}, "rows": 0})
                stat["ids"].add(peer["peer_id"])
                stat["rows"] += 1
                for value in row["values"]:
                    entry = stat["values"].setdefault(key(value), {"text": value, "ids": set(), "rows": 0})
                    entry["ids"].add(peer["peer_id"])
                    entry["rows"] += 1
        candidates, statistics = [], []
        for stat in sorted(stats.values(), key=lambda s: s["name"]):
            counts = {v["text"]: len(v["ids"]) for v in stat["values"].values()}
            for value in sorted(stat["values"].values(), key=lambda v: (-len(v["ids"]), v["text"])):
                candidates.append(PeerAttributeCandidate(property_name=stat["name"], value_text=value["text"],
                    occurrence_count=len(value["ids"]), attribute_row_count=value["rows"], source_peer_ids=sorted(value["ids"]),
                    frequency_within_attribute=round(len(value["ids"]) / len(stat["ids"]), 4),
                    overall_frequency=round(len(value["ids"]) / len(kept), 4)))
            statistics.append(PeerAttributeStat(property_name=stat["name"], coverage=len(stat["ids"]) / len(kept),
                occurrence_count=len(stat["ids"]), attribute_row_count=stat["rows"],
                missing_count=len(kept) - len(stat["ids"]), distinct_count=len(counts), top_value=min(counts, key=lambda v: (-counts[v], v)),
                value_counts=counts, source_peer_ids=sorted(stat["ids"])))
        return NormalizedPeerEvidence(peer_count=len(kept), candidates=candidates, statistics=statistics, products=kept, cleaning_summary=dict(summary))
