"""用裁剪后的类目响应和内存传输，离线核对定制查询、选择、绑定及回读。"""

import json
from types import SimpleNamespace
from urllib.parse import parse_qs

import httpx
import pytest
from pydantic import ValidationError

from auto_listing.adapters.alibaba1688_client import Alibaba1688Client
from auto_listing.agent.attribute_capability_graph import query_customization_node
from auto_listing.domain.customization import CustomizationDraft
from auto_listing.domain.errors import AlibabaResponseError
from auto_listing.services.customization_service import normalize_custom_query
from tests.unit.test_publish_workflow import _create_ready_workflow


@pytest.mark.parametrize(
    ("path", "props", "history", "expected"),
    [
        ("1813>122990003>202252417", [], [], []),
        (
            "15>201664803>1047277",
            [{"propId": 2002976, "name": "包装定制", "dataStr": [
                '{"id":6834026,"name":"贴条形码"}',
                '{"id":3916083,"name":"贴标签"}',
                '{"id":4138677,"name":"opp袋"}',
            ]}],
            [3916083, 4138677],
            [3916083, 4138677],
        ),
        (
            "201547901>1514>1048275",
            [
                {"propId": -88888935492, "type": "radio", "dataStr": ['{"name":"中文标"}']},
                {"propId": 2849173, "dataStr": [{"id": 6672965}, {"id": 6672966}, {"id": 6672967}]},
                {"propId": 2874470, "dataStr": [{"id": 6765918}, {"id": 6765919}]},
                {"propId": 1993894, "dataStr": [{"id": 3385720}, {"id": 3357317}]},
                {"propId": 1980533, "dataStr": [{"id": 6233245}, {"id": 6233246}]},
            ],
            [3416168, 3641638],
            [6672965, 6765918, 3385720, 6233245],
        ),
        (
            "1>2>3",
            [
                {"propId": -7, "type": "radio", "dataStr": [{"id": 11}, {"id": 12, "isDefault": True}]},
                {"propId": 8, "dataStr": [{"id": 13}, {"id": 14}, {"id": 15}, {"id": 16}]},
            ],
            [],
            [12, 13, 14, 15],
        ),
    ],
    ids=["banana", "hot-water-bag", "sponge", "radio-default"],
)
def test_local_offer_binding(tmp_path, path, props, history, expected):
    """同店同类目复用有效组合，空值跳过绑定，未知提交结果须回读且不重复提交。"""
    ids = path.split(">")
    category = int(ids[-1])
    events = []

    def respond(request):
        """拦截全部请求并验证表单，模拟一次保存结果未知后的成功回读。"""
        params = parse_qs(request.content.decode())
        assert params["access_token"] == ["offline"]
        if "alibaba.product.list.get" in request.url.path:
            assert params["categoryID"] == [str(category)]
            events.append("list")
            rows = [
                {"productID": 41, "categoryID": category + 1, "status": "published"},
                {"productID": 42, "categoryID": category, "status": "expired"},
                {"productID": 43, "categoryID": category, "status": "published"},
            ]
            return httpx.Response(200, json={"result": {"pageResult": {"resultList": rows}}})
        if "custom.offerV.save" in request.url.path:
            assert json.loads(params["offerIds"][0]) == [99]
            assert json.loads(params["valueIds"][0]) == expected
            assert params["source"] == ["ISV"]
            events.append("bind")
            return httpx.Response(200, json={"result": {"success": False}})
        assert "custom.query.byCate" in request.url.path
        assert [params[f"cate{i}Id"][0] for i in (1, 2, 3)] == ids
        offer = params.get("offerId", ["new"])[0]
        events.append(offer)
        model = {
            "sellerCustomService": {"customServiceProps": props},
            "offerCustomServiceValueIds": {"new": [], "43": history, "99": expected}[offer],
        }
        return httpx.Response(200, json={"result": {"success": True, "model": model}})

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        gateway = Alibaba1688Client("local", "local", "offline", http)
        schema = {"global": {"systemParam": {"catIds": path}}}
        result = query_customization_node(
            {"current_schema": schema, "category_id": category},
            SimpleNamespace(customization_gateway=gateway),
        )
        chosen = CustomizationDraft.model_validate(result["customization"])
        assert chosen.value_ids == expected
        workflow, _, drafts, artifacts = _create_ready_workflow(tmp_path, gateway)
        artifacts.write_json("JOB-1", "schema/final.raw.json", schema)
        draft = drafts.load("JOB-1")
        draft.customization = chosen
        drafts.save(draft, draft.revision)
        workflow._attach_customization("JOB-1", "99")
        workflow._attach_customization("JOB-1", "99")
        assert events == (["new", "list", "43", "bind", "99"] if expected else ["new"])
        assert artifacts.exists("JOB-1", "customization/bind_result.json") == bool(expected)


@pytest.mark.parametrize("ids", [[1, 2, 3, 4, 5], [1, 1], [0], []])
def test_invalid_manual_values(ids):
    """手工选择同样受数量、重复和服务编号约束。"""
    with pytest.raises(ValidationError):
        CustomizationDraft(enabled=True, selections=[{"prop_id": 1, "value_ids": ids}])


def test_failed_query_is_not_an_empty_category():
    """查询失败不得被当成没有定制服务。"""
    with pytest.raises(AlibabaResponseError):
        normalize_custom_query(
            {"result": {"success": False, "model": {"sellerCustomService": {"customServiceProps": []}}}},
            category_id=3,
            category_path=[1, 2, 3],
        )
