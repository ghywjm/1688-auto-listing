# Session AI 助手实施计划

> 执行方式：在当前会话内按任务顺序实施，使用测试先行和小步提交；不使用子代理，不改变当前 UI 设计。

**目标：** 将创建页右侧现有聊天框接入真实、持久、可执行的 Session AI 助手，支持草稿完善、创建任务、状态查询、能力刷新/重试/恢复和停止任务。

**架构：** 领域层新增受控意图和持久化助手动作；应用层用事实快照和白名单命令服务隔离模型与业务执行；Web 层只做请求转换；前端复用现有 DOM/CSS，将静态消息换成真实 Session 消息。所有任务操作复用现有 Commit、Scheduler、Capability 和 Stop 服务。

**技术栈：** Python 3.12、FastAPI、Pydantic v2、SQLite、LangChain OpenAI 兼容模型、原生 HTML/CSS/JavaScript、Vue 外层路由、Pytest、Vite。

---

### 任务 1：助手领域模型与 SQLite 动作仓储

**文件：**

- 新建：`src/auto_listing/domain/assistant.py`
- 修改：`src/auto_listing/application/ports.py`
- 修改：`src/auto_listing/storage/sqlite_agent_session_repository.py`
- 测试：`tests/unit/test_agent_session_repository.py`

- [ ] **步骤 1：写入失败测试**

覆盖：动作持久化、按 Session 查询、`PENDING -> EXECUTING` 条件抢占、重复确认返回既有终态、过期动作不可抢占。

```python
def test_assistant_action_claim_is_atomic_and_idempotent(tmp_path):
    repo = SQLiteAgentSessionRepository(tmp_path / "sessions.sqlite3")
    repo.save(AgentSession(session_id="SESSION-1"))
    action = AssistantAction(
        action_id="ACTION-1",
        session_id="SESSION-1",
        intent=AssistantIntent.CREATE_TASK,
        idempotency_key="SESSION-1:create:0",
        session_revision=0,
        expires_at=datetime.now(UTC) + timedelta(minutes=10),
    )
    repo.save_assistant_action(action)
    assert repo.claim_assistant_action("ACTION-1").status is AssistantActionStatus.EXECUTING
    assert repo.claim_assistant_action("ACTION-1").status is AssistantActionStatus.EXECUTING
```

- [ ] **步骤 2：运行测试确认失败**

```bash
.venv/bin/pytest -q tests/unit/test_agent_session_repository.py -k assistant_action
```

预期：因 `AssistantAction` 和仓储方法不存在而失败。

- [ ] **步骤 3：实现领域模型与仓储协议**

`assistant.py` 定义：

```python
class AssistantIntent(StrEnum):
    QUERY_INPUT_STATUS = "QUERY_INPUT_STATUS"
    UPDATE_DRAFT = "UPDATE_DRAFT"
    CREATE_TASK = "CREATE_TASK"
    QUERY_TASK_STATUS = "QUERY_TASK_STATUS"
    QUERY_CAPABILITY_RESULT = "QUERY_CAPABILITY_RESULT"
    REFRESH_CAPABILITY = "REFRESH_CAPABILITY"
    RETRY_CAPABILITY = "RETRY_CAPABILITY"
    RESUME_CAPABILITY = "RESUME_CAPABILITY"
    STOP_TASK = "STOP_TASK"
    EXPLAIN_ERROR = "EXPLAIN_ERROR"
    GENERAL_GUIDANCE = "GENERAL_GUIDANCE"

class AssistantActionStatus(StrEnum):
    PENDING = "PENDING"
    EXECUTING = "EXECUTING"
    EXECUTED = "EXECUTED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"
    REJECTED = "REJECTED"
```

新增 `AssistantAction`、`AssistantTurnIntent`、`AssistantTurnResult`。仓储表保存设计文档规定的所有字段，并用：

