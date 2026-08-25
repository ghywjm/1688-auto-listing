"""提供外部工作流可直接调用的无状态 1688 物流查询接口。"""

from collections.abc import Mapping
from typing import Never, Protocol

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field

from auto_listing.domain.errors import (
    AlibabaApiError,
    AlibabaResponseError,
    TaskNotFoundError,
    WorkflowInputError,
)
from auto_listing.services.shop_credential_manager import TokenRefreshError
from auto_listing.storage.shop_credential_repository import ShopCredentialNotFoundError


class WorkflowLogisticsServiceProtocol(Protocol):
    """声明物流工作流路由所需的1688只读查询能力。"""

    def list_send_goods_addresses(self) -> list[dict[str, object]]:
        """返回当前授权卖家的发货地址列表。"""
        ...

    def get_freight_templates(
        self,
        category_id: int,
        address_id: int | None = None,
    ) -> list[dict[str, object]]:
        """返回当前类目和发货地址可用的运费模板。"""
        ...

    def list_my_freight_templates(
        self,
        template_id: int | None = None,
        *,
        query_sub_template: bool = False,
        query_rate: bool = False,
    ) -> list[dict[str, object]]:
        """返回当前授权卖家的物流模板详情。"""
        ...


class WorkflowSendGoodsAddress(BaseModel):
    """表示可安全暴露给公网工作流的发货地址。"""

    id: int = Field(gt=0)
    label: str
    country: str = ""
    province: str = ""
    city: str = ""
    area: str = ""
    address_name: str = ""
    least_code: str = ""
    address_type: str = ""
    is_default: bool = False


class WorkflowSendGoodsAddressListResponse(BaseModel):
    """表示当前授权店铺的发货地址候选。"""

    addresses: list[WorkflowSendGoodsAddress]


class WorkflowTaskRequest(BaseModel):
    """表示属性工作流调用所属的已持久化任务。"""

    task_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")


class WorkflowFreightTemplateListRequest(WorkflowTaskRequest):
    """表示按类目和发货地址查询可用模板的条件。"""

    category_id: int = Field(gt=0)
    address_id: int = Field(gt=0)


class WorkflowFreightTemplateOption(BaseModel):
    """表示可供工作流选择的最小运费模板信息。"""

    id: int = Field(ge=0)
    name: str


class WorkflowFreightTemplateListResponse(BaseModel):
    """表示当前类目与发货地址可用的模板候选。"""

    templates: list[WorkflowFreightTemplateOption]


class WorkflowFreightTemplateDetailsRequest(WorkflowTaskRequest):
    """表示卖家物流模板详情查询条件。"""

    template_id: int | None = Field(default=None, ge=0)
    query_sub_template: bool = False
    query_rate: bool = False


class WorkflowFreightTemplateDetail(BaseModel):
    """表示不含商家身份信息的物流模板详情。"""

    id: int = Field(ge=0)
    name: str
    status: int | str | None = None
    from_area_code: str = ""
    address: str = ""
    remark: str = ""


class WorkflowFreightTemplateDetailsResponse(BaseModel):
    """表示指定物流模板的详情结果。"""

    templates: list[WorkflowFreightTemplateDetail]


def _logistics_service(
    request: Request,
    task_id: str,
) -> WorkflowLogisticsServiceProtocol:
    """读取应用中装配的无状态物流查询服务。"""
    resolver = request.app.state.task_alibaba_client_resolver
    if resolver is not None:
        return resolver.for_task(task_id)
    service = request.app.state.workflow_logistics_service
    if service is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="1688物流查询服务尚未配置",
        )
    return service


def _address_label(raw: Mapping[str, object]) -> str:
    """将官方三级分隔地址转换为稳定且可读的展示文本。"""
    full_address = str(raw.get("fullAddress") or "").strip()
    if full_address:
        return " ".join(part.strip() for part in full_address.split("^^^") if part.strip())
    return " ".join(
        part
        for part in (
            str(raw.get("provinceName") or "").strip(),
            str(raw.get("cityName") or "").strip(),
            str(raw.get("areaName") or "").strip(),
            str(raw.get("addressName") or "").strip(),
        )
        if part
    )


def _normalize_address(raw: Mapping[str, object]) -> WorkflowSendGoodsAddress:
    """只保留地址选择所需字段，主动丢弃电话、联系人和用户身份。"""
    address_id = raw.get("id")
    if address_id in (None, ""):
        raise AlibabaResponseError("发货地址结果缺少 id")
    return WorkflowSendGoodsAddress(
        id=_required_int(address_id, "发货地址 id"),
        label=_address_label(raw),
        country=str(raw.get("country") or ""),
        province=str(raw.get("provinceName") or ""),
        city=str(raw.get("cityName") or ""),
        area=str(raw.get("areaName") or ""),
        address_name=str(raw.get("addressName") or ""),
        least_code=str(raw.get("leastCode") or ""),
        address_type=str(raw.get("addressType") or ""),
        is_default=bool(raw.get("isDefault", False)),
    )


