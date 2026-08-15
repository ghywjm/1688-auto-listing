# 三路工作流真实终态、主动停止与后端协调器设计

## 目标与范围

本次只解决三个问题：

1. 百炼属性远程请求结束但业务输出失败时，禁止把分支标记为 `COMPLETED`。
2. 为任务提供持久化的主动停止语义，停止后不再查询、不再自动重提，也不接收迟到结果。
3. 将三路状态推进职责从前端页面迁移到后端协调器，关闭页面后仍能恢复查询。

图片工作流耗时较长，本次不增加 `QUEUED` 或 `RUNNING` 的运行期限。状态查询次数不计入三次远程执行预算。

## 远程执行与查询规则

每个分支的 `execution_attempts.v1.json` 继续只记录远程任务创建次数：

- `QUEUED`、`RUNNING`：只查询既有 `remote_id`，不得创建新远程任务。
- `FAILED`、`CANCELLED`：按现有可重试分类决定是否创建下一次远程任务。
- 只有创建新的远程任务才消耗一次预算，严格最多三次。
- 用户停止任务后，任何分支都不得查询或重提。

百炼工作流中调用单 worker 自动化服务时，平台节点必须执行一次 `POST /api/v1/tasks`，保存返回的自动化 `task_id`，再通过 `GET /api/v1/tasks/{task_id}` 查询同一任务。`QUEUED` 和 `RUNNING` 只等待；只有 `COMPLETED` 的最终结果才能进入清洗节点。该平台节点配置不在本仓库内，本仓库只负责正确消费其最终业务结果。

## 属性工作流真实终态

属性响应解析同时兼容两种格式：

- 既有直接 V2 结果对象。
- 业务信封 `{success, retryable, result, error_code, message}`。

处理顺序必须调整为：

1. 获取远程状态。
2. 若远程仍为 `QUEUED` 或 `RUNNING`，保存当前状态并返回。
3. 若远程为 `COMPLETED`，先解析业务输出。
4. 直接 V2 结果或 `success=true` 且 `result` 通过 V2 校验时，写入 `normalized.v2.json`，再把执行账本标为 `COMPLETED`。
5. `success=false` 或 V2 校验失败时，生成本地 `FAILED` 结果，将业务错误写入账本和 `parse_error.json`，并交由顶层进度服务落为 `WORKFLOW_FAILED`。

业务信封中的 `retryable=false` 必须覆盖基于错误文本的默认重试判断；`DATA_CLEAN_FAILED` 这类确定性数据错误不得消耗第二次执行。为避免改变所有平台响应，统一远程结果增加可选的 `retryable` 字段，缺失时继续使用现有错误分类规则。

## 主动停止状态

任务状态机新增 `WORKFLOW_STOPPED`：

- 允许从 `CONTEXT_READY`、`WORKFLOWS_RUNNING` 和 `WORKFLOW_FAILED` 进入；已失败任务停止后也不得再被兼容恢复逻辑重新查询。
- `WORKFLOW_STOPPED` 是本地终态，不自动恢复。
- 该状态允许人工删除。
- 第一版不提供继续运行；需要继续时创建新任务，避免复用已停止任务的远程副作用。

新增接口：

```http
POST /api/v2/tasks/{task_id}/stop
Content-Type: application/json

{"expected_revision": 3}
```

接口使用乐观锁，重复停止保持幂等；对已发布、发布中或发布结果未知的任务返回冲突。停止仅代表本地放弃，当前远程平台没有统一取消接口，因此响应和前端文案不得宣称远程任务已经取消。

三路提交、查询、状态保存和自动重提在远程调用返回后都必须再次读取任务。如果任务已停止或删除，结果直接丢弃，不得重建产物或修改账本。

## 后端状态协调器

新增单一职责的 `WorkflowProgressCoordinator`：

- 由 FastAPI 生命周期启动和关闭，不创建独立第二套应用。
- 默认每 10 秒扫描 `CONTEXT_READY`、`WORKFLOWS_RUNNING`，以及现有允许恢复的待提交失败任务。
- 对每个任务调用既有 `WorkflowProgressService.refresh()`，复用当前三路查询和重试规则。
- 单次任务失败只记录日志，不终止整个协调循环。
- 进程重启后重新扫描 SQLite，因此无需在内存保存任务队列。
- 同一进程内使用任务级互斥，避免协调器和人工刷新同时处理同一任务；SQLite revision 继续作为最终并发保护。

第一版部署约束为单个 Uvicorn worker。若以后横向扩容多个应用实例，再把协调器升级为数据库租约或独立 worker；本次不引入 Redis、Celery或第二个启动命令。

## 前端职责

任务详情页仍可定时 `GET /api/v2/tasks/{task_id}` 更新展示，但不得在定时器中调用 `POST .../workflows/refresh-all`。人工“刷新”也只重新读取任务；保留后端 `refresh-all` 接口用于诊断和兼容，不由正常页面自动调用。

运行中的任务展示“停止任务”按钮。用户确认后提交当前 revision；成功后立即重新读取任务，`WORKFLOW_STOPPED` 不再安排页面自动刷新。任务列表和详情页需要增加对应状态名称、颜色和可删除提示。

## 错误处理与可观测性

- 属性业务失败必须在任务 `last_error` 中展示 `error_code` 和 `message`，不能只留在文件系统。
- 协调器记录任务 ID、分支、remote ID 和异常类型，不输出密钥或原始图片数据。
- 查询网络异常保持任务可恢复，下轮继续查询同一 remote ID。
- 停止与远程查询并发时，以停止状态优先，迟到查询结果丢弃。

## 测试与提交边界

按测试先行分三次实现并提交本地 Git：

1. 属性业务失败真实落为 `FAILED`，覆盖直接 V2、成功信封、失败信封和 `retryable=false`。
2. `WORKFLOW_STOPPED` 状态、停止接口、迟到结果阻断和前端停止交互。
3. 后端协调器生命周期、重启恢复扫描、单任务异常隔离，以及前端移除调度调用。

每阶段运行对应单元测试、Ruff 和受影响文件的 Mypy；最终运行前端生产构建。实施过程不启动或重启用户当前后端服务。