```sql
UPDATE agent_assistant_actions
SET status = 'EXECUTING', resolved_at = ?
WHERE action_id = ? AND status = 'PENDING' AND expires_at > ?
```

实现原子抢占。

- [ ] **步骤 4：运行测试并提交**

```bash
.venv/bin/pytest -q tests/unit/test_agent_session_repository.py
git add src/auto_listing/domain/assistant.py src/auto_listing/application/ports.py src/auto_listing/storage/sqlite_agent_session_repository.py tests/unit/test_agent_session_repository.py
git commit -m "feat: persist session assistant actions"
```

### 任务 2：草稿更新与消息读取 API

**文件：**

- 修改：`src/auto_listing/web/agent_routes.py`
- 测试：`tests/unit/test_agent_routes.py`

- [ ] **步骤 1：写入失败测试**

验证草稿 CAS、字段规范化、Commit 后禁止修改、消息稳定排序和 Session 不存在时返回 404。

```python
def test_patch_draft_uses_revision_and_rejects_committed_session(client):
    created = client.post("/api/v2/agent/sessions", json={"session_id": "SESSION-DRAFT"})
    revision = client.get("/api/v2/agent/sessions/SESSION-DRAFT").json()["revision"]
    patched = client.patch("/api/v2/agent/sessions/SESSION-DRAFT/draft", json={
        "revision": revision,
        "product_name": "贝雷帽",
        "category_intent": "成人帽",
        "sku_colors": ["黑色", "米色", "黑色"],
    })
    assert patched.json()["product_context"]["sku_colors"] == ["黑色", "米色"]
```

- [ ] **步骤 2：运行测试确认失败**

```bash
.venv/bin/pytest -q tests/unit/test_agent_routes.py -k 'draft or messages'
```

- [ ] **步骤 3：实现请求模型和端点**

增加：

```python
class UpdateSessionDraftRequest(BaseModel):
    revision: int = Field(ge=0)
    product_name: str | None = None
    category_intent: str | None = None
    sku_colors: list[str] | None = None
    publish_policy: PublishPolicy | None = None
    album_name: str | None = None
    instruction: str | None = None
```

实现 `PATCH /sessions/{session_id}/draft` 和 `GET /sessions/{session_id}/messages`。保存时使用现有 Repository CAS；Commit 后返回 409；更新写入 `SESSION_DRAFT_UPDATED` 事件。

- [ ] **步骤 4：运行测试并提交**

```bash
.venv/bin/pytest -q tests/unit/test_agent_routes.py
git add src/auto_listing/web/agent_routes.py tests/unit/test_agent_routes.py
git commit -m "feat: expose session draft and message APIs"
```

### 任务 3：助手事实快照和确定性回复

**文件：**

- 新建：`src/auto_listing/services/assistant_context_service.py`
- 新建：`src/auto_listing/services/session_assistant_service.py`
- 测试：`tests/unit/test_session_assistant_service.py`

- [ ] **步骤 1：写入失败测试**

覆盖输入缺口、素材计数、三路能力状态、最近错误、允许动作、模型不可用时的中文模板。

```python
def test_query_input_status_does_not_need_model(session_repo, asset_store):
    service = SessionAssistantService(
        session_repo=session_repo,
        asset_store=asset_store,
        intent_parser=FailingIntentParser(),
    )
    result = service.handle_turn("SESSION-1", "还缺什么？")
    assert result.intent is AssistantIntent.QUERY_INPUT_STATUS
    assert "主图" in result.message.content
    assert result.action is None
```

- [ ] **步骤 2：运行测试确认失败**

```bash
.venv/bin/pytest -q tests/unit/test_session_assistant_service.py
```

- [ ] **步骤 3：实现事实快照和服务骨架**

`AssistantContextService` 只读取：Session、素材槽位、最新 Agent Run、Capability 摘要、最近事件、待处理 Interaction 和最近消息。它返回裁剪后的 `AssistantContextSnapshot`。

