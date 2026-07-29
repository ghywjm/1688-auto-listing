"""验证准备发布参数和读取最终产物的本地 API 路由。"""

from fastapi.testclient import TestClient

from auto_listing.domain.payload import PublishPayload
from auto_listing.storage.job_store import JobStore
from auto_listing.web.server import create_app


class FakePayloadWorkflow:
    """为路由测试提供无外部网络的 Payload 编排器替身。"""

    def prepare(self, job_id: str) -> PublishPayload:
        """返回固定的最小发布参数。"""
        return PublishPayload(cat_id=1, scene="popular", data_body={"formValues": {}})

    def get_payload(self, job_id: str) -> PublishPayload:
        """返回固定的最小发布参数。"""
        return self.prepare(job_id)

    def get_validation(self, job_id: str) -> list[object]:
        """返回无阻断问题的校验结果。"""
        return []


def test_payload_routes_prepare_and_read_without_publish(tmp_path) -> None:
    """验证准备接口返回 Payload，且不暴露任何商品发布路由。"""
    jobs = JobStore(tmp_path)
    jobs.create("JOB-1")
    client = TestClient(create_app(jobs, payload_workflow=FakePayloadWorkflow()))

    prepared = client.post("/api/jobs/JOB-1/prepare-payload")
    loaded = client.get("/api/jobs/JOB-1/payload")

    assert prepared.status_code == 200
    assert loaded.json()["cat_id"] == 1
    paths = [getattr(route, "path", "") for route in client.app.routes]
    assert all(not ("product" in path and "add" in path) for path in paths)
