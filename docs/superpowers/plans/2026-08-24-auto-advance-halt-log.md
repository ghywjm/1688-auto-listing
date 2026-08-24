# Automatic Advance Halt Logging Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 保留后台自动推进三次失败上限，在第三次失败后只记录一次熔断日志并停止后台与前端的无意义轮询，同时保留不限次人工恢复。

**Architecture:** 持续使用任务表中的 `automation_halted` 作为唯一熔断事实。协调器在失败计数首次达到三时记录一条警告，后续候选枚举跳过熔断任务；前端同样以该字段停止定时轮询。手动 `prepare-payload` 路由不增加熔断校验，因此人工恢复次数不受限制。

**Tech Stack:** Python 3.12、FastAPI、SQLite、pytest、Vue 3 静态前端。

---

### Task 1: 用失败测试锁定熔断日志和候选过滤

**Files:**
- Modify: `tests/unit/test_workflow_progress_coordinator.py`
- Modify: `src/auto_listing/services/workflow_progress_coordinator.py`

- [ ] **Step 1: 改造现有三次上限测试，要求警告只出现一次**

将草稿和发布参数两个上限测试的断言收紧为：

```python
messages = [
    record.getMessage()
    for record in caplog.records
    if "已达重试上限" in record.getMessage()
]
assert len(messages) == 1
task = repository.load("STUCK")
assert task.automation_failure_count == max_attempts
assert task.automation_halted is True
```

- [ ] **Step 2: 新增后台多轮扫描不再选中熔断任务的测试**

```python
def test_halted_task_is_removed_from_background_candidates_and_logs_once(
    tmp_path: Path,
    caplog: object,
) -> None:
    repository = SQLiteTaskRepository(tmp_path / "tasks.sqlite3")
    _task_in_state(repository, "HALTED", TaskState.DRAFT_READY)
    payload = FakePayloadWorkflow(fail=True)
    coordinator = WorkflowProgressCoordinator(
        repository,
        FakeProgressService(),
        payload_workflow=payload,
        interval_seconds=10,
    )

    with caplog.at_level(
        logging.INFO,
        logger="auto_listing.services.workflow_progress_coordinator",
    ):
        for _ in range(coordinator.AUTO_ADVANCE_MAX_FAILURES):
            coordinator.run_once()
        for _ in range(5):
            coordinator.run_once()

    assert payload.calls == ["HALTED"] * coordinator.AUTO_ADVANCE_MAX_FAILURES
    assert "HALTED" not in coordinator._candidate_task_ids()
    assert sum(
        "已达重试上限" in record.getMessage()
        for record in caplog.records
    ) == 1
```

- [ ] **Step 3: 运行定向测试并确认失败**

Run:

```bash
.venv/bin/pytest tests/unit/test_workflow_progress_coordinator.py \
  -k 'max_failures or halted_task_is_removed' -q
```

Expected: FAIL，现有协调器会重复记录上限警告，且 `_candidate_task_ids()` 仍返回熔断任务。

- [ ] **Step 4: 实现第三次失败时的一次性警告**

在 `_record_auto_advance_failure()` 保存持久化任务后加入：

```python
halted = next_failures >= self.AUTO_ADVANCE_MAX_FAILURES
saved = self.task_repository.save(
    current.model_copy(
        update={
            "automation_failure_count": next_failures,
            "automation_halted": halted,
            "last_error": last_error or current.last_error,
        }
    ),
    expected_revision=current.revision,
)
if halted:
    logger.warning(
        "任务 %s 自动推进已达重试上限（%d 次），已停止后续自动调度; last_error=%s",
        task_id,
        self.AUTO_ADVANCE_MAX_FAILURES,
        saved.last_error,
    )
```

将 `_auto_submit_workflows()`、`_auto_advance_draft()` 和 `_auto_advance_payload()` 中的已熔断分支保留为静默 `return`，不再打印上限警告。

- [ ] **Step 5: 从后台候选集合过滤熔断任务**

在 `_candidate_task_ids()` 的单任务过滤入口添加：

```python
for task in tasks:
    if task.automation_halted:
        continue
```

- [ ] **Step 6: 运行协调器全部测试**

Run:

```bash
.venv/bin/pytest tests/unit/test_workflow_progress_coordinator.py -q
```

Expected: PASS。

### Task 2: 锁定人工恢复不限次的路由契约

**Files:**
- Modify: `tests/unit/test_task_v2_routes.py`
- Verify only: `src/auto_listing/web/task_v2_routes.py`

- [ ] **Step 1: 增加可计数的人工恢复失败假实现**

```python
class CountingInvalidAssetWorkflow(InvalidAssetWorkflow):
    """记录熔断后的手动恢复次数。"""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def prepare(self, task_id: str) -> PublishPayload:
        self.calls.append(task_id)
        return super().prepare(task_id)
```

