# 核心接口兼容层实施计划

**目标：** 补齐 v2 Payload 读取接口，并用无状态 Web 适配器恢复四个旧调用路径。

**架构：** `task_v2_routes.py` 保持唯一处理逻辑，同时导出 v2 路由与兼容路由。
两套路由共享任务校验、Payload 调用和异常转换函数，底层只依赖当前
`TaskRepository` 与 `PayloadWorkflow`，不引入旧存储和旧状态机。

**技术栈：** Python 3.13、FastAPI、Pydantic v2、Pytest、Ruff、MyPy

---

### 任务 1：补齐 v2 Payload 读取接口

**文件：**

- 修改：`tests/unit/test_task_v2_routes.py`
- 修改：`src/auto_listing/web/task_v2_routes.py`

- [ ] **步骤 1：先编写失败测试**

扩展 `FakePayloadWorkflow`：

```python
def get_payload(self, task_id: str) -> PublishPayload:
    return self.prepare(task_id)

def get_validation(self, task_id: str) -> list[PayloadValidationIssue]:
    return [
        PayloadValidationIssue(
            code="TEST",
            field="data_body",
            message=f"任务 {task_id} 的测试问题",
            severity="warning",
        )
    ]
```

增加测试：

```python
def test_v2_reads_prepared_payload_and_validation(tmp_path: Path) -> None:
    client = _client(tmp_path, with_publish_workflows=True)
    client.post("/api/v2/tasks", json={"task_id": "TASK-1"})

    payload = client.get("/api/v2/tasks/TASK-1/payload")
    validation = client.get("/api/v2/tasks/TASK-1/validation")

    assert payload.status_code == 200
    assert payload.json()["data_body"]["task_id"] == "TASK-1"
    assert validation.status_code == 200
    assert validation.json()[0]["code"] == "TEST"
```

- [ ] **步骤 2：运行测试并确认因路由缺失而失败**

运行：

```bash
/opt/anaconda3/bin/python -m pytest \
  tests/unit/test_task_v2_routes.py::test_v2_reads_prepared_payload_and_validation -q
```

预期：失败，两个 `GET` 请求返回 `404` 或 `405`。

- [ ] **步骤 3：实现最小 v2 读取接口**

将 Payload 协议扩展为：

```python
class PayloadWorkflowProtocol(Protocol):
    def prepare(self, task_id: str) -> PublishPayload: ...
    def get_payload(self, task_id: str) -> PublishPayload: ...
    def get_validation(self, task_id: str) -> list[PayloadValidationIssue]: ...
```

增加共享处理函数：

```python
def _load_task(task_id: str, request: Request) -> ListingTask:
    try:
        return _task_repository(request).load(task_id)
    except InvalidJobIdError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except TaskNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def _read_payload(task_id: str, request: Request) -> PublishPayload:
    _load_task(task_id, request)
    try:
        return _payload_workflow(request).get_payload(task_id)
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=409,
            detail="发布参数尚未生成，请先调用 prepare-payload",
        ) from exc


def _read_validation(
    task_id: str,
    request: Request,
) -> list[PayloadValidationIssue]:
    _load_task(task_id, request)
    return _payload_workflow(request).get_validation(task_id)
```

在 v2 路由中增加：

```python
@router.get("/tasks/{task_id}/payload", response_model=PublishPayload)
def get_payload(task_id: str, request: Request) -> PublishPayload:
    return _read_payload(task_id, request)


@router.get(
    "/tasks/{task_id}/validation",
    response_model=list[PayloadValidationIssue],
)
def get_validation(
    task_id: str,
    request: Request,
) -> list[PayloadValidationIssue]:
    return _read_validation(task_id, request)
```

- [ ] **步骤 4：运行 v2 路由测试**

运行：

```bash
/opt/anaconda3/bin/python -m pytest tests/unit/test_task_v2_routes.py -q
```

预期：全部通过。

### 任务 2：增加旧路径兼容别名

**文件：**

- 修改：`tests/unit/test_task_v2_routes.py`
- 修改：`src/auto_listing/web/task_v2_routes.py`
- 修改：`src/auto_listing/web/server.py`

- [ ] **步骤 1：先编写失败测试**

增加测试：

```python
def test_legacy_core_routes_delegate_to_v2_services(tmp_path: Path) -> None:
    client = _client(tmp_path, with_publish_workflows=True)
    client.post("/api/v2/tasks", json={"task_id": "TASK-1"})

    status_response = client.get("/api/jobs/TASK-1")
    prepared = client.post("/api/jobs/TASK-1/prepare-payload")
    payload = client.get("/api/jobs/TASK-1/payload")
    validation = client.get("/api/jobs/TASK-1/validation")

    assert status_response.status_code == 200
    assert status_response.json()["task_id"] == "TASK-1"
    assert prepared.status_code == 200
    assert payload.json() == prepared.json()
    assert validation.status_code == 200
```

同时让现有 `test_v2_prepare_and_publish_routes_use_injected_workflows` 在调用准备接口前
通过 `POST /api/v2/tasks` 创建 `TASK-1`，以验证路由不会绕过任务仓储。

