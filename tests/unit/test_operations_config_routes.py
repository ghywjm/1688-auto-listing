"""测试运营配置管理路由。"""

from __future__ import annotations

import io
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from auto_listing.domain.errors import AlibabaApiError
from auto_listing.domain.listing_shop import ListingShop
from auto_listing.services.operations_workbook_service import (
    SHEET_COLUMNS,
    OperationsProfileResolver,
    operations_workbook_for_shop,
)
from auto_listing.storage.listing_shops import ListingShopNotFoundError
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
    app.state.workflow_logistics_service = Mock()
    app.state.workflow_logistics_service.list_my_freight_templates.return_value = [
        {"id": 10, "name": "新模板"}, {"id": 11, "name": "上传模板"},
    ]
    app.include_router(create_operations_config_router())

    return TestClient(app)


@pytest.fixture
def scoped_client(client):
    """挂载本地店铺目录，沿用实际的店铺范围校验。"""

    def get_shop(shop_id: str) -> ListingShop:
        """测试目录提供巨妙、第二店和一家已停用店铺。"""
        if shop_id not in {"jumiao", "second", "inactive"}:
            raise ListingShopNotFoundError(shop_id)
        return ListingShop(shop_id=shop_id, shop_name=shop_id, is_active=shop_id != "inactive")

    client.app.state.listing_shop_service = SimpleNamespace(get_shop=get_shop)
    second = Mock()
    second.list_my_freight_templates.return_value = [
        {"id": "15", "name": "第二店物流", "memberId": "private"},
        {"id": 16, "name": "新店包邮"},
    ]
    client.app.state.shop_runtime_factory = lambda shop_id: SimpleNamespace(
        workflow_logistics_service=second if shop_id == "second" else client.app.state.workflow_logistics_service
    )
    return client


def test_scoped_operations_config_starts_empty_and_saves_per_shop(scoped_client, mock_settings):
    """管理页与业务解析器使用同一份本店配置，默认店的文件不被影响。"""
    path = "/api/v2/operations-config"
    default_path = mock_settings.resolved_operations_workbook
    default_content = default_path.read_bytes()
    second_path = operations_workbook_for_shop(default_path, "second")
    assert operations_workbook_for_shop(default_path, "jumiao") == default_path
    assert second_path == default_path.parent / "shops" / "second" / default_path.name
    assert scoped_client.get(path + "?shop_id=second").json() == {
        "minimum_order": 1,
        "logistics_profiles": [],
        "pricing_rules": [],
    }
    assert not second_path.exists()
    second_config = {
        "minimum_order": 2,
        "logistics_profiles": [{"style_code": "贝雷帽", "freight_template_name": "第二店物流", "freight_template_id": 15}],
        "pricing_rules": [{"style_code": "贝雷帽", "begin_amount": 1, "unit_price": 16.5}],
    }
    assert scoped_client.put(path + "?shop_id=second", json=second_config).json() == second_config
    assert scoped_client.get(path + "?shop_id=second").json() == second_config
    assert scoped_client.get(path + "?shop_id=jumiao").json()["minimum_order"] == 1
    assert scoped_client.get(path + "/download?shop_id=second").content == second_path.read_bytes()
    assert scoped_client.get(path + "/download?shop_id=jumiao").content == default_content
    assert scoped_client.get(path).json()["pricing_rules"][0]["unit_price"] == 8.24
    profile = OperationsProfileResolver().resolve(
        second_path,
        category_id=1033061,
        style_codes={"贝雷帽"},
        freight_templates=[{"id": 15, "name": "第二店物流"}],
    )
    assert profile.logistics.freight_template_id == 15
    assert profile.pricing.ranges[0].unit_price == 16.5
    assert default_path.read_bytes() == default_content


