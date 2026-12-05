"""图片终审只恢复当前轮次，预览限制在任务内。"""
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from auto_listing.web.image_agent_routes import create_image_agent_router


def client_and_calls():
    calls = []
    session = SimpleNamespace(session_id="SESSION-1")
    pending = {"interrupt_id": "round-1", "pending_image_keys": ["main_1"]}
    async def resume(session_id, input_data):
        calls.append((session_id, input_data))
        return "RUN-2"
    def prepare(task_id, decision):
        assert decision == {"items": [{"image_key": "main_1", "decision": "approve"}]}
        return {"value": decision, "updates": []}
    app = FastAPI()
    app.state.agent_session_repository = SimpleNamespace(
        find_session_by_task_id=lambda task: session if task == "TASK-1" else None,
        latest_agent_run=lambda _: SimpleNamespace(result={"image_review": pending}),
    )
    app.state.image_agent_integration = SimpleNamespace(
        prepare_review=prepare,
        review_snapshot=lambda _: {"targets": [{"final_image_id": "image-1"}], "attempts": {}},
        runtime=SimpleNamespace(store=SimpleNamespace(read_image=lambda _: b"image", image_info=lambda _: {"image-1": {"mime": "image/png"}})),
    )
    app.state.agent_run_scheduler = SimpleNamespace(schedule_resume_run=resume)
    app.include_router(create_image_agent_router())
    return TestClient(app), calls


def test_stale_review_does_not_start_a_run():
    client, calls = client_and_calls()
    response = client.post("/api/v2/tasks/TASK-1/image-agent/review", json={"interrupt_id": "old-round", "decision": {}})
    assert response.status_code == 409
    assert not calls


def test_review_is_forwarded_to_parent_with_exact_interrupt_id():
    client, calls = client_and_calls()
    decision = {"items": [{"image_key": "main_1", "decision": "approve"}]}
    response = client.post("/api/v2/tasks/TASK-1/image-agent/review", json={"interrupt_id": "round-1", "decision": decision})
    assert response.status_code == 202
    assert calls == [("SESSION-1", {"session_id": "SESSION-1", "image_review_response": {"interrupt_id": "round-1", "decision": {"value": decision, "updates": []}}})]


def test_image_preview_cannot_read_another_tasks_image():
    client, _ = client_and_calls()
    assert client.get("/api/v2/tasks/TASK-1/image-agent/images/other-image").status_code == 404
    response = client.get("/api/v2/tasks/TASK-1/image-agent/images/image-1")
    assert response.content == b"image"
    assert response.headers["content-type"] == "image/png"
