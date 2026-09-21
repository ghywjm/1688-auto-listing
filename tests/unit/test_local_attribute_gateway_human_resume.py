"""本地属性网关的人工等待必须经过显式恢复。"""

import time

from auto_listing.adapters.local_attribute_gateway import LocalAttributeGateway
from auto_listing.agent.checkpoint_config import CheckpointConfig
from auto_listing.domain.ai_workflows import RemoteRunStatus
from auto_listing.storage.artifact_store import ArtifactStore
from tests.unit.test_attribute_capability_graph_real_workflow import dependencies


def _wait_for_status(gateway, run_id, expected):
    for _ in range(200):
        result = gateway.retrieve(run_id)
        if result.status is expected:
            return result
        time.sleep(0.02)
    raise AssertionError(f"本地属性网关未进入 {expected}")


def test_human_wait_survives_gateway_restart_and_requires_resume(tmp_path):
    deps = dependencies()
    deps.peer_collector.poll.side_effect = [
        {"status": "WAITING_FOR_HUMAN", "task_id": "task-1"},
        {"status": "COMPLETED", "result": {"products": [
            {"attributes": {"材质": "棉", "功能": "保暖"}}
        ]}},
    ]
    store = ArtifactStore(tmp_path / "runs")
    checkpoint = CheckpointConfig(tmp_path / "checkpoints.db")
    gateway = LocalAttributeGateway(deps, store, checkpoint)
    try:
        run_id = gateway.submit("", {"product_name": "商品", "lieu": "类目",
            "image": [{"url": "https://example.test/main.jpg"}]}).remote_id
        waiting = _wait_for_status(gateway, run_id, RemoteRunStatus.WAITING_USER)
        assert waiting.raw_response["peer_task_id"] == "task-1"
        assert waiting.raw_response["interaction_type"] == "HUMAN_ACTION"
    finally:
        gateway.close()

    restarted = LocalAttributeGateway(deps, store, checkpoint)
    try:
        for _ in range(3):
            assert restarted.retrieve(run_id).status is RemoteRunStatus.WAITING_USER
        assert deps.peer_collector.poll.call_count == 1
        assert restarted.resume_human(run_id).status is RemoteRunStatus.RUNNING
        completed = _wait_for_status(restarted, run_id, RemoteRunStatus.COMPLETED)
        assert completed.remote_id == run_id
        deps.peer_collector.submit.assert_called_once()
        deps.peer_collector.resume.assert_called_once_with("task-1")
        assert all(call.args == ("task-1",) for call in deps.peer_collector.poll.call_args_list)
    finally:
        restarted.close()


def test_approved_resume_survives_process_restart_before_execution(tmp_path):
    deps = dependencies()
    deps.peer_collector.poll.side_effect = [
        {"status": "WAITING_FOR_HUMAN", "task_id": "task-1"},
        {"status": "COMPLETED", "result": {"products": [
            {"attributes": {"材质": "棉", "功能": "保暖"}}
        ]}},
    ]
    store = ArtifactStore(tmp_path / "runs")
    checkpoint = CheckpointConfig(tmp_path / "checkpoints.db")
    gateway = LocalAttributeGateway(deps, store, checkpoint)
    try:
        run_id = gateway.submit("", {"product_name": "商品", "lieu": "类目",
            "image": [{"url": "https://example.test/main.jpg"}]}).remote_id
        _wait_for_status(gateway, run_id, RemoteRunStatus.WAITING_USER)
    finally:
        gateway.close()

    # 进程可能在批准已持久化、后台线程尚未执行时结束。
    store.write_json(run_id, "human_resume.json", {"status": "APPROVED"})
    restarted = LocalAttributeGateway(deps, store, checkpoint)
    try:
        assert _wait_for_status(restarted, run_id, RemoteRunStatus.COMPLETED).remote_id == run_id
        deps.peer_collector.submit.assert_called_once()
        deps.peer_collector.resume.assert_called_once_with("task-1")
    finally:
        restarted.close()