def test_first_import_requires_valid_rows_and_never_overwrites_another_store(
    scoped_client, mock_settings
):
    """新店可下载空模板，首次导入校验失败时保持空表，成功后只写本店。"""
    path = "/api/v2/operations-config"
    default_path = mock_settings.resolved_operations_workbook
    original = default_path.read_bytes()
    second_path = operations_workbook_for_shop(default_path, "second")
    response = scoped_client.get(path + "/download?shop_id=second")
    assert response.status_code == 200 and not second_path.exists()
    wb = load_workbook(io.BytesIO(response.content))
    for sheet, columns in SHEET_COLUMNS.items():
        assert list(wb[sheet].values) == [columns]
    wb["logistics_profiles"].append(("上架商品", "新店包邮"))
    wb["pricing_rules"].append(("上架商品", 0, 1))
    invalid = io.BytesIO()
    wb.save(invalid)
    response = scoped_client.post(
        path + "/upload?shop_id=second", files={"file": ("sheet.xlsx", invalid.getvalue())}
    )
    assert response.status_code == 422 and not second_path.exists()
    assert scoped_client.get(path + "?shop_id=second").json() == {
        "minimum_order": 1,
        "logistics_profiles": [],
        "pricing_rules": [],
    }
    wb["pricing_rules"].delete_rows(2)
    valid = io.BytesIO()
    wb.save(valid)
    wb.close()
    response = scoped_client.post(
        path + "/upload?shop_id=second", files={"file": ("sheet.xlsx", valid.getvalue())}
    )
    assert response.status_code == 200
    assert response.json() == {
        "minimum_order": 1,
        "logistics_profiles": [{"style_code": "上架商品", "freight_template_name": "新店包邮", "freight_template_id": 16}],
        "pricing_rules": [],
    }
    assert OperationsProfileResolver.read_rows(second_path)["logistics_profiles"][0]["运费模板ID"] == 16
    assert default_path.read_bytes() == original


@pytest.mark.parametrize(("shop_id", "expected"), [("missing", 404), ("inactive", 409)])
def test_unavailable_shops_cannot_access_operations(
    scoped_client, mock_settings, shop_id, expected
):
    """未知和停用店铺均不能读写运营表。"""
    path = "/api/v2/operations-config"
    params = {"shop_id": shop_id}
    assert scoped_client.get(path, params=params).status_code == expected
    assert scoped_client.get(path + "/freight-templates", params=params).status_code == expected
    assert scoped_client.get(path + "/download", params=params).status_code == expected
    assert (
        scoped_client.put(
            path, params=params, json={"logistics_profiles": [], "pricing_rules": []}
        ).status_code
        == expected
    )
    assert (
        scoped_client.post(
            path + "/upload", params=params, files={"file": ("empty.xlsx", b"")}
        ).status_code
        == expected
    )
    assert not operations_workbook_for_shop(
        mock_settings.resolved_operations_workbook, shop_id
    ).exists()


def test_legacy_operations_without_shop_directory_still_use_original_file(client, mock_settings):
    """旧 SQLite 模式不要求店铺目录，继续读写原有工作簿。"""
    path = "/api/v2/operations-config"
    assert (
        client.get(path + "/download").content
        == mock_settings.resolved_operations_workbook.read_bytes()
    )
    assert client.put(path, json={"logistics_profiles": [], "pricing_rules": []}).is_success
    assert client.get(path).json() == {"logistics_profiles": [], "pricing_rules": [], "minimum_order": 1}


@pytest.mark.parametrize("minimum,cost,amounts,expected", [
    (1, "2.10", [1, 500, 2000], ["2.90", "2.47", "2.40"]),
    (2, "2.30", [2, 500, 5000], ["3.07", "2.71", "2.63"]),
])
def test_preview_matches_profit_sheet_without_saving(client, mock_settings, minimum, cost, amounts, expected):
    """验证试算与利润表一致且不写入。"""
    content = mock_settings.resolved_operations_workbook.read_bytes()
    response = client.post("/api/v2/operations-config/pricing-preview", json={
        "minimum_order": minimum, "cost": cost,
    })
    assert response.json() == [
        {"begin_amount": amount, "unit_price": price}
        for amount, price in zip(amounts, expected, strict=True)
    ]
    assert mock_settings.resolved_operations_workbook.read_bytes() == content


def test_invalid_preset_or_cost_does_not_replace_configuration(client, mock_settings):
    """验证错误预设或成本不会覆盖配置。"""
    path = "/api/v2/operations-config"
    content = mock_settings.resolved_operations_workbook.read_bytes()
    config = {"minimum_order": 3, "logistics_profiles": [], "pricing_rules": []}
    assert client.put(path, json=config).status_code == 422
    for cost in ["0", "-1", "0.001", "无成本"]:
        assert client.post(path + "/pricing-preview", json={"minimum_order": 1, "cost": cost}).status_code == 422
    wb = load_workbook(io.BytesIO(content))
    sheet = wb.create_sheet("pricing_settings")
    sheet.append(["默认起订量"])
    sheet.append([3])
    uploaded = io.BytesIO()
    wb.save(uploaded)
    wb.close()
    response = client.post(path + "/upload", files={"file": ("ops.xlsx", uploaded.getvalue())})
    assert response.status_code == 422 and "默认起订量" in response.json()["detail"]
    assert mock_settings.resolved_operations_workbook.read_bytes() == content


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


