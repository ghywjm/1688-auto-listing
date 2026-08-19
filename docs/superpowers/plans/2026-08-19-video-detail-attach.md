# 详情视频关联 (videocenter.attach) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让 `intro_video` 上传后真正显示在 1688 商品详情视频位，方法是在 `PublishWorkflow.publish()` 拿到 `itemId` 之后自动调用 `alibaba.video.videocenter.attach`（`location=detailVideo`），失败不影响发布结果。

**Architecture:** 三层改动——`Alibaba1688Client` 新增 `attach_video()` 封装签名请求；`PublisherGateway` Protocol 新增对应方法签名；`PublishWorkflow.publish()` 在状态推进到 `PUBLISHED` 之后追加私有方法 `_attach_intro_video()`，内部读取已缓存的 `intro_video` videoId、做幂等标记检查、sleep 等待、调用 attach、捕获所有异常写入错误文件（不向上抛）。

**Tech Stack:** Python 3.12, pydantic, httpx, pytest。遵循现有 `upload_video`/`get_video` 代码风格。

---

### Task 1: Alibaba1688Client.attach_video()

**Files:**
- Modify: `src/auto_listing/adapters/alibaba1688_client.py`
- Test: `tests/unit/test_alibaba1688_client.py`

先确认这个测试文件是否已存在：

```bash
ls tests/unit/test_alibaba1688_client.py
```

如果不存在，创建新文件；如果存在，在文件末尾追加新测试类。

- [ ] **Step 1: 写失败测试**

在 `tests/unit/test_alibaba1688_client.py` 追加（如果文件不存在，先看 Task 1 Step 1.5 建文件骨架）：

```python
def test_attach_video_sends_correct_params_and_returns_true(monkeypatch) -> None:
    """attach_video 必须携带 productId/location/videoId 并在 result=true 时返回 True。"""
    captured: dict[str, object] = {}

    class FakeResponse:
        def raise_for_status(self) -> None:
            """模拟请求成功。"""

        def json(self) -> dict[str, object]:
            """返回官方文档示例的成功响应。"""
            return {"success": True, "result": True}

    class FakeHttpClient:
        def post(self, url, *, data, files, timeout):
            """记录调用参数并返回固定成功响应。"""
            captured["url"] = url
            captured["data"] = data
            return FakeResponse()

    client = Alibaba1688Client(
        app_key="APPKEY",
        app_secret="SECRET",
        access_token="TOKEN",
        http_client=FakeHttpClient(),
    )

    result = client.attach_video("123456", 987654, "detailVideo")

    assert result is True
    assert captured["data"]["productId"] == "123456"
    assert captured["data"]["location"] == "detailVideo"
    assert captured["data"]["videoId"] == 987654
    assert "com.alibaba.multimedia" in captured["url"]


def test_attach_video_returns_false_on_business_failure() -> None:
    """1688 返回 result=false 时必须返回 False 而不是抛异常。"""

    class FakeResponse:
        def raise_for_status(self) -> None:
            """模拟请求成功。"""

        def json(self) -> dict[str, object]:
            """返回官方文档示例的业务失败响应。"""
            return {"success": True, "result": False}

    class FakeHttpClient:
        def post(self, url, *, data, files, timeout):
            """返回固定业务失败响应。"""
            return FakeResponse()

    client = Alibaba1688Client(
        app_key="APPKEY",
        app_secret="SECRET",
        access_token="TOKEN",
        http_client=FakeHttpClient(),
    )

    result = client.attach_video("123456", 987654, "detailVideo")

    assert result is False
```

如果 `tests/unit/test_alibaba1688_client.py` 不存在，文件开头需要加：

```python
"""验证 1688 开放平台客户端的签名、请求构造和响应解析。"""

from __future__ import annotations

from auto_listing.adapters.alibaba1688_client import Alibaba1688Client
```

- [ ] **Step 2: 运行测试确认失败**

```bash
python -m pytest tests/unit/test_alibaba1688_client.py::test_attach_video_sends_correct_params_and_returns_true -v
```

预期：`FAILED`，报错 `AttributeError: 'Alibaba1688Client' object has no attribute 'attach_video'`

- [ ] **Step 3: 实现 attach_video**

在 `src/auto_listing/adapters/alibaba1688_client.py` 的 `get_video` 方法之后（`publish_product` 方法之前）插入：

