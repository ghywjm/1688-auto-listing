"""验证四个正式页面保持统一的 Listing Command 工作区。"""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
PUBLIC = ROOT / "frontend/public"


def _page(name: str) -> str:
    """读取一个正式静态页面。"""
    return (PUBLIC / name).read_text(encoding="utf-8")


def test_all_pages_share_brand_and_four_page_navigation() -> None:
    """所有页面必须保留统一品牌和四个生产入口。"""
    for name in ("tasks-sample.html", "sample.html", "workbench-sample.html", "operations-sample.html"):
        source = _page(name)
        assert "LISTING COMMAND" in source
        assert "商品发布指挥台" in source
        for target in ("tasks-sample.html", "sample.html", "workbench-sample.html", "operations-sample.html"):
            assert target in source


def test_task_list_distinguishes_empty_and_service_error_states() -> None:
    """真实空列表与服务离线必须显示不同提示。"""
    source = _page("tasks-sample.html")

    assert "没有找到任务" in source
    assert "任务服务暂不可用" in source
    assert "重新读取" in source
    assert "SampleAPI.listTasks" in source


def test_workbench_keeps_runtime_graph_and_agent_context() -> None:
    """任务详情使用可视化执行图、运行上下文和断点操作。"""
    source = _page("workbench-sample.html")

    assert "执行工作台" in source
    assert "运行上下文" in source
    assert "从断点继续" in source
    assert "data-run-node=\"title\"" in source
    assert "data-run-node=\"attribute\"" in source
    assert "data-run-node=\"images\"" in source
