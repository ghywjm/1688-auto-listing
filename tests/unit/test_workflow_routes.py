"""验证供外部工作流调用的无状态 1688 查询接口。"""

from pathlib import Path

from fastapi.testclient import TestClient

from auto_listing.domain.errors import AlibabaApiError, CategorySelectionError
from auto_listing.domain.marketplace import CategoryCandidate, CategorySelection
from auto_listing.services.category_service import CategoryService
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository
from auto_listing.web.server import create_app


class FakeWorkflowCategoryService:
    """记录无状态搜索调用并返回固定候选。"""

    def __init__(self) -> None:
        """初始化关键词调用记录。"""
        self.calls: list[str] = []
        self.subschema_calls: list[tuple[int, str, dict[str, object]]] = []

    def search(self, keyword: str) -> list[CategoryCandidate]:
        """返回一个不依赖本地任务的叶子类目。"""
        self.calls.append(keyword)
        return [
            CategoryCandidate(
                category_id=125748004,
                name="烘焙用纸",
                is_leaf=True,
            )
        ]

    def get_schema_for_category(
        self,
        category_id: int,
    ) -> tuple[CategorySelection, dict[str, object]]:
        """根据类目 ID 返回可用于属性表的最小 Schema。"""
        self.calls.append(f"schema:{category_id}")
        return (
            CategorySelection(
                category_id=category_id,
                name="烘焙用纸",
                scene="popular",
            ),
            {
                "data": {
                    "catProp": {
                        "fields": {
                            "dataSource": [
                                {
                                    "name": "p-287",
                                    "propertyId": 287,
                                    "label": "材质",
                                    "uiType": "select",
                                    "required": True,
                                    "dataSource": [{"value": 1, "text": "木浆纸"}],
                                }
                            ]
                        }
                    }
                },
                "hierarchy": {
                    "root": "root",
                    "structure": {"root": ["catProp"]},
                },
            },
        )

    def get_sub_schema(
        self,
        category_id: int,
        scene: str,
        data_body: dict[str, object],
    ) -> dict[str, object]:
        """记录请求并原样返回模拟的官方增量 Schema。"""
        self.subschema_calls.append((category_id, scene, data_body))
        return {
            "reload": False,
            "data": {
                "skuTable": {
                    "fields": {
                        "label": "规格报价",
                        "required": True,
                    }
                }
            },
        }


class FailingWorkflowCategoryService:
    """模拟 1688 网关明确拒绝查询。"""

    def search(self, keyword: str) -> list[CategoryCandidate]:
        """抛出可安全返回给调用方的网关错误。"""
        raise AlibabaApiError("1688 接口失败：401 access token invalid")

    def get_schema_for_category(
        self,
        category_id: int,
    ) -> tuple[CategorySelection, dict[str, object]]:
        """模拟 Schema 请求被 1688 网关拒绝。"""
        raise AlibabaApiError("1688 接口失败：401 access token invalid")

    def get_sub_schema(
        self,
        category_id: int,
        scene: str,
        data_body: dict[str, object],
    ) -> dict[str, object]:
        """模拟增量 Schema 请求被 1688 网关拒绝。"""
        raise AlibabaApiError("1688 接口失败：401 access token invalid")


class InvalidCategoryWorkflowService(FakeWorkflowCategoryService):
    """模拟已匹配类目不可用于发布。"""

    def get_schema_for_category(
        self,
        category_id: int,
    ) -> tuple[CategorySelection, dict[str, object]]:
        """拒绝非叶子类目。"""
        raise CategorySelectionError(f"类目 {category_id} 不是叶子类目")


def test_workflow_category_search_does_not_require_local_job(tmp_path: Path) -> None:
    """无状态接口只接收关键词，不要求预先创建 JOB-001。"""
    service = FakeWorkflowCategoryService()
    client = TestClient(
        create_app(
            task_repository=SQLiteTaskRepository(tmp_path / "tasks.sqlite3"),
            workflow_category_service=service,
            api_key="147258",
        )
    )

    response = client.post(
        "/workflow/1688/category/search",
        headers={"Authorization": "Bearer 147258"},
        json={"keyword": "空气炸锅纸"},
    )

    assert response.status_code == 200
    assert response.json()["candidates"][0]["category_id"] == 125748004
    assert service.calls == ["空气炸锅纸"]


