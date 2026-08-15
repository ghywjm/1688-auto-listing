# Directory Title Retry Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 修复目录标题工作流远程失败后因错误解析输入快照而产生的幽灵重试，并保持严格三次真实远程执行预算。

**Architecture:** `AiWorkflow.refresh_title()` 只同步远程状态；`DirectoryAiWorkflow.retry_title()` 根据持久化目录快照重新构造远程输入；`WorkflowProgressService` 在识别到可重试标题失败时调用目录重试协调器。重试事务在本地准备成功后才预留预算，并保留旧远程执行证据。

**Tech Stack:** Python 3.11、Pydantic、FastAPI、pytest、SQLite、原子 JSON 产物仓储。

---

### Task 1: 补齐额度确定性失败分类

**Files:**
- Modify: `src/auto_listing/domain/ai_workflows.py`
- Test: `tests/unit/test_ai_workflow.py`

- [ ] **Step 1: 写失败测试**

新增一个远程失败结果，错误中包含 `AllocationQuota.FreeTierOnly` 和
`free quota exhausted`，断言 `is_retryable_remote_failure()` 返回 `False`。

- [ ] **Step 2: 验证测试先失败**

Run: `pytest tests/unit/test_ai_workflow.py -k quota -q`

Expected: FAIL，当前分类器把额度错误识别成可重试。

- [ ] **Step 3: 最小实现**

把明确的额度和计费错误标记加入 `_DETERMINISTIC_FAILURE_MARKERS`，不改变未知平台
失败的既有默认行为。

- [ ] **Step 4: 验证测试通过**

Run: `pytest tests/unit/test_ai_workflow.py -k 'quota or deterministic' -q`

Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add src/auto_listing/domain/ai_workflows.py tests/unit/test_ai_workflow.py
git commit -m "fix: stop retrying workflow quota failures"
```

### Task 2: 将标题刷新改成纯远程状态同步

**Files:**
- Modify: `src/auto_listing/orchestration/ai_workflow.py`
- Test: `tests/unit/test_ai_workflow.py`

- [ ] **Step 1: 写失败测试**

提交标题任务，将远程查询结果设置为可重试 `FAILED`，调用 `refresh_title()` 后断言：

- 返回原始失败结果；
- 远程提交调用仍为一次；
- `submission.json` 仍指向失败远程 ID；
- `status.json` 和执行账本记录失败事实。

- [ ] **Step 2: 验证测试先失败**

Run: `pytest tests/unit/test_ai_workflow.py -k refresh_title_preserves_retryable_failure -q`

Expected: FAIL，当前刷新会立即创建第二个远程执行并删除旧证据。

- [ ] **Step 3: 最小实现**

删除 `refresh_title()` 中的自动重提块，只保留查询、校验、持久化和结果解析。图片
和属性分支保持不变，避免扩大本次修复范围。

- [ ] **Step 4: 验证测试通过**

Run: `pytest tests/unit/test_ai_workflow.py -k title -q`

Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add src/auto_listing/orchestration/ai_workflow.py tests/unit/test_ai_workflow.py
git commit -m "refactor: separate title refresh from retry submission"
```

### Task 3: 建立安全的目录标题重提事务

**Files:**
- Modify: `src/auto_listing/orchestration/ai_workflow.py`
- Modify: `src/auto_listing/orchestration/directory_ai_workflow.py`
- Test: `tests/unit/test_ai_workflow.py`
- Test: `tests/unit/test_directory_ai_workflow.py`

- [ ] **Step 1: 写本地准备失败测试**

构造已经失败的第一次远程执行，让目录 `prepare()` 抛出 `WorkflowInputError`，断言：

- 不发生第二次远程提交；
- 执行账本仍只有第一次；
- 旧 `submission.json`、`status.json` 和失败原始响应仍存在；
- 不留下含义为远程调用已开始的提交意图。

- [ ] **Step 2: 验证测试先失败**

Run: `pytest tests/unit/test_ai_workflow.py -k retry_title_deferred_prepare_failure -q`

Expected: FAIL，因为安全重提 API 尚不存在。

- [ ] **Step 3: 写成功重提测试**

从目录快照重新读取主图，断言新提交入参包含 `image_url`，第二次执行的
`retry_of_remote_id` 指向第一次远程 ID，账本使用次数为二。

- [ ] **Step 4: 实现底层重提事务**

在 `AiWorkflow` 增加：

```python
def retry_title_deferred(
    self,
    job_id: str,
    failed: RemoteRunResult,
    input_snapshot: BaseModel,
    prepare: Callable[[], tuple[TitleWorkflowInput, BaseModel]],
) -> RemoteRunResult:
    ...
```

执行顺序固定为：校验失败远程 ID和快照 → `prepare()` → 校验输入清单 → 保存旧执行
证据 → 写准备完成意图 → `reserve_retry()` → 写提交开始意图 → 远程提交 → 持久化新
远程 ID。新远程 ID 持久化以前不得删除旧证据。

- [ ] **Step 5: 实现目录重试入口**

`DirectoryAiWorkflow.retry_title(task_id, failed)` 从底层读取并严格校验
`DirectoryTitleWorkflowInput`，解析 `input_ref`，重新构建与首次提交相同的
`TitleWorkflowInput` 和 `DirectoryInputManifest`，再调用 `retry_title_deferred()`。

- [ ] **Step 6: 验证事务测试**

Run: `pytest tests/unit/test_ai_workflow.py tests/unit/test_directory_ai_workflow.py -q`

Expected: PASS。

- [ ] **Step 7: 提交**

