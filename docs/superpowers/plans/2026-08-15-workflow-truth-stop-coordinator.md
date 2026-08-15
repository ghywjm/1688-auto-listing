# Workflow Truth, Stop, and Coordinator Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 正确识别属性业务失败，提供持久化停止任务能力，并由后端持续推进三路状态而不依赖前端页面。

**Architecture:** 保留现有三路工作流和三次远程执行账本，在属性适配层先验证业务结果再写终态；在任务聚合增加不可自动恢复的 `WORKFLOW_STOPPED`；新增由 FastAPI lifespan 管理的单进程协调器，周期扫描 SQLite 并复用 `WorkflowProgressService`。前端只轮询任务 GET，不再自动触发远程查询。

**Tech Stack:** Python 3.11+、FastAPI、Pydantic v2、SQLite、pytest、Vue 3、Element Plus、Vite

---

### Task 1: 属性业务结果决定真实远程终态

**Files:**
- Modify: `src/auto_listing/domain/ai_workflows.py`
- Modify: `src/auto_listing/services/attribute_workflow_output_service.py`
- Modify: `src/auto_listing/orchestration/attribute_ai_workflow.py`
- Test: `tests/unit/test_attribute_workflow_output_service.py`
- Test: `tests/unit/test_attribute_ai_workflow.py`
- Test: `tests/unit/test_workflow_progress_service.py`

- [ ] **Step 1: 写失败测试**

增加业务失败信封用例，要求 `success=false` 返回包含 `retryable=False`、`error_code` 和 `message` 的结构化失败；增加工作流用例，要求远程 HTTP `COMPLETED` 但业务失败时，保存的执行账本状态为 `FAILED`、不生成 `normalized.v2.json`，顶层进度进入 `WORKFLOW_FAILED`。

```python
gateway.refreshed = RemoteRunResult(
    remote_id="resp-attr-1",
    status=RemoteRunStatus.COMPLETED,
    raw_response=business_failure_response,
)
result = service.refresh("TASK-1")
assert result.status is RemoteRunStatus.FAILED
assert result.retryable is False
assert artifacts.exists("TASK-1", NORMALIZED_PATH) is False
```

- [ ] **Step 2: 运行测试确认按预期失败**

Run: `python -m pytest tests/unit/test_attribute_workflow_output_service.py tests/unit/test_attribute_ai_workflow.py tests/unit/test_workflow_progress_service.py -q`

Expected: 新增断言失败，因为当前解析器只接受直接 V2 对象且工作流提前写入 `COMPLETED`。

- [ ] **Step 3: 实现最小业务结果模型和解析顺序**

为 `RemoteRunResult` 增加可选字段：

```python
retryable: bool | None = None
```

让 `is_retryable_remote_failure()` 优先使用显式值。属性解析器识别直接 V2 对象与业务信封；工作流在业务解析成功后才标记 `COMPLETED`，失败时构造并保存：

```python
RemoteRunResult(
    remote_id=result.remote_id,
    status=RemoteRunStatus.FAILED,
    raw_response=result.raw_response,
    error_message=f"{error_code}: {message}",
    retryable=retryable,
)
```

- [ ] **Step 4: 运行相关测试和静态检查**

Run: `python -m pytest tests/unit/test_attribute_workflow_output_service.py tests/unit/test_attribute_ai_workflow.py tests/unit/test_workflow_progress_service.py -q`

Run: `python -m ruff check src/auto_listing/domain/ai_workflows.py src/auto_listing/services/attribute_workflow_output_service.py src/auto_listing/orchestration/attribute_ai_workflow.py tests/unit/test_attribute_workflow_output_service.py tests/unit/test_attribute_ai_workflow.py tests/unit/test_workflow_progress_service.py`

Expected: 测试和 Ruff 均通过。

- [ ] **Step 5: 提交**

```bash
git add src/auto_listing/domain/ai_workflows.py src/auto_listing/services/attribute_workflow_output_service.py src/auto_listing/orchestration/attribute_ai_workflow.py tests/unit/test_attribute_workflow_output_service.py tests/unit/test_attribute_ai_workflow.py tests/unit/test_workflow_progress_service.py
git commit -m "fix: preserve attribute business failure truth"
```

### Task 2: 持久化停止任务并阻断迟到结果