def test_workflow_schema_get_returns_json_attribute_table(tmp_path: Path) -> None:
    """只提交类目 ID 即返回标准化规则和 JSON 属性表。"""
    service = FakeWorkflowCategoryService()
    client = TestClient(
        create_app(
            task_repository=SQLiteTaskRepository(tmp_path / "tasks.sqlite3"),
            workflow_category_service=service,
            api_key="147258",
        )
    )

    response = client.post(
        "/workflow/1688/schema/get",
        headers={"Authorization": "Bearer 147258"},
        json={"category_id": 125748004},
    )

    assert response.status_code == 200
    result = response.json()
    assert result["category"]["category_id"] == 125748004
    assert result["category"]["scene"] == "popular"
    assert result["raw_schema"]["hierarchy"]["root"] == "root"
    assert result["normalized_schema"]["item_properties"][0]["options"] == [
        {"value": 1, "text": "木浆纸"}
    ]
    assert result["attribute_table"]["cat_prop"]["p-287"]["text"] == ""
    assert "yaml" not in result
    assert service.calls == ["schema:125748004"]


def test_workflow_subschema_forwards_request_and_returns_raw_result(
    tmp_path: Path,
) -> None:
    """轻量路由只代理 getSubSchema，不合并或包装官方业务结果。"""
    service = FakeWorkflowCategoryService()
    client = TestClient(
        create_app(
            task_repository=SQLiteTaskRepository(tmp_path / "tasks.sqlite3"),
            workflow_category_service=service,
            api_key="147258",
        )
    )
    data_body = {
        "global": {"systemParam": {"catId": 1829}},
        "data": {
            "quotationType": {"value": 1},
            "saleProp": {"p-3216": [{"value": "白色", "text": "白色"}]},
        },
    }

    response = client.post(
        "/workflow/1688/schema/subschema",
        headers={"Authorization": "Bearer 147258"},
        json={
            "category_id": 1829,
            "scene": "popular",
            "data_body": data_body,
        },
    )

    assert response.status_code == 200
    assert response.json() == {
        "reload": False,
        "data": {
            "skuTable": {
                "fields": {
                    "label": "规格报价",
                    "required": True,
                }
            }
        },
    }
    assert service.subschema_calls == [(1829, "popular", data_body)]


def test_workflow_subschema_maps_alibaba_error_to_502(tmp_path: Path) -> None:
    """getSubSchema 的平台错误保持与其他无状态路由一致的 502 语义。"""
    client = TestClient(
        create_app(
            task_repository=SQLiteTaskRepository(tmp_path / "tasks.sqlite3"),
            workflow_category_service=FailingWorkflowCategoryService(),
            api_key="147258",
        )
    )

    response = client.post(
        "/workflow/1688/schema/subschema",
        headers={"Authorization": "Bearer 147258"},
        json={
            "category_id": 1829,
            "scene": "popular",
            "data_body": {"global": {}, "data": {}},
        },
    )

    assert response.status_code == 502
    assert "access token invalid" in response.json()["detail"]


def test_workflow_schema_get_rejects_invalid_category(tmp_path: Path) -> None:
    """不可发布类目返回明确的 400。"""
    client = TestClient(
        create_app(
            task_repository=SQLiteTaskRepository(tmp_path / "tasks.sqlite3"),
            workflow_category_service=InvalidCategoryWorkflowService(),
            api_key="147258",
        )
    )

    response = client.post(
        "/workflow/1688/schema/get",
        headers={"Authorization": "Bearer 147258"},
        json={"category_id": 1829},
    )

    assert response.status_code == 400
    assert "不是叶子类目" in response.json()["detail"]


def test_workflow_schema_get_maps_alibaba_error_to_502(tmp_path: Path) -> None:
    """Schema 查询的 Access Token 错误保持稳定的 502 语义。"""
    client = TestClient(
        create_app(
            task_repository=SQLiteTaskRepository(tmp_path / "tasks.sqlite3"),
            workflow_category_service=FailingWorkflowCategoryService(),
            api_key="147258",
        )
    )

    response = client.post(
        "/workflow/1688/schema/get",
        headers={"Authorization": "Bearer 147258"},
        json={"category_id": 1829},
    )

    assert response.status_code == 502
    assert "access token invalid" in response.json()["detail"]


def test_workflow_category_search_requires_api_key(tmp_path: Path) -> None:
    """公网无状态接口仍受统一 API Key 保护。"""
    client = TestClient(
        create_app(
            task_repository=SQLiteTaskRepository(tmp_path / "tasks.sqlite3"),
            workflow_category_service=FakeWorkflowCategoryService(),
            api_key="147258",
        )
    )

    response = client.post(
        "/workflow/1688/category/search",
        json={"keyword": "空气炸锅纸"},
    )

    assert response.status_code == 401


def test_workflow_category_search_returns_503_without_credentials(tmp_path: Path) -> None:
    """未装配 1688 凭证时返回明确的服务不可用错误。"""
    client = TestClient(
        create_app(
            task_repository=SQLiteTaskRepository(tmp_path / "tasks.sqlite3"), api_key="147258"
        )
    )

    response = client.post(
        "/workflow/1688/category/search",
        headers={"Authorization": "Bearer 147258"},
        json={"keyword": "空气炸锅纸"},
    )

    assert response.status_code == 503
    assert "尚未配置" in response.json()["detail"]


