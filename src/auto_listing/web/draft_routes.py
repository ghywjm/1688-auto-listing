"""定义内部商品草稿初始化、读取、局部编辑和内容确认接口。"""

from typing import Protocol

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field, JsonValue

from auto_listing.domain.draft import (
    DraftImages,
    DraftSaleValue,
    DraftSku,
    ProductDraft,
)
from auto_listing.domain.errors import (
    DraftNotFoundError,
    DraftValidationError,
    InvalidJobIdError,
    InvalidStateTransitionError,
    JobNotFoundError,
    RevisionConflictError,
    WorkflowOutputError,
)


class DraftWorkflowProtocol(Protocol):
    """声明草稿路由使用的初始化、编辑和确认能力。"""

    def initialize(self, job_id: str) -> ProductDraft:
        """初始化或读取现有草稿。"""
        ...

    def get(self, job_id: str) -> ProductDraft:
        """读取现有草稿。"""
        ...

    def update_title(self, job_id: str, revision: int, title: str) -> ProductDraft:
        """保存人工标题。"""
        ...

    def update_attributes(
        self, job_id: str, revision: int, updates: dict[str, dict[str, object]]
    ) -> ProductDraft:
        """保存普通属性值。"""
        ...

    def update_sale_properties(
        self, job_id: str, revision: int, updates: dict[str, list[DraftSaleValue]]
    ) -> ProductDraft:
        """保存销售属性并生成 SKU。"""
        ...

    def update_skus(
        self, job_id: str, revision: int, skus: list[DraftSku]
    ) -> ProductDraft:
        """保存 SKU 商业值。"""
        ...

    def update_images(
        self, job_id: str, revision: int, images: DraftImages
    ) -> ProductDraft:
        """保存三类图片分组。"""
        ...

    def update_terms(
        self,
        job_id: str,
        revision: int,
        logistics: dict[str, object],
        trade: dict[str, object],
    ) -> ProductDraft:
        """保存交易和物流草稿字段。"""
        ...

    def approve(self, job_id: str, revision: int) -> ProductDraft:
        """确认草稿内容。"""
        ...


class RevisionRequest(BaseModel):
    """表示所有草稿写操作必须携带的当前版本。"""

    revision: int = Field(ge=0)


class TitleUpdateRequest(RevisionRequest):
    """表示人工选择或编辑后的商品标题。"""

    selected_title: str


class AttributeValueRequest(BaseModel):
    """表示普通属性同时保存的真实值与展示文本。"""

    value: JsonValue | None = None
    text: str | None = None


class AttributesUpdateRequest(RevisionRequest):
    """表示一批普通属性局部更新。"""

    attributes: dict[str, AttributeValueRequest]


class SalePropertiesUpdateRequest(RevisionRequest):
    """表示销售属性完整选择，用于重新生成 SKU。"""

    sale_properties: dict[str, list[DraftSaleValue]]


class SkusUpdateRequest(RevisionRequest):
    """表示当前全部 SKU 组合及人工商业字段。"""

    skus: list[DraftSku]


class ImagesUpdateRequest(RevisionRequest):
    """表示人工排序和映射后的三类图片。"""

    images: DraftImages


class TermsUpdateRequest(RevisionRequest):
    """表示人工填写的交易和物流草稿字段。"""

    logistics: dict[str, JsonValue] = Field(default_factory=dict)
    trade: dict[str, JsonValue] = Field(default_factory=dict)


def _workflow(request: Request) -> DraftWorkflowProtocol:
    """取得应用中的草稿编排器，未装配时返回 503。"""
    value = request.app.state.draft_workflow
    if value is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="商品草稿工作流尚未配置",
        )
    return value


def _raise_http_error(exc: Exception) -> None:
    """把草稿领域异常转换为页面可处理的稳定 HTTP 状态。"""
    if isinstance(exc, (JobNotFoundError, DraftNotFoundError)):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if isinstance(exc, InvalidJobIdError):
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if isinstance(exc, RevisionConflictError):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if isinstance(exc, DraftValidationError):
        detail = [issue.model_dump(mode="json") for issue in exc.issues]
        raise HTTPException(status_code=422, detail=detail) from exc
    if isinstance(exc, (WorkflowOutputError, InvalidStateTransitionError)):
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    raise exc


def _call(action: object) -> ProductDraft:
    """执行路由动作并统一转换领域异常。"""
    try:
        return action()
    except HTTPException:
        raise
    except Exception as exc:
        _raise_http_error(exc)
        raise AssertionError("异常转换函数必须抛出异常") from exc


def create_draft_router() -> APIRouter:
    """创建草稿初始化、读取、五类编辑和确认路由。"""
    router = APIRouter(prefix="/api/jobs/{job_id}/draft")

    @router.post("/initialize", response_model=ProductDraft)
    def initialize(job_id: str, request: Request) -> ProductDraft:
        """首次从任务产物生成草稿，已有草稿时直接返回。"""
        return _call(lambda: _workflow(request).initialize(job_id))

    @router.get("", response_model=ProductDraft)
    def get_draft(job_id: str, request: Request) -> ProductDraft:
        """读取指定任务当前草稿和 revision。"""
        return _call(lambda: _workflow(request).get(job_id))

    @router.put("/title", response_model=ProductDraft)
    def update_title(
        job_id: str, body: TitleUpdateRequest, request: Request
    ) -> ProductDraft:
        """保存人工标题。"""
        return _call(
            lambda: _workflow(request).update_title(
                job_id, body.revision, body.selected_title
            )
        )

    @router.put("/attributes", response_model=ProductDraft)
    def update_attributes(
        job_id: str, body: AttributesUpdateRequest, request: Request
    ) -> ProductDraft:
        """保存普通属性值和文本。"""
        updates = {
            name: value.model_dump(mode="json")
            for name, value in body.attributes.items()
        }
        return _call(
            lambda: _workflow(request).update_attributes(
                job_id, body.revision, updates
            )
        )

    @router.put("/sale-properties", response_model=ProductDraft)
    def update_sale_properties(
        job_id: str, body: SalePropertiesUpdateRequest, request: Request
    ) -> ProductDraft:
        """保存销售属性并返回重新生成的 SKU。"""
        return _call(
            lambda: _workflow(request).update_sale_properties(
                job_id, body.revision, body.sale_properties
            )
        )

    @router.put("/skus", response_model=ProductDraft)
    def update_skus(
        job_id: str, body: SkusUpdateRequest, request: Request
    ) -> ProductDraft:
        """保存当前 SKU 组合的价格、库存、编码和图片。"""
        return _call(
            lambda: _workflow(request).update_skus(job_id, body.revision, body.skus)
        )

    @router.put("/image-groups", response_model=ProductDraft)
    def update_images(
        job_id: str, body: ImagesUpdateRequest, request: Request
    ) -> ProductDraft:
        """保存三类图片排序和分组。"""
        return _call(
            lambda: _workflow(request).update_images(
                job_id, body.revision, body.images
            )
        )

    @router.put("/terms", response_model=ProductDraft)
    def update_terms(
        job_id: str, body: TermsUpdateRequest, request: Request
    ) -> ProductDraft:
        """保存人工填写的交易和物流草稿字段。"""
        return _call(
            lambda: _workflow(request).update_terms(
                job_id, body.revision, body.logistics, body.trade
            )
        )

    @router.post("/approve-content", response_model=ProductDraft)
    def approve(
        job_id: str, body: RevisionRequest, request: Request
    ) -> ProductDraft:
        """完成内容校验并标记人工确认，不执行 1688 发布。"""
        return _call(lambda: _workflow(request).approve(job_id, body.revision))

    return router
