"""定义外部工作流与本应用之间可演进、可严格校验的 v1 契约。"""

from __future__ import annotations

from typing import Literal, Self
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator, model_validator

from auto_listing.domain.marketplace import NormalizedSchema

SchemaHash = str
AttributeValueV1 = str | list[str]


class StrictContractModel(BaseModel):
    """为契约子结构提供禁止未知字段的共同约束。"""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class VersionedContractV1(StrictContractModel):
    """为 v1 跨系统根消息提供固定版本。"""

    contract_version: Literal["1.0"] = "1.0"


class CategoryContextV1(StrictContractModel):
    """表示属性工作流本轮处理的唯一 1688 类目上下文。"""

    category_id: int = Field(gt=0)
    name: str = Field(min_length=1)
    scene: Literal["cbu", "industry", "popular"]


class ProductContextV1(StrictContractModel):
    """保存工作流可以使用且不含平台凭证的商品事实。"""

    product_name: str = Field(min_length=1)
    material_description: str = ""
    facts: dict[str, JsonValue] = Field(default_factory=dict)


class ImageResultV1(StrictContractModel):
    """保留图片工作流 URL 与语义标签的一一对应关系。"""

    image_urls: list[str] = Field(default_factory=list)
    image_labels: list[str] = Field(default_factory=list)

    @field_validator("image_urls")
    @classmethod
    def validate_http_urls(cls, values: list[str]) -> list[str]:
        """拒绝非 HTTP(S) 图片地址，避免下游再猜测传输协议。"""
        for value in values:
            parsed = urlparse(value)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise ValueError("image_urls 只能包含 HTTP(S) URL")
        return values

    @model_validator(mode="after")
    def validate_label_mapping(self) -> Self:
        """要求标签与 URL 等长且唯一，确保后续图片绑定可无歧义解析。"""
        if len(self.image_urls) != len(self.image_labels):
            raise ValueError("image_labels 必须与 image_urls 一一对应")
        if len(set(self.image_labels)) != len(self.image_labels):
            raise ValueError("image_labels 不能包含重复标签")
        return self


class AttributeWorkflowInputV1(VersionedContractV1):
    """定义属性工作流的稳定、无凭证输入消息。"""

    job_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    category: CategoryContextV1
    schema_hash: SchemaHash = Field(pattern=r"^[A-Fa-f0-9]{64}$")
    normalized_schema: NormalizedSchema = Field(alias="schema")
    product_context: ProductContextV1
    image_result: ImageResultV1 = Field(default_factory=ImageResultV1)

    @model_validator(mode="after")
    def validate_snapshot_identity(self) -> Self:
        """锁定类目、场景和 Schema 摘要，阻断跨任务或旧快照结果。"""
        if self.normalized_schema.schema_hash != self.schema_hash:
            raise ValueError("schema_hash 与 schema 快照不一致")
        if self.normalized_schema.category_id != self.category.category_id:
            raise ValueError("category_id 与 schema 快照不一致")
        if self.normalized_schema.scene != self.category.scene:
            raise ValueError("scene 与 schema 快照不一致")
        return self


class SalePropertyImageBindingV1(StrictContractModel):
    """声明一个销售属性值与图片工作流语义标签的绑定。"""

    property_label: str = Field(min_length=1)
    value_text: str = Field(min_length=1)
    image_label: str = Field(min_length=1)


class UnresolvedFieldV1(StrictContractModel):
    """表示工作流无法可靠填写且必须由上游补充的字段。"""

    field: str = Field(min_length=1)
    reason: str = Field(min_length=1)


class AttributeWorkflowOutputV1(VersionedContractV1):
    """定义属性文本、销售属性图片绑定和未决项的 v1 输出。"""

    schema_hash: SchemaHash = Field(pattern=r"^[A-Fa-f0-9]{64}$")
    cat_prop: dict[str, AttributeValueV1] = Field(default_factory=dict)
    sale_prop: dict[str, list[str]] = Field(default_factory=dict)
    sale_property_image_bindings: list[SalePropertyImageBindingV1] = Field(default_factory=list)
    unresolved: list[UnresolvedFieldV1] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_unique_bindings(self) -> Self:
        """禁止同一属性值多绑图或同一图片标签被复用到不同属性值。"""
        pairs = [
            (binding.property_label, binding.value_text)
            for binding in self.sale_property_image_bindings
        ]
        if len(set(pairs)) != len(pairs):
            raise ValueError("销售属性值不能重复绑定图片")
        labels = [binding.image_label for binding in self.sale_property_image_bindings]
        if len(set(labels)) != len(labels):
            raise ValueError("图片标签不能被多个销售属性值复用")
        return self
