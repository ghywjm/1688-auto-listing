# Agent Session 前端迁移实施计划

## 目标

把生产“创建任务”页面从旧的 `workflowJson -> input-snapshot` 链路迁移到已经存在的 Agent Session API，使用真实 Session、SessionAsset、Commit Intent 和 AgentRun 驱动创建、续传、重试与跳转；同时让任务详情页能够读取同一次 Session/Run 的事件与待处理交互。

## 当前代码结论

- `frontend/src/pages/NewTask.js` 仍要求用户填写任务 ID、标题候选数量、SKU 颜色等迁移前字段，并通过 `putTaskInputSnapshot` 写入 V1 输入。
- `src/auto_listing/web/agent_routes.py` 已提供 Session 创建、素材增删查、Commit、Run、事件和人工交互接口。
- `TaskCommitService` 使用 Session、执行输入和素材指纹生成稳定 Commit Intent；同一 Session 的 Commit 可以安全重试。
- `InputUploadService` 在 Commit 时强制要求至少一张 `main` 图和一张 `sku` 图，模板图最多一张；前端必填规则必须与此一致。
- 报价意图与用户执行要求不属于创建页输入。报价数据由属性工作流和聚水潭事实产生，Run 的 `user_instruction` 固定为空字符串。

## 最终数据流

```text
填写商品名称、类目、商品编码、发布策略与素材
  -> POST /api/v2/agent/sessions
  -> POST /api/v2/agent/sessions/{session_id}/assets（逐文件）
  -> POST /api/v2/agent/sessions/{session_id}/commit
  -> POST /api/v2/agent/sessions/{session_id}/runs
  -> /task/{task_id}?session={session_id}&run={run_id}
```

刷新恢复流程：

```text
读取本地草稿中的 session_id
  -> GET Session
  -> GET Session assets
  -> 已 Commit：恢复 task_id
  -> 已有 run_id：进入任务详情
  -> 未完成：从上次失败阶段继续
```

## 文件边界

### 新建

- `frontend/src/features/new-task-state.js`：纯函数状态模型，负责表单默认值、必填校验、Session 请求、素材键、上传队列、阶段文案和详情页路由参数。
- `frontend/src/assets/styles/new-task.css`：新版创建任务启动台的独立样式与响应式规则。
- `tests/frontend/new-task-state.test.mjs`：使用 Node 内置测试运行器验证状态模型。

### 修改

- `frontend/src/api/client.js`：增加 Agent Session、素材、Commit、Run、事件和交互 API。
- `frontend/src/pages/NewTask.js`：替换旧字段、旧视图和旧提交链路，接入分阶段恢复。
- `frontend/src/pages/TaskDetail.js`：从 query 恢复 Session/Run，加载运行状态、事件和待处理交互，并在详情页展示真实运行上下文。
- `frontend/src/main.js`：加载新版样式和需要的 Element Plus 图标。
- `tests/unit/test_frontend_create_task_contract.py`：把旧快照契约断言改成 Agent Session 契约断言。
- `tests/unit/test_frontend_task_detail_contract.py`：补充 Session/Run 上下文契约断言。

## 实施任务

### 任务 1：定义可测试的创建任务状态模型

1. 先写 Node 失败测试，覆盖以下行为：
   - 只有商品名称、类目名称、主图和 SKU 图齐全时允许提交。
   - Session 请求包含真实字段和发布策略，不包含 `pricing_intent`、`instruction`、候选数量或 SKU 颜色。
   - 素材按 `slot + original_name + size_bytes` 生成稳定键，服务器已有素材不会进入补传队列。
   - 详情页 URL 同时携带 `session` 和 `run`。
2. 运行 `node --test tests/frontend/new-task-state.test.mjs`，确认测试因模块不存在而失败。
3. 实现纯函数模块并再次运行测试至通过。

### 任务 2：补齐 Agent API 客户端

1. 先修改 Python 前端契约测试，要求客户端出现所有真实端点和逐文件 `FormData(slot, file)`。
2. 运行专项测试确认旧客户端不满足新契约。
3. 在 `client.js` 增加：
   - `createAgentSession`
   - `getAgentSession`
   - `cancelAgentSession`
   - `uploadSessionAsset`
   - `listSessionAssets`
   - `deleteSessionAsset`
   - `commitAgentSession`
   - `startAgentRun`
   - `getAgentRun`
   - `getAgentEvents`
   - `getPendingInteractions`
   - `resolveAgentInteraction`
4. 保留旧 API 供已有链接兼容，新创建页停止调用它。

### 任务 3：迁移生产创建页