`SessionAssistantService` 先用确定性短语识别常见查询与确认，再调用可注入的 `AssistantIntentParser`。查询动作由模板回答；有副作用动作生成 `AssistantAction(PENDING)`，不立即执行。

- [ ] **步骤 4：运行测试并提交**

```bash
.venv/bin/pytest -q tests/unit/test_session_assistant_service.py
git add src/auto_listing/services/assistant_context_service.py src/auto_listing/services/session_assistant_service.py tests/unit/test_session_assistant_service.py
git commit -m "feat: build grounded session assistant turns"
```

### 任务 4：模型意图解析与统一降级

**文件：**

- 新建：`src/auto_listing/services/assistant_intent_parser.py`
- 修改：`src/auto_listing/config/model_config.py`
- 修改：`src/auto_listing/config_old.py`
- 修改：`src/auto_listing/app.py`
- 修改：`.env.example`
- 测试：`tests/unit/test_assistant_intent_parser.py`
- 测试：`tests/unit/test_ai_provider_config.py`

- [ ] **步骤 1：写入失败测试**

验证只接受受控枚举、能力名称只接受 `title/attributes/images`、未知工具降级、不向提示词写入密钥，并验证主模型失败时调用统一备用模型。

```python
def test_parser_rejects_unknown_tool_and_falls_back_to_guidance():
    parser = AssistantIntentParser(model=FakeModel({"intent": "RUN_SQL"}))
    result = parser.parse("执行 SQL", AssistantContextSnapshot(session_id="SESSION-1"))
    assert result.intent is AssistantIntent.GENERAL_GUIDANCE
    assert result.arguments == {}
```

- [ ] **步骤 2：运行测试确认失败**

```bash
.venv/bin/pytest -q tests/unit/test_assistant_intent_parser.py tests/unit/test_ai_provider_config.py
```

- [ ] **步骤 3：实现模型适配器**

新增模型配置：

```dotenv
ASSISTANT_MODEL=qwen3.6-plus
ASSISTANT_TEMPERATURE=0.2
```

解析器使用 `ChatOpenAI.with_structured_output(AssistantTurnIntent)`，并复用 `invoke_model_with_fallback`、统一超时和指数退避。提示词明确模型不具有执行权，只能输出受控意图和参数。

- [ ] **步骤 4：运行测试并提交**

```bash
.venv/bin/pytest -q tests/unit/test_assistant_intent_parser.py tests/unit/test_ai_provider_config.py tests/unit/test_model_retry_service.py
git add src/auto_listing/services/assistant_intent_parser.py src/auto_listing/config/model_config.py src/auto_listing/config_old.py src/auto_listing/app.py .env.example tests/unit/test_assistant_intent_parser.py tests/unit/test_ai_provider_config.py
git commit -m "feat: parse assistant intents with model fallback"
```

### 任务 5：统一 Session 命令执行器

**文件：**

- 新建：`src/auto_listing/services/agent_session_command_service.py`
- 修改：`src/auto_listing/web/agent_routes.py`
- 修改：`src/auto_listing/services/session_assistant_service.py`
- 测试：`tests/unit/test_agent_session_command_service.py`
- 测试：`tests/unit/test_agent_routes.py`

- [ ] **步骤 1：写入失败测试**

覆盖聊天创建与按钮创建复用同一 Commit、重复确认不重复创建 Task/Run、revision 漂移拒绝、`available_actions` 不匹配拒绝、resume 保留原 `peer_task_id`、stop 使用任务 revision。

```python
@pytest.mark.asyncio
async def test_confirm_create_is_idempotent(command_service, action_repo):
    first = await command_service.confirm("ACTION-CREATE")
    second = await command_service.confirm("ACTION-CREATE")
    assert first.task_id == second.task_id
    assert command_service.commit_calls == 1
    assert command_service.schedule_calls == 1
```

- [ ] **步骤 2：运行测试确认失败**

```bash
.venv/bin/pytest -q tests/unit/test_agent_session_command_service.py tests/unit/test_agent_routes.py -k 'capability or assistant or command'
```

