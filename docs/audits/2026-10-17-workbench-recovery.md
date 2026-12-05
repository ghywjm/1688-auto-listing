# 执行工作台修复与同步范围

## 本次行为

- 取消静态流程图，按时间展示真实执行节点、中文状态及错误原因。
- 三路能力独立显示失败步骤、外部执行编号、尝试次数及服务端允许的恢复动作。
- 工作台入口记住最近打开的任务标识；返回、刷新时从后端重新读取状态及最新 Run。
- 修复 iframe 与外层路由不同步；未绑定任务时显示空状态。
- 部分接口失败保留最后一次读取的结果，并自动重连。
- 主图、人工处理、发布确认、停止任务及发布结果链接继续使用真实 API。

## 云端运行文件

前端：

- `frontend/public/workbench-sample.html`
- `frontend/public/sample-api.js`
- `frontend/public/sample-nav.js`
- `frontend/src/router.js`

后端：

- `src/auto_listing/services/node_event_recorder.py`（新增）
- `src/auto_listing/agent/checkpoint_config.py`
- `src/auto_listing/services/agent_run_scheduler.py`
- `src/auto_listing/application/ports.py`
- `src/auto_listing/storage/sqlite_agent_session_repository.py`
- `src/auto_listing/web/agent_routes.py`

本轮需要同时更新前后端并重启后端。前端先执行 `npm run build`，使用完整构建产物部署。
节点事件使用既有 `agent_events` 表，无新增数据库迁移或依赖。
不要同步本地 `.env`、运行数据库、测试临时目录。已有客服、教程、海报及素材管理改动另见既有同步范围，本轮没有重新生成海报。

## 验证

- 真实 LangGraph 与隔离 SQLite：子节点失败定位、人工等待、断点恢复和历史保留。
- 隔离真实 FastAPI + Playwright：切页返回、页面刷新、切换最新 Run、轮询推进、断线重连、未绑定/已删除任务及超过 1000 条事件回放。
- 素材管理浏览器回归，前端相关契约、仓储、调度及任务 API 测试。
- 前端构建、代码检查及桌面/390px 页面检查。

历史任务未保存过的节点细节无法补录；页面展示已有服务端事实。
目前只在本地更新，尚未部署云端，也未发起真实商品发布。