def _normalize_template_option(
    raw: Mapping[str, object],
) -> WorkflowFreightTemplateOption:
    """将可用模板缩减为选择所需的 ID 和名称。"""
    template_id = raw.get("id")
    if template_id in (None, ""):
        raise AlibabaResponseError("运费模板结果缺少 id")
    return WorkflowFreightTemplateOption(
        id=_required_int(template_id, "运费模板 id"),
        name=str(raw.get("name") or template_id),
    )


def _normalize_template_detail(
    raw: Mapping[str, object],
) -> WorkflowFreightTemplateDetail:
    """过滤 memberId 等身份字段并标准化模板详情。"""
    template_id = raw.get("id")
    if template_id in (None, ""):
        raise AlibabaResponseError("物流模板详情缺少 id")
    raw_status = raw.get("status")
    normalized_status = raw_status if isinstance(raw_status, (int, str)) else None
    return WorkflowFreightTemplateDetail(
        id=_required_int(template_id, "物流模板详情 id"),
        name=str(raw.get("name") or template_id),
        status=normalized_status,
        from_area_code=str(raw.get("fromAreaCode") or ""),
        address=str(raw.get("addressCodeText") or ""),
        remark=str(raw.get("remark") or ""),
    )


def _required_int(value: object, field: str) -> int:
    """将外部接口的整数或整数字符串字段转成整数，否则抛出稳定错误。"""
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise AlibabaResponseError(f"{field} 不是合法整数")
    try:
        return int(value)
    except ValueError as exc:
        raise AlibabaResponseError(f"{field} 不是合法整数") from exc


def _raise_http_error(exc: Exception) -> Never:
    """把输入和1688网关错误转换为稳定HTTP语义。"""
    if isinstance(exc, TaskNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if isinstance(exc, (WorkflowInputError, ShopCredentialNotFoundError)):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if isinstance(exc, TokenRefreshError):
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if isinstance(exc, ValueError):
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if isinstance(exc, (AlibabaApiError, AlibabaResponseError)):
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    raise exc


def create_logistics_workflow_router() -> APIRouter:
    """创建供外部工作流调用的1688物流查询路由。"""
    router = APIRouter(prefix="/workflow/1688/logistics")

    @router.post(
        "/addresses/list",
        response_model=WorkflowSendGoodsAddressListResponse,
    )
    def list_addresses(
        body: WorkflowTaskRequest,
        request: Request,
    ) -> WorkflowSendGoodsAddressListResponse:
        """查询并返回不含联系人和电话的店铺发货地址。"""
        try:
            addresses = _logistics_service(
                request,
                body.task_id,
            ).list_send_goods_addresses()
            return WorkflowSendGoodsAddressListResponse(
                addresses=[_normalize_address(item) for item in addresses]
            )
        except HTTPException:
            raise
        except Exception as exc:
            _raise_http_error(exc)
            raise AssertionError("异常转换函数必须抛出异常") from exc

    @router.post(
        "/freight-templates/list",
        response_model=WorkflowFreightTemplateListResponse,
    )
    def list_freight_templates(
        body: WorkflowFreightTemplateListRequest,
        request: Request,
    ) -> WorkflowFreightTemplateListResponse:
        """按类目和发货地址返回可供选择的运费模板。"""
        try:
            templates = _logistics_service(request, body.task_id).get_freight_templates(
                body.category_id,
                body.address_id,
            )
            return WorkflowFreightTemplateListResponse(
                templates=[_normalize_template_option(item) for item in templates]
            )
        except HTTPException:
            raise
        except Exception as exc:
            _raise_http_error(exc)
            raise AssertionError("异常转换函数必须抛出异常") from exc

    @router.post(
        "/freight-templates/details",
        response_model=WorkflowFreightTemplateDetailsResponse,
    )
    def list_freight_template_details(
        body: WorkflowFreightTemplateDetailsRequest,
        request: Request,
    ) -> WorkflowFreightTemplateDetailsResponse:
        """查询指定卖家物流模板的详情和可选子模板费率。"""
        try:
            templates = _logistics_service(
                request,
                body.task_id,
            ).list_my_freight_templates(
                body.template_id,
                query_sub_template=body.query_sub_template,
                query_rate=body.query_rate,
            )
            return WorkflowFreightTemplateDetailsResponse(
                templates=[_normalize_template_detail(item) for item in templates]
            )
        except HTTPException:
            raise
        except Exception as exc:
            _raise_http_error(exc)
            raise AssertionError("异常转换函数必须抛出异常") from exc

    return router
