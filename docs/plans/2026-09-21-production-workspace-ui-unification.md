# 生产工作台 UI 统一实施计划

## 目标

把生产前端的共享侧边栏、任务列表、运营配置和任务详情统一到已经确认的 Listing Command 工作台视觉体系，并让 API 服务不可用时以页面内状态呈现，保留所有真实业务操作和数据契约。

## 原因分析

- 上一轮只重构了 `NewTask.js` 和新建任务专用样式，共享 `AppSidebar.js`、`TaskList.js`、`OperationsConfig.js` 仍是第一版控制台。
- `/tasks` 与 `/operations` 在首次请求失败时调用全局 `ElMessage.error`，正文继续显示空表格和 Element Plus 默认空状态，因此后端未启动时既出现红色浮层，又让页面看起来像真实的“零数据”。
- 任务详情已接入 Session、Run、事件和交互数据，但页面外壳仍由旧卡片与大量内联样式组成，和已确认的执行工作台视觉没有统一。
- 截图中的 `HTTP 502 Bad Gateway` 来自 Vite 将 `/api` 代理到未启动的 `127.0.0.1:4060`；它不应触发旧 UI，但需要提供清楚的恢复入口。

## 设计方向

- 使用近黑绿导航 Rail、暖白工作区、橙色主操作、薄边框和紧凑数据排版。
- 共享导航按 `Workspace` 与 `Control` 分组，只列出真实存在的页面。
- 桌面保持 188px Rail，1080px 以下折叠成 72px 图标栏，760px 以下变成顶部横向导航。
- 任务列表采用指标带、筛选命令栏和可扫描的任务行；运营配置采用规则分区与固定保存 Dock；任务详情沿用真实业务组件并统一壳层和视觉密度。
- 不伪造在线状态和示例数据。首次加载失败显示 `服务暂不可用`、原始错误与重试按钮；已有成功数据后的刷新失败保留最后一份数据。

## 文件范围

- `frontend/src/components/AppSidebar.js`：新版共享 Rail、品牌、导航分组和环境标识。
- `frontend/src/pages/TaskList.js`：指标带、任务队列、空状态和服务离线状态。
- `frontend/src/pages/OperationsConfig.js`：运营规则编辑区、页面内错误状态和保存 Dock。
- `frontend/src/pages/TaskDetail.js`：执行工作台页面类名、顶部命令区和页面内加载错误。
- `frontend/src/assets/styles/shared.css`：统一设计令牌、共享组件、四档响应式规则。
- `frontend/src/main.js`：注册共享界面使用的 Element Plus 图标。
- `tests/unit/test_frontend_workspace_ui_contract.py`：锁定新版共享壳层、离线降级和页面结构。

## 实施步骤

1. 新增前端工作台契约测试，要求新版 Rail、响应式断点、自定义空状态与页面内 API 错误；运行并确认旧实现失败。
2. 重构 `AppSidebar.js` 与共享 CSS，确保新建任务页、任务列表、运营配置、任务详情共用同一套导航结构。
3. 重构 `TaskList.js`，保留服务端分页、筛选、工作流执行次数、删除确认和 revision；增加 `serviceError` 并在无缓存数据时显示可重试离线状态。
4. 重构 `OperationsConfig.js`，保留读取、保存、Excel 导入导出、校验、dirty 状态和离开保护；增加页面内加载错误和自定义空规则状态。
5. 给 `TaskDetail.js` 加入统一的执行工作台外壳、头部和服务错误区，保留现有 Session/Run、恢复、草稿、校验与发布操作。
6. 运行前端契约测试、全部前端相关 Python 测试、Node 状态测试、Vite 生产构建和 `git diff --check`。
7. 在 1440px、1280px 和 390px 视口检查 `/tasks`、`/operations`、`/create` 与可访问的任务详情，确认无横向溢出、遮挡或旧版导航残留。

## 验收标准

- 四个生产页面使用同一 Listing Command 导航 Rail；不再出现“第一版生产控制台”。
- `/tasks` 和 `/operations` 不再使用 Element Plus 默认纸箱空状态。
- API 502 或无法连接时，页面显示可恢复的服务离线状态，并提供重试；不把请求失败显示成“0 条数据”。
- 任务列表和运营配置的原有 API、确认、校验、导入导出和保存行为全部保留。
- 新建任务页视觉不回退，移动端导航可操作，所有交互目标保持至少 44px。
- 专项测试、构建和视觉验收通过后再提交 Git。
