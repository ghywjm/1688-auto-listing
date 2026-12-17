"""提供运营配置在线查看、编辑和上传接口。"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, UploadFile, status
from fastapi.responses import FileResponse
from openpyxl import Workbook
from pydantic import BaseModel, Field, ValidationError, model_validator

from auto_listing.domain.errors import AutoListingError, WorkflowInputError
from auto_listing.domain.operations import QuantityPriceRange
from auto_listing.services.operations_workbook_service import (
    SETTINGS_COLUMNS,
    SHEET_COLUMNS,
    OperationsProfileResolver,
    ProfitMargins,
    calculate_quantity_ranges,
    check_price_steps,
    match_freight_template,
    operations_workbook_for_shop,
)
from auto_listing.web.logistics_routes import _normalize_template_option
from auto_listing.web.shop_scope import require_shop, shop_runtime

_XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class LogisticsProfileRow(BaseModel):
    """物流配置表的一行数据。"""

    model_config = {"populate_by_name": True, "str_strip_whitespace": True}

    style_code: str = Field(alias="款式编码", pattern="^[^=]", serialization_alias="style_code")
    freight_template_name: str = Field(
        alias="运费模板名称", pattern="^[^=]", serialization_alias="freight_template_name"
    )
    freight_template_id: int | None = Field(
        default=None, alias="运费模板ID", gt=0, serialization_alias="freight_template_id"
    )


class PricingRuleRow(BaseModel):
    """数量报价表的一行数据。"""

    model_config = {"populate_by_name": True, "str_strip_whitespace": True}

    sku_code: str | None = Field(
        default=None, alias="商品编码", pattern="^[^=]", serialization_alias="sku_code",
        exclude_if=lambda v: v is None,
    )
    style_code: str | None = Field(
        default=None, alias="款式编码", pattern="^[^=]", serialization_alias="style_code",
        exclude_if=lambda v: v is None,
    )
    begin_amount: int = Field(alias="起订量", gt=0, serialization_alias="begin_amount")
    unit_price: float = Field(alias="单价", gt=0, multiple_of=0.0001, serialization_alias="unit_price")

    @model_validator(mode="after")
    def validate_code(self):
        if bool(self.sku_code) == bool(self.style_code):
            raise ValueError("请填写商品编码，不能同时填写旧款式编码")
        return self


class OperationsConfig(BaseModel):
    """运营配置的完整数据结构。"""

    logistics_profiles: list[LogisticsProfileRow]
    pricing_rules: list[PricingRuleRow]
    minimum_order: Literal[1, 2] = 1
    profit_margins: ProfitMargins | None = Field(default=None, exclude_if=lambda v: v is None)


class PricingPreview(BaseModel):
    """试算值只用于展示，任务的真实成本来自聚水潭。"""

    cost: Decimal = Field(gt=0, max_digits=16, decimal_places=4)
    minimum_order: Literal[1, 2]
    profit_margins: ProfitMargins | None = None


def _get_operations_workbook_path(request: Request) -> Path:
    """获取运营配置文件路径，未配置时返回503。"""
    settings = getattr(request.app.state, "settings", None)
    if settings is None or not hasattr(settings, "resolved_operations_workbook"):
        raise HTTPException(status_code=503, detail="运营配置路径尚未配置")
    return operations_workbook_for_shop(
        settings.resolved_operations_workbook, request.state.shop_id or "jumiao"
    )


def _read_operations_config(source: Path | BytesIO) -> OperationsConfig:
    """复用实际业务流程的工作簿格式，上传先在内存中完成校验。"""
    try:
        return OperationsConfig.model_validate(OperationsProfileResolver.read_rows(source))
    except (WorkflowInputError, ValidationError) as exc:
        raise HTTPException(422, detail=f"运营配置校验失败: {exc}") from exc


def _shop_templates(request: Request) -> list[dict[str, object]]:
    """每次读取当前店铺的实时模板，只返回运营选择需要的两个字段。"""
    service = shop_runtime(request).workflow_logistics_service
    if service is None:
        raise HTTPException(503, "本店尚未关联 1688 账号，请先完成授权")
    try:
        return [
            _normalize_template_option(item).model_dump()
            for item in service.list_my_freight_templates()
        ]
    except (AutoListingError, ValidationError) as exc:
        raise HTTPException(502, "无法读取本店运费模板，请检查 1688 授权后重试") from exc


def _save_config(request: Request, config: OperationsConfig) -> OperationsConfig:
    """在线保存和导入走同一入口，整表校验通过后才替换本店工作簿。"""
    path = _get_operations_workbook_path(request)
    prices: dict[tuple[str, str], list[tuple[int, Decimal]]] = defaultdict(list)
    for rule in config.pricing_rules:
        key = ("商品", rule.sku_code) if rule.sku_code else ("款式", rule.style_code)
        prices[key].append((rule.begin_amount, Decimal(str(rule.unit_price))))
    for (kind, code), steps in prices.items():
        try:
            check_price_steps(steps)
        except WorkflowInputError as exc:
            raise HTTPException(422, f"{kind}“{code}”的报价无效，{exc}") from exc

    templates = _shop_templates(request) if config.logistics_profiles else []
    seen: set[str] = set()
    problems: list[str] = []
    for row in config.logistics_profiles:
        if row.style_code in seen:
            problems.append(f"物流配置中款式“{row.style_code}”重复")
            continue
        seen.add(row.style_code)
        try:
            matched = match_freight_template(
                templates,
                style_code=row.style_code,
                name=row.freight_template_name,
                template_id=row.freight_template_id,
            )
        except WorkflowInputError as exc:
            problems.append(str(exc))
            continue
        if matched.freight_template_name != row.freight_template_name:
            problems.append(f"款式“{row.style_code}”的模板 ID 与名称不一致，请重新选择")
        row.freight_template_id = matched.freight_template_id
    if problems:
        raise HTTPException(422, "\n".join(problems))
    _save_workbook(path, _workbook_bytes(config))
    return config


def _workbook_bytes(config: OperationsConfig) -> bytes:
    """将编辑后的数据或新店空模板转换为同样格式的 Excel。"""
    workbook = Workbook()
    workbook.remove(workbook.active)  # 删除默认工作表

    # 写入物流配置表
    logistics_sheet = workbook.create_sheet("logistics_profiles")
    logistics_sheet.append(SHEET_COLUMNS["logistics_profiles"])
    for logistics_row in config.logistics_profiles:
        logistics_sheet.append(
            [
                logistics_row.style_code,
                logistics_row.freight_template_name,
                logistics_row.freight_template_id,
            ]
        )

    # 写入数量报价表
    pricing_sheet = workbook.create_sheet("pricing_rules")
    legacy = any(row.style_code for row in config.pricing_rules)
    columns = SHEET_COLUMNS["pricing_rules"]
    pricing_sheet.append((*columns, "款式编码") if legacy else columns)
    for pricing_row in config.pricing_rules:
        pricing_sheet.append(
            [
                pricing_row.sku_code,
                pricing_row.begin_amount,
                pricing_row.unit_price,
                *([pricing_row.style_code] if legacy else []),
            ]
        )

    settings = workbook.create_sheet("pricing_settings")
    settings.append(SETTINGS_COLUMNS)
    margins = config.profit_margins or {}
    blank = (None, None, None)
    settings.append([config.minimum_order, *margins.get("1", blank), *margins.get("2", blank)])

    output = BytesIO()
    try:
        workbook.save(output)
    finally:
        workbook.close()
    return output.getvalue()


def _save_workbook(path: Path, content: bytes) -> None:
    """首次保存创建本店目录，工作簿写完后再替换该店原文件。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as directory:
        staged = Path(directory) / path.name
        staged.write_bytes(content)
        staged.replace(path)


