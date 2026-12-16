"""生图 API 2.0 的本地输入与服务边界 DTO，不包含生图执行逻辑。"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ImageAPIError(RuntimeError):
    """生图服务边界的结构化错误。"""

    def __init__(self, code, message, status=0, details=None):
        """保存错误代码、HTTP 状态及字段问题。"""
        super().__init__(message)
        self.code, self.status, self.details = code, status, details or []


class ImageInputModel(BaseModel):
    """拒绝废弃或未知入参的公共边界模型。"""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ImageClaims(ImageInputModel):
    """用户确认的包装说明和宣称边界。"""

    packaging_notes: list[str] = Field(default_factory=list)
    forbidden_claims: list[str] = Field(default_factory=list)
    unknown_facts: list[str] = Field(default_factory=list)


class ImageVariant(ImageInputModel):
    """稳定视觉规格及其原图依据。"""

    client_variant_id: str = Field(min_length=1, max_length=160)
    color_name: str = Field(min_length=1)
    image_asset_id: str | None = None
    reference_asset_id: str | None = None
    is_main: bool = False


class ImageGenerationInput(ImageInputModel):
    """一次生成版本的完整本地业务输入。"""

    product_name: str = Field(min_length=1)
    product_asset_ids: list[str] = Field(min_length=1, max_length=6)
    front_asset_id: str
    ai_mine_asset_id: str | None = None
    detail_asset_ids: list[str] = Field(default_factory=list)
    variants: list[ImageVariant] = Field(min_length=1)
    params: dict[str, str | int | float] = Field(default_factory=dict)
    business_positioning: list[str] = Field(default_factory=list)
    claim_constraints: ImageClaims = Field(default_factory=ImageClaims)

    @model_validator(mode="after")
    def material_references(self):
        """校验原图用途、主规格与同规格引用的一致性。"""
        shared = self.product_asset_ids + self.detail_asset_ids
        if self.front_asset_id not in self.product_asset_ids:
            raise ValueError("正面图必须选自商品原图")
        if self.ai_mine_asset_id and self.ai_mine_asset_id not in shared:
            raise ValueError("AI 挖掘依据必须选自商品或细节原图")
        if sum(v.is_main for v in self.variants) != 1:
            raise ValueError("请明确选择一个主规格")
        if len({v.client_variant_id for v in self.variants}) != len(self.variants):
            raise ValueError("视觉规格编号不能重复")
        independent = shared + [v.image_asset_id for v in self.variants if v.image_asset_id]
        if len(independent) != len(set(independent)):
            raise ValueError("相同原图请使用引用，不能重复充当独立素材")
        for variant in self.variants:
            if variant.image_asset_id and variant.reference_asset_id:
                raise ValueError("规格独立原图与同规格引用只能选一个")
            if not variant.image_asset_id:
                if not variant.reference_asset_id and variant.is_main:
                    variant.reference_asset_id = self.front_asset_id
                if variant.reference_asset_id not in shared:
                    raise ValueError("每个非主规格需要明确的同规格原图")
        return self


class RemoteImage(BaseModel):
    """远端原始文件的可核验元信息。"""

    image_id: str
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    mime: Literal["image/png", "image/jpeg", "image/webp"]
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    byte_size: int = Field(gt=0)


class ImageTaskSnapshot(BaseModel):
    """生图 API 返回的精简任务事实。"""

    protocol_version: Literal["2.0"]
    task_id: str
    client_request_id: str
    client_task_id: str
    generation_revision: int
    run_no: int
    status: Literal[
        "queued", "running", "waiting_review", "blocked", "stopping", "stopped", "done", "failed"
    ]
    reason: dict | None = None
    available_actions: list[Literal["review", "resume", "resume_with_replay", "stop", "delivery"]]
    progress: dict[str, int]
    command: dict


class ImageReviewItem(ImageInputModel):
    """一个图位绑定候选版本的审核决定。"""

    image_key: str
    decision: Literal["approve", "reject", "use_attempt", "drop"]
    attempt_id: int | None = None
    reason: str = ""
    target: Literal["writer", "copy", "plan"] = "writer"


class ImageReviewCommand(ImageInputModel):
    """绑定轮次、审核凭据和命令键的整轮决定。"""

    command_id: str = Field(min_length=1, max_length=160)
    expected_run_no: int = Field(ge=1)
    review_token: str = Field(min_length=1)
    reviewer: str = ""
    items: list[ImageReviewItem] = Field(min_length=1)


class ImageResumeCommand(ImageInputModel):
    """明确恢复原任务及可选计费重发授权。"""

    command_id: str = Field(min_length=1, max_length=160)
    expected_run_no: int = Field(ge=1)
    allow_uncertain_replay: bool = False


class ImageStopCommand(ImageInputModel):
    """停止意图的稳定命令身份。"""

    command_id: str = Field(min_length=1, max_length=160)


class DeliverySlot(BaseModel):
    """交付图位的角色、顺序与视觉规格关联。"""

    image_key: str
    image_type: str
    role: Literal["main", "detail", "sku"]
    position: int = Field(ge=1)
    client_variant_id: str | None = None


class DeliveredImage(DeliverySlot, RemoteImage):
    """已终审成品及原始文件元信息。"""

    review_status: Literal["approved", "accepted"]


class ImageDelivery(BaseModel):
    """固定生成版本的不可变成品清单。"""

    task_id: str
    generation_revision: int
    run_no: int
    delivery_revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    complete: bool
    images: list[DeliveredImage]
    dropped: list[DeliverySlot]


class ImageGenerationRecord(BaseModel):
    """本地生成意图、远端事实和导入结果。"""

    task_id: str
    session_id: str
    generation_revision: int
    # 旧记录直接用上架任务号，必须沿用原绑定来查询、审核和交付。
    client_task_id: str = Field(default_factory=lambda data: data["task_id"])
    client_request_id: str
    input: ImageGenerationInput
    materials: dict[str, dict]
    remote_materials: dict[str, RemoteImage] = Field(default_factory=dict)
    request: dict | None = None
    remote: ImageTaskSnapshot | None = None
    phase: Literal["prepared", "creating", "active", "create_failed", "stopped"] = "prepared"
    selected: bool = True
    last_error: str | None = None
    delivery: ImageDelivery | None = None
    imported_files: dict[str, dict] = Field(default_factory=dict)
    import_status: Literal["pending", "downloading", "ready", "adopted", "manual_required"] = (
        "pending"
    )
    sku_bindings: dict[str, list[str]] = Field(default_factory=dict)
    adopted_fingerprint: str | None = None
    manual_takeover: bool = False
    stop_requested: bool = False
