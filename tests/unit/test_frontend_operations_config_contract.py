"""运营配置页面必须连接真实后端契约。"""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
PAGE = ROOT / "frontend/src/pages/OperationsConfig.js"
CLIENT = ROOT / "frontend/src/api/client.js"


def test_operations_page_uses_real_crud_and_excel_apis() -> None:
    """验证页面使用真实读取、保存和 Excel 接口。"""
    source = PAGE.read_text(encoding="utf-8")

    assert "API.getOperationsConfig()" in source
    assert "API.updateOperationsConfig" in source
    assert "API.uploadOperationsConfig" in source
    assert "API.downloadOperationsConfig()" in source
    assert "临时示例数据" not in source
    assert "TODO" not in source
    assert "setTimeout" not in source


def test_operations_page_has_real_file_input_and_unsaved_state() -> None:
    """验证页面提供文件选择和未保存状态保护。"""
    source = PAGE.read_text(encoding="utf-8")

    assert 'accept=".xlsx"' in source
    assert "handleImportFile" in source
    assert "dirty" in source
    assert "beforeunload" in source


def test_operations_api_client_exposes_backend_contract() -> None:
    """验证 API 客户端暴露后端已有的运营配置契约。"""
    source = CLIENT.read_text(encoding="utf-8")

    assert "getOperationsConfig()" in source
    assert "updateOperationsConfig(config)" in source
    assert "uploadOperationsConfig(file)" in source
    assert "downloadOperationsConfig()" in source
