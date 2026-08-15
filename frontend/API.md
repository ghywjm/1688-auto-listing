# 前端 API 约定

前端统一使用 `src/api/client.js` 请求同源 `/api/v2` 路径。请求层负责 30 秒超时、页面卸载取消、JSON/FormData 处理和结构化 `ApiError`。

生产凭证不得出现在 JavaScript、静态 HTML、文档示例或浏览器存储中。API Key 由 Nginx 反向代理层从服务器环境变量注入。

当前生产页面使用的核心方法：

- `API.listTasks(...)`、`API.getTask(taskId)`
- `API.createTask(input)`、`API.uploadInputs(...)`
- `API.submitTitleFromDirectory(...)`、`API.submitImagesFromDirectory(...)`、`API.submitAttributesFromDirectory(...)`
- `API.assembleDraft(...)`、`API.preparePayload(...)`、`API.publishTask(...)`
- `API.getOperationsConfig()`、`API.updateOperationsConfig(...)`
- `API.initIntelligentDetail(...)`、`API.submitIntelligentDetail(...)`
