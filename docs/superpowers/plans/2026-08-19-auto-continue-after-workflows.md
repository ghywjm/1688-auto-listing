# 自动继续流程：移除草稿组装和准备发布的手动停顿点

## 问题

当前流程在三路工作流完成后有两个手动停顿点：

1. **RESULTS_READY → DRAFT_READY**：三路工作流完成后，需要手动点击"组装草稿"按钮
2. **DRAFT_READY → READY_FOR_PUBLISH**：草稿就绪后，需要手动点击"继续准备发布参数"按钮

这两个停顿点原本是为了做"智能详情页"和"图片优化"，现在这些功能暂时不做了，所以不应该停下来。

## 期望流程

创建任务 → 执行工作流 → **自动组装草稿** → **自动准备发布参数** → 等待发布确认

## 方案设计

### 方案概述

在后台协调器 `WorkflowProgressCoordinator` 中增加自动推进逻辑：
- 当任务到达 `RESULTS_READY` 时，自动调用草稿组装
- 当任务到达 `DRAFT_READY` 时，自动调用发布参数准备

### 实现细节

#### 1. 扩展 WorkflowProgressCoordinator 的监控范围

**当前监控状态**：
```python
_ACTIVE_STATES = (TaskState.CONTEXT_READY, TaskState.WORKFLOWS_RUNNING)
```

**修改为**：
```python
_ACTIVE_STATES = (
    TaskState.CONTEXT_READY,
    TaskState.WORKFLOWS_RUNNING,
    TaskState.RESULTS_READY,      # 新增：自动组装草稿
    TaskState.DRAFT_READY,        # 新增：自动准备发布参数
)
```

#### 2. 在协调器中注入所需的服务依赖

需要注入两个服务：
- `DraftAssemblyProtocol` - 用于组装草稿
- `PayloadPreparationProtocol` - 用于准备发布参数

#### 3. 在 refresh_task 或 run_once 中添加自动推进逻辑

```python
def refresh_task(self, task_id: str) -> WorkflowProgressReport:
    """按任务锁防止后台轮询与手动刷新重复查询。"""
    with self._locks_guard:
        task_lock = self._task_locks.setdefault(task_id, Lock())
    if not task_lock.acquire(blocking=False):
        task = self.task_repository.load(task_id)
        return WorkflowProgressReport(task_id=task_id, task_state=task.state)
    try:
        # 原有的三路工作流刷新逻辑
        report = self.progress_service.refresh(task_id)
        
        # 新增：自动推进逻辑
        task = self.task_repository.load(task_id)
        
        # 自动组装草稿
        if task.state == TaskState.RESULTS_READY:
            logger.info("任务 %s 三路完成，自动组装草稿", task_id)
            try:
                self.draft_assembly.assemble(task_id, operations_profile_id=None)
                logger.info("任务 %s 草稿组装完成", task_id)
            except Exception as e:
                logger.exception("任务 %s 自动组装草稿失败: %s", task_id, e)
                # 失败不阻断，用户仍可手动操作
        
        # 自动准备发布参数
        elif task.state == TaskState.DRAFT_READY:
            logger.info("任务 %s 草稿就绪，自动准备发布参数", task_id)
            try:
                self.payload_workflow.prepare(task_id)
                logger.info("任务 %s 发布参数准备完成", task_id)
            except Exception as e:
                logger.exception("任务 %s 自动准备发布参数失败: %s", task_id, e)
                # 失败不阻断，用户仍可手动操作
        
        return report
    finally:
        task_lock.release()
```

#### 4. 前端保留手动按钮作为回退

前端按钮保持不变，因为：
- 如果自动推进失败，用户仍可手动操作
- 提供更好的可观测性
- 允许多次重试（比如发布参数准备失败后修正再试）

### 改动文件清单

1. **src/auto_listing/services/workflow_progress_coordinator.py**
   - 修改 `_ACTIVE_STATES` 包含 `RESULTS_READY` 和 `DRAFT_READY`
   - `__init__` 中注入 `draft_assembly` 和 `payload_workflow` 服务
   - 在 `refresh_task` 中添加自动推进逻辑

2. **src/auto_listing/web/server.py**
   - 在创建 `WorkflowProgressCoordinator` 时传入额外的服务依赖

### 优势

1. **最小改动**：只需修改后台协调器，不需要改动状态机或前端
2. **容错性好**：自动推进失败不会阻断流程，用户仍可手动操作
3. **向后兼容**：前端按钮保留，不影响现有操作习惯
4. **可观测**：每个自动推进都有日志记录

### 风险与缓解

**风险1**：自动推进可能与手动点击冲突
- **缓解**：使用任务锁机制，已有的 `_task_locks` 可以防止并发

**风险2**：自动推进失败后用户不知道
- **缓解**：保留前端按钮，用户可以手动重试；后端有日志记录

**风险3**：无法支持需要人工决策的场景（如选择 operations_profile_id）
- **缓解**：自动推进时使用默认值 `None`；如果需要选择，用户可以回退到 `DRAFT_READY` 后手动操作

**风险4**：永久性数据问题导致日志刷屏、revision 自增、任务变砖
- **缓解**：协调器在 `WorkflowProgressCoordinator.AUTO_ADVANCE_MAX_FAILURES = 3` 次失败后停止自动推进，日志降级为 `WARNING` 并指明 `last_error`，等待人工介入。计数为内存状态（任务级 `_auto_advance_failures` 字典），与 `_task_locks` 同样在 `_locks_guard` 下读写。
- **状态转换清零**：任务离开 `RESULTS_READY`/`DRAFT_READY`（成功推进到下一阶段、手工跳转、跨重启等）时自动清零计数；服务重启也会清零。
- **可观测性**：自动推进日志包含「第 N 次」序号；超限日志包含 task_id、上限值和 last_error，便于排查。

## 测试验证

1. 创建新任务，等待三路工作流完成
2. 观察是否自动进入 `DRAFT_READY`
3. 观察是否自动进入 `READY_FOR_PUBLISH`
4. 验证最终可以正常发布

## 后续优化（可选）

1. 在前端增加"自动推进中"的 UI 提示
2. 支持通过配置开关控制是否启用自动推进
3. 在任务详情页显示自动推进的日志记录
