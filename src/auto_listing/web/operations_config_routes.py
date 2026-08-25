"""提供运营配置在线查看、编辑和上传接口。"""

from __future__ import annotations

import io
import shutil
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request, UploadFile, status
from openpyxl import Workbook, load_workbook
from pydantic import BaseModel, Field

from auto_listing.services.operations_workbook_service import (
    SHEET_COLUMNS,
    SHOP_LOGISTICS_COLUMNS,
)


class LogisticsProfileRow(BaseModel):
    """物流配置表的一行数据。"""

    model_config = {"populate_by_name": True}

    shop_id: str | None = Field(
        default=None,
        alias="店铺ID",
        min_length=1,
        serialization_alias="shop_id",
    )
    style_code: str = Field(alias="款式编码", min_length=1, serialization_alias="style_code")
    freight_template_name: str = Field(alias="运费模板名称", min_length=1, serialization_alias="freight_template_name")


class PricingRuleRow(BaseModel):
    """数量报价表的一行数据。"""

    model_config = {"populate_by_name": True}

    style_code: str = Field(alias="款式编码", min_length=1, serialization_alias="style_code")
    begin_amount: int = Field(alias="起订量", gt=0, serialization_alias="begin_amount")
    unit_price: float = Field(alias="单价", gt=0, serialization_alias="unit_price")


class OperationsConfig(BaseModel):
    """运营配置的完整数据结构。"""

    logistics_profiles: list[LogisticsProfileRow]
    pricing_rules: list[PricingRuleRow]


class UpdateOperationsConfigRequest(BaseModel):
    """更新运营配置的请求结构。"""

    logistics_profiles: list[dict[str, Any]]
    pricing_rules: list[dict[str, Any]]


def _get_operations_workbook_path(request: Request) -> Path:
    """获取运营配置文件路径，未配置时返回503。"""
    settings = getattr(request.app.state, "settings", None)
    if settings is None or not hasattr(settings, "resolved_operations_workbook"):
        raise HTTPException(status_code=503, detail="运营配置路径尚未配置")
    return settings.resolved_operations_workbook


def _read_operations_config(path: Path) -> OperationsConfig:
    """读取Excel文件并转换为结构化数据。"""
    if not path.is_file():
        raise HTTPException(status_code=404, detail=f"运营配置文件不存在: {path}")

    try:
        workbook = load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"无法读取运营配置文件: {exc}",
        ) from exc

    try:
        if set(workbook.sheetnames) != set(SHEET_COLUMNS):
            raise HTTPException(
                status_code=422,
                detail="运营配置必须包含且仅包含 logistics_profiles 和 pricing_rules 两张表",
            )

        result: dict[str, list[dict[str, Any]]] = {}

        for sheet_name, expected_columns in SHEET_COLUMNS.items():
            worksheet = workbook[sheet_name]
            iterator = worksheet.iter_rows(values_only=True)

            try:
                header = tuple(next(iterator))
            except StopIteration as exc:
                raise HTTPException(
                    status_code=422,
                    detail=f"工作表 {sheet_name} 缺少表头",
                ) from exc

            valid_headers = {expected_columns}
            if sheet_name == "logistics_profiles":
                valid_headers.add(SHOP_LOGISTICS_COLUMNS)
            if header not in valid_headers:
                raise HTTPException(
                    status_code=422,
                    detail=f"工作表 {sheet_name} 列名或顺序不符: 期望 {expected_columns}, 实际 {header}",
                )

            records: list[dict[str, Any]] = []
            for row_number, values in enumerate(iterator, start=2):
                if all(value is None or value == "" for value in values):
                    continue
                if len(values) != len(header):
                    raise HTTPException(
                        status_code=422,
                        detail=f"工作表 {sheet_name} 第 {row_number} 行列数不正确",
                    )
                records.append(dict(zip(header, values, strict=True)))

            result[sheet_name] = records

        return OperationsConfig(
            logistics_profiles=[
                LogisticsProfileRow(**row) for row in result["logistics_profiles"]
            ],
            pricing_rules=[
                PricingRuleRow(**row) for row in result["pricing_rules"]
            ],
        )
    finally:
        workbook.close()


def _write_operations_config(path: Path, config: OperationsConfig) -> None:
    """将结构化数据写入Excel文件。"""
    workbook = Workbook()
    workbook.remove(workbook.active)  # 删除默认工作表

    # 写入物流配置表
    logistics_sheet = workbook.create_sheet("logistics_profiles")
    logistics_sheet.append(SHOP_LOGISTICS_COLUMNS)
    for row in config.logistics_profiles:
        logistics_sheet.append(
            [row.shop_id or "*", row.style_code, row.freight_template_name]
        )

    # 写入数量报价表
    pricing_sheet = workbook.create_sheet("pricing_rules")
    pricing_sheet.append(SHEET_COLUMNS["pricing_rules"])
    for row in config.pricing_rules:
        pricing_sheet.append([row.style_code, row.begin_amount, row.unit_price])

    try:
        workbook.save(path)
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"保存运营配置失败: {exc}",
        ) from exc
    finally:
        workbook.close()