```python
    def attach_video(self, product_id: str, video_id: int, location: str) -> bool:
        """将视频中心的视频关联到商品指定展示位，返回是否绑定成功。"""
        payload = self._call(
            "alibaba.video.videocenter.attach",
            {
                "productId": product_id,
                "location": location,
                "videoId": video_id,
            },
            namespace="com.alibaba.multimedia",
        )
        self._raise_top_level_error(payload)
        return bool(payload.get("result"))
```

- [ ] **Step 4: 运行测试确认通过**

```bash
python -m pytest tests/unit/test_alibaba1688_client.py -v
```

预期：全部 `PASSED`

- [ ] **Step 5: 提交**

```bash
git add src/auto_listing/adapters/alibaba1688_client.py tests/unit/test_alibaba1688_client.py
git commit -m "feat: 新增 1688 视频中心 attach_video 客户端方法"
```

---

### Task 2: PublisherGateway Protocol 新增 attach_video 签名

**Files:**
- Modify: `src/auto_listing/application/ports.py:204-209`

这一步不需要测试（Protocol 只是类型声明，mypy/类型检查在后续任务里通过 Task 3 的测试间接验证）。

- [ ] **Step 1: 修改 Protocol 定义**

在 `src/auto_listing/application/ports.py` 找到：

```python
class PublisherGateway(Protocol):
    """声明正式发布商品所需的唯一远程写能力。"""

    def publish_product(self, payload: PublishPayload) -> dict[str, object]:
        """提交商品发布参数。"""
        ...
```

替换为：

```python
class PublisherGateway(Protocol):
    """声明正式发布商品所需的唯一远程写能力。"""

    def publish_product(self, payload: PublishPayload) -> dict[str, object]:
        """提交商品发布参数。"""
        ...

    def attach_video(self, product_id: str, video_id: int, location: str) -> bool:
        """将视频中心的视频关联到商品指定展示位。"""
        ...
```

- [ ] **Step 2: 确认 Alibaba1688Client 结构性满足新 Protocol**

```bash
python -c "
from auto_listing.adapters.alibaba1688_client import Alibaba1688Client
from auto_listing.application.ports import PublisherGateway
assert hasattr(Alibaba1688Client, 'attach_video')
print('OK: attach_video 已存在于 Alibaba1688Client')
"
```

预期输出：`OK: attach_video 已存在于 Alibaba1688Client`

- [ ] **Step 3: 提交**

```bash
git add src/auto_listing/application/ports.py
git commit -m "feat: PublisherGateway 新增 attach_video 契约"
```

---

### Task 3: PublishWorkflow 追加 _attach_intro_video（无缓存跳过场景）

**Files:**
- Modify: `src/auto_listing/orchestration/publish_workflow.py`
- Test: `tests/unit/test_publish_workflow.py`

这是本次最核心的改动，拆成 4 个子场景（Task 3-6）逐个用 TDD 实现，每个场景独立提交。

- [ ] **Step 1: 写失败测试（场景：无 intro_video 缓存，跳过不报错）**

在 `tests/unit/test_publish_workflow.py` 顶部 import 区加一行：

```python
from auto_listing.storage.artifact_store import ArtifactStore
```

（如果已经 import 过 `ArtifactStore`，跳过这一行，文件里已有 `from auto_listing.storage.artifact_store import ArtifactStore`，不需要重复添加。）

在 `class FakePublisher` 定义之后追加一个新的 fake：

```python
class AttachCapablePublisher(FakePublisher):
    """在基础发布能力之上记录 attach_video 调用参数。"""

    def __init__(self, *, attach_result: bool = True, attach_error: Exception | None = None) -> None:
        """保存 attach 调用的固定返回值或待抛出异常。"""
        super().__init__()
        self.attach_result = attach_result
        self.attach_error = attach_error
        self.attach_calls: list[tuple[str, int, str]] = []

    def attach_video(self, product_id: str, video_id: int, location: str) -> bool:
        """记录调用参数，按配置返回结果或抛出异常。"""
        self.attach_calls.append((product_id, video_id, location))
        if self.attach_error is not None:
            raise self.attach_error
        return self.attach_result
```

在文件末尾追加测试：

```python
def test_publish_skips_attach_when_no_intro_video_cached(tmp_path: Path) -> None:
    """没有 intro_video 缓存文件时不得调用 attach，也不得报错。"""
    publisher = AttachCapablePublisher()
    workflow, tasks, _, artifacts = _create_ready_workflow(tmp_path, publisher)

    result = workflow.publish("JOB-1", "PUBLISH-JOB-1")

    assert result["item_id"] == "123456"
    assert publisher.attach_calls == []
    assert tasks.load("JOB-1").state is TaskState.PUBLISHED
```

