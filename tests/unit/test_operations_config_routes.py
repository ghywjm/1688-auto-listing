"""测试运营配置管理路由。"""

from __future__ import annotations

import io
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from auto_listing.web.operations_config_routes import create_operations_config_router


@pytest.fixture
def mock_settings(tmp_path: Path):
    """创建模拟的settings对象。"""
    operations_path = tmp_path / "operations.xlsx"

    # 创建一个有效的Excel文件
    wb = Workbook()
    wb.remove(wb.active)

    logistics_sheet = wb.create_sheet("logistics_profiles")
    logistics_sheet.append(("款式编码", "运费模板名称"))
    logistics_sheet.append(("贝雷帽", "运费模版-气泡袋"))
    logistics_sheet.append(("黑胶贝壳帽", "指导运费-纸箱"))

    pricing_sheet = wb.create_sheet("pricing_rules")
    pricing_sheet.append(("款式编码", "起订量", "单价"))
    pricing_sheet.append(("贝雷帽", 1, 8.24))
    pricing_sheet.append(("贝雷帽", 500, 8.0))

    wb.save(operations_path)
    wb.close()

    mock_settings = Mock()
    mock_settings.resolved_operations_workbook = operations_path
    return mock_settings


@pytest.fixture
def client(mock_settings):
    """创建测试客户端。"""
    from fastapi import FastAPI

    app = FastAPI()
    app.state.settings = mock_settings
    app.include_router(create_operations_config_router())

    return TestClient(app)


def test_get_operations_config(client):
    """测试读取运营配置。"""
    response = client.get("/api/v2/operations-config")

    assert response.status_code == 200
    data = response.json()

    assert "logistics_profiles" in data
    assert "pricing_rules" in data
    assert len(data["logistics_profiles"]) == 2
    assert len(data["pricing_rules"]) == 2

    assert data["logistics_profiles"][0]["style_code"] == "贝雷帽"
    assert data["logistics_profiles"][0]["freight_template_name"] == "运费模版-气泡袋"

    assert data["pricing_rules"][0]["style_code"] == "贝雷帽"
    assert data["pricing_rules"][0]["begin_amount"] == 1
    assert data["pricing_rules"][0]["unit_price"] == 8.24


def test_update_operations_config(client, mock_settings):
    """测试在线编辑运营配置。"""
    new_config = {
        "logistics_profiles": [
            {"店铺ID": "shop-a", "款式编码": "新款式", "运费模板名称": "新模板"}
        ],
        "pricing_rules": [
            {"款式编码": "新款式", "起订量": 10, "单价": 5.5}
        ],
    }

    response = client.put("/api/v2/operations-config", json=new_config)

    assert response.status_code == 200
    data = response.json()

    assert len(data["logistics_profiles"]) == 1
    assert data["logistics_profiles"][0]["shop_id"] == "shop-a"
    assert data["logistics_profiles"][0]["style_code"] == "新款式"
    assert len(data["pricing_rules"]) == 1
    assert data["pricing_rules"][0]["unit_price"] == 5.5

    # 验证文件确实被更新
    response = client.get("/api/v2/operations-config")
    assert response.status_code == 200
    data = response.json()
    assert data["logistics_profiles"][0]["shop_id"] == "shop-a"
    assert data["logistics_profiles"][0]["style_code"] == "新款式"