**Files:**
- Modify: `src/auto_listing/domain/task.py`
- Modify: `src/auto_listing/application/ports.py`
- Modify: `src/auto_listing/storage/sqlite_task_repository.py`
- Create: `src/auto_listing/services/task_stop_service.py`
- Modify: `src/auto_listing/web/task_v2_routes.py`
- Modify: `src/auto_listing/orchestration/ai_workflow.py`
- Modify: `src/auto_listing/orchestration/attribute_ai_workflow.py`
- Modify: `src/auto_listing/services/workflow_progress_service.py`
- Modify: `frontend/src/api/client.js`
- Modify: `frontend/src/utils/state-meta.js`
- Modify: `frontend/src/pages/TaskDetail.js`
- Test: `tests/unit/test_task_state_machine.py`
- Test: `tests/unit/test_task_v2_routes.py`
- Test: `tests/unit/test_ai_workflow.py`
- Test: `tests/unit/test_attribute_ai_workflow.py`
- Test: `tests/unit/test_workflow_progress_service.py`
- Test: `tests/unit/test_frontend_production_contract.py`

- [ ] **Step 1: 写状态机、接口和迟到结果失败测试**

覆盖从 `CONTEXT_READY`、`WORKFLOWS_RUNNING`、`WORKFLOW_FAILED` 到 `WORKFLOW_STOPPED`，停止请求携带 revision，重复停止幂等，停止任务允许删除；覆盖停止后 `WorkflowProgressService.refresh()` 不调用任何远程客户端；覆盖远程调用期间停止任务后不写回状态。

```python
response = client.post(
    "/api/v2/tasks/TASK-1/stop",
    json={"expected_revision": running.revision},
)
assert response.json()["state"] == "WORKFLOW_STOPPED"
assert repository.load("TASK-1").state is TaskState.WORKFLOW_STOPPED
```

- [ ] **Step 2: 运行测试确认按预期失败**

Run: `python -m pytest tests/unit/test_task_state_machine.py tests/unit/test_task_v2_routes.py tests/unit/test_ai_workflow.py tests/unit/test_attribute_ai_workflow.py tests/unit/test_workflow_progress_service.py tests/unit/test_frontend_production_contract.py -q`

Expected: `WORKFLOW_STOPPED`、停止接口和前端调用不存在。

- [ ] **Step 3: 实现领域状态、停止服务和路由**

新增状态及迁移，并实现窄服务：

```python
class TaskStopService:
    def stop(self, task_id: str, *, expected_revision: int) -> ListingTask:
        task = self.task_repository.load(task_id)
        if task.state is TaskState.WORKFLOW_STOPPED:
            return task
        target = transition_task_state(task.state, TaskState.WORKFLOW_STOPPED)
        return self.task_repository.save(
            task.model_copy(update={"state": target, "last_error": "用户已停止任务"}),
            expected_revision=expected_revision,
        )
```

在 `create_app()` 注入服务，并新增 `POST /api/v2/tasks/{task_id}/stop`。所有远程提交和查询返回后重新读取任务，若为 `WORKFLOW_STOPPED` 则抛出不可写回的领域异常或直接丢弃结果。

- [ ] **Step 4: 实现前端停止交互**

新增：

```javascript
stopTask(taskId, expectedRevision) {
  return apiRequest('POST', `/api/v2/tasks/${encodeURIComponent(taskId)}/stop`, {
    body: { expected_revision: expectedRevision },
  });
}
```

详情页仅在 `CONTEXT_READY`、`WORKFLOWS_RUNNING`、`WORKFLOW_FAILED` 显示危险色“停止任务”，确认后调用接口并重新 GET；状态元数据增加“已停止”，任务列表允许删除。

- [ ] **Step 5: 运行测试、前端构建和静态检查**

Run: `python -m pytest tests/unit/test_task_state_machine.py tests/unit/test_task_v2_routes.py tests/unit/test_ai_workflow.py tests/unit/test_attribute_ai_workflow.py tests/unit/test_workflow_progress_service.py tests/unit/test_frontend_production_contract.py -q`

Run: `npm --prefix frontend run build`

Run: `python -m ruff check src/auto_listing/domain/task.py src/auto_listing/services/task_stop_service.py src/auto_listing/web/task_v2_routes.py src/auto_listing/services/workflow_progress_service.py`

Expected: 全部通过。

- [ ] **Step 6: 提交**

```bash
git add src/auto_listing/domain/task.py src/auto_listing/application/ports.py src/auto_listing/storage/sqlite_task_repository.py src/auto_listing/services/task_stop_service.py src/auto_listing/web/task_v2_routes.py src/auto_listing/web/server.py src/auto_listing/orchestration/ai_workflow.py src/auto_listing/orchestration/attribute_ai_workflow.py src/auto_listing/services/workflow_progress_service.py frontend/src/api/client.js frontend/src/utils/state-meta.js frontend/src/pages/TaskDetail.js tests/unit/test_task_state_machine.py tests/unit/test_task_v2_routes.py tests/unit/test_ai_workflow.py tests/unit/test_attribute_ai_workflow.py tests/unit/test_workflow_progress_service.py tests/unit/test_frontend_production_contract.py
git commit -m "feat: stop workflow tasks safely"
```