- [ ] **Step 2: 运行测试确认失败**

```bash
python -m pytest tests/unit/test_publish_workflow.py::test_publish_skips_attach_when_no_intro_video_cached -v
```

预期：`PASSED`（这一步预期直接通过，因为 `_attach_intro_video` 还不存在，`publish()` 现有逻辑本来就不会调用任何 attach——这个测试是在**验证新增逻辑之前**的基线行为，为后续任务加保护网。如果这一步意外失败，说明现有 `_create_ready_workflow` 或 `FakePublisher` 契约有问题，需要先停下来排查，不要继续。）

- [ ] **Step 3: 提交基线测试**

```bash
git add tests/unit/test_publish_workflow.py
git commit -m "test: 补充无 intro_video 缓存时 publish 行为基线"
```

---

### Task 4: 实现 _attach_intro_video 核心逻辑（成功路径）

**Files:**
- Modify: `src/auto_listing/orchestration/publish_workflow.py`
- Test: `tests/unit/test_publish_workflow.py`

- [ ] **Step 1: 写失败测试（场景：有缓存、attach 成功）**

在 `tests/unit/test_publish_workflow.py` 末尾追加：

```python
def test_publish_attaches_intro_video_when_cached(tmp_path: Path) -> None:
    """有 intro_video 缓存时，发布成功后必须调用 attach 并写入成功标记。"""
    publisher = AttachCapablePublisher(attach_result=True)
    workflow, tasks, _, artifacts = _create_ready_workflow(tmp_path, publisher)
    artifacts.write_json(
        "JOB-1",
        "video/intro_video_id.json",
        {"video_id": 987654, "status": "ready", "uploaded_at": "2026-08-19T00:00:00Z"},
    )

    result = workflow.publish("JOB-1", "PUBLISH-JOB-1")

    assert result["item_id"] == "123456"
    assert publisher.attach_calls == [("123456", 987654, "detailVideo")]
    attach_marker = artifacts.read_json("JOB-1", "video/intro_video_attach.json")
    assert attach_marker["video_id"] == 987654
    assert attach_marker["product_id"] == "123456"
    assert "attached_at" in attach_marker
```

- [ ] **Step 2: 运行测试确认失败**

```bash
python -m pytest tests/unit/test_publish_workflow.py::test_publish_attaches_intro_video_when_cached -v
```

预期：`FAILED`，因为 `publisher.attach_calls` 为空列表（`_attach_intro_video` 尚未实现，永远不会被调用）

- [ ] **Step 3: 实现 _attach_intro_video**

在 `src/auto_listing/orchestration/publish_workflow.py` 文件头部的 import 区，添加：

```python
import time
from datetime import UTC, datetime
```

（检查文件当前 import 是否已经有 `from datetime import UTC, datetime` 之类的写法——当前文件顶部只 import 了 `TaskState, transition_task_state`，没有 `datetime`，需要新增这两行。）

找到 `publish()` 方法中这一段（大约在文件的第 120-131 行区域）：

```python
        self._save_publish_state(
            job_id,
            TaskState.PUBLISHED,
            payload_sha256=digest,
            published_item_id=str(item_id),
        )
        return result
```

替换为：

```python
        self._save_publish_state(
            job_id,
            TaskState.PUBLISHED,
            payload_sha256=digest,
            published_item_id=str(item_id),
        )
        self._attach_intro_video(job_id, str(item_id))
        return result
```

在类的末尾（`_save_publish_state` 方法之后）新增私有方法：

```python
    def _attach_intro_video(self, job_id: str, item_id: str) -> None:
        """把已缓存的介绍视频关联到商品详情视频位，失败仅记录不影响发布结果。"""
        cache_path = "video/intro_video_id.json"
        if not self.artifacts.exists(job_id, cache_path):
            return
        marker_path = "video/intro_video_attach.json"
        if self.artifacts.exists(job_id, marker_path):
            marker = self.artifacts.read_json(job_id, marker_path)
            if isinstance(marker, dict) and marker.get("product_id") == item_id:
                return
        cached = self.artifacts.read_json(job_id, cache_path)
        if not isinstance(cached, dict) or "video_id" not in cached:
            return
        video_id = int(cached["video_id"])
        time.sleep(5)
        try:
            success = self.publisher.attach_video(item_id, video_id, "detailVideo")
        except Exception as exc:
            self.artifacts.write_json(
                job_id,
                "video/intro_video_attach_error.json",
                {
                    "video_id": video_id,
                    "product_id": item_id,
                    "error": str(exc),
                    "failed_at": datetime.now(UTC).isoformat(),
                },
            )
            return
        if not success:
            self.artifacts.write_json(
                job_id,
                "video/intro_video_attach_error.json",
                {
                    "video_id": video_id,
                    "product_id": item_id,
                    "error": "1688 返回绑定失败（result=false）",
                    "failed_at": datetime.now(UTC).isoformat(),
                },
            )
            return
        self.artifacts.write_json(
            job_id,
            marker_path,
            {
                "video_id": video_id,
                "product_id": item_id,
                "attached_at": datetime.now(UTC).isoformat(),
            },
        )
```

