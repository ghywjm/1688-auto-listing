# 任务绑定多店铺与 Token 自动刷新实施计划

> **执行方式：** 主实现在本会话按 TDD 顺序执行，提交前进行一次独立只读审查。

**目标：** 让每个新任务固定绑定一家 1688 店铺，并让属性工作流、运费模板、图片相册和正式发布全部通过该任务的店铺长效令牌获取有效 Access Token。

**架构：** 任务只持久化 `shop_id`，不持久化任何 Token。属性工作流只向项目 API 传递 `task_id`，后端通过任务查找店铺，再由客户端工厂按需刷新 Token 并生成店铺客户端。不使用全局“当前店铺”，也不回退到 `.env` 中的固定 Access Token。

**技术栈：** Python 3.12、FastAPI、Pydantic v2、SQLite、httpx、Vue 3、Element Plus、Vite、pytest。

---

### 任务 1：任务模型和 SQLite 迁移

**文件：**
- 修改：`src/auto_listing/domain/task.py`
- 修改：`src/auto_listing/application/ports.py`
- 修改：`src/auto_listing/storage/sqlite_task_repository.py`
- 测试：`tests/unit/test_sqlite_task_repository.py`

- [ ] 先写失败测试：创建任务时持久化 `shop_id`，迁移后旧行保持 `NULL`。
- [ ] 运行定向 pytest，确认因缺少字段而失败。
- [ ] 增加 `ListingTask.shop_id`、`create(..., shop_id=...)` 和 SQLite schema v3 迁移。
- [ ] 运行仓储测试并确认通过。

### 任务 2：店铺长效令牌导入与可用客户端

**文件：**
- 修改：`src/auto_listing/services/shop_credential_manager.py`
- 修改：`src/auto_listing/adapters/alibaba1688_client_factory.py`
- 修改：`src/auto_listing/web/shop_routes.py`
- 测试：`tests/unit/test_shop_credential_manager_retry.py`
- 新增测试：`tests/unit/test_alibaba1688_client_factory.py`
- 新增测试：`tests/unit/test_shop_routes.py`

- [ ] 先写失败测试：长效令牌可立即换取凭证，新 Refresh Token 覆盖旧值，占位令牌被拒绝。
- [ ] 先写失败测试：工厂使用 `get_valid_token(shop_id)` 构建指定店铺客户端。
- [ ] 实现令牌导入、刷新状态和不泄漏秘密的 API 响应。
- [ ] 运行店铺凭证与路由测试。

### 任务 3：创建任务时锁定店铺

**文件：**
- 修改：`src/auto_listing/domain/task_input.py`
- 修改：`src/auto_listing/services/input_upload_service.py`
- 修改：`src/auto_listing/web/input_upload_routes.py`
- 测试：`tests/unit/test_input_upload_routes.py`

- [ ] 先写失败测试：生产装配了店铺管理器时，缺少、不存在、禁用或 Token 不可用的店铺不得创建任务。
- [ ] 先写失败测试：已创建任务的店铺不得通过快照重放更换。
- [ ] 把 `shop_id` 加入表单、任务和快照摘要，并实现服务端校验。
- [ ] 运行输入快照测试。

### 任务 4：任务级 1688 客户端解析与全链路接入

**文件：**
- 新增：`src/auto_listing/services/task_alibaba_client_resolver.py`
- 修改：`src/auto_listing/orchestration/draft_assembly_workflow.py`
- 修改：`src/auto_listing/orchestration/payload_workflow.py`
- 修改：`src/auto_listing/orchestration/publish_workflow.py`
- 修改：`src/auto_listing/orchestration/intelligent_detail_workflow.py`
- 修改：`src/auto_listing/app.py`
- 测试：`tests/unit/test_draft_assembly_workflow.py`
- 测试：`tests/unit/test_payload_workflow.py`
- 测试：`tests/unit/test_publish_workflow.py`

- [ ] 先写失败测试：任务 A/B 分别解析为店铺 A/B 客户端，无店铺任务必须失败而不回退。
- [ ] 实现解析器，让草稿 Schema/运费、图片上传、详情页和发布在操作开始时按 `task_id` 获取客户端。
- [ ] 调整服务启动装配顺序，不再向业务工作流注入固定 Access Token 客户端。
- [ ] 运行编排层定向测试。

### 任务 5：属性工作流 API 按任务解析店铺

**文件：**
- 修改：`src/auto_listing/orchestration/directory_ai_workflow.py`
- 修改：`src/auto_listing/web/logistics_routes.py`
- 修改：`src/auto_listing/web/workflow_routes.py`
- 修改：`src/auto_listing/web/server.py`
- 测试：`tests/unit/test_logistics_workflow_routes.py`

- [ ] 先写失败测试：物流地址、模板列表和详情请求必须携带 `task_id`，并使用该任务客户端。
- [ ] 确保提交给百炼的业务参数包含已有 `job_id`，作为 HTTP 节点的 `task_id`。
- [ ] 实现路由级任务解析，不接收客户端传入的 Token。
- [ ] 运行物流和目录工作流测试。

### 任务 6：多店铺运费模板匹配

**文件：**
- 修改：`src/auto_listing/domain/operations.py`
- 修改：`src/auto_listing/services/operations_workbook_service.py`
- 测试：`tests/unit/test_operations_workbook_service.py`

- [ ] 先写失败测试：相同款式在店铺 A/B 能匹配不同模板，并支持 `*` 通用回退。
- [ ] 使解析器兼容现有两列工作簿，新格式增加“店铺ID”且精确店铺优先。
- [ ] 不覆盖用户当前 `config/operations.xlsx`，仅修改解析和校验代码。
- [ ] 运行运营工作簿测试。

### 任务 7：正式前端店铺管理与任务选择

**文件：**
- 新增：`frontend/src/pages/Shops.js`
- 修改：`frontend/src/pages/NewTask.js`
- 修改：`frontend/src/pages/TaskDetail.js`
- 修改：`frontend/src/api/client.js`
- 修改：`frontend/src/router.js`
- 修改：`frontend/src/components/AppSidebar.js`
- 修改：`frontend/src/main.js`
- 测试：`tests/unit/test_frontend_create_task_contract.py`
- 新增测试：`tests/unit/test_frontend_shop_contract.py`

- [ ] 先写失败合同测试：店铺页、API、路由和侧边栏存在，新任务必须选店并上传 `shop_id`。
- [ ] 实现店铺列表、长效令牌导入、手动刷新和状态展示。
- [ ] 在新任务页加必选 `el-select`，在任务详情展示已绑定店铺。
- [ ] 运行前端合同测试和 `npm run build`。

### 任务 8：综合验证与 Git 提交

**文件：**
- 验证：`tests/unit/`
- 验证：`frontend/dist/`

- [ ] 运行所有相关后端测试，再运行完整 pytest。
- [ ] 执行前端生产构建。
- [ ] 使用两个模拟店铺验证同时任务不串 Token 和运费模板。
- [ ] 确认 Git diff 中不包含用户已有工作簿、WAL 和输入目录改动。
- [ ] 只暂存本次文件并创建一个语义清晰的 Git 提交。
