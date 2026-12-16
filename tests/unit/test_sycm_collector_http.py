"""SYCM 当前 HTTP 契约、任务绑定和等待预算。"""

import json

import httpx
import pytest

from auto_listing.adapters import sycm_collector_http as module
from auto_listing.adapters.sycm_collector_http import SycmCollectorHttpAdapter


def query_result(keyword="雷锋帽", **updates):
    """构造单词查询响应。"""
    return {
        "source": "start",
        "query_keyword": keyword,
        "shop_id": "shop_a",
        "shop_identity": {"company_name": "测试店铺"},
        "success": True,
        "status": "ok",
        "date_range": "30d",
        "data_date_range": "2026-09-19|2026-10-18",
        "complete": True,
        "record_count": 1,
        "raw_count": 1,
        "page_count": 1,
        "terms": [
            {
                "keyword": keyword,
                "rank": 1,
                "level": "P1",
                "score": 0.75,
                "metrics": {
                    "search_index": 123.456,
                    "click_rate": 0,
                    "pay_conversion_rate": None,
                    "product_index": 20,
                    "supply_demand_index": 1.5,
                    "monthly_promotion_price": None,
                },
            }
        ],
        **updates,
    }


def job_result(**updates):
    """构造采集任务状态响应。"""
    return {
        "success": True,
        "status": "succeeded",
        "done": True,
        "job_id": "job_1",
        "shop_id": "shop_a",
        "progress": {"total": 1, "finished": 1},
        "results": [query_result()],
        **updates,
    }


def adapter_for(handler, **kwargs):
    """构建使用模拟传输的采集客户端。"""
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return SycmCollectorHttpAdapter("http://sycm", "test-token", client=client, **kwargs), client


def test_30d_job_submission_polling_and_all_evidence_are_preserved():
    """验证近三十天任务的提交、轮询和证据留存。"""
    calls = []

    def handler(request):
        """模拟采集接口响应并核对请求。"""
        calls.append(request)
        assert request.headers["Authorization"] == "Bearer test-token"
        if request.method == "POST":
            assert json.loads(request.content) == {
                "product_name": "雷锋帽",
                "core_keywords": ["贝雷帽"],
                "date_range": "30d",
                "top_k": 10,
                "shop_id": "shop_a",
            }
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "status": "queued",
                    "job_id": "job_1",
                    "shop_id": "shop_a",
                },
            )
        assert request.url.path == "/api/sycm/search-terms/jobs/job_1/wait"
        return httpx.Response(
            200,
            json=job_result(
                progress={"total": 2, "finished": 2},
                results=[query_result(), query_result("贝雷帽")],
            ),
        )

    adapter, client = adapter_for(handler, shop_id="shop_a")
    with client:
        result = adapter.query_batch_async(" 雷锋帽 ", ["雷锋帽", " 贝雷帽 ", "贝雷帽"])
        assert len(calls) == 2
        assert result.query_count == result.finished_count == 2
        assert result.job_id == "job_1" and result.shop_id == "shop_a"
        row = result.results[0]
        assert row.complete and row.record_count == row.raw_count == 1
        assert row.data_date_range == "2026-09-19|2026-10-18"
        assert row.terms[0].score == 0.75
        assert row.terms[0].metrics.click_rate == 0
        assert row.terms[0].metrics.pay_conversion_rate is None
        assert "fallback" not in row.model_dump()
        adapter.close()
        assert not client.is_closed


@pytest.mark.parametrize(
    "kwargs",
    [
        {"date_range": "7d"},
        {"top_k": 101},
        {"max_wait_seconds": 0},
        {"core_keywords": ["词甲", "词乙", "词丙"]},
    ],
)
def test_invalid_request_is_rejected_before_submitting(kwargs):
    """验证无效请求在提交前被拒绝。"""
    def handler(request):
        """模拟采集接口响应并核对请求。"""
        raise AssertionError("非法参数不应发起远程任务")

    adapter, client = adapter_for(handler)
    with client, pytest.raises(ValueError):
        adapter.query_batch_async("雷锋帽", **kwargs)


