# 上架工作室正式 UI 风格替换

## 结果与范围

将用户已确认的独立设计预览应用到正式 Vue 前端，正式入口为 `http://127.0.0.1:8080/#/tasks`。
森林绿侧栏、冷白工作区、浅绿选中态与珊瑚色错误提示在任务、创建、执行、运营配置和教程中统一使用。
独立预览 `frontend/design-preview/` 保留。正式页面使用真实 API，不导入预览任务、示例图片或模拟进度。

本轮仅修改前端、相关回归测试和文档，没有修改后端代码、接口或业务状态机，也没有执行云端部署。
仓库中此前已有的后端改动属于其他任务，不能根据当前 git diff 全部归到本轮。
已认可的 `marketplace/` 海报及导出图未重新生成。

## 文件清单

| 文件 | 本轮用途 |
| --- | --- |
| `frontend/index.html` | 页面标题与图标 |
| `frontend/src/App.vue` | 侧栏工作区外壳、保留创建页缓存与主内容跳转 |
| `frontend/src/main.js` | 全局图标组件和正式样式入口 |
| `frontend/src/components/AppHeader.vue` | 可收起并记住状态的桌面侧栏、面包屑、手机折叠菜单、教程与客服入口 |
| `frontend/src/components/UiIcon.vue` | 共用 SVG 图标映射 |
| `frontend/src/components/ProductImage.vue` | 主图加载及缺图占位 |
| `frontend/src/components/AssetManager.vue` | 六类素材卡片直接选择或拖入文件、逐项删除与重试、管理弹窗 |
| `frontend/src/components/AssistantPanel.vue` | 助手外观与确认动作呈现 |
| `frontend/src/components/ExecutionStream.vue` | 流式执行步骤、失败原因与可展开详情 |
| `frontend/src/views/TasksView.vue` | 真实商品卡片、网格与列表、查询筛选、安全删除 |
| `frontend/src/views/CreateView.vue` | 分段资料编辑、素材、高级设置与助手布局，发布策略保留单一入口 |
| `frontend/src/views/WorkbenchView.vue` | 能力概览、完整节点流、能力筛选与商品上下文 |
| `frontend/src/views/OperationsView.vue` | 运营配置外观，保留读取、编辑及 Excel 操作 |
| `frontend/src/views/HelpView.vue` | 新排版、对应操作说明及教程图 |
| `frontend/src/assets/styles/shared.css` | 已确认设计的共用视觉规则 |
| `frontend/src/assets/styles/studio.css` | 正式业务组件与响应式适配，绑定真实执行状态配色 |
| `frontend/src/assets/styles/support.css` | 客服、教程和更多工具入口 |
| `frontend/src/assets/styles/operations.css` | 运营规则页面样式 |
| `frontend/src/assets/styles/help.css` | 教程页面样式 |
| `frontend/public/help-assets/*.png` | 五张新风格教程截图 |
| `tests/frontend/test_session_asset_management.py` | 适配移动导航、等待真实保存响应、检查商品卡片真实信息 |
| `tests/unit/test_frontend_workspace_ui_contract.py` | 更新工作室品牌断言 |
| `frontend/README.md` | 正式结构、设计风格与同步说明 |

`useCreateDraft.js`、`useWorkbench.js`、API client 和路由配置在本轮保持原有业务实现。
任务卡片通过已有任务列表、Session 和素材接口读取数据，以最多四个并发 worker 补充商品信息；
离开或翻页后丢弃旧批次的补充结果。没有主图或图片加载失败时明确显示占位。

## 关键交互

- 点击素材卡片或拖入文件后立即上传，移除重复的大块添加区；传错图片可直接删除，失败文件支持重试或移除，管理弹窗继续可用。
- 创建页移除重复的发布设置卡片，发布策略与相册名称统一在高级设置中编辑，任务提交继续读取同一草稿字段。
- 任务数量显示自然数字，不再将 0 补成 00。
- 创建页切页保留草稿及待上传文件；刷新恢复成功上传的素材、草稿与助手确认动作。
- 工作台默认显示全部流程的节点，直接标出所属流程、步骤、状态和失败消息；技术标识可展开。
- 点击能力可筛选该能力与主流程，随时可返回全部流程；原有单能力恢复动作继续使用服务端结果。
- 切页、刷新或出现新 Run 时重读真实状态，部分接口失败时保留上次节点并恢复同步。
- 任务删除继续校验允许删除标识、完整任务 ID 和服务端 revision。
- 运营配置的未保存提醒、保存和 Excel 导入导出继续使用原接口。
- 桌面顶部提供侧栏收起与展开按钮，收起后保留图标导航，切页及刷新后记住选择。
- 手机导航支持关闭按钮、遮罩、选择导航项与 Esc 关闭；打开后移动键盘焦点，关闭后回到菜单按钮。

## 验证结果

- Vite 生产构建通过。
- 48 项前端与容器契约检查通过。
- 2 项 JavaScript 助手检查通过。
- 11 项浏览器回归通过：使用隔离 SQLite、素材目录、Excel 与真实 FastAPI 接口。
  覆盖删除失败与重试、刷新后素材恢复、失败上传移除、助手确认、提交后定位、真实商品卡片、
  任务安全删除、运营保存与 Excel、工作台切页/刷新/新 Run、部分接口断线、超过 1000 条事件以及业务无效结果。
- 正式 8080 只读检查：五个页面分别在 1440、390、375 和 812px 宽度下检查，20 个组合均无横向溢出、无 iframe、无页面脚本异常。
  手机菜单打开及 Esc 关闭、客服弹窗也通过实际点击验证。
- 后续精简验证：桌面 1440、1305、1024、901px 宽度下可收为 68px 图标栏，正文同步扩展；切页、刷新后仍保留收起状态。
  手机端保留完整菜单，并通过关闭按钮和 Esc 关闭。四个统计值均显示单个 0，创建页只有一个主图上传入口和一个发布策略控件。
  浏览器回归通过素材卡片实际文件选择器上传，并验证高级设置中的发布策略提交后写入真实隔离 Session。
- 教程中的创建、运营配置、客服与手机图来自正式服务只读截图；工作台图来自隔离 API 的失败步骤示例。
- `git diff --check` 通过。

正式服务检查时任务列表为 0 条，显示真实空态；没有为展示新界面写入正式任务。
浏览器回归没有调用真实模型或执行店铺发布，上述结果不代表真实外部发布业务验收。

## 云端同步

完整同步 `frontend/` 后重建前端镜像，或构建后同步完整 `dist/`，不要只覆盖 Vue 源码。
保留云端环境配置和 API 代理设置。具体命令见 `frontend/README.md`。
本轮后端接口无需变更；若需同步此前的后端改动，应另外核对对应任务清单。
