"""验证 v2 本地目录 AI 工作流提交接口及稳定错误语义。"""

from pathlib import Path

from fastapi.testclient import TestClient

from auto_listing.domain.ai_workflows import RemoteRunResult, RemoteRunStatus
from auto_listing.domain.errors import WorkflowInputError
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository
from auto_listing.web.server import create_app


class FakeDirectoryAiWorkflow:
    """记录标题、图片和属性目录提交调用。"""

    def __init__(self) -> None:
        """初始化空调用记录。"""
        self.calls: list[tuple[str, str]] = []

    def submit_title(self, task_id: str, value: object) -> RemoteRunResult:
        """记录标题目录提交并返回稳定远程结果。"""
        self.calls.append(("submit_title", task_id))
        return _result("resp-directory-1")

    def submit_images(self, task_id: str, value: object) -> RemoteRunResult:
        """记录图片目录提交并返回稳定远程结果。"""
        self.calls.append(("submit_images", task_id))
        return _result("exec-directory-1")

    def submit_attributes(self, task_id: str, value: object) -> RemoteRunResult:
        """记录属性目录提交并返回稳定远程结果。"""
        self.calls.append(("submit_attributes", task_id))
        return _result("resp-attribute-directory-1")


class InvalidDirectoryAiWorkflow(FakeDirectoryAiWorkflow):
    """模拟输入目录引用非法。"""

    def submit_title(self, task_id: str, value: object) -> RemoteRunResult:
        """在标题目录提交时抛出安全输入错误。"""
        raise WorkflowInputError("输入目录引用不能逃逸输入根目录")


class EmptyRefDirectoryAiWorkflow(FakeDirectoryAiWorkflow):
    """模拟输入目录引用为空。"""

    def submit_title(self, task_id: str, value: object) -> RemoteRunResult:
        """把空引用交给统一目录安全错误边界。"""
        raise WorkflowInputError("输入目录引用必须是输入根目录内的安全相对路径")


def _result(remote_id: str) -> RemoteRunResult:
    """创建稳定排队结果。"""
    return RemoteRunResult(
        remote_id=remote_id,
        status=RemoteRunStatus.QUEUED,
        raw_response={"id": remote_id},
    )


def _client(
    tmp_path: Path,
    workflow: object | None,
    *,
    api_key: str | None = None,
) -> TestClient:
    """创建注入指定目录编排器和可选鉴权的测试客户端。"""
    return TestClient(
        create_app(
            task_repository=SQLiteTaskRepository(tmp_path / "tasks.sqlite3"),
            directory_ai_workflow=workflow,
            api_key=api_key,
        )
    )


def test_v2_title_directory_submit_delegates_request(tmp_path: Path) -> None:
    """标题目录接口应委托独立目录编排器并返回标准远程状态。"""
    workflow = FakeDirectoryAiWorkflow()
    response = _client(tmp_path, workflow).post(
        "/api/v2/tasks/JOB-1/workflows/title/submit-from-directory",
        json={
            "input_ref": "TEST-001-images",
            "product_info": "按动橡皮擦",
            "task_type": "generate",
        },
    )

    assert response.status_code == 200
    assert response.json()["remote_id"] == "resp-directory-1"
    assert workflow.calls == [("submit_title", "JOB-1")]


def test_v2_image_directory_submit_delegates_request(tmp_path: Path) -> None:
    """图片目录接口应委托独立目录编排器并保留 Coze 字段别名。"""
    workflow = FakeDirectoryAiWorkflow()
    response = _client(tmp_path, workflow).post(
        "/api/v2/tasks/JOB-1/workflows/images/submit-from-directory",
        json={
            "input_ref": "TEST-001-images",
            "category": "文具",
            "Product_Name": "按动橡皮擦",
            "filename": "REAL-AI-001",
        },
    )

    assert response.status_code == 200
    assert response.json()["remote_id"] == "exec-directory-1"
    assert workflow.calls == [("submit_images", "JOB-1")]


def test_v2_attribute_directory_submit_delegates_request(tmp_path: Path) -> None:
    """属性目录接口应复用主图并委托属性异步编排器。"""
    workflow = FakeDirectoryAiWorkflow()
    response = _client(tmp_path, workflow).post(
        "/api/v2/tasks/JOB-1/workflows/attributes/submit-from-directory",
        json={
            "input_ref": "TEST-001-images",
            "product_code": "TEST-001",
            "product_name": "按动橡皮擦",
            "lieu": "橡皮擦",
        },
    )

    assert response.status_code == 200
    assert response.json()["remote_id"] == "resp-attribute-directory-1"
    assert workflow.calls == [("submit_attributes", "JOB-1")]


def test_directory_routes_report_missing_configuration(tmp_path: Path) -> None:
    """未装配目录编排器时必须明确返回 503。"""
    response = _client(tmp_path, None).post(
        "/api/v2/tasks/JOB-1/workflows/title/submit-from-directory",
        json={
            "input_ref": "TEST-001-images",
            "product_info": "按动橡皮擦",
            "task_type": "generate",
        },
    )

    assert response.status_code == 503
    assert "目录" in response.json()["detail"]


def test_directory_routes_map_input_errors_to_bad_request(tmp_path: Path) -> None:
    """安全目录校验错误必须映射为 400 而不是服务异常。"""
    response = _client(tmp_path, InvalidDirectoryAiWorkflow()).post(
        "/api/v2/tasks/JOB-1/workflows/title/submit-from-directory",
        json={
            "input_ref": "../escape",
            "product_info": "按动橡皮擦",
            "task_type": "generate",
        },
    )

    assert response.status_code == 400
    assert "逃逸" in response.json()["detail"]


def test_directory_routes_map_empty_input_ref_to_bad_request(tmp_path: Path) -> None:
    """空目录引用也应使用统一 400 领域错误，而不是框架 422。"""
    response = _client(tmp_path, EmptyRefDirectoryAiWorkflow()).post(
        "/api/v2/tasks/JOB-1/workflows/title/submit-from-directory",
        json={
            "input_ref": "",
            "product_info": "按动橡皮擦",
            "task_type": "generate",
        },
    )

    assert response.status_code == 400
    assert "输入目录引用" in response.json()["detail"]


def test_directory_routes_require_api_key(tmp_path: Path) -> None:
    """目录入口必须继承全局 API 鉴权边界。"""
    response = _client(
        tmp_path,
        FakeDirectoryAiWorkflow(),
        api_key="test-api-key",
    ).post(
        "/api/v2/tasks/JOB-1/workflows/title/submit-from-directory",
        json={
            "input_ref": "TEST-001-images",
            "product_info": "按动橡皮擦",
            "task_type": "generate",
        },
    )

    assert response.status_code == 401