- [ ] **Step 4: 运行测试确认通过**

```bash
python -m pytest tests/unit/test_publish_workflow.py -v
```

预期：全部 `PASSED`（包括 Task 3 的基线测试和这个新测试）

注意：这个测试会真实 `time.sleep(5)`，单个测试运行变慢 5 秒是预期的。如果需要加速测试，可以在 Task 6 完成后统一考虑给 `PublishWorkflow.__init__` 加一个可注入的 `sleep_seconds` 参数，但这超出当前范围，先接受 5 秒等待。

- [ ] **Step 5: 提交**

```bash
git add src/auto_listing/orchestration/publish_workflow.py tests/unit/test_publish_workflow.py
git commit -m "feat: PublishWorkflow 发布成功后自动关联介绍视频"
```

---

### Task 5: attach 失败场景（不影响发布结果）

**Files:**
- Modify: `tests/unit/test_publish_workflow.py`

- [ ] **Step 1: 写测试（场景：attach 抛异常，publish 仍返回成功）**

在 `tests/unit/test_publish_workflow.py` 末尾追加：

```python
def test_publish_succeeds_even_when_attach_raises(tmp_path: Path) -> None:
    """attach 调用抛异常时必须写错误文件，但 publish 仍返回发布成功结果。"""
    publisher = AttachCapablePublisher(attach_error=RuntimeError("网络超时"))
    workflow, tasks, _, artifacts = _create_ready_workflow(tmp_path, publisher)
    artifacts.write_json(
        "JOB-1",
        "video/intro_video_id.json",
        {"video_id": 987654, "status": "ready", "uploaded_at": "2026-08-19T00:00:00Z"},
    )

    result = workflow.publish("JOB-1", "PUBLISH-JOB-1")

    assert result["item_id"] == "123456"
    assert tasks.load("JOB-1").state is TaskState.PUBLISHED
    error = artifacts.read_json("JOB-1", "video/intro_video_attach_error.json")
    assert error["video_id"] == 987654
    assert "网络超时" in error["error"]
    assert not artifacts.exists("JOB-1", "video/intro_video_attach.json")


def test_publish_succeeds_even_when_attach_returns_false(tmp_path: Path) -> None:
    """1688 明确返回绑定失败时必须写错误文件，但 publish 仍返回发布成功结果。"""
    publisher = AttachCapablePublisher(attach_result=False)
    workflow, tasks, _, artifacts = _create_ready_workflow(tmp_path, publisher)
    artifacts.write_json(
        "JOB-1",
        "video/intro_video_id.json",
        {"video_id": 987654, "status": "ready", "uploaded_at": "2026-08-19T00:00:00Z"},
    )

    result = workflow.publish("JOB-1", "PUBLISH-JOB-1")

    assert result["item_id"] == "123456"
    error = artifacts.read_json("JOB-1", "video/intro_video_attach_error.json")
    assert "result=false" in error["error"]
```

- [ ] **Step 2: 运行测试确认通过**

```bash
python -m pytest tests/unit/test_publish_workflow.py::test_publish_succeeds_even_when_attach_raises tests/unit/test_publish_workflow.py::test_publish_succeeds_even_when_attach_returns_false -v
```

预期：全部 `PASSED`（`_attach_intro_video` 在 Task 4 已经实现了这两条分支的逻辑，这里只是补充验证，预期直接通过而不需要改代码）

- [ ] **Step 3: 提交**

```bash
git add tests/unit/test_publish_workflow.py
git commit -m "test: 验证 attach 失败不影响 publish 成功结果"
```

---

### Task 6: 幂等性验证（重复调用不重复 attach）

**Files:**
- Modify: `tests/unit/test_publish_workflow.py`

- [ ] **Step 1: 写测试（场景：已有成功标记，跳过重复调用）**

在 `tests/unit/test_publish_workflow.py` 末尾追加：