1. 先把创建页契约测试改为要求新字段、新状态与新调用顺序，并确认失败。
2. 重写 `NewTask.js`：
   - 表单只保留 `productName`、`productCode`、`categoryIntent`、`publishPolicy`、`albumName` 和六类素材。
   - 页面加载时恢复文本草稿和 `session_id/task_id/run_id`，再从服务端恢复素材事实。
   - 素材逐文件上传，最多三个并发；单文件失败保留失败状态并只补传失败项。
   - Commit 失败重试同一 Session；Run 失败只重试 Run，不重新 Commit。
   - Run 已启动后跳转任务详情并携带 Session/Run 参数。
   - 用户更改 Session 已绑定的商品事实时，明确新建 Session，避免把新输入提交到旧 Session。
3. 将已确认的 V2 视觉稿迁入生产页面：商品主图作为主画布、商品身份置顶、素材槽位在右侧、底部只保留只读任务摘要、发布策略和一个主操作按钮。
4. 页面中的槽位数量、必要输入数量、文件名、文件大小、上传状态和错误信息全部来自实际数据。

### 任务 4：接入任务详情运行上下文

1. 先补充失败契约测试，要求详情页读取 `session`、`run` 查询参数及 events/interactions API。
2. `TaskDetail.js` 在原 ListingTask 事实之外并行读取：
   - Agent Session
   - AgentRun
   - Agent events
   - Pending interactions
3. 展示运行 ID、Session 状态、当前节点、最近事件和需要用户处理的中断。
4. 保留现有任务详情、发布校验、草稿和旧任务链接兼容；缺少 Session/Run 参数时继续只显示原任务数据。

### 任务 5：验证与提交

1. 运行：
   - `node --test tests/frontend/new-task-state.test.mjs`
   - `pytest tests/unit/test_frontend_create_task_contract.py tests/unit/test_frontend_task_detail_contract.py tests/unit/test_agent_routes.py -q`
   - `npm --prefix frontend run build`
   - `git diff --check`
2. 启动本地服务，在桌面与窄屏视口验证：
   - 无横向溢出和元素遮挡。
   - 主图、SKU 图必填提示准确。
   - 创建 Session、上传、Commit、Run 的每个阶段有真实反馈。
   - 失败后按钮文案和重试范围准确。
   - 进入详情页后能够显示 Session/Run 上下文。
3. 只暂存本计划涉及的前端、测试和文档文件并创建 Git 提交。

## 降级与错误规则

- 浏览器请求超时：保留当前 Session 和服务端素材，显示原因与“继续”操作。
- 单个素材失败：不删除已上传素材，只补传失败文件。
- Commit 返回冲突：展示后端真实错误；若 Session 已有 `active_task_id`，恢复已有任务。
- Run 返回“已有运行”：不重新 Commit，直接进入已提交任务详情，由任务状态继续展示执行结果。
- 详情页 events/interactions 临时不可用：任务主体继续展示，运行上下文标记为暂不可用，不阻断 ListingTask 状态轮询。
- 业务工作流内部是否降级由后端 Agent 图决定；前端不把失败伪装成成功。

## 验收标准

- 新创建页代码不再调用 `putTaskInputSnapshot`，也不构造 `workflowJson`。
- 页面不再展示报价意图、执行要求、任务 ID、候选数量、SKU 颜色或平台选择。
- 必填规则与 `InputUploadService` 一致：商品名称、类目、主图、SKU 图。
- 刷新能够恢复 Session 和已经上传的素材；未上传的浏览器本地文件明确提示重新选择。
- Commit 和 Run 可独立重试，且不会重复创建任务。
- 任务详情能够在有 query 上下文时显示真实 Session、Run、events 和 interactions；旧链接仍可使用。
- 专项测试、前端构建和浏览器视觉检查全部通过。

## 实施结果（2026-09-21）

- [x] 新增 Agent Session 全生命周期 API 客户端。
- [x] 新增可独立测试的创建任务状态模型和分阶段恢复判断。
- [x] 生产创建页停止使用 `workflowJson` 和 V1 `input-snapshot`。
- [x] 接入六类 SessionAsset、三并发上传、失败文件补传、服务端素材恢复与删除。
- [x] 接入 Commit 与 Run 独立重试；`task_id` 已有而 `run_id` 缺失时只重试 Run。
- [x] 任务详情接入 Session、Run、events 和 pending interactions，并保留旧链接兼容。
- [x] 桌面 1280px 与窄屏 390px 浏览器验收通过，无横向溢出，控制台无错误。
- [x] Node 状态测试 5 项、Python 前端与 Agent 专项回归 56 项、Vite 生产构建通过。

本次没有启动真实外部工作流。验收覆盖本地页面交互、FastAPI 真实路由/存储/Commit/Run 调度测试和生产构建；正式商品的端到端创建与发布仍应在后端服务和外部凭证可用时单独执行，避免把前端迁移验收误写成业务发布成功。