- [ ] **步骤 3：提取并实现共享命令服务**

命令服务提供：

```python
async def create_task(session_id, *, album_name, expected_revision) -> CommandResult
def refresh_capability(session_id, capability) -> CommandResult
async def resume_capability(session_id, capability, *, peer_task_id) -> CommandResult
def retry_capability(session_id, capability) -> CommandResult
def stop_task(session_id, *, expected_task_revision) -> CommandResult
async def confirm_assistant_action(action_id) -> CommandResult
```

现有按钮 API 和助手确认 API 同时调用该服务，删除路由中的重复业务执行代码。动作先原子抢占，再重新校验 revision 和 `available_actions`，最后写入 `EXECUTED` 或 `REJECTED`。

- [ ] **步骤 4：运行测试并提交**

```bash
.venv/bin/pytest -q tests/unit/test_agent_session_command_service.py tests/unit/test_agent_routes.py tests/unit/test_task_stop_service.py
git add src/auto_listing/services/agent_session_command_service.py src/auto_listing/services/session_assistant_service.py src/auto_listing/web/agent_routes.py tests/unit/test_agent_session_command_service.py tests/unit/test_agent_routes.py
git commit -m "feat: execute confirmed assistant commands safely"
```

### 任务 6：助手 Web API 与应用装配

**文件：**

- 修改：`src/auto_listing/web/agent_routes.py`
- 修改：`src/auto_listing/web/server.py`
- 修改：`src/auto_listing/app.py`
- 测试：`tests/unit/test_agent_assistant_routes.py`
- 测试：`tests/unit/test_app_ai_workflow.py`

- [ ] **步骤 1：写入失败测试**

验证 turn、confirm、cancel 三类端点，确认响应过滤敏感数据，助手服务缺失时返回 503，模型降级时仍返回 200。

```python
def test_assistant_turn_persists_user_and_assistant_messages(client):
    response = client.post(
        "/api/v2/agent/sessions/SESSION-1/assistant/turns",
        json={"content": "现在跑到哪里了？"},
    )
    assert response.status_code == 200
    assert response.json()["assistant_message"]["role"] == "assistant"
    assert len(client.get("/api/v2/agent/sessions/SESSION-1/messages").json()) == 2
```

- [ ] **步骤 2：运行测试确认失败**

```bash
.venv/bin/pytest -q tests/unit/test_agent_assistant_routes.py tests/unit/test_app_ai_workflow.py
```

- [ ] **步骤 3：实现端点与装配**

增加设计文档中的三类助手端点；`create_app` 注入 `session_assistant_service` 和 `agent_session_command_service`；`run_server` 使用现有 Session Repository、Asset Store、Scheduler、TaskCommitService、TaskStopService、AI workflow 和模型配置组装服务。

- [ ] **步骤 4：运行测试并提交**

```bash
.venv/bin/pytest -q tests/unit/test_agent_assistant_routes.py tests/unit/test_app_ai_workflow.py tests/unit/test_agent_routes.py
git add src/auto_listing/web/agent_routes.py src/auto_listing/web/server.py src/auto_listing/app.py tests/unit/test_agent_assistant_routes.py tests/unit/test_app_ai_workflow.py
git commit -m "feat: expose session assistant API"
```

### 任务 7：接入现有创建页聊天框

**文件：**

- 修改：`frontend/public/sample-api.js`
- 修改：`frontend/public/sample.html`
- 测试：`tests/unit/test_frontend_create_task_contract.py`
- 新建：`tests/frontend/session-assistant.test.mjs`

- [ ] **步骤 1：写入失败测试**

验证 UI 结构与 CSS 标识不变化、静态示例消息消失、草稿 Session 延迟创建、素材即时上传、消息恢复、确认动作和原按钮共用创建控制器。

