"""比较主映射与候选映射的规范发布参数快照。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from auto_listing.domain.payload import PublishPayload, compute_payload_sha256


class PayloadSnapshotDifference(BaseModel):
    """记录一个可定位到 JSON Pointer 的映射差异。"""

    model_config = ConfigDict(extra="forbid")

    path: str
    kind: str
    primary: JsonValue | None = None
    candidate: JsonValue | None = None


class PayloadSnapshotComparison(BaseModel):
    """保存两个规范 Payload 的摘要和有限差异列表。"""

    model_config = ConfigDict(extra="forbid")

    matches: bool
    primary_sha256: str
    candidate_sha256: str
    differences: list[PayloadSnapshotDifference] = Field(default_factory=list)
    truncated: bool = False


def compare_payload_snapshots(
    primary: PublishPayload,
    candidate: PublishPayload,
    *,
    max_differences: int = 100,
) -> PayloadSnapshotComparison:
    """按稳定键顺序递归比较 JSON，并限制单次差异数量。"""
    if max_differences < 1:
        raise ValueError("max_differences 必须大于零")
    primary_value = primary.model_dump(mode="json")
    candidate_value = candidate.model_dump(mode="json")
    differences: list[PayloadSnapshotDifference] = []
    truncated = _collect_differences(
        primary_value,
        candidate_value,
        "",
        differences,
        max_differences,
    )
    return PayloadSnapshotComparison(
        matches=not differences,
        primary_sha256=compute_payload_sha256(primary),
        candidate_sha256=compute_payload_sha256(candidate),
        differences=differences,
        truncated=truncated,
    )


def _collect_differences(
    primary: JsonValue,
    candidate: JsonValue,
    path: str,
    differences: list[PayloadSnapshotDifference],
    limit: int,
) -> bool:
    """递归收集差异，达到上限时返回已截断标记。"""
    if len(differences) >= limit:
        return True
    if isinstance(primary, dict) and isinstance(candidate, dict):
        truncated = False
        for key in sorted(set(primary) | set(candidate)):
            child_path = f"{path}/{_escape_pointer(key)}"
            if key not in primary:
                differences.append(
                    PayloadSnapshotDifference(
                        path=child_path,
                        kind="missing_primary",
                        candidate=candidate[key],
                    )
                )
            elif key not in candidate:
                differences.append(
                    PayloadSnapshotDifference(
                        path=child_path,
                        kind="missing_candidate",
                        primary=primary[key],
                    )
                )
            else:
                truncated = (
                    _collect_differences(
                        primary[key],
                        candidate[key],
                        child_path,
                        differences,
                        limit,
                    )
                    or truncated
                )
            if len(differences) >= limit:
                return True
        return truncated
    if isinstance(primary, list) and isinstance(candidate, list):
        for index in range(max(len(primary), len(candidate))):
            child_path = f"{path}/{index}"
            if index >= len(primary):
                differences.append(
                    PayloadSnapshotDifference(
                        path=child_path,
                        kind="missing_primary",
                        candidate=candidate[index],
                    )
                )
            elif index >= len(candidate):
                differences.append(
                    PayloadSnapshotDifference(
                        path=child_path,
                        kind="missing_candidate",
                        primary=primary[index],
                    )
                )
            elif _collect_differences(
                primary[index],
                candidate[index],
                child_path,
                differences,
                limit,
            ):
                return True
            if len(differences) >= limit:
                return True
        return False
    if type(primary) is not type(candidate) or primary != candidate:
        differences.append(
            PayloadSnapshotDifference(
                path=path or "/",
                kind="value_mismatch",
                primary=primary,
                candidate=candidate,
            )
        )
    return False


def _escape_pointer(value: str) -> str:
    """按 RFC 6901 转义 JSON Pointer 路径片段。"""
    return value.replace("~", "~0").replace("/", "~1")
