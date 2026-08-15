# 任务详情、三路状态与草稿组装计划

**目标：** 任务详情只读取 v2 任务响应中的持久化三路执行摘要，展示已用/剩余次数与错误，并在 `RESULTS_READY` 时允许组装草稿。

1. 先添加静态契约，确认不再请求旧 `full-pipeline` 状态。
2. 直接映射 `task.workflows.title/images/attributes`，展示远程 ID、状态、次数、剩余预算和最近错误。
3. 仅对 `NOT_STARTED/FAILED/CANCELLED` 且剩余次数大于零的分支显示手动启动/重试。
4. `RESULTS_READY` 时调用 `assembleDraft`，防重复点击，完成后重读服务端状态。
5. 加载失败保留已有详情；可见页面 10 秒轮询，隐藏页面 30 秒，终态停止。
6. 运行契约、Node 语法、Vite 构建和路由测试，提交 `feat: drive task detail from v2 state`。