```python
def test_publish_does_not_reattach_when_marker_already_matches(tmp_path: Path) -> None:
    """已存在匹配的成功标记时，重新触发 attach 逻辑不得再次调用远程接口。"""
    publisher = AttachCapablePublisher(attach_result=True)
    workflow, tasks, _, artifacts = _create_ready_workflow(tmp_path, publisher)
    artifacts.write_json(
        "JOB-1",
        "video/intro_video_id.json",
        {"video_id": 987654, "status": "ready", "uploaded_at": "2026-08-19T00:00:00Z"},
    )

    workflow.publish("JOB-1", "PUBLISH-JOB-1")
    assert len(publisher.attach_calls) == 1

    workflow._attach_intro_video("JOB-1", "123456")

    assert len(publisher.attach_calls) == 1
```

- [ ] **Step 2: 运行测试确认通过**

```bash
python -m pytest tests/unit/test_publish_workflow.py::test_publish_does_not_reattach_when_marker_already_matches -v
```

预期：`PASSED`（Task 4 实现的幂等标记检查逻辑已经覆盖这个场景，这里是补充验证）

注意：这个测试直接调用了 `workflow._attach_intro_video(...)` 私有方法（而不是走完整的 `publish()` 流程），因为 `publish()` 在任务已经是 `PUBLISHED` 状态时会通过 `_load_existing_success()` 提前返回，根本不会重新执行到 attach 那一步——这正是设计文档里说明的"正常重复调用不会重复 attach"的机制。这个测试验证的是另一个独立场景：如果直接调用 `_attach_intro_video`（例如未来某个"补做 attach"的运维脚本场景），也不会因为标记已存在而重复调用远程接口。

- [ ] **Step 3: 提交**

```bash
git add tests/unit/test_publish_workflow.py
git commit -m "test: 验证 attach 幂等标记阻止重复调用"
```

---

### Task 7: 全量回归测试

**Files:** 无新增/修改文件，仅验证

- [ ] **Step 1: 运行完整单测套件**

```bash
python -m pytest tests/unit/ -v 2>&1 | tail -30
```

预期：`test_publish_workflow.py` 和 `test_alibaba1688_client.py` 全部通过，且总通过数比改动前只多不少（之前基线是 545 passed / 3 pre-existing failed，见 `be826a0` 提交时的记录；这次预期变为 545 + 新增测试数，3 个预先存在的失败不受影响）。

```bash
python -m pytest tests/unit/ 2>&1 | tail -5
```

- [ ] **Step 2: 如果有非预期失败，逐个排查**

如果 `test_operations_workbook_service.py::test_repository_operations_template_matches_parser_contract`、`test_payload_validation_service.py::test_validate_payload_rejects_mixed_or_invalid_quantity_pricing`、`test_attribute_workflow_v2_end_to_end.py::test_attribute_workflow_v2_reaches_publish_ready` 这三个测试失败，是本次改动之前就存在的已知问题（与本次改动无关），不需要修复。除此之外任何新增的失败都需要停下来排查根因，不要跳过。

- [ ] **Step 3: 最终提交（如果 Step 2 有额外修复）**

如果 Step 2 没有发现新问题，这一步跳过（Task 1-6 的提交已经覆盖全部改动）。如果发现并修复了问题：

```bash
git add -A
git commit -m "fix: 修复 attach 集成引入的回归"
```

---

## Self-Review 记录

**Spec 覆盖检查：**
- 触发时机（publish() 内部自动追加） → Task 4 覆盖
- 范围（只给 intro_video，main_video 不动） → Task 4 的 `_attach_intro_video` 只读取 `intro_video_id.json`，未涉及 main_video，符合范围
- 错误处理（失败记录警告，不影响 publish 成功） → Task 5 覆盖
- 幂等性（本地文件标记） → Task 4 实现 + Task 6 验证
- 代码改动点 1-4（client/Protocol/Workflow/app.py） → Task 1/2/3-6 覆盖 client、Protocol、Workflow；app.py 未新增改动，因为 `build_publish_workflow` 已经把 `alibaba_client` 作为 `publisher` 传入，`Alibaba1688Client` 新增方法后自动满足新 Protocol，无需改 app.py 依赖注入代码

**占位符扫描：** 未发现 TBD/TODO/"类似 Task N"等占位符，所有测试代码和实现代码均为完整可运行内容。

**类型一致性检查：** `attach_video(product_id: str, video_id: int, location: str) -> bool` 签名在 Task 1（实现）、Task 2（Protocol）、Task 3-6（测试里的 fake 实现）三处保持一致。