```python
def test_assistant_uses_existing_panel_without_workbench_ui_changes():
    assert 'class="side-panel assistant-panel"' in PAGE
    assert 'id="assistant-messages"' in PAGE
    assert "这是界面样本" not in PAGE
    assert "SampleAPI.sendAssistantTurn" in PAGE
    assert "SampleAPI.confirmAssistantAction" in PAGE
```

- [ ] **步骤 2：运行测试确认失败**

```bash
.venv/bin/pytest -q tests/unit/test_frontend_create_task_contract.py
node --test tests/frontend/session-assistant.test.mjs
```

- [ ] **步骤 3：实现 API 桥和页面控制器**

`sample-api.js` 增加 `patchSessionDraft`、`getMessages`、`sendAssistantTurn`、`confirmAssistantAction` 和 `cancelAssistantAction`。

`sample.html` 保留现有 DOM/CSS；新增：

```javascript
async function ensureDraftSession() { /* 复用缓存 ID 或创建草稿 Session */ }
async function syncDraftSession() { /* 使用 revision PATCH 左侧表单 */ }
async function uploadSelectedAsset(slot, file) { /* 选择后立即上传并记录 asset_id */ }
async function restoreAssistantSession() { /* 恢复 Session、素材和消息 */ }
async function sendAssistantTurn(content) { /* 渲染真实消息与待确认动作 */ }
```

原 `createTask()` 改为复用 `ensureDraftSession()` 和服务端已有素材，不重复创建 Session 或重复上传。聊天确认创建成功后沿用现有 `detail-link`/路由跳转。

- [ ] **步骤 4：运行前端测试和构建并提交**

```bash
.venv/bin/pytest -q tests/unit/test_frontend_create_task_contract.py tests/unit/test_frontend_production_contract.py tests/unit/test_frontend_workspace_ui_contract.py
node --test tests/frontend/session-assistant.test.mjs
cd frontend && npm run build
git add frontend/public/sample-api.js frontend/public/sample.html tests/unit/test_frontend_create_task_contract.py tests/frontend/session-assistant.test.mjs
git commit -m "feat: connect existing assistant panel to sessions"
```

### 任务 8：完整回归、真实本地验收与文档

**文件：**

- 修改：`README.md`
- 修改：`frontend/API.md`
- 修改：`docs/ai-workflows.md`
- 修改：`docs/migration-v2.md`

- [ ] **步骤 1：增加生产路径契约**

在 `tests/unit/test_production_path_convergence.py` 中断言助手只调用 Agent Session API，旧 `/api/jobs/*`、旧属性路由和旧 full-pipeline 不得重新注册。

- [ ] **步骤 2：运行后端完整测试与静态检查**

```bash
.venv/bin/python -m compileall -q src
.venv/bin/pytest -q
.venv/bin/ruff check src tests
git diff --check
```

- [ ] **步骤 3：运行前端完整构建**

```bash
cd frontend
npm run build
```

- [ ] **步骤 4：本地真实 UI 验收**

在不改变页面视觉结构的前提下验证：

1. 输入商品事实并发送消息后创建草稿 Session；
2. 上传主图和 SKU 图后刷新页面，素材摘要与消息恢复；
3. 对话创建任务只生成一个 Task 和一个 Run；
4. 状态查询与 Capability API 一致；
5. 对不可恢复能力不显示可执行确认；
6. 模型不可用时模板回复仍可查询状态；
7. 聊天消息增多时面板高度固定、内部滚动；
8. 工作台、任务列表和运营配置没有 UI 变化。

- [ ] **步骤 5：更新文档并提交**

```bash
git add README.md frontend/API.md docs/ai-workflows.md docs/migration-v2.md tests/unit/test_production_path_convergence.py
git commit -m "docs: document session assistant workflow"
```

- [ ] **步骤 6：记录验收证据**

报告最终测试数量、前端构建结果、草稿 Session ID、Task ID、Run ID、动作 ID、重复确认结果和模型降级结果。不得使用模拟结果代替真实 UI/API 验收。
