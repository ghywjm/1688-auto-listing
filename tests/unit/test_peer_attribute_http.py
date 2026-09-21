import json
import httpx
import pytest


def test_async_api_upload_and_status_keep_same_task_id():
    from auto_listing.adapters.peer_attribute_http import PeerAttributeHttpAdapter
    calls = []
    def handle(request):
        calls.append(request)
        assert request.headers["X-API-Key"] == "test"
        if request.method == "POST":
            body = json.loads(request.content)
            assert body["target_leaf_category"] == "橡皮擦"
            assert body["image_url"] == "https://example.org/image.jpg"
            return httpx.Response(202, json={"task_id": "task1", "status": "pending"})
        assert request.url.path == "/api/v1/tasks/task1"
        return httpx.Response(200, json={"task_id": "task1", "status": "completed", "result": {"products": []}})
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        adapter = PeerAttributeHttpAdapter("http://peer", "test", client=client)
        ref = adapter.submit(image_url="https://example.org/image.jpg", category_name="橡皮擦")
        assert ref == "task1"
        assert adapter.poll(ref)["status"] == "COMPLETED"
        assert len(calls) == 2


def test_unknown_status_is_not_silently_polled_forever():
    from auto_listing.adapters.peer_attribute_http import PeerAttributeHttpAdapter
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"status": "oops"}))) as client:
        with pytest.raises(ValueError, match="状态"):
            PeerAttributeHttpAdapter("http://peer", "test", client=client).poll("task1")


def test_resume_prepares_browser_and_requeues_original_task():
    from auto_listing.adapters.peer_attribute_http import PeerAttributeHttpAdapter
    paths = []

    def handle(request):
        paths.append((request.method, request.url.path))
        if request.url.path == "/api/v1/browser/prepare":
            return httpx.Response(200, json={"state": "ready", "ready": True})
        assert request.url.path == "/api/v1/tasks/task1/resume"
        return httpx.Response(200, json={"task_id": "task1", "status": "queued"})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        assert PeerAttributeHttpAdapter("http://peer", "test", client=client).resume("task1")["status"] == "QUEUED"
    assert paths == [("POST", "/api/v1/browser/prepare"),
                     ("POST", "/api/v1/tasks/task1/resume")]


def test_resume_reconciles_lost_response_by_reading_same_task():
    from auto_listing.adapters.peer_attribute_http import PeerAttributeHttpAdapter
    paths = []

    def handle(request):
        paths.append(request.url.path)
        if request.url.path == "/api/v1/browser/prepare":
            return httpx.Response(200, json={"ready": True})
        if request.method == "POST":
            return httpx.Response(409, json={"detail": "not resumable"})
        return httpx.Response(200, json={"task_id": "task1", "status": "running"})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        assert PeerAttributeHttpAdapter("http://peer", "test", client=client).resume("task1")["status"] == "RUNNING"
    assert paths[-2:] == ["/api/v1/tasks/task1/resume", "/api/v1/tasks/task1"]


def test_resume_transport_disconnect_checks_original_task():
    from auto_listing.adapters.peer_attribute_http import PeerAttributeHttpAdapter
    paths = []

    def handle(request):
        paths.append(request.url.path)
        if request.url.path == "/api/v1/browser/prepare":
            return httpx.Response(200, json={"ready": True})
        if request.method == "POST":
            raise httpx.RemoteProtocolError("response lost")
        return httpx.Response(200, json={"task_id": "task1", "status": "queued"})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        assert PeerAttributeHttpAdapter("http://peer", "test", client=client).resume("task1")["status"] == "QUEUED"
    assert paths.count("/api/v1/tasks/task1/resume") == 1


def test_resume_does_not_requeue_before_browser_is_ready():
    from auto_listing.adapters.peer_attribute_http import PeerAttributeHttpAdapter
    paths = []

    def handle(request):
        paths.append(request.url.path)
        return httpx.Response(200, json={"state": "verification_required", "ready": False})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(ValueError, match="尚未就绪"):
            PeerAttributeHttpAdapter("http://peer", "test", client=client).resume("task1")
    assert paths == ["/api/v1/browser/prepare"]