def create_operations_config_router() -> APIRouter:
    """创建运营配置管理接口。"""
    router = APIRouter(prefix="/api/v2/operations-config", dependencies=[Depends(require_shop)])

    @router.get("/freight-templates")
    def list_freight_templates(request: Request) -> dict[str, list[dict[str, object]]]:
        """按店铺拉取模板，在运营页面无需预先指定商品类目。"""
        return {"templates": _shop_templates(request)}

    @router.post("/pricing-preview")
    def preview_pricing(value: PricingPreview) -> list[QuantityPriceRange]:
        """用当前所选方案试算，不修改工作簿或任务。"""
        try:
            return calculate_quantity_ranges(value.cost, value.minimum_order, value.profit_margins)
        except WorkflowInputError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.get("", response_model=OperationsConfig)
    def get_operations_config(request: Request) -> OperationsConfig:
        """读取当前运营配置内容。"""
        path = _get_operations_workbook_path(request)
        if not path.is_file():
            return OperationsConfig(logistics_profiles=[], pricing_rules=[])
        return _read_operations_config(path)

    @router.put("", response_model=OperationsConfig, status_code=status.HTTP_200_OK)
    def update_operations_config(
        value: OperationsConfig,
        request: Request,
    ) -> OperationsConfig:
        """在线编辑运营配置并保存到Excel。"""
        return _save_config(request, value)

    @router.post("/upload", response_model=OperationsConfig, status_code=status.HTTP_200_OK)
    def upload_operations_config(
        file: UploadFile,
        request: Request,
    ) -> OperationsConfig:
        """上传运营配置Excel文件并替换现有配置。"""
        if not file.filename or not file.filename.endswith(".xlsx"):
            raise HTTPException(
                status_code=422,
                detail="只支持 .xlsx 格式的 Excel 文件",
            )

        return _save_config(request, _read_operations_config(BytesIO(file.file.read())))

    @router.get("/download")
    def download_operations_config(request: Request) -> Response:
        """下载当前店铺工作簿，尚未配置的店铺返回空模板。"""
        path = _get_operations_workbook_path(request)
        if path.is_file():
            return FileResponse(path=path, filename="operations.xlsx", media_type=_XLSX_TYPE)
        return Response(
            _workbook_bytes(OperationsConfig(logistics_profiles=[], pricing_rules=[])),
            headers={"Content-Disposition": 'attachment; filename="operations.xlsx"'},
            media_type=_XLSX_TYPE,
        )

    return router
