# API 集成说明

## 请求边界

- 浏览器只访问当前域名下的 `/api`。
- 开发环境由 Vite 代理到 `127.0.0.1:4060`。
- 生产环境由 Nginx 转发并注入 API Key。
- 前端不保存任务列表、任务状态或凭证。
- 创建页仅用 `localStorage` 保存 24 小时内未提交的文字草稿，不保存素材和服务端事实。

## 状态刷新

工作台先读取 `/api/v2/tasks/{task_id}`，从返回值获取最新 `session_id` 和 `run_id`，再并发读取
Session、Run、能力、事件和待处理交互。可轮询任务前台每 2 秒刷新，隐藏标签页每 15 秒刷新；
任一时刻只允许一个刷新请求执行。

顶层任务达到稳定终态后停止轮询。`READY_FOR_PUBLISH` 仅在自动发布策略下继续轮询；
`PUBLISH_UNKNOWN` 不自动重试。

## 单能力恢复

服务端返回每个能力的 `available_actions`。前端只在对应动作存在时显示刷新、恢复或重试，调用：

```text
POST /api/v2/agent/sessions/{session_id}/capabilities/{capability}/refresh
POST /api/v2/agent/sessions/{session_id}/capabilities/{capability}/resume
POST /api/v2/agent/sessions/{session_id}/capabilities/{capability}/retry
```

调用返回新 `run_id` 时，工作台立即切换到新 Run，同时保持原 task 和 session。

## 错误语义

`SampleApiError` 保留 `status`、`detail` 和 `retryable`。只有网络错误、限流和 5xx 标记为可重试；
确定性 4xx 必须向用户显示真实错误，不自动重复提交。
