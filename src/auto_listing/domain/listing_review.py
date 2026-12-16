"""可缺项保存的商品工作资料，独立于通过校验的正式草稿。"""

from datetime import UTC, datetime

from pydantic import BaseModel, Field, JsonValue

from auto_listing.domain.draft import DraftCategory, DraftValidationIssue, MeasurementFiles, MeasurementPhotos, ProductDraft


class WorkingProduct(ProductDraft):
    """保存允许缺失字段的待审核商品资料。"""
    category: DraftCategory | None = None


class ListingReview(BaseModel):
    """记录商品资料版本、候选结果和审核状态。"""
    task_id: str
    revision: int = 0
    publish_policy: str = "CONFIRM_BEFORE_PUBLISH"
    manual_required: bool = False
    collection_complete: bool = False
    capability_retries: dict[str, int] = Field(default_factory=dict)
    retrying_capabilities: list[str] = Field(default_factory=list)
    pending_candidates: list[str] = Field(default_factory=list)
    confirmed_revision: int | None = None
    image_generation: dict[str, JsonValue] = Field(default_factory=dict)
    image_replacements: dict[str, dict[str, JsonValue]] = Field(default_factory=dict)
    input_context: dict[str, JsonValue] = Field(default_factory=dict)
    category_resolution: dict[str, JsonValue] = Field(default_factory=dict)
    assembled_revision: int | None = None
    product: WorkingProduct
    pending_measurement: MeasurementFiles | None = None
    measurement_choices: dict[str, list[dict[str, str]]] = Field(default_factory=dict)
    measurement_suggestions: list[MeasurementPhotos] = Field(default_factory=list)
    manual_fields: list[str] = Field(default_factory=list)
    sources: dict[str, str] = Field(default_factory=dict)
    candidates: dict[str, JsonValue] = Field(default_factory=dict)
    failures: dict[str, str] = Field(default_factory=dict)
    issues: list[DraftValidationIssue] = Field(default_factory=list)
    prepared_revision: int | None = None
    payload_sha256: str | None = None
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
