# Vue 3 + Vite 单页工程迁移实施计划

> **执行方式：** 当前任务内按 TDD 逐项执行，不使用子代理或 Superpowers。阶段完成后创建独立本地 Git 提交。

**目标：** 把多 HTML 全局脚本前端迁移为可构建的 Vue 3 + Vite + Vue Router + Pinia 单页应用，保留现有任务列表、创建任务、任务详情和运营配置信息结构。

**架构：** Vite 只生成一个 `index.html`，Hash Router 承载四个第一版页面，避免静态服务器刷新 404。本阶段使用兼容适配器把已有 Vue 页面工厂挂入 Router，后续阶段再按业务边界拆分 store 和组件，避免同时改动 UI 与流程逻辑。

**技术栈：** Vue 3、Vite、Vue Router、Pinia、Element Plus、Vitest 构建契约和现有 Pytest 静态契约。

---

### Task 1：锁定 SPA 工程契约

**文件：**
- 新建：`tests/unit/test_frontend_vite_contract.py`
- 新建：`frontend/package.json`
- 新建：`frontend/vite.config.js`
- 新建：`frontend/index.html`

- [ ] 先写失败契约，要求 `package.json` 具有 `dev/build/preview`、四个运行时依赖和单一 Vite 入口。
- [ ] 运行 `pytest -q tests/unit/test_frontend_vite_contract.py`，确认因工程文件缺失而失败。
- [ ] 创建最小 Vite 工程和锁文件，不从 CDN 加载运行时。
- [ ] 重跑契约，确认工程层要求通过。

### Task 2：建立 Router、Pinia 和兼容入口

**文件：**
- 新建：`frontend/src/main.js`
- 新建：`frontend/src/router.js`
- 新建：`frontend/src/stores/navigation.js`
- 修改：`frontend/src/components/AppSidebar.js`

- [ ] 扩展契约，要求 Hash Router 提供 `/tasks`、`/create`、`/task/:taskId`、`/operations`，并且不提供第一版排除的图片审核路由。
- [ ] 在 `main.js` 中显式注入 Vue、Element Plus、Router 和 Pinia，再按固定顺序加载旧页面工厂。
- [ ] 使用 `navigation` store 记录当前路由，仅保存 UI 状态，不保存任务事实。
- [ ] 把侧边栏改为路由跳转，删除静态示例任务和第一版不上线的图片优化入口。

### Task 3：使现有页面适配单页路由

**文件：**
- 修改：`frontend/src/pages/TaskList.js`
- 修改：`frontend/src/pages/NewTask.js`
- 修改：`frontend/src/pages/TaskDetail.js`
- 修改：`frontend/src/pages/OperationsConfig.js`

- [ ] 任务列表和新建任务按钮改用 Router，不再导航到 `.html`。
- [ ] 任务详情从 `route.params.taskId` 读取任务 ID，同时保留旧查询参数兼容作为回退。
- [ ] 页面链接统一通过路由导航，不改动本阶段之外的创建和发布业务。
- [ ] 运行 Node 语法检查和 Pytest 契约。

### Task 4：构建、回归与阶段提交

**文件：**
- 生成：`frontend/package-lock.json`
- 删除：`frontend/public/*.html`
- 修改：`frontend/README.md`

- [ ] 运行 `npm install`生成精确依赖锁。
- [ ] 运行 `npm run build`，确认输出只有 SPA 入口和构建资产。
- [ ] 删除会被 Vite 原样复制的旧多页 HTML，更新前端启动与构建说明。
- [ ] 重跑本阶段契约、前端构建、Python 定向测试和 `git diff --check`。
- [ ] 仅暂存本阶段文件，提交 `feat: migrate frontend to vite spa`。

## 自检

- 规格覆盖：本计划只完成阶段 5 工程迁移；单页创建可恢复流程、真实运营配置、智能详情降级和发布确认分别留在后续独立阶段。
- 类型一致：路由参数统一为 `taskId`，路径统一为 `/tasks`、`/create`、`/task/:taskId`、`/operations`。
- 无占位符：所有任务均给出精确文件、命令、边界和验收结果。
