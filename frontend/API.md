# 前端 API 约定

前端统一通过 `public/sample-api.js` 请求同源 API。请求层负责超时、JSON/FormData、结构化错误
和 Blob 下载；API Key 由 Vite 开发代理或生产 Nginx 在服务端注入，不进入浏览器代码与存储。

创建页使用：

- `createSession`、`uploadAsset`、`commitSession`、`startRun`。

执行工作台使用：

- `getTask`、`getSession`、`getRun`、`getEvents`、`getInteractions`。
- `getCapabilities`、`refreshCapability`、`resumeCapability`、`retryCapability`。
- `resolveInteraction`、`stopTask`。

任务列表使用：

- `listTasks`、`deleteTask`。

运营配置使用：

- `getOperations`、`updateOperations`、`uploadOperations`、`downloadOperations`。

前端不调用 `/api/jobs/*`、目录提交、full-pipeline 或同步属性接口。