def _validate_excel_file(content: bytes) -> None:
    """校验上传的Excel文件格式和结构。"""
    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:
        raise HTTPException(
            status_code=422,
            detail=f"文件不是有效的 xlsx 格式: {exc}",
        ) from exc

    try:
        if set(workbook.sheetnames) != set(SHEET_COLUMNS):
            raise HTTPException(
                status_code=422,
                detail=f"Excel 必须包含且仅包含 logistics_profiles 和 pricing_rules 两张表，当前: {workbook.sheetnames}",
            )

        for sheet_name, expected_columns in SHEET_COLUMNS.items():
            worksheet = workbook[sheet_name]
            iterator = worksheet.iter_rows(values_only=True)

            try:
                header = tuple(next(iterator))
            except StopIteration as exc:
                raise HTTPException(
                    status_code=422,
                    detail=f"工作表 {sheet_name} 缺少表头",
                ) from exc

            valid_headers = {expected_columns}
            if sheet_name == "logistics_profiles":
                valid_headers.add(SHOP_LOGISTICS_COLUMNS)
            if header not in valid_headers:
                raise HTTPException(
                    status_code=422,
                    detail=f"工作表 {sheet_name} 列名或顺序不符: 期望 {expected_columns}, 实际 {header}",
                )

            # 校验至少有一行数据
            has_data = False
            for values in iterator:
                if not all(value is None or value == "" for value in values):
                    has_data = True
                    break

            if not has_data:
                raise HTTPException(
                    status_code=422,
                    detail=f"工作表 {sheet_name} 必须至少包含一行数据",
                )
    finally:
        workbook.close()


def create_operations_config_router() -> APIRouter:
    """创建运营配置管理接口。"""
    router = APIRouter(prefix="/api/v2/operations-config")

    @router.get("", response_model=OperationsConfig)
    def get_operations_config(request: Request) -> OperationsConfig:
        """读取当前运营配置内容。"""
        path = _get_operations_workbook_path(request)
        return _read_operations_config(path)

    @router.put("", response_model=OperationsConfig, status_code=status.HTTP_200_OK)
    def update_operations_config(
        value: UpdateOperationsConfigRequest,
        request: Request,
    ) -> OperationsConfig:
        """在线编辑运营配置并保存到Excel。"""
        path = _get_operations_workbook_path(request)

        # 转换为Pydantic模型以进行校验
        try:
            config = OperationsConfig(
                logistics_profiles=[
                    LogisticsProfileRow(**row) for row in value.logistics_profiles
                ],
                pricing_rules=[
                    PricingRuleRow(**row) for row in value.pricing_rules
                ],
            )
        except Exception as exc:
            raise HTTPException(
                status_code=422,
                detail=f"数据校验失败: {exc}",
            ) from exc

        # 创建备份
        backup_path = path.with_suffix(".xlsx.backup")
        if path.exists():
            shutil.copy2(path, backup_path)

        try:
            _write_operations_config(path, config)
            # 成功后删除备份
            if backup_path.exists():
                backup_path.unlink()
            return config
        except Exception:
            # 失败时恢复备份
            if backup_path.exists():
                shutil.copy2(backup_path, path)
                backup_path.unlink()
            raise

    @router.post("/upload", response_model=OperationsConfig, status_code=status.HTTP_200_OK)
    async def upload_operations_config(
        file: UploadFile,
        request: Request,
    ) -> OperationsConfig:
        """上传运营配置Excel文件并替换现有配置。"""
        if not file.filename or not file.filename.endswith(".xlsx"):
            raise HTTPException(
                status_code=422,
                detail="只支持 .xlsx 格式的 Excel 文件",
            )

        path = _get_operations_workbook_path(request)

        # 读取上传的文件内容
        content = await file.read()

        # 校验文件格式和结构
        _validate_excel_file(content)

        # 创建备份
        backup_path = path.with_suffix(".xlsx.backup")
        if path.exists():
            shutil.copy2(path, backup_path)

        try:
            # 写入新文件
            path.write_bytes(content)

            # 读取并返回新配置
            config = _read_operations_config(path)

            # 成功后删除备份
            if backup_path.exists():
                backup_path.unlink()

            return config
        except Exception:
            # 失败时恢复备份
            if backup_path.exists() and path.exists():
                shutil.copy2(backup_path, path)
                backup_path.unlink()
            raise

    @router.get("/download")
    async def download_operations_config(request: Request):
        """下载当前运营配置Excel文件。"""
        from fastapi.responses import FileResponse

        path = _get_operations_workbook_path(request)
        if not path.is_file():
            raise HTTPException(status_code=404, detail="运营配置文件不存在")

        return FileResponse(
            path=path,
            filename="operations.xlsx",
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    return router
