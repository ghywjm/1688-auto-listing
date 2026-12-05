# 前端 API 约定

前端统一通过 `src/api/client.js` 的 `api` 模块请求同源 API。请求层负责超时、JSON/FormData、结构化错误
和 Blob 下载；API Key 由 Vite 开发代理或生产 Nginx 在服务端注入，不进入浏览器代码与存储。

创建页使用：

- `createSession`、`patchSessionDraft`、`uploadAsset`、`getAssets`、`deleteAsset`、`commitSession`、`startRun`。
- `getMessages`、`getAssistantActions`、`sendAssistantTurn`。
- `confirmAssistantAction`、`cancelAssistantAction`。

创建页只保留一个草稿 Session。输入变更经 500ms 合并后使用 revision 更新；选择文件后立即上传，
浏览器刷新时从服务端恢复素材和对话。助手创建任务和“开始创建任务”按钮复用同一个 Session、
Commit 与 Run 控制器，不能各自创建任务。

未变更的表单不重复 PATCH，避免推进 revision 导致助手待确认动作失效。上传失败的文件仍可删除或重试，
已删除或已上传成功的本地 File 不会在提交时重复上传。切页保留创建组件，正式提交后再进入创建页会开启新草稿。

助手事实查询可直接执行。修改草稿、创建任务、能力重试/恢复和停止任务必须先返回持久化
`PENDING` 动作，再由用户确认或取消。前端只渲染服务端返回的动作，不自行推断权限。

执行工作台使用：

- `getTask`、`getSession`、`getRun`、`getEvents`、`getTaskEvents`、`getInteractions`。
- `getCapabilities`、`refreshCapability`、`resumeCapability`、`retryCapability`。
- `resolveInteraction`、`stopTask`。

任务列表使用：

- `listTasks`、`deleteTask`。

运营配置使用：

- `getOperations`、`updateOperations`、`uploadOperations`、`downloadOperations`。

前端不调用 `/api/jobs/*`、目录提交、full-pipeline 或同步属性接口。API Key、模型 Key 和外部
自动化凭证不得写入 LocalStorage；本地缓存只保存草稿 Session ID、revision、表单文本和最近任务定位。
