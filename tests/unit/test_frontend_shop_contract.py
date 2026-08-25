"""验证正式 Vue SPA 接入店铺管理和任务店铺选择。"""

from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_spa_registers_shop_management_page_and_navigation() -> None:
    """正式 SPA 必须注册店铺页、路由和侧边导航。"""
    main = (PROJECT_ROOT / "frontend/src/main.js").read_text(encoding="utf-8")
    router = (PROJECT_ROOT / "frontend/src/router.js").read_text(encoding="utf-8")
    sidebar = (PROJECT_ROOT / "frontend/src/components/AppSidebar.js").read_text(
        encoding="utf-8"
    )
    shops = PROJECT_ROOT / "frontend/src/pages/Shops.js"

    assert shops.is_file()
    assert "createShopsApp" in main
    assert "path: '/shops'" in router
    assert "店铺管理" in sidebar
    assert "go('/shops')" in sidebar


def test_api_and_create_page_bind_selected_shop_to_snapshot() -> None:
    """新建任务必须将所选店铺写入输入快照。"""
    api = (PROJECT_ROOT / "frontend/src/api/client.js").read_text(encoding="utf-8")
    create_page = (PROJECT_ROOT / "frontend/src/pages/NewTask.js").read_text(
        encoding="utf-8"
    )

    assert "listShops" in api
    assert "importShopRefreshToken" in api
    assert "refreshShopToken" in api
    assert "formData.append('shop_id', shopId)" in api
    assert "window.API.listShops" in create_page
    assert "v-model=\"form.shopId\"" in create_page
    assert "shopId: form.shopId" in create_page
    assert "选择店铺" in create_page


def test_operations_page_edits_shop_specific_freight_templates() -> None:
    """运营配置页必须为每条运费模板选择店铺或通配项。"""
    source = (PROJECT_ROOT / "frontend/src/pages/OperationsConfig.js").read_text(
        encoding="utf-8"
    )

    assert "shop_id" in source
    assert "适用店铺" in source
    assert "window.API.listShops" in source
