"""验证供外部工作流调用的无状态 1688 物流查询接口。"""

from pathlib import Path

from fastapi.testclient import TestClient

from auto_listing.domain.errors import AlibabaApiError, WorkflowInputError
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository
from auto_listing.web.server import create_app


class FakeWorkflowLogisticsService:
    """记录物流查询并返回官方风格的原始结果。"""

    def __init__(self) -> None:
        """初始化调用记录。"""
        self.freight_list_calls: list[tuple[int, int | None]] = []
        self.freight_detail_calls: list[tuple[int | None, bool, bool]] = []

    def list_send_goods_addresses(self) -> list[dict[str, object]]:
        """返回包含敏感字段的模拟发货地址。"""
        return [
            {
                "id": 5523650,
                "addressName": "义乌市",
                "addressType": "0",
                "areaName": "义乌市",
                "cityName": "金华市",
                "country": "CN",
                "fullAddress": "浙江省^^^金华市^^^义乌市^^^义乌市",
                "isDefault": False,
                "leastCode": "330782",
                "mobile": "18657278398",
                "provinceName": "浙江省",
                "sendGoodsContactor": "测试联系人",
                "userId": 1624961198,
            }
        ]

    def get_freight_templates(
        self,
        category_id: int,
        address_id: int | None = None,
    ) -> list[dict[str, object]]:
        """记录类目和地址，并返回可用模板列表。"""
        self.freight_list_calls.append((category_id, address_id))
        return [
            {"id": 1, "name": "卖家承担运费", "memberId": "private-member"},
            {"id": 11864709, "name": "义乌模板", "memberId": "private-member"},
        ]

    def list_my_freight_templates(
        self,
        template_id: int | None = None,
        *,
        query_sub_template: bool = False,
        query_rate: bool = False,
    ) -> list[dict[str, object]]:
        """记录模板详情参数并返回官方风格详情。"""
        self.freight_detail_calls.append((template_id, query_sub_template, query_rate))
        return [
            {
                "addressCodeText": "湖北省 荆门市 东宝区",
                "fromAreaCode": "420802",
                "id": template_id or 11864709,
                "memberId": "private-member",
                "name": "test168",
                "remark": "",
                "status": 1,
            }
        ]


class FailingWorkflowLogisticsService(FakeWorkflowLogisticsService):
    """模拟1688拒绝物流查询。"""

    def list_send_goods_addresses(self) -> list[dict[str, object]]:
        """抛出稳定的网关业务错误。"""
        raise AlibabaApiError("1688 接口失败：401 access token invalid")


class _TaskClientResolver:
    """按任务返回店铺物流客户端。"""

    def __init__(self, clients: dict[str, FakeWorkflowLogisticsService]) -> None:
        """保存任务与物流客户端的测试映射。"""
        self.clients = clients
        self.requested: list[str] = []

    def for_task(self, task_id: str) -> FakeWorkflowLogisticsService:
        """返回任务绑定的物流客户端。"""
        self.requested.append(task_id)
        return self.clients[task_id]


class _InvalidTaskResolver:
    """模拟任务未绑定店铺的物流客户端解析器。"""

    def for_task(self, task_id: str) -> object:
        """报告任务无店铺上下文。"""
        raise WorkflowInputError(f"任务 {task_id} 未绑定店铺")


def test_workflow_logistics_maps_invalid_task_shop_to_409(tmp_path: Path) -> None:
    """物流工作流应将未绑定店铺映射为可操作冲突。"""
    client = TestClient(
        create_app(
            task_repository=SQLiteTaskRepository(tmp_path / "tasks.sqlite3"),
            task_alibaba_client_resolver=_InvalidTaskResolver(),
            api_key="147258",
        )
    )

    response = client.post(
        "/workflow/1688/logistics/addresses/list",
        headers={"X-API-Key": "147258"},
        json={"task_id": "LEGACY"},
    )

    assert response.status_code == 409


