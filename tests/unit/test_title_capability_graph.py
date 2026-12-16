"""当前 Title Capability Graph 的路由和最终门禁测试。"""

import pytest

from auto_listing.agent.title_capability_graph import (
    decide_continue_repair,
    decide_repair_or_finalize,
    finalize_node,
    keyword_stage_route,
)
from auto_listing.agent import title_capability_graph as graph_module
from auto_listing.domain.title_capability import BusinessStatus, ExecutionStatus


async def test_checkpointable_node_returns_failed_step():
    """验证 test_checkpointable_node_raises_returned_technical_error 对应的业务约束。"""
    wrapped = graph_module._checkpointable_node(
        "load_title_writing_rules",
        lambda state: {"error": "网络中断"},
    )

    result = await wrapped({})
    assert result["failed_node"] == "load_title_writing_rules"
    assert "网络中断" in result["error"]


def exact_title():
    """执行 exact_title 对应的处理逻辑。"""
    return "面罩针织帽" + "保" * 25


def test_title_input_removes_name_connectors_before_planning_and_validation():
    """标题生成输入与历史候选均先规范化商品名连接符。"""
    state = graph_module.initialize_title_node(
        {
            "session_id": "banana",
            "product_name": "捏捏乐-香蕉",
            "product_info": "商品名称为捏捏乐-香蕉。类目为捏捏乐。",
        }
    )
    assert state["product_name"] == "捏捏乐香蕉"
    assert state["product_info"] == "商品名称为捏捏乐香蕉。类目为捏捏乐。"
    assert "-" not in state["product_info"]


def test_title_resume_also_normalizes_historical_product_name():
    """断点恢复也规范化历史任务中的商品名。"""
    state = graph_module.initialize_title_node(
        {
            "product_name": "捏捏乐－香蕉",
            "product_info": "商品名称为捏捏乐－香蕉。",
            "last_retry_count": 0,
            "title_retry_count": 1,
            "failed_node": "generate_titles",
        }
    )
    assert state["product_name"] == "捏捏乐香蕉"
    assert state["resume_until"] == "generate_titles"


def test_keyword_stage_route_stops_on_error():
    """验证 test_keyword_stage_route_stops_on_error 对应的业务约束。"""
    assert keyword_stage_route({"error": None}) == "continue"
    assert keyword_stage_route({"error": "采集失败"}) == "failed"


@pytest.mark.parametrize("fails", [False, True])
@pytest.mark.asyncio
async def test_keyword_node_passes_sycm_shop_and_closes_client(monkeypatch, fails):
    """验证关键词节点传入店铺并关闭客户端。"""
    from types import SimpleNamespace
    from auto_listing.services.keyword_source_collector import KeywordPool

    seen = {}

    class Adapter:
        """模拟生意参谋的连接生命周期。"""
        def __init__(self, **kwargs):
            """初始化采集测试依赖。"""
            seen.update(kwargs)

        def __enter__(self):
            """进入模拟客户端上下文。"""
            return self

        def __exit__(self, *args):
            """记录采集客户端关闭。"""
            seen["closed"] = True

    class Collector:
        """记录标题关键词采集所用的店铺。"""
        def __init__(self, **kwargs):
            """初始化采集测试依赖。"""
            pass

        async def collect_all_sources(self, **kwargs):
            """模拟汇总各来源关键词。"""
            if fails:
                raise RuntimeError("来源采集失败")
            return KeywordPool()

    secret = SimpleNamespace(get_secret_value=lambda: "test-token")
    monkeypatch.setattr(
        graph_module,
        "Settings",
        lambda: SimpleNamespace(
            sycm_base_url="http://sycm",
            sycm_api_token=secret,
            sycm_shop_id="shop_a",
            image_search_base_url="http://image",
            image_search_api_token=secret,
            suggest_base_url="http://suggest",
            suggest_api_key=secret,
        ),
    )
    monkeypatch.setattr(graph_module, "SycmCollectorHttpAdapter", Adapter)
    monkeypatch.setattr(graph_module, "KeywordSourceCollector", Collector)
    monkeypatch.setattr(graph_module, "ImageSearchCollectorHttpAdapter", lambda **kw: object())
    monkeypatch.setattr(graph_module, "SuggestCollectorHttpAdapter", lambda **kw: object())
    result = await graph_module.collect_keyword_sources_node(
        {
            "product_name": "贝雷帽",
            "competitor_parse_result": {},
            "competitor_cleaning_result": {"clean_titles": []},
            "keyword_parse_raw": "",
        }
    )
    assert seen["shop_id"] == "shop_a" and seen["closed"]
    assert bool(result["error"]) is fails


def test_title_loop_retries_before_limit():
    """验证 test_title_loop_retries_before_limit 对应的业务约束。"""
    state = {
        "error": None,
        "locked_valid_candidates": [],
        "current_target_count": 5,
        "iteration": 1,
        "max_iterations": 4,
    }

    assert decide_repair_or_finalize(state) == "repair"


def test_title_loop_finishes_when_target_reached():
    """验证 test_title_loop_finishes_when_target_reached 对应的业务约束。"""
    state = {
        "error": None,
        "locked_valid_candidates": [{"title": str(index)} for index in range(5)],
        "current_target_count": 5,
        "iteration": 0,
        "max_iterations": 4,
    }

    assert decide_repair_or_finalize(state) == "finalize"
    assert decide_continue_repair(state) == "finalize"


def test_title_loop_finishes_at_total_round_limit():
    """验证 test_title_loop_finishes_at_total_round_limit 对应的业务约束。"""
    state = {
        "error": None,
        "locked_valid_candidates": [],
        "current_target_count": 1,
        "iteration": 3,
        "max_iterations": 4,
    }

    assert decide_repair_or_finalize(state) == "finalize"


def test_finalize_uses_only_double_reviewed_titles(monkeypatch):
    """验证 test_finalize_uses_only_double_reviewed_titles 对应的业务约束。"""
    monkeypatch.setattr(
        "auto_listing.agent.title_capability_graph.TitleResultStore.save_result",
        lambda *args, **kwargs: "ref",
    )
    title = exact_title()
    result = finalize_node(
        {
            "session_id": "TEST-001",
            "seen_titles": ["面罩针织帽太短", title],
            "locked_valid_candidates": [{"candidate_index": 1, "title": title}],
            "iteration": 3,
            "max_iterations": 4,
            "error": None,
        }
    )["title_result"]

    assert result.execution_status == ExecutionStatus.COMPLETED
    assert result.business_status == BusinessStatus.PARTIAL_SUCCESS
    assert result.publishable is True
    assert result.selected_title == title


def test_finalize_execution_error_is_never_publishable(monkeypatch):
    """验证 test_finalize_execution_error_is_never_publishable 对应的业务约束。"""
    monkeypatch.setattr(
        "auto_listing.agent.title_capability_graph.TitleResultStore.save_result",
        lambda *args, **kwargs: "ref",
    )
    result = finalize_node(
        {
            "session_id": "TEST-001",
            "seen_titles": [exact_title()],
            "locked_valid_candidates": [{"candidate_index": 1, "title": exact_title()}],
            "iteration": 1,
            "max_iterations": 4,
            "error": "模型超时",
        }
    )["title_result"]

    assert result.execution_status == ExecutionStatus.FAILED
    assert result.business_status == BusinessStatus.FAILED
    assert result.publishable is False
    assert result.selected_title is None
