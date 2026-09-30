"""验证运营配置页面连接真实后端契约。"""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
PAGE = (ROOT / "frontend/public/operations-sample.html").read_text(encoding="utf-8")
API = (ROOT / "frontend/public/sample-api.js").read_text(encoding="utf-8")


def test_operations_page_uses_real_crud_and_excel_apis() -> None:
    """页面必须使用真实读取、保存、导入和导出接口。"""
    for call in (
        "SampleAPI.getOperations()",
        "SampleAPI.updateOperations",
        "SampleAPI.uploadOperations",
        "SampleAPI.downloadOperations()",
    ):
        assert call in PAGE
    assert "临时示例数据" not in PAGE
    assert "TODO" not in PAGE


def test_operations_page_protects_unsaved_changes() -> None:
    """文件选择和规则编辑必须标记脏状态并拦截误关闭。"""
    assert 'accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"' in PAGE
    assert "state.dirty" in PAGE
    assert "beforeunload" in PAGE
    assert "event.returnValue = ''" in PAGE


def test_operations_api_bridge_matches_backend_paths() -> None:
    """API 桥接层必须暴露当前 v2 运营配置路径。"""
    assert "getOperations: function" in API
    assert "updateOperations: function" in API
    assert "uploadOperations: function" in API
    assert "downloadOperations: function" in API
    assert "/api/v2/operations-config" in API