def test_upload_shop_specific_logistics_config(client, tmp_path: Path) -> None:
    """导入三列物流表时应保留店铺维度。"""
    new_excel = tmp_path / "shop_operations.xlsx"
    workbook = Workbook()
    workbook.remove(workbook.active)
    logistics_sheet = workbook.create_sheet("logistics_profiles")
    logistics_sheet.append(("店铺ID", "款式编码", "运费模板名称"))
    logistics_sheet.append(("shop-a", "贝雷帽", "A店模板"))
    pricing_sheet = workbook.create_sheet("pricing_rules")
    pricing_sheet.append(("款式编码", "起订量", "单价"))
    pricing_sheet.append(("贝雷帽", 1, 8.24))
    workbook.save(new_excel)
    workbook.close()

    with new_excel.open("rb") as stream:
        response = client.post(
            "/api/v2/operations-config/upload",
            files={"file": ("operations.xlsx", stream, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )

    assert response.status_code == 200
    assert response.json()["logistics_profiles"][0]["shop_id"] == "shop-a"


def test_update_with_invalid_data(client):
    """测试使用无效数据更新配置。"""
    invalid_config = {
        "logistics_profiles": [
            {"款式编码": "", "运费模板名称": "模板"}  # 空款式编码
        ],
        "pricing_rules": [],
    }

    response = client.put("/api/v2/operations-config", json=invalid_config)

    assert response.status_code == 422


def test_upload_operations_config(client, tmp_path: Path):
    """测试上传Excel文件。"""
    # 创建一个新的Excel文件
    new_excel = tmp_path / "new_operations.xlsx"
    wb = Workbook()
    wb.remove(wb.active)

    logistics_sheet = wb.create_sheet("logistics_profiles")
    logistics_sheet.append(("款式编码", "运费模板名称"))
    logistics_sheet.append(("上传款式", "上传模板"))

    pricing_sheet = wb.create_sheet("pricing_rules")
    pricing_sheet.append(("款式编码", "起订量", "单价"))
    pricing_sheet.append(("上传款式", 100, 10.5))

    wb.save(new_excel)
    wb.close()

    # 上传文件
    with open(new_excel, "rb") as f:
        response = client.post(
            "/api/v2/operations-config/upload",
            files={"file": ("operations.xlsx", f, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )

    assert response.status_code == 200
    data = response.json()

    assert len(data["logistics_profiles"]) == 1
    assert data["logistics_profiles"][0]["style_code"] == "上传款式"
    assert data["pricing_rules"][0]["begin_amount"] == 100


def test_upload_invalid_excel(client, tmp_path: Path):
    """测试上传无效的Excel文件。"""
    # 创建一个缺少必需工作表的Excel
    invalid_excel = tmp_path / "invalid.xlsx"
    wb = Workbook()
    wb.save(invalid_excel)
    wb.close()

    with open(invalid_excel, "rb") as f:
        response = client.post(
            "/api/v2/operations-config/upload",
            files={"file": ("invalid.xlsx", f, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )

    assert response.status_code == 422


def test_upload_non_xlsx_file(client, tmp_path: Path):
    """测试上传非xlsx文件。"""
    txt_file = tmp_path / "test.txt"
    txt_file.write_text("not an excel file")

    with open(txt_file, "rb") as f:
        response = client.post(
            "/api/v2/operations-config/upload",
            files={"file": ("test.txt", f, "text/plain")},
        )

    assert response.status_code == 422
    assert "只支持 .xlsx 格式" in response.json()["detail"]


def test_download_operations_config(client):
    """测试下载Excel文件。"""
    response = client.get("/api/v2/operations-config/download")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

    # 验证可以读取下载的内容
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(response.content), read_only=True)
    assert set(wb.sheetnames) == {"logistics_profiles", "pricing_rules"}
    wb.close()


def test_backup_on_update_failure(client, mock_settings):
    """测试更新失败时恢复备份。"""
    # 先读取原始配置
    response = client.get("/api/v2/operations-config")
    original_data = response.json()

    # 尝试用无效数据更新（会失败）
    invalid_config = {
        "logistics_profiles": [
            {"款式编码": "", "运费模板名称": "模板"}
        ],
        "pricing_rules": [],
    }

    response = client.put("/api/v2/operations-config", json=invalid_config)
    assert response.status_code == 422

    # 验证原始配置未被破坏
    response = client.get("/api/v2/operations-config")
    assert response.status_code == 200
    assert response.json() == original_data
