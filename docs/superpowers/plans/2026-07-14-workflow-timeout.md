# Workflow Timeout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将 `run` 命令异步工作流等待的默认值设为一小时，并拒绝非正数或超过一小时的值。

**Architecture:** 命令行解析器是等待时长的唯一入口。通过一个本地 `argparse` 转换函数在解析阶段校验范围；`main` 和 `YamlJobRunner` 继续接收解析后的浮点秒数，无须改变任务状态、缓存或轮询实现。

**Tech Stack:** Python 3.12、argparse、pytest。

---

### Task 1: 为 `run --timeout` 写回归测试

**Files:**
- Modify: `tests/unit/test_app.py`

- [ ] **Step 1: 写入失败测试**

```python
def test_build_parser_uses_one_hour_timeout_by_default() -> None:
    args = build_parser().parse_args(["run", "--input", "inputs/job.yaml"])

    assert args.timeout == 3600.0


@pytest.mark.parametrize("value", ["0", "-1", "3600.1"])
def test_build_parser_rejects_timeout_outside_one_hour(value: str) -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args(
            ["run", "--input", "inputs/job.yaml", "--timeout", value]
        )
```

- [ ] **Step 2: 运行失败测试，确认当前默认 600 秒且未限制上限**

Run: `pytest tests/unit/test_app.py -q`

Expected: 新增默认值断言失败，且 `3600.1` 未被拒绝。

### Task 2: 在参数解析层加入一小时范围校验

**Files:**
- Modify: `src/auto_listing/app.py:37-76`

- [ ] **Step 1: 添加转换函数和常量**

```python
MAX_WORKFLOW_TIMEOUT_SECONDS = 3600.0


def _workflow_timeout_seconds(value: str) -> float:
    seconds = float(value)
    if not 0 < seconds <= MAX_WORKFLOW_TIMEOUT_SECONDS:
        raise argparse.ArgumentTypeError("--timeout 必须大于 0 且不超过 3600 秒")
    return seconds
```

- [ ] **Step 2: 修改 `run` 参数定义**

```python
run_parser.add_argument(
    "--timeout",
    type=_workflow_timeout_seconds,
    default=MAX_WORKFLOW_TIMEOUT_SECONDS,
    help="单次等待异步工作流的最长秒数（最大 3600 秒）",
)
```

- [ ] **Step 3: 运行测试验证通过**

Run: `pytest tests/unit/test_app.py -q`

Expected: 所有测试通过。

### Task 3: 扩大验证并提交代码

**Files:**
- Modify: `src/auto_listing/app.py`
- Modify: `tests/unit/test_app.py`

- [ ] **Step 1: 运行相关工作流测试**

Run: `pytest tests/unit/test_app.py tests/unit/test_yaml_job_runner.py -q`

Expected: 全部通过。

- [ ] **Step 2: 检查变更范围**

Run: `git diff --check && git diff -- src/auto_listing/app.py tests/unit/test_app.py`

Expected: 无空白错误，且只包含超时参数与测试变更。

- [ ] **Step 3: 提交代码变更**

```bash
git add src/auto_listing/app.py tests/unit/test_app.py
git commit -m "feat: cap workflow timeout at one hour"
```
