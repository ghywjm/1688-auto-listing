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
            assert body["minimum_comment_count"] == 0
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


@pytest.mark.parametrize(("options", "expected"), [({}, 0), ({"minimum_comment_count": 10}, 10)])
def test_main_image_upload_defaults_to_no_comment_filter(tmp_path, options, expected):
    """验证主图上传默认不启用评价筛选。"""
    from auto_listing.adapters.peer_attribute_http import PeerAttributeHttpAdapter

    image = tmp_path / "main.png"
    image.write_bytes(b"sample")

    def handle(request):
        assert request.headers["content-type"].startswith("multipart/form-data")
        assert f'name="minimum_comment_count"\r\n\r\n{expected}\r\n'.encode() in request.content
        assert b'name="target_product_count"\r\n\r\n10\r\n' in request.content
        return httpx.Response(202, json={"task_id": "task1"})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        adapter = PeerAttributeHttpAdapter("http://peer", "test", client=client)
        assert adapter.submit(image_url=str(image), category_name="捏捏乐", **options) == "task1"


def test_unknown_status_is_not_silently_polled_forever():
    from auto_listing.adapters.peer_attribute_http import PeerAttributeHttpAdapter
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"status": "oops"}))) as client:
        with pytest.raises(ValueError, match="状态"):
            PeerAttributeHttpAdapter("http://peer", "test", client=client).poll("task1")


def test_resume_checks_http_session_and_requeues_original_task():
    """HTTP 会话就绪时恢复原任务，不再调用浏览器准备接口。"""
    from auto_listing.adapters.peer_attribute_http import PeerAttributeHttpAdapter
    paths = []

    def handle(request):
        paths.append((request.method, request.url.path))
        if request.url.path == "/api/v1/session/status":
            assert request.method == "GET"
            return httpx.Response(200, json={"state": "ready", "ready": True})
        assert request.url.path == "/api/v1/tasks/task1/resume"
        assert request.method == "POST"
        return httpx.Response(200, json={"task_id": "task1", "status": "queued"})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        assert PeerAttributeHttpAdapter("http://peer", "test", client=client).resume("task1")["status"] == "QUEUED"
    assert paths == [("GET", "/api/v1/session/status"),
                     ("POST", "/api/v1/tasks/task1/resume")]


def test_resume_reconciles_lost_response_by_reading_same_task():
    from auto_listing.adapters.peer_attribute_http import PeerAttributeHttpAdapter
    paths = []

    def handle(request):
        paths.append(request.url.path)
        if request.url.path == "/api/v1/session/status":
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
        if request.url.path == "/api/v1/session/status":
            return httpx.Response(200, json={"ready": True})
        if request.method == "POST":
            raise httpx.RemoteProtocolError("response lost")
        return httpx.Response(200, json={"task_id": "task1", "status": "queued"})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        assert PeerAttributeHttpAdapter("http://peer", "test", client=client).resume("task1")["status"] == "QUEUED"
    assert paths.count("/api/v1/tasks/task1/resume") == 1


def test_resume_does_not_requeue_before_http_session_is_ready():
    """HTTP 会话需要人工处理时禁止恢复采集。"""
    from auto_listing.adapters.peer_attribute_http import PeerAttributeHttpAdapter
    paths = []

    def handle(request):
        paths.append(request.url.path)
        return httpx.Response(200, json={"state": "verification_required", "ready": False})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(ValueError, match="尚未就绪"):
            PeerAttributeHttpAdapter("http://peer", "test", client=client).resume("task1")
    assert paths == ["/api/v1/session/status"]


def test_resume_session_auth_failure_does_not_requeue():
    """会话状态接口鉴权失败时不得提交恢复请求。"""
    from auto_listing.adapters.peer_attribute_http import PeerAttributeHttpAdapter
    paths = []

    def handle(request):
        paths.append((request.method, request.url.path))
        return httpx.Response(401, json={"detail": "unauthorized"})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(httpx.HTTPStatusError):
            PeerAttributeHttpAdapter("http://peer", "test", client=client).resume("task1")
    assert paths == [("GET", "/api/v1/session/status")]