def test_workflow_logistics_resolves_client_from_task_id(tmp_path: Path) -> None:
    """属性工作流只传任务ID，后端必须解析该任务店铺客户端。"""
    service_a = FakeWorkflowLogisticsService()
    resolver = _TaskClientResolver({"TASK-A": service_a})
    client = TestClient(
        create_app(
            task_repository=SQLiteTaskRepository(tmp_path / "tasks.sqlite3"),
            task_alibaba_client_resolver=resolver,
            api_key="147258",
        )
    )

    response = client.post(
        "/workflow/1688/logistics/freight-templates/list",
        headers={"X-API-Key": "147258"},
        json={"task_id": "TASK-A", "category_id": 1829, "address_id": 5523650},
    )

    assert response.status_code == 200
    assert resolver.requested == ["TASK-A"]
    assert service_a.freight_list_calls == [(1829, 5523650)]


def test_workflow_logistics_addresses_are_normalized_and_private(
    tmp_path: Path,
) -> None:
    """地址路由仅返回选择所需字段，不泄露电话、联系人和用户 ID。"""
    service = FakeWorkflowLogisticsService()
    client = TestClient(
        create_app(
            task_repository=SQLiteTaskRepository(tmp_path / "tasks.sqlite3"),
            workflow_logistics_service=service,
            api_key="147258",
        )
    )

    response = client.post(
        "/workflow/1688/logistics/addresses/list",
        headers={"X-API-Key": "147258"},
        json={"task_id": "TASK-1"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "addresses": [
            {
                "id": 5523650,
                "label": "浙江省 金华市 义乌市 义乌市",
                "country": "CN",
                "province": "浙江省",
                "city": "金华市",
                "area": "义乌市",
                "address_name": "义乌市",
                "least_code": "330782",
                "address_type": "0",
                "is_default": False,
            }
        ]
    }
    serialized = response.text
    assert "18657278398" not in serialized
    assert "测试联系人" not in serialized
    assert "1624961198" not in serialized


def test_workflow_logistics_templates_forward_selection_parameters(
    tmp_path: Path,
) -> None:
    """模板列表和详情路由必须准确转发类目、地址和详情开关。"""
    service = FakeWorkflowLogisticsService()
    client = TestClient(
        create_app(
            task_repository=SQLiteTaskRepository(tmp_path / "tasks.sqlite3"),
            workflow_logistics_service=service,
            api_key="147258",
        )
    )
    headers = {"Authorization": "Bearer 147258"}

    available = client.post(
        "/workflow/1688/logistics/freight-templates/list",
        headers=headers,
        json={"task_id": "TASK-1", "category_id": 1829, "address_id": 5523650},
    )
    details = client.post(
        "/workflow/1688/logistics/freight-templates/details",
        headers=headers,
        json={
            "template_id": 11864709,
            "task_id": "TASK-1",
            "query_sub_template": True,
            "query_rate": False,
        },
    )

    assert available.status_code == 200
    assert available.json() == {
        "templates": [
            {"id": 1, "name": "卖家承担运费"},
            {"id": 11864709, "name": "义乌模板"},
        ]
    }
    assert details.status_code == 200
    assert details.json() == {
        "templates": [
            {
                "id": 11864709,
                "name": "test168",
                "status": 1,
                "from_area_code": "420802",
                "address": "湖北省 荆门市 东宝区",
                "remark": "",
            }
        ]
    }
    assert service.freight_list_calls == [(1829, 5523650)]
    assert service.freight_detail_calls == [(11864709, True, False)]
    assert "private-member" not in available.text
    assert "private-member" not in details.text


def test_workflow_logistics_routes_return_stable_errors(tmp_path: Path) -> None:
    """服务缺失和1688业务失败分别映射为503与502。"""
    headers = {"X-API-Key": "147258"}
    unavailable = TestClient(
        create_app(
            task_repository=SQLiteTaskRepository(tmp_path / "tasks.sqlite3"), api_key="147258"
        )
    )

    missing = unavailable.post(
        "/workflow/1688/logistics/addresses/list",
        headers=headers,
        json={"task_id": "TASK-1"},
    )

    assert missing.status_code == 503

    failing = TestClient(
        create_app(
            task_repository=SQLiteTaskRepository(tmp_path / "tasks.sqlite3"),
            workflow_logistics_service=FailingWorkflowLogisticsService(),
            api_key="147258",
        )
    )
    rejected = failing.post(
        "/workflow/1688/logistics/addresses/list",
        headers=headers,
        json={"task_id": "TASK-1"},
    )

    assert rejected.status_code == 502
    assert "access token invalid" in rejected.json()["detail"]