```bash
git add src/auto_listing/orchestration/ai_workflow.py src/auto_listing/orchestration/directory_ai_workflow.py tests/unit/test_ai_workflow.py tests/unit/test_directory_ai_workflow.py
git commit -m "feat: safely retry directory title workflows"
```

### Task 4: 将安全重试接入三路进度协调

**Files:**
- Modify: `src/auto_listing/services/workflow_progress_service.py`
- Modify: `src/auto_listing/web/server.py`
- Modify: `src/auto_listing/web/directory_ai_routes.py`
- Test: `tests/unit/test_workflow_progress_service.py`
- Test: `tests/unit/test_server.py`

- [ ] **Step 1: 写失败测试**

为进度服务注入标题重试协议。标题返回可重试失败时，断言调用一次
`retry_title(task_id, failed)`，报告中的标题结果替换为新提交的 `QUEUED`；确定性
失败时断言不调用重试并把任务保存为 `WORKFLOW_FAILED`。

- [ ] **Step 2: 验证测试先失败**

Run: `pytest tests/unit/test_workflow_progress_service.py -k title_retry -q`

Expected: FAIL，进度服务尚未调用目录重试协调器。

- [ ] **Step 3: 最小实现并装配依赖**

增加 `TitleWorkflowRetryProtocol`，在标题刷新得到可重试失败时调用目录重试器。
`create_app()` 将现有 `directory_ai_workflow` 注入 `WorkflowProgressService`；没有目录
重试器时保持失败终态，不进行不安全的底层自动重提。

- [ ] **Step 4: 验证协调测试**

Run: `pytest tests/unit/test_workflow_progress_service.py tests/unit/test_server.py -q`

Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add src/auto_listing/services/workflow_progress_service.py src/auto_listing/web/server.py src/auto_listing/web/directory_ai_routes.py tests/unit/test_workflow_progress_service.py tests/unit/test_server.py
git commit -m "feat: coordinate safe directory title retries"
```

### Task 5: 增加幽灵尝试受控修复能力

**Files:**
- Modify: `src/auto_listing/services/workflow_execution_budget.py`
- Create: `scripts/repair_phantom_workflow_attempt.py`
- Test: `tests/unit/test_workflow_execution_budget.py`
- Test: `tests/unit/test_repair_phantom_workflow_attempt.py`

- [ ] **Step 1: 写严格前置条件测试**

只有最新尝试为无远程 ID 的 `SUBMISSION_STARTED`，且不存在活动提交意图和活动提交
结果时允许修复。存在任一不确定远程证据时必须拒绝。

- [ ] **Step 2: 验证测试先失败**

Run: `pytest tests/unit/test_workflow_execution_budget.py tests/unit/test_repair_phantom_workflow_attempt.py -q`

Expected: FAIL，受控修复接口和命令尚不存在。

- [ ] **Step 3: 最小实现**

提供默认 dry-run 的修复命令。执行模式将幽灵尝试从远程执行账本移入独立审计文件，
恢复一次预算，不修改或伪造远程 ID。命令必须使用显式任务 ID 和分支，禁止通配符。

- [ ] **Step 4: 验证修复测试**

Run: `pytest tests/unit/test_workflow_execution_budget.py tests/unit/test_repair_phantom_workflow_attempt.py -q`

Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add src/auto_listing/services/workflow_execution_budget.py scripts/repair_phantom_workflow_attempt.py tests/unit/test_workflow_execution_budget.py tests/unit/test_repair_phantom_workflow_attempt.py
git commit -m "feat: repair local phantom workflow attempts"
```

### Task 6: 全量验证与 blm001 操作交接

**Files:**
- Modify: `docs/superpowers/plans/2026-08-15-directory-title-retry.md`

- [ ] **Step 1: 运行静态检查和测试**

Run:

```bash
python -m ruff check src tests scripts
python -m mypy src/auto_listing/domain/ai_workflows.py src/auto_listing/orchestration/ai_workflow.py src/auto_listing/orchestration/directory_ai_workflow.py src/auto_listing/services/workflow_execution_budget.py src/auto_listing/services/workflow_progress_service.py
pytest tests/unit -q
```

Expected: 全部通过。

- [ ] **Step 2: 对 blm001 只运行 dry-run**

Run:

```bash
python scripts/repair_phantom_workflow_attempt.py --output-root output --task-id blm001 --branch title
```

Expected: 输出严格前置条件检查结果，不修改运行时产物。

- [ ] **Step 3: 提交验证记录**

在本计划末尾记录实际验证命令、结果和 dry-run 结论，然后提交：

```bash
git add docs/superpowers/plans/2026-08-15-directory-title-retry.md
git commit -m "docs: record directory title retry verification"
```

实际修复 `output/blm001` 属于运行时数据操作，不纳入 Git 源码提交；必须在用户确认
dry-run 结果后单独执行，并且不重启后端。

## 实际验证记录

执行日期：2026-08-15。

- 本次变更文件 Ruff：通过，`All checks passed!`。
- 5 个核心源文件 mypy：通过，`Success: no issues found in 5 source files`。
- 单元测试：除运营模板仓库契约测试外全部通过。被排除测试读取用户当前未提交的
  `config/operations.xlsx`，其中运费模板为“3.8运费 原（纸箱装）”，测试固定提供
  “运费模版-气泡袋”，与本次标题重试修改无关。
- 全仓库 Ruff 仍存在 11 个既有未使用导入或变量错误，集中在图片优化测试和旧
  `full_pipeline_routes.py`，本次未越界修改。
- `blm001` dry-run 返回“title 工作流不存在可修复的重试尝试”；当前
  `output/blm001` 已无执行账本。修复后的 dry-run 未创建任何运行时文件。
- 验证及实现全程未重启后端。