### Task 3: 后端协调器接管三路状态推进

**Files:**
- Create: `src/auto_listing/services/workflow_progress_coordinator.py`
- Modify: `src/auto_listing/web/server.py`
- Modify: `src/auto_listing/app.py`
- Modify: `frontend/src/pages/TaskDetail.js`
- Test: `tests/unit/test_workflow_progress_coordinator.py`
- Test: `tests/unit/test_frontend_production_contract.py`
- Test: `tests/unit/test_web.py`

- [ ] **Step 1: 写协调器和前端职责失败测试**

使用真实 SQLite 仓储和可控进度服务验证：协调器只扫描可刷新状态、逐任务异常隔离、停止事件能结束循环。前端契约要求自动定时器中不存在 `refreshTaskWorkflows(taskId)`，只调用 `getTask(taskId)`。

```python
coordinator.run_once()
assert progress.calls == ["TASK-RUNNING"]
assert "TASK-STOPPED" not in progress.calls
```

- [ ] **Step 2: 运行测试确认按预期失败**

Run: `python -m pytest tests/unit/test_workflow_progress_coordinator.py tests/unit/test_frontend_production_contract.py tests/unit/test_web.py -q`

Expected: 协调器模块不存在，前端仍在自动调用 `refreshTaskWorkflows`。

- [ ] **Step 3: 实现协调器**

协调器提供可单测的单次扫描和可停止循环：

```python
class WorkflowProgressCoordinator:
    def run_once(self) -> None:
        for state in self.refreshable_states:
            tasks, _ = self.task_repository.list_tasks(state=state, limit=100)
            for task in tasks:
                self._refresh_one(task.task_id)

    def run(self, stop_event: Event) -> None:
        while not stop_event.is_set():
            self.run_once()
            stop_event.wait(self.interval_seconds)
```

使用任务 ID 级锁跳过同进程重复刷新；捕获单任务异常并继续下一任务。通过 FastAPI lifespan 创建后台线程并在 shutdown 设置事件、有限等待线程退出。测试创建的应用在未注入协调器时不启动线程。

- [ ] **Step 4: 移除前端调度职责**

`scheduleAutoRefresh()` 保留 GET 展示刷新，但删除其中的 `syncWorkflowProgress()`；人工刷新也只执行 `loadTask()`。后端兼容 `refresh-all` 接口保持不变。

- [ ] **Step 5: 运行测试、构建和静态检查**

Run: `python -m pytest tests/unit/test_workflow_progress_coordinator.py tests/unit/test_frontend_production_contract.py tests/unit/test_web.py tests/unit/test_workflow_progress_service.py -q`

Run: `python -m ruff check src/auto_listing/services/workflow_progress_coordinator.py src/auto_listing/web/server.py src/auto_listing/app.py tests/unit/test_workflow_progress_coordinator.py`

Run: `python -m mypy --follow-imports=skip src/auto_listing/services/workflow_progress_coordinator.py src/auto_listing/services/task_stop_service.py src/auto_listing/orchestration/attribute_ai_workflow.py`

Run: `npm --prefix frontend run build`

Expected: 所有命令退出码为 0。

- [ ] **Step 6: 提交**

```bash
git add src/auto_listing/services/workflow_progress_coordinator.py src/auto_listing/web/server.py src/auto_listing/app.py frontend/src/pages/TaskDetail.js tests/unit/test_workflow_progress_coordinator.py tests/unit/test_frontend_production_contract.py tests/unit/test_web.py
git commit -m "feat: coordinate workflow progress in backend"
```

### Task 4: 最终回归

**Files:**
- Verify only; do not modify user-owned `config/operations.xlsx` or `inputs/`

- [ ] **Step 1: 运行相关完整回归**

Run: `python -m pytest tests/unit/test_attribute_workflow_output_service.py tests/unit/test_attribute_ai_workflow.py tests/unit/test_workflow_progress_service.py tests/unit/test_workflow_progress_coordinator.py tests/unit/test_task_state_machine.py tests/unit/test_task_v2_routes.py tests/unit/test_ai_workflow.py tests/unit/test_frontend_production_contract.py tests/unit/test_web.py -q`

Expected: 全部通过。

- [ ] **Step 2: 运行前端生产构建**

Run: `npm --prefix frontend run build`

Expected: Vite 构建成功。

- [ ] **Step 3: 检查提交和工作区边界**

Run: `git log -4 --oneline`

Run: `git status --short`

Expected: 三个实现提交和本计划提交存在；剩余未提交内容仅为用户原有的 `config/operations.xlsx` 与实际 `inputs/` 目录。
