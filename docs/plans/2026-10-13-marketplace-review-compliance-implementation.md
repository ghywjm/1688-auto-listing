# 1688 服务市场复审合规与海报实施计划

**目标：** 为正式前端增加教程、电话客服和应用市场入口，并生成十二张可提交的 920px 服务详情分段图和一张完整长图。

**架构：** 保留现有 Vue Router + iframe 页面结构，通过共享 CSS/JavaScript 为所有页面提供一致的服务市场支持条和客服对话框。教程作为第五个正式静态页面接入 Hash Router；海报由独立 HTML 模板引用真实界面截图后自动导出。

**技术栈：** Vue 3、Vue Router、原生 HTML/CSS/JavaScript、Python Playwright、Chrome、Pytest、Node test、Vite。

---

### 任务 1：锁定服务市场合规契约

**文件：**

- 新建：`tests/unit/test_frontend_marketplace_compliance.py`
- 修改：`tests/unit/test_frontend_vite_contract.py`

- [x] 断言五个正式页面均加载 `sample-support.css`、`sample-support.js` 和 `sample-nav.js`。
- [x] 断言共享脚本包含电话、客服时间、拨号链接和官方应用市场地址。
- [x] 断言 Router 注册 `/help`，外层视图装配 `/help.html`。
- [x] 断言教程覆盖创建、三路能力、恢复、运营配置和发布确认。
- [x] 运行定向测试，确认因文件和路由尚未创建而失败。

### 任务 2：实现共享支持条与教程路由

**文件：**

- 新建：`frontend/public/sample-support.css`
- 新建：`frontend/public/sample-support.js`
- 新建：`frontend/public/help.html`
- 修改：`frontend/public/tasks-sample.html`
- 修改：`frontend/public/sample.html`
- 修改：`frontend/public/workbench-sample.html`
- 修改：`frontend/public/operations-sample.html`
- 修改：`frontend/public/sample-nav.js`
- 修改：`frontend/src/main.js`
- 修改：`frontend/src/router.js`

- [x] 在五个页面加载共享支持资源和统一站内导航脚本。
- [x] 实现桌面右上角、移动端底部支持条。
- [x] 实现客服电话对话框、`tel:` 链接、Escape 关闭和焦点可达性。
- [x] 新增教程页面，并接入独立 HTML 和父级 SPA 两种导航方式。
- [x] 运行定向测试，确认合规契约通过。

### 任务 3：锁定海报物料契约

**文件：**

- 新建：`tests/unit/test_marketplace_poster_assets.py`

- [x] 断言海报源文件包含七个带稳定 ID 的 920px 分段。
- [x] 断言文案只描述当前真实能力，并包含客服电话、客服时间和三个审核入口。
- [x] 断言导出目录包含七张宽 920px 的 PNG。
- [x] 运行测试，确认因海报源文件和导出图片不存在而失败。

### 任务 4：捕获真实界面并制作海报

**文件：**

- 新建：`scripts/capture_marketplace_screenshots.py`
- 新建：`scripts/export_marketplace_posters.py`
- 新建：`marketplace/poster.html`
- 新建：`marketplace/assets/*.png`
- 新建：`marketplace/exports/*.png`

- [x] 启动 Vite，使用系统 Chrome 捕获创建页、执行工作台、运营配置、教程和客服对话框的真实渲染。
- [x] 制作七段海报源页面，引用真实截图并使用当前产品设计令牌。
- [x] 逐段导出 920px PNG，检查所有导出尺寸。
- [x] 运行海报物料测试，确认七张图片全部通过。

### 任务 5：完整验证

**文件：**

- 修改：`frontend/README.md`

- [x] 记录新增教程路由、共享支持条和海报物料位置。
- [x] 运行前端相关 Pytest、Node 测试和 `npm run build`。
- [x] 在 1440px 与 390px 视口检查五个页面入口、客服对话框和教程导航。
- [x] 逐张检查七张海报，确认中文、截图、电话和时间清晰无误。
- [x] 运行 `git diff --check` 并核对工作区只包含本次文件及用户原有未跟踪文件。

### 任务 6：扩展为分章图文教程

**文件：**

- 修改：`frontend/public/help.html`
- 修改：`scripts/capture_marketplace_screenshots.py`
- 修改：`tests/unit/test_frontend_marketplace_compliance.py`
- 新建：`frontend/public/help-assets/*.png`

- [x] 用失败测试锁定五章目录、真实截图、编号步骤、完成标志和异常处理。
- [x] 让截图脚本同步生成教程所需图片资源。
- [x] 将教程改为 C 方案的分章图文手册，兼顾桌面和移动端。
- [x] 运行定向测试、构建和 390px/1440px 浏览器验收。
- [x] 更新海报中的教程截图并复核七张导出图。

### 任务 7：按参考案例重做服务详情长图

**文件：**

- 修改：`marketplace/poster.html`
- 修改：`scripts/export_marketplace_posters.py`
- 修改：`tests/unit/test_marketplace_poster_assets.py`
- 修改：`docs/design/2026-10-13-marketplace-review-compliance-design.md`

- [x] 用失败测试锁定十二段结构、参考案例式配色、真实截图标注与完整长图导出。
- [x] 将旧七段黑橙海报替换为青绿、黄色、白底的连续详情页。
- [x] 使用创建页、执行工作台、运营配置、教程和客服截图；已按后续要求移除圈选、连线与局部放大。
- [x] 保留三种发布策略的真实边界，不增加成功率、时长或平台审核承诺。
- [x] 导出十二张分段图和完整长图，完成视觉复核与自动化验证。
