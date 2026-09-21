"""动态 Schema 子图的稳定输出模型。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from auto_listing.domain.marketplace import NormalizedSchema


class DynamicSchemaResolution(BaseModel):
    """保存动态 Schema 合并、重载和收敛过程的可审计结果。"""

    model_config = ConfigDict(extra="forbid")

    raw_schema: dict[str, object]
    normalized_schema: NormalizedSchema
    iterations: int = Field(ge=1)
    stable: bool
    reload_count: int = Field(default=0, ge=0)
    schema_hash_history: list[str] = Field(min_length=1)
