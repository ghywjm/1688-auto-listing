"""验证生产页面统一使用 Listing Command 工作台界面。"""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SIDEBAR = ROOT / "frontend/src/components/AppSidebar.js"
TASK_LIST = ROOT / "frontend/src/pages/TaskList.js"
OPERATIONS = ROOT / "frontend/src/pages/OperationsConfig.js"
TASK_DETAIL = ROOT / "frontend/src/pages/TaskDetail.js"
SHARED_CSS = ROOT / "frontend/src/assets/styles/shared.css"


def test_shared_shell_uses_listing_command_navigation() -> None:
    """所有页面共用有品牌层级和分组语义的新版 Rail。"""
    sidebar = SIDEBAR.read_text(encoding="utf-8")
    css = SHARED_CSS.read_text(encoding="utf-8")

    assert "Listing Command" in sidebar
    assert "商品发布指挥台" in sidebar
    assert "Workspace" in sidebar
    assert "Control" in sidebar
    assert "command-rail" in sidebar
    assert "第一版生产控制台" not in sidebar
    assert "@media (max-width: 1080px)" in css
    assert "@media (max-width: 760px)" in css


def test_task_list_has_inline_offline_and_custom_empty_states() -> None:
    """列表请求失败与真实空列表必须有不同的页面内状态。"""
    source = TASK_LIST.read_text(encoding="utf-8")

    assert "serviceError" in source
    assert "服务暂不可用" in source
    assert "重新连接" in source
    assert "task-queue-empty" in source
    assert "<el-empty" not in source
    assert "API.listTasks" in source


def test_operations_has_inline_offline_and_rule_workspace() -> None:
    """运营配置必须保留真实接口，并使用规则工作台与自定义空状态。"""
    source = OPERATIONS.read_text(encoding="utf-8")

    assert "serviceError" in source
    assert "运营规则" in source
    assert "重新连接" in source
    assert "operations-rule-empty" in source
    assert "operations-save-dock" in source
    assert "<el-empty" not in source
    assert "API.getOperationsConfig()" in source
    assert "API.updateOperationsConfig" in source


def test_task_detail_uses_execution_workspace_shell() -> None:
    """任务详情必须挂载已确认的执行工作台视觉语义。"""
    source = TASK_DETAIL.read_text(encoding="utf-8")

    assert "execution-workspace-page" in source
    assert "execution-command-header" in source
    assert "execution-service-error" in source
    assert "Agent 运行上下文" in source
