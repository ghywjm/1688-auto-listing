"""定义平台无关的内部商品草稿、属性、SKU 和图片分组模型。"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, Field, JsonValue, field_validator, model_validator

from auto_listing.domain.marketplace import SchemaOption
from auto_listing.domain.customization import CustomizationDraft
from auto_listing.domain.operations import QuantityPriceRange


class DraftCategory(BaseModel):
    """保存工作流确认的类目及初始化时使用的实时 Schema 快照标识。"""

    category_id: int
    name: str
    scene: str
    schema_hash: str


class DraftAttribute(BaseModel):
    """保存一个普通属性的填写规则、合法选项和值与文本。"""

    name: str
    property_id: int
    label: str
    ui_type: str
    field_type: str
    required: bool
    options: list[SchemaOption] = Field(default_factory=list)
    customizable: bool = False
    rules: dict[str, JsonValue] = Field(default_factory=dict)
    value: JsonValue | None = None
    text: str | None = None


class DraftSaleValue(BaseModel):
    """保存一个销售属性值以及可选 SKU 图片映射。"""

    value: JsonValue
    text: str
    image_url: str | None = None


class DraftSaleProperty(BaseModel):
    """保存销售属性规则和用户当前选择的值列表。"""

    name: str
    property_id: int
    label: str
    required: bool
    support_img: bool
    customizable: bool = False
    rules: dict[str, JsonValue] = Field(default_factory=dict)
    options: list[SchemaOption] = Field(default_factory=list)
    values: list[DraftSaleValue] = Field(default_factory=list)


class DraftSku(BaseModel):
    """保存一个销售属性组合及必须由用户提供的商业字段。"""

    combination_key: str
    sale_values: dict[str, JsonValue]
    price: str | None = None
    stock: int | None = Field(default=None, ge=0)
    sku_code: str = ""
    barcode: str = ""
    sku_id: str = ""
    style_code: str = ""
    image_binding_key: str = ""
    image_url: str | None = None
    weight_g: Decimal | None = Field(default=None, gt=0)
    length_cm: Decimal | None = Field(default=None, gt=0)
    width_cm: Decimal | None = Field(default=None, gt=0)
    height_cm: Decimal | None = Field(default=None, gt=0)


class DraftPricingMode(StrEnum):
    """区分最终互斥的规格报价与数量报价。"""

    SPECIFICATION = "specification"
    QUANTITY = "quantity"


class DraftPricing(BaseModel):
    """保存报价方式、运营数量阶梯和库存汇总。"""

    mode: DraftPricingMode = DraftPricingMode.SPECIFICATION
    quantity_ranges: list[QuantityPriceRange] = Field(default_factory=list)
    quantity_cost: Decimal | None = None
    total_sales: int | None = Field(default=None, ge=0)
    matched_rule_id: str = ""
    rule_version: str = ""


class DraftImages(BaseModel):
    """保存上架商品的主图、详情图和 SKU 图。"""

    main_images: list[str] = Field(default_factory=list)
    detail_images: list[str] = Field(default_factory=list)
    sku_images: list[str] = Field(default_factory=list)
    sku_image_bindings: dict[str, str] = Field(default_factory=dict)


class DraftVideos(BaseModel):
    """保存主图视频和介绍视频的来源配置：URL 或 inputs/ 相对路径二选一。"""

    main_video_url: str | None = None
    main_video_local_path: str | None = None
    intro_video_url: str | None = None
    intro_video_local_path: str | None = None






class IntelligentDetailPage(BaseModel):
    """保存智能详情页的元数据和编辑器返回的HTML内容。"""

    status: str = "pending"
    render_mode: str = "intelligent"
    recognise_id: str | None = None
    page_id: str | None = None
    page_content: str | None = None
    editor_url: str | None = None
    last_updated: datetime | None = None
    downgrade_reason: str | None = None
    downgraded_at: datetime | None = None

    @model_validator(mode="after")
    def infer_legacy_completed_status(self) -> "IntelligentDetailPage":
        """兼容旧草稿：已有 HTML 但没有状态字段时视为已完成。"""
        if self.page_content and self.status == "pending":
            self.status = "completed"
        return self


class MeasurementFiles(BaseModel):
    """引用同一任务内的两张实测照片，允许暂未匹配规格。"""

    weight: str = Field(pattern=r"^[a-f0-9]{64}\.(jpg|png)$")
    dimensions: str = Field(pattern=r"^[a-f0-9]{64}\.(jpg|png)$")


class MeasurementPhotos(MeasurementFiles):
    """已经绑定到同一打包规格的实测照片。"""

    sku_key: str = Field(min_length=1)

    @property
    def paths(self) -> tuple[str, str]:
        """列出当前规格的重量和尺寸实测图路径。"""
        return f"review/media/{self.weight}", f"review/media/{self.dimensions}"


class CustomProductAttribute(BaseModel):
    """1688 自定义属性名和值，具体内容由运营填写。"""

    model_config = {"str_strip_whitespace": True}
    propName: str = Field(min_length=1, max_length=10)
    text: str = Field(min_length=1, max_length=50)


class ProductDraft(BaseModel):
    """作为断点恢复和后续 Payload 生成的内部唯一草稿。"""

    job_id: str
    revision: int = Field(default=0, ge=0)
    category: DraftCategory
    title_candidates: list[str] = Field(default_factory=list)
    selected_title: str = ""
    custom_attributes: list[CustomProductAttribute] = Field(default_factory=list, max_length=3)
    attributes: dict[str, DraftAttribute] = Field(default_factory=dict)
    sale_properties: dict[str, DraftSaleProperty] = Field(default_factory=dict)
    skus: list[DraftSku] = Field(default_factory=list)
    images: DraftImages = Field(default_factory=DraftImages)
    measurement: MeasurementPhotos | list[MeasurementPhotos] | None = None
    videos: DraftVideos = Field(default_factory=DraftVideos)
    intelligent_detail: IntelligentDetailPage | None = None
    logistics: dict[str, JsonValue] = Field(default_factory=dict)
    trade: dict[str, JsonValue] = Field(default_factory=dict)
    pricing: DraftPricing = Field(default_factory=DraftPricing)
    customization: CustomizationDraft | None = None
    operations_sha256: str = ""
    confirmed: bool = False
    created_at: datetime
    updated_at: datetime

    @field_validator("measurement")
    @classmethod
    def unique_measurement_skus(cls, value):
        """兼容原单组草稿，多组时每个 SKU 只提交一对照片。"""
        if isinstance(value, list) and len({pair.sku_key for pair in value}) != len(value):
            raise ValueError("同一规格只能提交一组实测图")
        return value or None

    @property
    def measurement_pairs(self) -> list[MeasurementPhotos]:
        """将历史单组和多规格照片统一为有序列表。"""
        if isinstance(self.measurement, MeasurementPhotos):
            return [self.measurement]
        return self.measurement or []


class DraftValidationIssue(BaseModel):
    """表示草稿中一个可定位、可展示且会阻止确认的校验问题。"""

    code: str
    field: str
    message: str
    severity: str = "error"


def create_product_draft(
    job_id: str,
    category: DraftCategory,
    **values: object,
) -> ProductDraft:
    """使用统一时间戳创建内部商品草稿。"""
    now = datetime.now(UTC)
    return ProductDraft.model_validate(
        {
            "job_id": job_id,
            "category": category,
            "created_at": now,
            "updated_at": now,
            **values,
        }
    )