- [ ] **步骤 2：运行测试并确认旧路径返回 404**

运行：

```bash
/opt/anaconda3/bin/python -m pytest \
  tests/unit/test_task_v2_routes.py::test_legacy_core_routes_delegate_to_v2_services -q
```

预期：失败，`GET /api/jobs/TASK-1` 或 Payload 旧路径返回 `404`。

- [ ] **步骤 3：增加共享准备处理函数与兼容路由**

将现有准备路由的逻辑提取为：

```python
def _prepare_payload(task_id: str, request: Request) -> PublishPayload:
    _load_task(task_id, request)
    try:
        return _payload_workflow(request).prepare(task_id)
    except PayloadValidationError as exc:
        detail = [
            issue.model_dump(mode="json") if hasattr(issue, "model_dump") else str(issue)
            for issue in exc.issues
        ]
        raise HTTPException(status_code=422, detail=detail) from exc
```

增加：

```python
def create_task_compatibility_router() -> APIRouter:
    router = APIRouter()

    @router.get(
        "/api/jobs/{job_id}",
        response_model=ListingTask,
        deprecated=True,
    )
    def get_legacy_task(job_id: str, request: Request) -> ListingTask:
        return _load_task(job_id, request)

    @router.post(
        "/api/jobs/{job_id}/prepare-payload",
        response_model=PublishPayload,
        deprecated=True,
    )
    def prepare_legacy_payload(
        job_id: str,
        request: Request,
    ) -> PublishPayload:
        return _prepare_payload(job_id, request)

    @router.get(
        "/api/jobs/{job_id}/payload",
        response_model=PublishPayload,
        deprecated=True,
    )
    def get_legacy_payload(job_id: str, request: Request) -> PublishPayload:
        return _read_payload(job_id, request)

    @router.get(
        "/api/jobs/{job_id}/validation",
        response_model=list[PayloadValidationIssue],
        deprecated=True,
    )
    def get_legacy_validation(
        job_id: str,
        request: Request,
    ) -> list[PayloadValidationIssue]:
        return _read_validation(job_id, request)

    return router
```

在 `server.py` 注册：

```python
app.include_router(create_task_compatibility_router())
app.include_router(create_task_v2_router())
```

- [ ] **步骤 4：运行兼容层与 Web 安全测试**

运行：

```bash
/opt/anaconda3/bin/python -m pytest \
  tests/unit/test_task_v2_routes.py \
  tests/unit/test_web.py \
  tests/unit/test_web_security.py -q
```

预期：全部通过。

### 任务 3：补充错误语义、文档和质量门禁

**文件：**

- 修改：`tests/unit/test_task_v2_routes.py`
- 修改：`docs/migration-v2.md`

- [ ] **步骤 1：增加错误语义测试**

覆盖以下行为：

```python
class MissingPayloadWorkflow(FakePayloadWorkflow):
    def get_payload(self, task_id: str) -> PublishPayload:
        raise FileNotFoundError("publish_payload.json")


def test_payload_read_requires_existing_task(tmp_path: Path) -> None:
    client = _client(tmp_path, with_publish_workflows=True)
    response = client.get("/api/v2/tasks/NOT-FOUND/payload")
    assert response.status_code == 404


def test_payload_read_reports_unprepared_payload_as_conflict(
    tmp_path: Path,
) -> None:
    repository = SQLiteTaskRepository(tmp_path / ".state/tasks.sqlite3")
    repository.create("TASK-1")
    client = TestClient(
        create_app(
            task_repository=repository,
            payload_workflow=MissingPayloadWorkflow(),
        )
    )
    response = client.get("/api/v2/tasks/TASK-1/payload")
    assert response.status_code == 409
```

- [ ] **步骤 2：更新迁移文档**

把“v2 不再提供全部 `/api/jobs/*`”改为：

```markdown
- `/api/jobs/*` 的旧类目、人工草稿和页面路由不再提供。
- 任务状态与 Payload 的四个旧路径只保留轻量兼容别名，业务实现统一使用 v2。
```

- [ ] **步骤 3：运行定向测试**

```bash
/opt/anaconda3/bin/python -m pytest \
  tests/unit/test_task_v2_routes.py \
  tests/unit/test_payload_workflow.py \
  tests/unit/test_upload_store.py \
  tests/unit/test_web.py \
  tests/unit/test_web_security.py -q
```

- [ ] **步骤 4：运行完整质量门禁**

```bash
/opt/anaconda3/bin/python -m pytest -q
/opt/anaconda3/bin/python -m ruff check .
/opt/anaconda3/bin/python -m ruff format --check .
/opt/anaconda3/bin/python -m mypy src
```

所有命令必须退出码为 `0`。

- [ ] **步骤 5：提交实现**

```bash
git add \
  src/auto_listing/web/task_v2_routes.py \
  src/auto_listing/web/server.py \
  tests/unit/test_task_v2_routes.py \
  docs/migration-v2.md \
  docs/plans/2026-07-29-core-api-compatibility-implementation.md
git commit -m "fix: restore core task and payload api compatibility"
```