def test_submission_business_failure_does_not_poll_or_resubmit():
    """验证提交业务失败后不轮询也不重复提交。"""
    calls = []

    def handler(request):
        """模拟采集接口响应并核对请求。"""
        calls.append(request)
        return httpx.Response(200, json={"success": False, "status": "invalid_shop", "job_id": ""})

    adapter, client = adapter_for(handler)
    with client, pytest.raises(RuntimeError, match="invalid_shop"):
        adapter.query_batch_async("雷锋帽")
    assert len(calls) == 1


@pytest.mark.parametrize(
    "change",
    [
        {"job_id": "another_job"},
        {"shop_id": "shop_b"},
        {"results": [query_result(shop_id="shop_b")]},
        {"status": "unknown", "done": False},
        {"results": [query_result("其他词")]},
        {"results": [query_result(date_range="7d")]},
        {"progress": {"total": 1, "finished": 0}},
    ],
)
def test_poll_cannot_switch_job_shop_or_accept_unknown_status(change):
    """验证轮询不能切换任务、店铺或接受未知状态。"""
    def handler(request):
        """模拟采集接口响应并核对请求。"""
        return httpx.Response(
            200,
            json=(
                {"success": True, "status": "queued", "job_id": "job_1", "shop_id": "shop_a"}
                if request.method == "POST"
                else job_result(**change)
            ),
        )

    adapter, client = adapter_for(handler, shop_id="shop_a")
    with client, pytest.raises(ValueError):
        adapter.query_batch_async("雷锋帽")


def test_partial_job_keeps_failure_action_and_structured_skips():
    """验证部分成功保留失败操作和跳过原因。"""
    failed = query_result(
        "贝雷帽",
        success=False,
        status="need_login",
        complete=False,
        terms=[],
        next_action="refresh_shop_login",
        message="请刷新登录",
    )

    def handler(request):
        """模拟采集接口响应并核对请求。"""
        return httpx.Response(
            200,
            json=(
                {"success": True, "status": "queued", "job_id": "job_1", "shop_id": "shop_a"}
                if request.method == "POST"
                else job_result(
                    status="partial_ok",
                    results=[query_result(), failed],
                    progress={"total": 3, "finished": 2},
                    skipped_queries=[
                        {
                            "source": "core_keyword_2",
                            "product_name": "帽子",
                            "reason": "deadline_not_enough",
                        }
                    ],
                    warnings=["上游存在失败项"],
                )
            ),
        )

    adapter, client = adapter_for(handler)
    with client:
        result = adapter.query_batch_async("雷锋帽", ["贝雷帽", "帽子"])
    assert result.status == "partial_ok" and result.finished_count == 2
    assert result.results[1].next_action == "refresh_shop_login"
    assert result.skipped_queries[0].product_name == "帽子"
    assert result.warnings == ["上游存在失败项"]


def test_submission_consumes_wait_budget_and_timeout_keeps_job_id(monkeypatch):
    """验证提交耗时计入等待预算并在超时保留任务号。"""
    clock = [0.0]
    calls = []
    monkeypatch.setattr(module.time, "monotonic", lambda: clock[0])

    def handler(request):
        """模拟采集接口响应并核对请求。"""
        calls.append(request)
        if request.method == "POST":
            assert request.extensions["timeout"]["read"] <= 5
            clock[0] = 4
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "status": "queued",
                    "job_id": "job_1",
                    "shop_id": "shop_a",
                },
            )
        assert int(request.url.params["timeout_seconds"]) == 1
        assert request.extensions["timeout"]["read"] <= 1
        clock[0] = 5.1
        return httpx.Response(200, json=job_result(done=False, status="running", results=[]))

    adapter, client = adapter_for(handler)
    with client, pytest.raises(TimeoutError, match="job_1"):
        adapter.query_batch_async("雷锋帽", max_wait_seconds=5)
    assert len(calls) == 2


def test_non_json_response_is_reported_without_echoing_body():
    """验证非结构化响应报错时不泄露正文。"""
    adapter, client = adapter_for(lambda r: httpx.Response(200, text="private-cookie-value"))
    with client, pytest.raises(ValueError, match="JSON") as error:
        adapter.query_batch_async("雷锋帽")
    assert "private-cookie-value" not in str(error.value)