def test_workflow_category_search_maps_alibaba_error_to_502(tmp_path: Path) -> None:
    """把 Access Token 等 1688 网关错误转换为稳定的 502。"""
    client = TestClient(
        create_app(
            task_repository=SQLiteTaskRepository(tmp_path / "tasks.sqlite3"),
            workflow_category_service=FailingWorkflowCategoryService(),
            api_key="147258",
        )
    )

    response = client.post(
        "/workflow/1688/category/search",
        headers={"Authorization": "Bearer 147258"},
        json={"keyword": "空气炸锅纸"},
    )

    assert response.status_code == 502
    assert "access token invalid" in response.json()["detail"]


class _ChildPropGateway:
    """为路由端到端测试提供带 childPropUrl 的最小类目网关。"""

    def get_sub_schema(
        self,
        category_id: int,
        scene: str,
        data_body: dict[str, object],
    ) -> dict[str, object]:
        """返回带已填写父属性 async.childPropUrl 的动态 Schema。"""
        return {
            "reload": False,
            "data": {
                "catProp": {
                    "fields": {
                        "dataSource": [
                            {
                                "name": "p-2176",
                                "propertyId": 2176,
                                "label": "品牌",
                                "async": {
                                    "childPropUrl": (
                                        "/popular/simpleAsyncRender.htm"
                                        "?optType=cbuRender&catId=125748004"
                                    )
                                },
                            }
                        ]
                    }
                }
            },
        }

    def query_async_info(
        self,
        opt_type: str,
        data_json: dict[str, object],
    ) -> dict[str, object]:
        """返回下一层子属性定义。"""
        return {
            "data": {
                "catProp": {
                    "fields": {
                        "dataSource": [
                            {"name": "p-9999", "propertyId": 9999, "label": "系列"}
                        ]
                    }
                }
            }
        }


def test_workflow_subschema_expands_child_properties_end_to_end(tmp_path: Path) -> None:
    """通过真实 CategoryService 装配，验证接口返回已展开子属性的 Schema。"""
    service = CategoryService(_ChildPropGateway())
    client = TestClient(
        create_app(
            task_repository=SQLiteTaskRepository(tmp_path / "tasks.sqlite3"),
            workflow_category_service=service,
            api_key="147258",
        )
    )

    response = client.post(
        "/workflow/1688/schema/subschema",
        headers={"Authorization": "Bearer 147258"},
        json={
            "category_id": 125748004,
            "scene": "popular",
            "data_body": {
                "global": {"systemParam": {"catId": 125748004}},
                "data": {"catProp": {"p-2176": {"value": 4363356}}},
            },
        },
    )

    assert response.status_code == 200
    data_source = response.json()["data"]["catProp"]["fields"]["dataSource"]
    assert [prop["name"] for prop in data_source] == ["p-2176", "p-9999"]


class _BadChildPropUrlGateway(_ChildPropGateway):
    """模拟 1688 返回缺少 optType 的 childPropUrl。"""

    def get_sub_schema(
        self,
        category_id: int,
        scene: str,
        data_body: dict[str, object],
    ) -> dict[str, object]:
        """返回 childPropUrl 缺少 optType 的动态 Schema。"""
        return {
            "reload": False,
            "data": {
                "catProp": {
                    "fields": {
                        "dataSource": [
                            {
                                "name": "p-2176",
                                "propertyId": 2176,
                                "label": "品牌",
                                "async": {
                                    "childPropUrl": "/popular/simpleAsyncRender.htm?catId=1"
                                },
                            }
                        ]
                    }
                }
            },
        }


def test_workflow_subschema_maps_schema_structure_error_to_502(tmp_path: Path) -> None:
    """childPropUrl 缺少唯一 optType 时映射为 502 而不是 500。"""
    client = TestClient(
        create_app(
            task_repository=SQLiteTaskRepository(tmp_path / "tasks.sqlite3"),
            workflow_category_service=CategoryService(_BadChildPropUrlGateway()),
            api_key="147258",
        )
    )

    response = client.post(
        "/workflow/1688/schema/subschema",
        headers={"Authorization": "Bearer 147258"},
        json={
            "category_id": 125748004,
            "scene": "popular",
            "data_body": {
                "global": {"systemParam": {"catId": 125748004}},
                "data": {"catProp": {"p-2176": {"value": 4363356}}},
            },
        },
    )

    assert response.status_code == 502
    assert "optType" in response.json()["detail"]
