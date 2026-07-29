# 核心接口兼容层设计

日期：2026-07-29

## 目标

补齐自动上架流水线缺少的任务、Payload 和校验读取接口，同时保留旧调用路径。
兼容层只复用当前 v2 任务仓储与 `PayloadWorkflow`，不得恢复旧 `JobStore`、
旧分支状态机、人工草稿编辑、任务绑定类目编排、YAML 启动器或审核页面。

## 方案选择

采用“v2 为唯一实现，旧路径作为轻量别名”的方案：

- v2 路由是规范接口和唯一业务实现。
- `/api/jobs/*` 兼容路由只委托给同一组处理函数，不保存任何旧状态。
- 兼容路由在 OpenAPI 中标记为已弃用，便于调用方逐步迁移。
- 不复制 Payload 读取、异常映射或任务查询逻辑。

不采用以下方案：

- 只新增 v2 接口：会让仍使用旧路径的调用方继续收到 404。
- 恢复旧路由模块和旧领域模型：会重新引入双状态源与已经淘汰的人工流程。

## HTTP 契约

### 规范 v2 接口

| 方法 | 路径 | 响应 |
| --- | --- | --- |
| `GET` | `/api/v2/tasks/{task_id}/payload` | `PublishPayload` |
| `GET` | `/api/v2/tasks/{task_id}/validation` | `list[PayloadValidationIssue]` |

现有接口保持不变：

| 方法 | 路径 |
| --- | --- |
| `GET` | `/api/v2/tasks/{task_id}` |
| `POST` | `/api/v2/tasks/{task_id}/prepare-payload` |

### 旧路径兼容别名

| 方法 | 路径 | 委托目标 |
| --- | --- | --- |
| `GET` | `/api/jobs/{job_id}` | v2 任务查询 |
| `POST` | `/api/jobs/{job_id}/prepare-payload` | v2 Payload 准备 |
| `GET` | `/api/jobs/{job_id}/payload` | v2 Payload 读取 |
| `GET` | `/api/jobs/{job_id}/validation` | v2 校验结果读取 |

`GET /api/jobs/{job_id}` 返回当前 `ListingTask` 结构。它提供路径兼容，但不会伪造
已经移除的 `branches` 和 `remote_ids`。远程标题、图片任务状态继续由现有四个
`/api/jobs/{job_id}/workflows/*` 接口查询。

## 分层与依赖

兼容接口仍位于 Web 适配层：

1. `task_v2_routes.py` 定义可复用的任务、Payload 处理函数。
2. v2 路由和兼容路由调用同一处理函数。
3. 处理函数仅依赖 `TaskRepository`、Payload 读取协议和发布参数领域模型。
4. `PayloadWorkflow` 继续负责读取 `publish_payload.json` 与 `validation.json`。

不得让领域层、编排层或存储层反向依赖 FastAPI。

## 错误语义

- 不安全任务 ID：`400`。
- 任务不存在或已被生命周期清理：`404`。
- Payload 尚未生成：`409`，提示先调用 `prepare-payload`。
- Payload 校验未运行：返回空数组，与当前 `UploadStore` 语义一致。
- Payload 准备校验失败：`422`，返回结构化问题。
- 服务未装配：`503`。

兼容路径和 v2 路径必须返回相同的状态码与响应体。

## 测试策略

按测试驱动顺序实现：

1. 先为两个 v2 读取接口编写失败测试。
2. 实现读取协议和路由，确认 v2 测试通过。
3. 再为四个旧路径别名编写失败测试。
4. 实现兼容路由，确认其响应与 v2 完全一致。
5. 测试不存在任务、不安全 ID、未生成 Payload、空校验结果和服务未装配。
6. 运行路由定向测试、完整单元测试、Ruff、格式检查与 MyPy。

## 明确排除

本次不恢复：

- `category_workflow.py`、旧 `category_routes.py`
- `draft_workflow.py`、`draft_service.py`
- `file_draft_service.py`、旧 `draft_routes.py`
- `yaml_job_runner.py`、`job_input.py`
- `job_store.py`、旧状态机和分支状态
- 审核网页、模板、CSS、JavaScript 和本地图片访问接口