- [ ] **Step 2: 增加熔断后人工恢复可重复调用的回归测试**

```python
def test_halted_task_allows_unlimited_manual_prepare_attempts(tmp_path: Path) -> None:
    repository = SQLiteTaskRepository(tmp_path / ".state/tasks.sqlite3")
    task = repository.create("TASK-HALTED")
    task = repository.save(
        task.model_copy(
            update={"automation_failure_count": 3, "automation_halted": True}
        ),
        expected_revision=task.revision,
    )
    workflow = CountingInvalidAssetWorkflow()
    client = TestClient(
        create_app(task_repository=repository, payload_workflow=workflow),
        raise_server_exceptions=False,
    )

    responses = [
        client.post("/api/v2/tasks/TASK-HALTED/prepare-payload")
        for _ in range(4)
    ]

    assert [response.status_code for response in responses] == [422] * 4
    assert workflow.calls == ["TASK-HALTED"] * 4
    latest = repository.load("TASK-HALTED")
    assert latest.automation_failure_count == 3
    assert latest.automation_halted is True
```

- [ ] **Step 3: 运行人工恢复定向测试**

Run:

```bash
.venv/bin/pytest tests/unit/test_task_v2_routes.py \
  -k 'halted_task_allows_unlimited_manual_prepare_attempts' -q
```

Expected: PASS，证明现有手动路由不受自动熔断次数限制。

### Task 3: 熔断后停止前端定时轮询

**Files:**
- Modify: `frontend/src/pages/TaskDetail.js`
- Modify: `tests/unit/test_frontend_publish_console_contract.py`

- [ ] **Step 1: 增加前端契约失败测试**

```python
def test_halted_automatic_task_stops_polling_but_keeps_manual_recovery() -> None:
    """自动熔断后必须停止定时轮询，但人工恢复仍可用。"""
    assert "if (!task.value || task.value.automation_halted) return false;" in PAGE
    assert "!task.value?.auto_publish || task.value?.automation_halted" in PAGE
    assert "API.preparePayload(taskId)" in PAGE
```

- [ ] **Step 2: 运行前端契约测试并确认失败**

Run:

```bash
.venv/bin/pytest tests/unit/test_frontend_publish_console_contract.py \
  -k halted_automatic_task -q
```

Expected: FAIL，`shouldAutoRefresh` 尚未检查 `automation_halted`。

- [ ] **Step 3: 在轮询决策入口停止熔断任务**

将 `shouldAutoRefresh` 的入口改为：

```javascript
const shouldAutoRefresh = computed(() => {
  if (!task.value || task.value.automation_halted) return false;
  if (task.value.state === 'READY_FOR_PUBLISH') return Boolean(task.value.auto_publish);
  return [
    'CONTEXT_READY', 'WORKFLOWS_RUNNING', 'RESULTS_READY', 'DRAFT_READY',
    'ASSET_PREPARING', 'PUBLISHING',
  ].includes(task.value.state);
});
```

- [ ] **Step 4: 运行前端契约测试**

Run:

```bash
.venv/bin/pytest tests/unit/test_frontend_publish_console_contract.py -q
```

Expected: PASS。

### Task 4: 全量验证并提交

**Files:**
- Verify: `src/auto_listing/services/workflow_progress_coordinator.py`
- Verify: `frontend/src/pages/TaskDetail.js`
- Verify: `tests/unit/test_workflow_progress_coordinator.py`
- Verify: `tests/unit/test_task_v2_routes.py`
- Verify: `tests/unit/test_frontend_publish_console_contract.py`

- [ ] **Step 1: 运行定向测试集**

Run:

```bash
.venv/bin/pytest \
  tests/unit/test_workflow_progress_coordinator.py \
  tests/unit/test_task_v2_routes.py \
  tests/unit/test_frontend_publish_console_contract.py -q
```

Expected: PASS。

- [ ] **Step 2: 运行完整单元测试**

Run:

```bash
.venv/bin/pytest tests/unit -q
```

Expected: PASS。

- [ ] **Step 3: 运行静态检查**

Run:

```bash
.venv/bin/ruff check src tests
git diff --check
```

Expected: 无错误。

- [ ] **Step 4: 仅提交本次代码与测试**

```bash
git add \
  src/auto_listing/services/workflow_progress_coordinator.py \
  frontend/src/pages/TaskDetail.js \
  tests/unit/test_workflow_progress_coordinator.py \
  tests/unit/test_task_v2_routes.py \
  tests/unit/test_frontend_publish_console_contract.py
git commit -m "fix: stop polling halted automatic tasks"
```

不纳入 `config/operations.xlsx`、SQLite `-wal/-shm` 或任务输入目录。
