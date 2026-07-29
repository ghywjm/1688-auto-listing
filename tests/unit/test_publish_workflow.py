"""验证正式发布必须确认、保存回执且不对不确定结果自动重试。"""

from pathlib import Path

import pytest

from auto_listing.domain.errors import AlibabaApiError, PublishRejectedError, PublishUnknownError
from auto_listing.domain.payload import PublishPayload
from auto_listing.orchestration.publish_workflow import PublishWorkflow
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.job_store import JobStore


class FakePublisher:
    """模拟新版商品发布接口并记录调用次数。"""

    def __init__(self) -> None:
        """初始化调用计数和可配置返回。"""
        self.calls = 0

    def publish_product(self, payload: PublishPayload) -> dict[str, object]:
        """返回官方业务成功的最小发布结果。"""
        self.calls += 1
        return {"itemId": 123456, "offerStatus": "PUBLISHED", "qualityScore": 65}


def test_publish_requires_exact_confirmation_before_calling_remote(tmp_path: Path) -> None:
    """确认词不匹配时不得调用任何真实发布动作。"""
    jobs = JobStore(tmp_path)
    jobs.create("JOB-1")
    artifacts = ArtifactStore(tmp_path)
    artifacts.write_json("JOB-1", "publish_payload.json", {"cat_id": 1, "scene": "popular", "data_body": {}})
    publisher = FakePublisher()
    workflow = PublishWorkflow(jobs, artifacts, publisher)

    with pytest.raises(PublishUnknownError, match="确认词"):
        workflow.publish("JOB-1", "wrong")

    assert publisher.calls == 0


class FailingPublisher:
    """模拟远程发布抛出带具体消息的异常。"""

    def publish_product(self, payload: PublishPayload) -> dict[str, object]:
        """始终抛出携带 1688 业务错误细节的异常。"""
        raise RuntimeError("新版商品发布业务失败：INVALID_PARAM 缺少必填属性")


class RejectedPublisher:
    """模拟 1688 明确返回的业务拒绝。"""

    def publish_product(self, payload: PublishPayload) -> dict[str, object]:
        """始终返回可确定的 1688 业务拒绝。"""
        raise AlibabaApiError("CHK_BASIC_REQUIRED 供货方式为必填项")


def test_publish_records_underlying_error_message_when_remote_fails(tmp_path: Path) -> None:
    """远程失败时必须把真实错误消息保存进 publish_unknown.json 并附在异常上。"""
    jobs = JobStore(tmp_path)
    jobs.create("JOB-1")
    artifacts = ArtifactStore(tmp_path)
    artifacts.write_json("JOB-1", "publish_payload.json", {"cat_id": 1, "scene": "popular", "data_body": {}})
    workflow = PublishWorkflow(jobs, artifacts, FailingPublisher())

    with pytest.raises(PublishUnknownError, match="缺少必填属性"):
        workflow.publish("JOB-1", "PUBLISH-JOB-1")

    unknown = artifacts.read_json("JOB-1", "publish_unknown.json")
    assert unknown["reason"] == "RuntimeError"
    assert "缺少必填属性" in unknown["message"]


def test_definitive_business_rejection_does_not_lock_retry(tmp_path: Path) -> None:
    """明确业务拒绝不得被误记为结果不确定。"""
    jobs = JobStore(tmp_path)
    jobs.create("JOB-1")
    artifacts = ArtifactStore(tmp_path)
    artifacts.write_json("JOB-1", "publish_payload.json", {"cat_id": 1, "scene": "popular", "data_body": {}})
    workflow = PublishWorkflow(jobs, artifacts, RejectedPublisher())

    with pytest.raises(PublishRejectedError, match="CHK_BASIC_REQUIRED"):
        workflow.publish("JOB-1", "PUBLISH-JOB-1")
    assert artifacts.read_json("JOB-1", "publish_intent.json")["status"] == "REJECTED"

    workflow.publisher = FakePublisher()
    assert workflow.publish("JOB-1", "PUBLISH-JOB-1")["item_id"] == "123456"


def test_publish_saves_item_id_result_after_success(tmp_path: Path) -> None:
    """发布成功后应保存 itemId、状态和可点击的商品地址。"""
    jobs = JobStore(tmp_path)
    jobs.create("JOB-1")
    artifacts = ArtifactStore(tmp_path)
    artifacts.write_json("JOB-1", "publish_payload.json", {"cat_id": 1, "scene": "popular", "data_body": {}})
    workflow = PublishWorkflow(jobs, artifacts, FakePublisher())

    result = workflow.publish("JOB-1", "PUBLISH-JOB-1")

    assert result["item_id"] == "123456"
    assert result["product_url"] == "https://detail.1688.com/offer/123456.html"
    assert artifacts.read_json("JOB-1", "publish_result.json") == result
