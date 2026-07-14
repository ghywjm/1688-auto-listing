# 已确认失败缓存自动重置 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 自动重置远程平台明确失败的单个工作流分支，保留状态不确定任务的防重复提交保护。

**Architecture:** 新增专用分支缓存重置服务，由运行器在已收到 `FAILED` 或 `CANCELLED` 结果后调用。服务通过 `JobStore` 原子移除对应远程 ID 和失败状态，通过受控路径删除对应产物目录。

**Tech Stack:** Python 3.12、pytest、Pydantic。

---

### Task 1: 定义失败分支缓存重置服务

**Files:**
- Create: `src/auto_listing/services/workflow_cache_reset_service.py`
- Create: `tests/unit/test_workflow_cache_reset_service.py`

- [ ] 写入失败测试：标题失败只移除 `title/`、`bailian_task_id`，Coze ID 和图片目录保持不变。
- [ ] 运行：`python -m pytest tests/unit/test_workflow_cache_reset_service.py -q`，预期导入失败。
- [ ] 实现 `reset_confirmed_failure(job_id, branch_name)`，仅允许 `title` 与 `images`，并原子更新任务记录。
- [ ] 运行同一测试，预期通过。

### Task 2: 在明确失败时调用服务

**Files:**
- Modify: `src/auto_listing/orchestration/yaml_job_runner.py`
- Modify: `tests/unit/test_yaml_job_runner.py`

- [ ] 写入失败测试：远程 `FAILED` 后运行器清除对应 ID，但仍抛出本次失败。
- [ ] 运行：`python -m pytest tests/unit/test_yaml_job_runner.py -q`，预期断言失败。
- [ ] 在 `_poll_many` 的 `FAILED/CANCELLED` 分支记录“已自动清理”日志并调用重置服务；不改动提交意图不确定分支。
- [ ] 运行目标测试，预期通过。

### Task 3: 验证与手动重置当前任务

**Files:**
- Modify: `README.md`

- [ ] 更新 README，说明明确失败自动清理与不确定状态保留的差异。
- [ ] 通过 `JobStore` 重置当前 `TEST-002` 的标题和图片分支，保留类目、属性和标题图片相册映射。
- [ ] 运行：`python -m pytest -q --basetemp C:\tmp\auto-listing-cache-reset-final`。
- [ ] 运行：`python -m compileall -q src tests` 和 `git diff --check`。