def test_mixed_sku_and_legacy_quotes_roundtrip_without_reinterpreting_codes(client):
    path = "/api/v2/operations-config"
    config = {"logistics_profiles": [], "pricing_rules": [
        {"style_code": "001", "begin_amount": 1, "unit_price": 8},
        {"sku_code": "001", "begin_amount": 1, "unit_price": 3},
    ]}
    assert client.put(path, json=config).is_success
    assert client.get(path).json()["pricing_rules"] == config["pricing_rules"]
    config["pricing_rules"][1]["style_code"] = "其他款式"
    assert client.put(path, json=config).status_code == 422


def test_update_operations_config(client, mock_settings):
    """测试在线编辑运营配置。"""
    new_config = {
        "logistics_profiles": [{"款式编码": "新款式", "运费模板名称": "新模板"}],
        "pricing_rules": [{"款式编码": "新款式", "起订量": 10, "单价": 5.5}],
    }

    response = client.put("/api/v2/operations-config", json=new_config)

    assert response.status_code == 200
    data = response.json()

    assert len(data["logistics_profiles"]) == 1
    assert data["logistics_profiles"][0]["style_code"] == "新款式"
    assert len(data["pricing_rules"]) == 1
    assert data["pricing_rules"][0]["unit_price"] == 5.5

    # 验证文件确实被更新
    response = client.get("/api/v2/operations-config")
    assert response.status_code == 200
    data = response.json()
    assert data["logistics_profiles"][0]["style_code"] == "新款式"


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
            files={
                "file": (
                    "operations.xlsx",
                    f,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )

    assert response.status_code == 200
    data = response.json()

    assert len(data["logistics_profiles"]) == 1
    assert data["logistics_profiles"][0]["style_code"] == "上传款式"
    assert data["logistics_profiles"][0]["freight_template_id"] == 11
    assert data["pricing_rules"][0]["begin_amount"] == 100


def test_template_catalog_uses_selected_shop_and_omits_private_fields(scoped_client):
    """验证模板目录严格按店铺读取并过滤私有字段。"""
    path = "/api/v2/operations-config/freight-templates"
    assert scoped_client.get(path + "?shop_id=second").json() == {
        "templates": [{"id": 15, "name": "第二店物流"}, {"id": 16, "name": "新店包邮"}]
    }
    assert scoped_client.get(path + "?shop_id=jumiao").json()["templates"][0]["id"] == 10


@pytest.mark.parametrize(("template_id", "name", "reason"), [
    (15, "新模板", "不可用"), (10, "上传模板", "不一致"), (None, "第二店物流", "未在账号"),
])
def test_bad_templates_never_replace_workbook(scoped_client, mock_settings, template_id, name, reason):
    """验证错误模板不会覆盖现有配置。"""
    path = "/api/v2/operations-config"
    original = mock_settings.resolved_operations_workbook.read_bytes()
    row = {"style_code": "捏捏乐", "freight_template_name": name, "freight_template_id": template_id}
    response = scoped_client.put(path, json={"logistics_profiles": [row], "pricing_rules": []})
    assert response.status_code == 422 and reason in response.json()["detail"]
    wb = load_workbook(io.BytesIO(original))
    sheet = wb["logistics_profiles"]
    sheet.delete_rows(2, 2)
    sheet["C1"] = "运费模板ID"
    sheet.append(["捏捏乐", name, template_id])
    content = io.BytesIO()
    wb.save(content)
    wb.close()
    response = scoped_client.post(path + "/upload", files={"file": ("ops.xlsx", content.getvalue())})
    assert response.status_code == 422 and reason in response.json()["detail"]
    assert mock_settings.resolved_operations_workbook.read_bytes() == original


def test_catalog_failure_keeps_readable_original_and_blocks_write(client, mock_settings):
    """验证模板目录不可用时可读但不可写。"""
    path = "/api/v2/operations-config"
    original = mock_settings.resolved_operations_workbook.read_bytes()
    client.app.state.workflow_logistics_service.list_my_freight_templates.side_effect = AlibabaApiError("不可用")
    assert client.get(path + "/freight-templates").status_code == 502
    config = client.get(path).json()
    assert config["logistics_profiles"][0]["freight_template_name"] == "运费模版-气泡袋"
    assert client.put(path, json=config).status_code == 502
    client.app.state.workflow_logistics_service = None
    assert client.put(path, json=config).status_code == 503
    assert mock_settings.resolved_operations_workbook.read_bytes() == original


def test_save_rejects_duplicate_styles_and_invalid_price_steps(client):
    """验证保存时拒绝重复款式和无效阶梯。"""
    path = "/api/v2/operations-config"
    row = {"style_code": "贝雷帽", "freight_template_name": "新模板"}
    assert client.put(path, json={"logistics_profiles": [row, row], "pricing_rules": []}).status_code == 422
    first = {"style_code": "贝雷帽", "begin_amount": 1, "unit_price": 3}
    for invalid in [first, {**first, "begin_amount": 2, "unit_price": 4}]:
        response = client.put(path, json={"logistics_profiles": [], "pricing_rules": [first, invalid]})
        assert response.status_code == 422
        assert "贝雷帽" in response.json()["detail"]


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
            files={
                "file": (
                    "invalid.xlsx",
                    f,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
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
    assert (
        response.headers["content-type"]
        == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )

    # 验证可以读取下载的内容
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
        "logistics_profiles": [{"款式编码": "", "运费模板名称": "模板"}],
        "pricing_rules": [],
    }

    response = client.put("/api/v2/operations-config", json=invalid_config)
    assert response.status_code == 422

    # 验证原始配置未被破坏
    response = client.get("/api/v2/operations-config")
    assert response.status_code == 200
    assert response.json() == original_data


def test_custom_margins_roundtrip_preview_resolver_and_manual_override(client, mock_settings):
    """验证利润率保存、试算、正式报价及手动优先级。"""
    from decimal import Decimal

    path = "/api/v2/operations-config"
    config = {
        "minimum_order": 1, "logistics_profiles": [], "pricing_rules": [],
        "profit_margins": {"1": [20, 12.5, 10], "2": [18, 12.5, 10]},
    }
    assert client.put(path, json=config).json() == config
    assert client.get(path).json() == config
    preview = client.post(path + "/pricing-preview", json={
        "cost": "2.10", "minimum_order": 1, "profit_margins": config["profit_margins"],
    })
    assert preview.status_code == 200
    assert preview.json()[0]["unit_price"] == "2.71"
    downloaded = client.get(path + "/download").content
    assert client.post(path + "/upload", files={
        "file": ("config.xlsx", downloaded, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    }).json() == config
    resolver = OperationsProfileResolver()
    rule = resolver.resolve_pricing(
        mock_settings.resolved_operations_workbook, category_id=1,
        style_code="自动", quantity_cost=Decimal("2.10"),
    )
    assert str(rule.ranges[0].unit_price) == "2.71"
    config["pricing_rules"] = [{"style_code": "自动", "begin_amount": 7, "unit_price": 8.88}]
    assert client.put(path, json=config).status_code == 200
    rule = resolver.resolve_pricing(
        mock_settings.resolved_operations_workbook, category_id=1,
        style_code="自动", quantity_cost=Decimal("2.10"),
    )
    assert [(r.begin_amount, float(r.unit_price)) for r in rule.ranges] == [(7, 8.88)]


@pytest.mark.parametrize("margins", [
    {"1": [20, 25, 10]}, {"1": [97.5, 12, 10]}, {"1": [20, 12]},
    {"1": [20, -1, 0]}, {"3": [20, 12, 10]},
])
def test_invalid_margins_preserve_workbook(client, mock_settings, margins):
    """验证无效利润率不会改变工作簿。"""
    original = mock_settings.resolved_operations_workbook.read_bytes()
    response = client.put("/api/v2/operations-config", json={
        "logistics_profiles": [], "pricing_rules": [], "profit_margins": margins,
    })
    assert response.status_code == 422
    assert mock_settings.resolved_operations_workbook.read_bytes() == original
