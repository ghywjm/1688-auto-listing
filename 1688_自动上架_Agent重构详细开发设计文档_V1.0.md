# 1688 自动上架 Agent 重构详细开发设计文档 V1.0

> 文档定位：现有 `1688-auto-listing` 项目的演进式 Agent 重构实施设计。  
> 目标读者：负责实际改造的 Claude Code / Python 工程师 / 项目维护者。  
> 基线原则：**在当前已跑通的自动上架源码上重构，不新建另一套平行上架系统，不重写已经验证的确定性平台协议。**

---

## 0. 文档状态与决策结论

### 0.1 当前分析基线

本设计基于以下事实源交叉形成：

1. 当前完整 `1688-auto-listing` 源码；
2. 当前 Git 历史、reflog、revert/stash 线索；
3. 已真实成功发布的任务 Artifact，特别是 `BLST-004020`；
4. 已完整拆解的标题工作流脚本、提示词、质检与循环逻辑；
5. 已完整拆解的属性百炼工作流，包括同行清洗、固定策略、基础属性、多级动态 Schema、完整刷新与循环收敛；
6. `Agent工程技术体系与实现参考手册` 中关于 LangChain / LangGraph / State / Runtime Context / Checkpoint / Interrupt / Subgraph / Tool 的工程边界。

当前上传源码快照的基本规模：

- `src/**/*.py`：105 个 Python 文件，约 18,595 行；
- `tests/test_*.py`：86 个测试文件，约 16,516 行；
- 当前主分支快照：`codex/v2-auto-publish`，分析时 HEAD 为 `139fb7a`；
- 当前工作树并非 clean，包含运行数据库、`operations.xlsx`、输入目录等本地变化，因此**不能以 git clean 与否判断业务基线是否有效**。

### 0.2 真值优先级

当 README、旧测试、旧设计文档、Git 标题和当前实现发生冲突时，采用以下优先级：

```text
真实成功发布 Artifact
    > 当前生效源码行为
    > Git diff / reflog 对行为演进的解释
    > 当前有效测试
    > README / 历史设计文档
    > 已 revert / reset / stash 的历史实验
```

这是本次重构最重要的原则之一。项目已经存在“旧测试/README 与真实成功行为不一致”“业务 diff 混入看似无关 commit”的历史，不能机械按文档恢复旧规则。

### 0.3 本次重构的最终产品定位

目标不是：

```text
给原来的固定表单加一个聊天框
```

而是：

```text
用户通过 Chat / Form / API 给出上架目标
        ↓
Listing Agent 理解目标、补齐可自动获取的信息、处理不确定性
        ↓
TitleSubgraph / AttributeSubgraph / ImageCapability
        ↓
ProductDraft
        ↓
现有确定性 Execution Plane
Schema / Operations / SKU / Pricing / Payload / Validation / Publish
        ↓
1688
```

产品层面可理解为：**一个总上架 Agent + 两个专业子 Agent（标题、属性）**。  
工程层面正式实现为：

- `ListingAgentGraph`
- `TitleSubgraph`
- `AttributeSubgraph`
- 一组确定性 Domain Services / Ports / Adapters

不采用三个彼此自治、各自拥有 Planner/Memory/会话的 Multi-Agent 系统。

---

# 1. 当前系统：哪些必须继承，哪些需要替换

## 1.1 当前真实主链

当前系统核心链路为：

```text
NewTask / workflow.json / Input Snapshot
        ↓
ListingTask
        ↓
WorkflowProgressCoordinator
        ├─ 百炼 Title
        ├─ Coze Image
        └─ 百炼 Attribute
        ↓
WorkflowProgressService
        ↓
DraftAssemblyWorkflow
        ↓
ProductDraft
        ↓
PayloadWorkflow
        ↓
PublishPayload
        ↓
PublishWorkflow
        ↓
1688
```

当前系统高度自动化，但“下一步做什么”主要由固定状态与固定三路工作流决定，属于：

> Deterministic Workflow Orchestrator + AI Steps

本次目标是将上层控制方式演进为：

> Agent Control Plane + Deterministic Listing Execution Plane

## 1.2 强保留的现有资产

以下能力原则上不重写：

### 领域和状态

- `domain/task.py::ListingTask`
- `domain/task.py::TaskState`
- `TASK_TRANSITIONS`
- revision / CAS 语义
- `TaskInputSnapshot` 的不可变输入思想
- `domain/draft.py::ProductDraft`

### 1688 / 商品事实 / Schema

- `Alibaba1688Client`
- `JushuitanClient`
- `CategoryService`
- `SchemaService`
- `CustomizationService`
- 现有官方 Schema 解析/规范化基础能力

### 运营与发布执行

- `OperationsWorkbookService`
- 买家保障选择规则
- `AlibabaListingMapper` / `build_publish_payload`
- `PayloadValidationService`
- `PayloadWorkflow`
- `PublishWorkflow`
- 相册上传、视频 attach、智能详情降级等现有成熟能力

### 持久化与证据

- `SQLiteTaskRepository`
- `ArtifactStore`
- `DraftStore`
- 远程提交前写 intent 的安全思想
- 任务结果、Schema、Payload、发布回执的 Artifact 证据链

## 1.3 需要重构或退出主链的能力

- 百炼标题主链；
- `title_service.parse_title_candidates()` 作为正式业务 Gate；
- 百炼属性 `AttributeAiWorkflow`；
- 固定“三个远程工作流必须同时完成”的 `WorkflowProgressService` 主路径；
- `WorkflowProgressCoordinator` 中的业务脑 `if/elif`；
- `DirectoryAiWorkflow` 的“标题/图片/属性三路固定合同”主路径；
- 百炼平台产生的 Object/String wrapper 兼容代码；
- 属性 V1 与 V2 并存的 legacy 主路径；
- 三套重复 Dynamic Schema 业务推理。

## 1.4 暂不重构

图片链暂时保持当前 Coze 方案：

- Coze 图片 workflow 仍是外部 Capability；
- `ImageGroups` 继续作为 canonical 图片结果；
- 图片审核/优化工作流可继续存在；
- 不在本阶段重写图片生成逻辑。

---

# 2. 不可协商的业务与平台 Contract

以下规则必须作为 `NON-NEGOTIABLE CONTRACTS` 写入代码测试和 Claude 开发约束，不能因“架构更优雅”自行改变。

## 2.1 类目与数据源

1. 用户/开始节点明确提供的目标类目是 Business Truth；
2. 同行类目只作为证据质量信号，不覆盖用户明确类目；
3. 聚水潭是自有商品 / SKU 事实的主要来源；
4. 同行数据 + LLM 属于软证据，不得覆盖真实 SKU 事实；
5. 最新 1688 Schema 是合法性与编码边界，不是商品事实来源。

## 2.2 销售属性与真实 SKU

1. 销售属性优先来自聚水潭真实 SKU；
2. 不允许同行/LLM 凭空制造不存在的 SKU 维度；
3. 多 SKU 图片必须通过稳定 binding key / sku_code 显式绑定，禁止按数组位置猜；
4. 同一个支持图片的销售属性值不能被多个 SKU 绑定成不同图片；
5. 自定义销售属性值使用稳定负 ID，并在 `saleProp`、`skuTable`、`officialLogistics` 等所有引用处一致复用。

## 2.3 数量报价特殊兼容协议

这是高风险核心协议，不能恢复为“官方文档上的简单互斥”。

真实业务目标：按产品数量报价（三档价）。

当前已验证平台兼容流程：

```text
QUANTITY baseline
quotationType=2 + priceRange
        ↓
SPECIFICATION bootstrap
quotationType=1 + skuTable
SKU price 可用第一档数量价作为 Schema bootstrap 占位
        ↓
QUANTITY convergence
quotationType=2 + priceRange
        ↓
最终发布 Payload
quotationType=2 + priceRange + skuTable + totalSales
```

中间规格报价的占位价：

- 只是为了让 Schema/前端 SKU 结构初始化；
- 不是最终商品事实；
- 不能污染真实 SKU price/cost。

真实成功任务 `BLST-004020` 已验证：

- `quotationType = 2`
- 三档价格：1 → 3.03，500 → 2.94，2000 → 2.86
- 6 行 `skuTable`
- `totalSales = 6000`
- 最终 `offerStatus = PUBLISHED`
- `itemId = 1076150903224`

旧 README/旧测试中“数量报价不得有 skuTable”的契约属于历史设计，不能作为新系统验收真值。

## 2.4 SKU 物流

- `officialLogistics` 采用 SKU 维度；
- 每个 SKU 的重量、长、宽、高需保持合法；
- 商品级重量/体积也按现有聚合逻辑处理；
- 不得由 LLM 猜测缺失物流数值。

## 2.5 买家保障

- 已 OPEN 的独立/多选服务可按当前规则自动选择；
- 单选/阶梯履约承诺：只有一个 OPEN 时可自动选；
- 多个 OPEN 时必须由配置或用户明确选择；
- Agent 不得自行承诺 24h/48h/72h 等履约能力。

## 2.6 发布安全

- Agent 绝不直接调用真实商品发布 API；
- 所有正式写操作必须通过 `PublishWorkflow`；
- 远程发布前持久化 publish intent；
- 明确平台拒绝 → `PUBLISH_REJECTED`；
- 结果不确定 → `PUBLISH_UNKNOWN`；
- `PUBLISH_UNKNOWN` 严禁自动重发；
- 服务重启 reconcile 不能再次发真实写请求；
- 发布成功后的 attach/bind 为幂等非致命后处理。

## 2.7 标题业务真值

当前真实 Artifact 已暴露严重漏洞：百炼返回“候选池质量 fail / 不可进入发布链 / 暂无合格标题”，旧 `TitleResult` 却把“暂无合格标题”作为候选，最终真实发布。

新系统必须保证：

```text
远程/模型执行完成 != 标题业务成功
```

`publishable=false` 时任何文本都不能自动进入 `ProductDraft.selected_title`。

---

# 3. 目标分层架构

## 3.1 总体架构

```text
┌──────────────────────────────────────────────┐
│ Interaction Layer                            │
│ Chat / Advanced Form / External API          │
└───────────────────────┬──────────────────────┘
                        ▼
┌──────────────────────────────────────────────┐
│ Agent Session Layer                          │
│ AgentSession / Messages / PendingInteraction │
│ ProductContext / ListingGoal                 │
└───────────────────────┬──────────────────────┘
                        ▼
┌──────────────────────────────────────────────┐
│ ListingAgentGraph                            │
│ Goal / Requirements / HITL / Capability Plan │
└──────────┬────────────────┬──────────────────┘
           ▼                ▼
     TitleSubgraph     AttributeSubgraph      ImageCapability
           │                │                     │
           │                │                     └─ Coze
           │                └─ external browser / JST / Schema
           └─ external browser / SYCM / LLM / rules
                        │
                        ▼
                  ProductDraft
                        │
┌───────────────────────▼──────────────────────┐
│ Deterministic Execution Plane               │
│ ListingTask / Operations / Payload / Publish │
└───────────────────────┬──────────────────────┘
                        ▼
                       1688
```

## 3.2 LangChain / LangGraph 的职责

### LangChain

只承担组件层：

- ChatModel；
- PromptTemplate；
- Structured Output；
- parser / runnable；
- 必要的 model callbacks / tracing。

### LangGraph

只承担运行时与显式状态流程：

- State；
- conditional edge；
- cycle；
- Subgraph；
- Checkpoint；
- Interrupt / Resume；
- 并行能力 fan-out / join；
- durable execution。

### 不做

- 不把所有现有 Service 包成 model-visible Tools；
- 不做一个 50 Tools 的自由 ReAct；
- 不让 LLM 直接生成 PublishPayload；
- 不让 Checkpoint 代替数据库业务真值或外部副作用幂等。

---

# 4. 核心领域模型

## 4.1 AgentSession

`AgentSession` 表示一次持续的用户工作会话，是可变状态；它不是 `ListingTask`。

建议字段：

```python
class AgentSession(BaseModel):
    session_id: str
    status: AgentSessionStatus
    revision: int
    goal: ListingGoal | None
    product_context: ProductContext
    active_task_id: str | None
    last_error: str | None
    created_at: datetime
    updated_at: datetime
```

建议状态：

```text
ACTIVE
WAITING_FOR_USER
WAITING_EXTERNAL
EXECUTING
REVIEW_REQUIRED
COMPLETED
CANCELLED
ERROR
```

Session 状态只表达用户/业务层粗粒度状态，不复制 Title iteration、Schema round 等 Graph 内部状态。

## 4.2 ListingGoal

只描述用户要做什么，不承载商品事实。

```python
class ListingAction(StrEnum):
    CREATE_LISTING
    CHECK_STATUS
    REGENERATE_TITLE
    REGENERATE_ATTRIBUTES
    MODIFY_DRAFT
    REVIEW_DRAFT
    PUBLISH
    RESUME
    CANCEL

class PublishPolicy(StrEnum):
    AUTO
    CONFIRM_BEFORE_PUBLISH
    DRAFT_ONLY
```

建议：

```python
class ListingGoal(BaseModel):
    action: ListingAction
    scope: str
    publish_policy: PublishPolicy
    target_task_id: str | None
    instruction: str
```

## 4.3 ProductContext

表示“我们已经确认知道什么”和“用户想怎么做”，不是最终发布表单。

建议包含：

```text
product_name
product_code
category_intent
category_id
current_title
brand_name
pricing_intent
media_refs
listing_preferences
provenance
```

必须保留 provenance。最小方案：

```python
provenance: dict[str, EvidenceRef]
```

证据来源至少区分：

```text
USER_CONFIRMED
SYSTEM_OF_RECORD
DETERMINISTIC_DERIVATION
LLM_INFERENCE
PEER_EVIDENCE
```

不同字段可以有不同 source priority，但用户明确输入和系统事实不能被同行软证据覆盖。

## 4.4 ListingExecutionInput

表示 Agent 已收集完必要信息、准备 Commit 时的稳定业务输入。

包含：

- product_name；
- product_code；
- category_intent；
- pricing_intent；
- publish_policy；
- current_title；
- brand_name；
- image_policy / image instruction；
- 用户已确认的业务偏好。

不包含：

- LLM temperature；
- model id；
- prompt 文本；
- top_p；
- 浏览器 service URL；
- API key。

这些是 Runtime/Settings，不是商品执行事实。

## 4.5 TaskInputSnapshotV2

V1 保留用于历史任务；Agent 新任务使用 V2。

```python
class TaskInputSnapshotV2(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: Literal[2] = 2
    task_id: str
    album_name: str | None
    execution_input: ListingExecutionInput
    files: list[TaskInputFile]
    snapshot_sha256: str
```

Snapshot SHA 的计算继续采用稳定排序 + canonical JSON + SHA-256。

## 4.6 PendingInteraction

不要只叫 PendingDecision，因为等待用户可能是验证码动作。

```text
MISSING_INFORMATION
SELECTION
CONFIRMATION
HUMAN_ACTION
RISK_REVIEW
```

建议字段：

```text
interaction_id
session_id
type
status
reason_code
message
options
answer
created_at
resolved_at
```

## 4.7 CapabilityOutcome

统一 Title / Attribute / Image 的外层运行语义：

```text
execution_status:
  COMPLETED
  WAITING_USER
  WAITING_EXTERNAL
  FAILED

business_status:
  SUCCESS
  PARTIAL
  NEEDS_INPUT
  FAILED
  SKIPPED
```

外层字段：

```text
capability
execution_status
business_status
publishable
retryable
error_code
message
artifact_ref
```

禁止只用 `success: bool` 混合执行和业务成功。

---

# 5. AgentSession 与 ListingTask 的边界

## 5.1 为什么必须分开

聊天阶段用户可以反复修改：

- 商品名；
- 类目；
- 报价意图；
- 图片；
- 是否发布；
- 标题是否重做。

当前 `TaskInputSnapshot` 是 frozen，正式任务又有 revision / remote intent / publish safety，因此不能在第一条聊天消息时就创建不可变 Task。

## 5.2 正式 Commit Point

定义：

```text
commit_session_to_task()
```

流程：

```text
AgentSession / ProductContext
        ↓
resolve_requirements
        ↓
READY_TO_COMMIT
        ↓
写 task commit intent
        ↓
生成 ListingExecutionInput
        ↓
物化正式 inputs/{task_id}
        ↓
TaskInputSnapshotV2
        ↓
ListingTask CREATED
        ↓
CONTEXT_READY
        ↓
关联 agent_session_tasks
        ↓
commit intent COMPLETED
```

Session 在 Commit 前 mutable；Task 在 Commit 后进入现有 durable execution 语义。

## 5.3 1:N 关系

数据库允许：

```text
AgentSession 1 ─── N ListingTask
```

V1 Runtime 业务限制：一个 Session 同一时间最多一个 active Task。

不要第一版实现批量并发上架。

---

# 6. 持久化设计

## 6.1 数据库边界

推荐三个独立 SQLite 文件：

```text
现有 ListingTask DB
  output/.state/tasks.sqlite3

新增 Agent Session DB
  output/.state/agent_sessions.sqlite3

新增 LangGraph Checkpoint DB
  output/.state/langgraph_checkpoints.sqlite3
```

原因：

- ListingTask DB 是业务状态真值；
- AgentSession DB 是会话/用户交互真值；
- Checkpoint DB 是 Graph durable execution snapshot；
- 三者更新频率、生命周期、schema/version 和敏感程度不同。

不得把 Checkpoint 当 AgentSession DB。

## 6.2 Agent Session DB 表

建议：

### `agent_sessions`

```text
session_id PK
status
revision
goal_json
product_context_json
active_task_id
last_error
created_at
updated_at
```

使用 revision/CAS；不要最后写入 wins。

### `agent_messages`

```text
message_id PK
session_id
role
content
created_at
```

聊天记录独立追加，不把整段 history 反复写进 session JSON。

### `agent_interactions`

```text
interaction_id PK
session_id
type
status
reason_code
prompt
options_json
answer_json
created_at
resolved_at
```

### `agent_session_tasks`

```text
session_id
task_id
created_at
```

### `agent_task_commit_intents`

用于跨 Session DB / Task DB 的可恢复 Commit。

至少包含：

```text
intent_id
session_id
task_id
execution_input_sha256
status
created_at
completed_at
last_error
```

## 6.3 Checkpoint

V1：`thread_id = session_id`。

Checkpoint 只保存必要 Graph State，不保存：

- 大型 raw schema；
- 全部同行原始产品；
- 大段 prompt；
- 原始浏览器 DOM；
- PublishPayload 全文；
- Secret。

大型证据继续写入 ArtifactStore，Graph State 保存 `artifact_ref`。

## 6.4 第一版不引入长期 LangGraph Store

当前已有：

- AgentSession；
- ArtifactStore；
- ListingTask；
- ProductDraft；
- Checkpoint。

V1 不再增加长期 Memory Store / Vector Memory，避免多份 Source of Truth。

---

# 7. ListingAgentGraph 设计

## 7.1 State

建议：

```python
class ListingAgentState(TypedDict):
    session_id: str
    goal: ListingGoal | None
    product_context: ProductContext | None

    task_id: str | None
    execution_input_ref: str | None

    capability_plan: CapabilityPlan | None

    title_outcome: TitleCapabilityResult | None
    attribute_outcome: AttributeCapabilityResult | None
    image_outcome: ImageCapabilityResult | None

    pending_interaction: PendingInteraction | None
    draft_revision: int | None
    publish_decision: PublishDecision | None

    stop_reason: str | None
    errors: list[AgentError]
    warnings: list[AgentWarning]
```

不复制 `ListingTask.state`；需要时由 `task_id -> TaskRepository.load()` 获取。

## 7.2 Runtime Context / DI

示意：

```python
@dataclass
class ListingAgentRuntime:
    session_repository: AgentSessionRepository
    task_repository: TaskRepository
    task_commit_service: TaskCommitService

    artifact_store: ArtifactStore
    draft_store: DraftStore

    title_capability: TitleCapability
    attribute_capability: AttributeCapability
    image_capability: ImageCapability

    draft_assembly: DraftAssemblyWorkflow
    payload_workflow: PayloadWorkflow
    publish_workflow: PublishWorkflow

    goal_interpreter: GoalInterpreter
    requirement_service: RequirementResolutionService
    settings: AgentSettings
```

主 Graph Runtime 不直接暴露 Peer Browser Client；浏览器 Client 属专业 Subgraph 内部依赖。

## 7.3 主节点

```text
interpret_goal
load_session_context
merge_product_context
resolve_requirements
resolve_information
request_user
commit_task
plan_capabilities
execute_title
execute_attributes
execute_images
join_capabilities
assemble_draft
handle_draft_issue
prepare_payload
publish_decision
publish
reconcile_publish
finalize_session
```

## 7.4 主路由

```text
User input
  ↓
interpret_goal
  ↓
merge_product_context
  ↓
resolve_requirements
  ├─ user_required → interrupt
  ├─ tool_resolvable → resolve_information
  └─ ready → commit_task / execute existing task action

commit_task
  ↓
plan_capabilities
  ↓
fan-out Title / Attribute / Image
  ↓
join_capabilities
  ├─ WAITING_USER → interrupt
  ├─ WAITING_EXTERNAL → scheduler resume later
  ├─ FAILED → failure policy
  └─ SUCCESS → assemble_draft

assemble_draft
  ├─ DraftValidationIssue → HITL / partial draft
  └─ success → PayloadWorkflow.prepare

prepare_payload
  ├─ AssetPending → WAITING_EXTERNAL
  └─ READY_FOR_PUBLISH

publish_decision
  ├─ DRAFT_ONLY → stop ready
  ├─ CONFIRM → interrupt
  └─ AUTO → PublishWorkflow
```

## 7.5 Ask only when system cannot reliably resolve

Requirement Resolver 必须区分：

```text
MISSING_BUT_TOOL_RESOLVABLE
MISSING_AND_USER_REQUIRED
```

例：

- 类目 ID 可通过 CategoryService 解析 → 不问用户；
- 聚水潭 SKU 可自动查 → 不问用户；
- 两个同名商品无法唯一选择 → 问用户；
- 多个履约承诺 → 问用户；
- Browser CAPTCHA → Human Action。

---

# 8. Scheduler 与外部等待

## 8.1 拆分 WorkflowProgressCoordinator

当前 `WorkflowProgressCoordinator` 同时是 Runtime + Business Brain。

目标拆为：

```text
AgentRunScheduler
  = 扫描、锁、唤醒、恢复

ListingAgentGraph
  = 业务下一步决策
```

Scheduler 不应再写：

```python
if task.state == RESULTS_READY:
    assemble()
elif task.state == DRAFT_READY:
    prepare()
```

只负责：

```text
扫描 runnable session
取得 per-session lock
invoke/resume same thread_id
记录 run 级异常
```

## 8.2 外部轮询不得长时间阻塞一个 Node

禁止：

```python
while status != completed:
    sleep(20)
    poll()
```

统一 Tick 模型：

```text
Tick 1: submit → persist external_task_id → WAITING_EXTERNAL
Tick 2: poll once → RUNNING → WAITING_EXTERNAL
Tick N: poll once → COMPLETED → continue
```

## 8.3 WAITING_EXTERNAL 与 WAITING_USER 分开

- `WAITING_EXTERNAL`：Scheduler 自动续跑；
- `WAITING_USER`：LangGraph interrupt，必须用户/人工操作后 resume。

Browser service 的 `waiting_for_human` 必须映射为 `PendingInteraction.HUMAN_ACTION`。

---

# 9. TitleSubgraph 详细设计

## 9.1 目标

将当前外部百炼标题链迁回本项目，但保留已经验证的业务语义：

```text
多源采集
→ 标准化/候选治理
→ 统一关键词规划
→ 规划整理
→ 轻量规则知识上下文
→ 候选标题生成
→ 硬规则 Gate
→ 语义质检
→ 槽位状态合并 / 定向修复
→ 最终业务结果
```

## 9.2 推荐节点

```text
collect_title_evidence
normalize_title_evidence
build_candidate_terms
load_keyword_planning_rules
plan_keywords
normalize_keyword_plan
load_title_writing_rules
initialize_title_loop

[loop]
generate_title_slots
hard_validate_titles
semantic_review_titles
merge_title_round
route_title_round

finalize_title_result
```

## 9.3 外部同行标题服务

`1688_AItitle` 是独立浏览器自动化服务，主项目只通过 HTTP Port 调用。

定义：

```python
class PeerTitleCollectorPort(Protocol):
    def submit(...) -> ExternalTaskRef: ...
    def poll(task_id: str) -> ExternalTaskStatus: ...
    def resume(task_id: str) -> ExternalTaskStatus: ...
    def get_result(task_id: str) -> PeerTitleCollectionResult: ...
```

浏览器 profile、Cookie、代理、DOM、验证码实现全部留在服务内部。

## 9.4 SYCM

标题这一段只使用**上游已选好的最多 3 个查询词**。不在 TitleSubgraph 增加二次“查询词选择模型”。

## 9.5 Keyword Planner

模型职责：

- 确定商品主体；
- 理解 `candidate_terms`；
- 合理拆分真实组合词；
- 合并重复；
- 分类；
- 规划 P0/P1/P2/P3；
- blocked terms。

结构至少包含：

```text
product_anchor
keyword_groups:
  core_keywords
  long_tail_words
  attribute_words
  description_words
  selling_point_words
  marketing_words
  positioning_words
  context_words:
    audience
    season
    scenario
blocked_terms
```

硬约束：

- `candidate_terms` 是候选词主表；
- 不能凭空造词；
- 不能跨词拼接；
- 不做无来源同义改写；
- 输出词必须是候选完整文本或合法连续片段；
- 唯一 P0；
- P0 位于 core keywords。

使用 LangChain Structured Output；不要保留百炼的 JSON String wrapper。

## 9.6 KeywordPlanNormalizer

原“脚本2/关键词规划整理”迁为确定性 Service：

- 生成稳定 `keyword_id`；
- 计算 char/char_unit count；
- rank/state mapping；
- validation；
- 构造精简 `title_planning_json` 业务对象；
- 不重复复制 `usable_terms`；
- `keyword_groups` 是可用词主结构。

## 9.7 RuleKnowledgeService

V1 不引入 LlamaIndex/复杂向量 RAG。

使用轻量规则库：

```text
get_keyword_planning_rules(context)
get_title_template_rules(planner_view)
get_platform_title_rules(planner_view)
```

原则：

- 小规模固定规则尽量全召回；
- 规则版本可追踪；
- 知识层不重新规划关键词；
- 不生成标题；
- 不建立另一套 relation graph / template slot planner。

## 9.8 Title Generator

首轮生成完整候选池；后续只修失败槽位。

模型输出只保留必要字段：

```text
candidate_index
title
title_direction
used_template_name
difference_tags
risk_notes
```

不要信模型自报：

- 实际字符单位；
- 实际 used keywords；
- platform rule pass；
- final compliance。

## 9.9 TitleHardRuleValidator

确定性 Gate，至少覆盖：

- candidate slot 完整性；
- 标题严格 60 字符单位：中文=2，英数字=1；
- primary core 唯一与位置；
- core 重复；
- secondary core 数量/位置；
- blocked terms；
- long-tail 组成词重复；
- 标题重复；
- 真实 title → used keywords 重算；
- 词池外业务表达检测。

### `UNPLANNED_TERM_IN_TITLE`

不得简单用字符串差集。应实现合法词区间最大覆盖/重叠处理，避免长尾包含原子词导致误杀。

## 9.10 Semantic Reviewer

只读取 Hard PASS 候选。

判断：

- 自然度；
- 商品语义一致性；
- 明显堆词；
- 修饰关系；
- 平台可读性。

不能覆盖硬规则。

Hard PASS 为空时：

```json
{"candidate_checks": []}
```

属于正常业务路径。

## 9.11 标题循环

核心是候选槽位，不是整批重生成。

每个失败槽位必须保留：

```text
candidate_index
previous_title
previous_title_direction
previous_template_name
failure_codes
failure_reasons
```

合格槽位锁定，后续轮次禁止修改。

当前最终循环语义：

```text
done == true → 提前结束
否则最多 4 轮
no_progress_rounds 仅记录，不作为退出条件
```

不要恢复旧的“连续两轮无进展直接退出”方案。

## 9.12 TitleCapabilityResult

建议：

```python
class TitleCapabilityResult(BaseModel):
    execution_status: ExecutionStatus
    business_status: BusinessStatus
    publishable: bool

    target_count: int
    valid_count: int
    selected_title: str | None
    best_available_title: str | None

    valid_candidates: list[TitleCandidate]
    failed_candidates: list[RejectedTitleCandidate]
    iterations: int

    rule_version: str
    stop_reason: str | None
    artifact_ref: str | None
```

业务 Gate：当前标题策略要求目标候选池全部达到发布条件，才 `publishable=true`。  
`best_available_title` 可供用户查看，但不可被 DraftAssembly 自动当正式标题。

---

# 10. AttributeSubgraph 详细设计

## 10.1 目标

将百炼属性 Workflow 的核心业务逻辑迁回 Python/LangGraph，直接复用现有 Service，不通过本项目 HTTP 自调用。

## 10.2 结构

```text
AttributeSubgraph
  ├─ resolve_category
  ├─ query_jushuitan_facts
  ├─ collect_peer_attributes
  ├─ normalize_peer_attributes
  ├─ load_base_schema
  ├─ resolve_customization
  ├─ evaluate_peer_candidates
  ├─ load_listing_policy
  ├─ resolve_initial_form
  ├─ DynamicSchemaSubgraph
  └─ finalize_attribute_result
```

开头三个事实流尽量并行：

```text
Category/Schema
Jushuitan
Peer Browser
```

## 10.3 Category

直接调用 `CategoryService`，不要 HTTP 调 `/workflow/1688/category/search`。

新版匹配策略：

```text
完整路径精确匹配
  > 叶子名称精确匹配
  > 路径兼容的唯一包含匹配
  > NEEDS_INPUT
```

“API 只返回一个候选”不能在名称明显矛盾时无条件自动选。

## 10.4 Jushuitan

直接复用 `JushuitanClient`。默认匹配模式按当前生效行为使用 exact。

归一成 typed facts：

- product code；
- sku id/code；
- properties_value；
- cost；
- sale/base price；
- stock；
- weight；
- length/width/height；
- box qty；
- trade facts。

Jushuitan 结果是商品事实，不再被理解成一段“工作流 JSON”。

## 10.5 同行浏览器服务

所有浏览器自动化独立部署。

主项目定义：

```python
class PeerAttributeCollectorPort(Protocol):
    submit(...)
    poll(task_id)
    resume(task_id)
    get_result(task_id)
```

状态统一：

```text
QUEUED
RUNNING
WAITING_FOR_HUMAN
COMPLETED
FAILED
```

`WAITING_FOR_HUMAN` → 主 Agent HITL。

## 10.6 PeerAttributeNormalizer

把当前完整 JS 迁成 Python 纯确定性 Service，保留：

- Object/String/wrapper 兼容只用于 migration adapter，canonical 内部用 typed object；
- 产品按 `search_rank`；
- 失败产品过滤；
- 属性文本规范化；
- 同商品内精确去重；
- 多值拆分；
- 价格/销量/交易结构表过滤；
- 包装/件重尺矩阵边界识别；
- SKU matrix 边界识别；
- 边界后 attrs 丢弃；
- peer_id；
- `occurrence_count` 按“同行数”计；
- `attribute_row_count` 单独计原始行数；
- coverage / missing / distinct / top value；
- value statistics / source_peer_ids。

输出：`NormalizedPeerEvidence`。

## 10.7 属性 LLM 职责极窄

唯一核心任务：

> 基于目标商品图片，在“同行真实候选属性值”之间做相似度/相关性排序。

输入：

- target image；
- peer products；
- peer attribute statistics；
- source peer ids。

输出：

```text
RankedPeerAttributeCandidates
```

模型不能决定：

- property_id；
- official enum ID；
- 类目 ID；
- SKU；
- stock；
- price；
- 物流；
- 1688 component value。

这些必须由确定性 Resolver + Schema 完成。

## 10.8 ListingPolicyConfig

当前百炼“固定配置项”迁成版本化业务策略。

现有规则包括：

- 产地=义乌；
- 品牌=物岛；
- 是否跨境出口专供货源=是；
- 销售属性尺码 fallback=均码；
- 主要销售地区=最新 Schema 全选合法选项；
- 每真实 SKU 库存基线按当前运行项目规则；
- 支付时扣减；
- 现货；
- 网上订购支持；
- 定时开售窗口；
- 混批支持；
- 报价方式根据真实 SKU 成本/运营规则决定。

注意：历史百炼 fixed_config 中曾出现库存注释/数值漂移，迁移时必须以当前 Python 成功发布逻辑与 Golden Contract 为准，不机械照抄 JS 常量。

建议：

- 算法写代码；
- 高频修改值放 YAML/DB/现有配置；
- 每个配置带 version；
- business intent 需要实时 Schema resolve 到官方 value。

## 10.9 InitialAttributeFormResolver

把基础属性大脚本拆为可测 Services：

```text
ItemPropertyResolver
SalePropertyResolver
JushuitanFactResolver
PeerCandidateResolver
SpecialFieldPolicy
SchemaOptionResolver
```

核心优先级：

```text
固定策略字段：fixed > Jushuitan > peer
商品事实字段：Jushuitan > fixed > peer
销售属性：Jushuitan真实SKU > fixed fallback
无可靠来源：空
```

特殊规则继续保留：

- “主要下游平台”：同行统计频次 + Schema official options + 长字节限制；
- “功能”：最多 2 或 Schema 更小 maxItems；
- 商品长宽高只有所有真实 SKU 完整且一致时填写；
- 重量类取真实 SKU 合法聚合；
- 上市年份/季节只按实时 Schema 策略；
- sale properties 不使用同行制造真实 SKU。

字段身份优先：

```text
Schema name/property key
> property_id
> label compatibility fallback
```

不要继续以 label 作为 canonical key。

## 10.10 AttributeCapabilityResult

继续复用 `AttributeWorkflowOutputV2` 作为核心业务 Contract，逐步把它从“百炼输出合同”改成“本项目 canonical attribute contract”。

外层：

```text
execution_status
business_status
publishable
output: AttributeWorkflowOutputV2
unresolved_fields
warnings
errors
stop_reason
schema_hash
evidence_ref
```

第一阶段继续让现有 `assemble_attribute_result_v2()` 消费 output，降低迁移面。

---

# 11. Canonical Dynamic Schema Engine

## 11.1 目标

当前实际存在：

1. 百炼内部 Dynamic Schema 固定点循环；
2. `DraftAssemblyWorkflow` 二/三级级联 preflight 补偿；
3. `PayloadWorkflow` asset-bound final Schema convergence。

最终目标：

```text
1 个业务 DynamicSchemaEngine
+
1 个 Publish-time Final Schema Verification
```

DraftAssembly 不再拥有另一套属性推理引擎。

## 11.2 目录职责

```text
orchestration/dynamic_schema_subgraph.py
  = 运行时循环和路由

services/dynamic_schema/
  engine.py
  schema_merger.py
  form_reconciler.py
  probe_manager.py
  convergence.py
  validators.py
```

内部可复用现有 `schema_service.parse_schema` / `merge_sub_schema` 等能力，但需要把百炼中的关键语义补齐为项目级服务。

## 11.3 Subgraph

```text
initialize_dynamic_schema
        ↓
prepare_dynamic_round
        ↓
get_sub_schema
        ↓
process_incremental_schema
   ├─ reload → get_full_schema
   │            ↓
   │      process_full_refresh
   │            ↓
   │      prepare_dynamic_round
   ├─ continue → prepare_dynamic_round
   ├─ completed → END SUCCESS
   ├─ needs_input → END NEEDS_INPUT
   └─ failed → END FAILED
```

## 11.4 Convergence

不能只看 schema_hash。

收敛必须同时满足：

```text
schema_structure_stable
form_stable
business_modules_stable
dynamic_probes_stable
form_complete_no_blockers
```

`schema_stable` 在 Python 新版统一改名为 `is_converged`。

## 11.5 Dynamic Probe

必须保留：

- pending probe fields；
- completed probe fields；
- value signatures；
- changed value 重新入 pending；
- 当前请求真正提交的 probe fields；
- probe 状态参与 state signature / convergence。

成功调用一次 `getSubSchema` 即完成当前提交 probe，不等待 1688 `fields.value` 回显。

## 11.6 FormReconciler

重要规则：

> `getSubSchema/getSchema` 回显 `fields.value = null` 不能清除已经通过最新 Schema 选项合法性校验的本地值。

只在以下情况清除：

- 字段 removed；
- hidden；
- disabled / not writable；
- option 已失效；
- Schema 规则明确不再允许。

## 11.7 Full Schema Reload

`reload=true` 表示 Recovery/Rebase，不表示普通“出现子字段”。

流程：

```text
incremental response reload=true
→ get full schema
→ replace/rebase baseline
→ sync current form
→ complete preceding probes
→ iteration +1
→ 强制下一轮 getSubSchema 再确认
```

完整刷新成功后：

```text
is_converged = false
continue = true
```

除非达到 max_iterations。

即使 full schema 看起来完全相同，也必须再确认一轮。这个行为禁止被“优化掉”。

## 11.8 错误处理

当前 `CategoryService.get_sub_schema()` 中异步子属性查询存在 broad exception swallowing 风险。新版必须分类：

- transient dependency → retry / waiting external；
- invalid platform response → typed external error；
- auth → nonretryable config/auth；
- programming bug → raise；
- 不允许 `except Exception: pass` 把失败伪装成“没有子字段”。

---

# 12. Pricing / SKU Compatibility Protocol

建立：

```python
PricingSkuCompatibilityProtocol
```

它是确定性领域协议，不是 Agent/Prompt。

职责：

- 规格报价 vs 数量报价业务意图；
- quantity baseline；
- spec bootstrap；
- quantity convergence；
- bootstrap placeholder price；
- internal SKU vs formal Schema skuTable；
- 最终 payload quantity compatibility；
- totalSales；
- 与 PayloadValidator 共用一套 contract。

迁移策略：

1. 先写 characterization/golden tests；
2. 抽取 protocol；
3. 让旧 `DraftAssembly`/`PayloadService` 调新 protocol；
4. 对比 payload；
5. 再删除旧重复实现。

这是风险最高模块之一，不允许 Phase 1 提前“大清理”。

---

# 13. 浏览器自动化边界

所有浏览器自动化都是独立服务。

主项目禁止引入：

- Playwright；
- browser profile；
- Cookie 登录态；
- 代理；
- DOM selector；
- 页面风控处理；
- CAPTCHA 内部实现。

统一异步控制 Contract：

```text
submit(request) → external_task_id
poll(external_task_id)
resume(external_task_id)
get_result(external_task_id)
```

状态：

```text
QUEUED
RUNNING
WAITING_FOR_HUMAN
COMPLETED
FAILED
```

每种业务结果独立 typed model：

- `PeerTitleCollectionResult`
- `PeerAttributeCollectionResult`

不要用 `dict[str, Any]` 统一所有业务结果。

## 13.1 external task id / intent

提交前写 submission intent；获得 task id 后持久化；Graph resume 优先 poll 已存在 task，不重新 submit。

Checkpoint 不能代替 external task id 幂等。

---

# 14. DraftAssembly 过渡设计

## 14.1 第一阶段保留

第一阶段新 Title/Attribute 输出适配现有 DraftAssembly，先证明：

```text
新 Title + 新 Attribute + 旧 Image
→ 原有 ProductDraft
→ 原有 Payload
→ 原有 Publish
```

## 14.2 Reader 解耦

当前 `ai_reader` 同时读 title + images，目标拆：

```text
TitleResultReader
ImageResultReader
AttributeResultReader
```

DraftAssembly 不再依赖一个“AI三路总 Reader”。

## 14.3 标题 Gate

禁止继续：

```python
title_result.candidates[0]
```

必须：

```text
TitleCapabilityResult.publishable == true
AND selected_title 非空
```

`best_available_title` 仅用于展示/人工选择。

## 14.4 最终瘦身

当 Attribute DynamicSchemaEngine 经过 Golden 验证后：

- 移除 DraftAssembly 第二套业务属性动态推理；
- DraftAssembly 只做 Title + Attribute + Image + Operations → ProductDraft；
- 最终 asset-bound verification 仍留 PayloadWorkflow。

## 14.5 TaskInputReader

修复当前 `_load_videos_config()` 等直接使用 `Path("output")/Path("inputs")` 的路径依赖。

新增：

```text
TaskInputReader
```

兼容 Snapshot V1/V2，向 DraftAssembly 返回 `ResolvedTaskInput`。

---

# 15. PayloadWorkflow / PublishWorkflow

## 15.1 PayloadWorkflow

V1 Agent 重构阶段作为确定性 Capability 基本保持。

继续负责：

- 1688 相册正式资产；
- asset-bound final Schema；
- 运费；
- 买家保障；
- 视频准备；
- mapper；
- validation；
- manifest / snapshot。

它不得重新调用同行 LLM/属性生成。

## 15.2 Final Schema Verification

保留：

```text
Attribute-time Dynamic Schema convergence
+
Publish-time Asset-bound Schema Verification
```

二者职责不同，不视为重复。

## 15.3 PublishWorkflow

强保留：

- confirmed payload；
- manifest / hash 校验；
- publish intent-before-write；
- explicit reject vs unknown；
- reconcile；
- attach video；
- bind customization；
- 防重复写。

Agent model 不获得底层 `add_product` Tool。

---

# 16. Error / Retry / Recovery 模型

错误至少分类：

```text
BUSINESS
VALIDATION
TRANSIENT_EXTERNAL
AUTH_CONFIGURATION
BUDGET_EXHAUSTED
SIDE_EFFECT_UNKNOWN
PROGRAMMING
```

原则：

### Business / Validation

转 typed result / PendingInteraction，不盲重试。

### Transient External

使用限定 retry policy，指数退避/平台约束。

### Auth/Configuration

不可通过重复执行解决，直接暂停并提示配置。

### Side-effect Unknown

remote submission / publish 不得自动重做。

### Programming

必须 raise + trace，不能包装成“业务失败”。

## 16.1 Retry 语义

当前“整个 title/images/attributes 分支最多三次真实远程执行”不能原样套在新 Title/Attribute Subgraph。

新版区分：

- Coze remote workflow execution budget；
- Browser external task execution budget；
- LLM transient retry；
- LLM semantic retry loop（业务层，例如 Title 最多4轮）；
- Dynamic Schema business max iterations；
- Graph `recursion_limit` 只做 runtime fuse。

---

# 17. API 设计

第一版新增最少 Agent API：

```text
POST /api/v2/agent/sessions
GET  /api/v2/agent/sessions/{session_id}
POST /api/v2/agent/sessions/{session_id}/messages
POST /api/v2/agent/sessions/{session_id}/assets
POST /api/v2/agent/sessions/{session_id}/commit
GET  /api/v2/agent/sessions/{session_id}/events
```

`messages` 可同时承担对 PendingInteraction 的回答；不强制单独 `/resume` HTTP。

现有高级表单/任务 API 保留，至少在 V1 迁移期继续可用。

---

# 18. 前端策略

核心 Agent 后端完成前，不同时大改前端。

现有：

- NewTask；
- TaskDetail；
- Partial Draft Editor；
- Publish Console。

继续保留。

后续新增：

```text
新建上架
  [AI 对话]
  [高级表单]
```

两个入口最终进入同一 Agent/Execution Runtime。

---

# 19. 建议目标目录

> 以下是目标形态，不要求一次性创建全部文件。

```text
src/auto_listing/
├── domain/
│   ├── task.py                         # 保留
│   ├── task_input.py                   # V1 + V2
│   ├── draft.py                        # 保留
│   ├── agent_session.py                # 新
│   ├── listing_context.py              # 新
│   ├── capability.py                   # 新
│   ├── title_agent.py                  # 新
│   ├── attribute_agent.py              # 新
│   └── external_task.py                # 新
│
├── application/
│   ├── ports.py                        # 保留
│   └── agent_ports.py                  # 新
│
├── services/
│   ├── category_service.py             # 复用/增强
│   ├── schema_service.py               # 复用
│   ├── customization_service.py        # 复用
│   ├── operations_workbook_service.py  # 复用
│   ├── agent_session_service.py
│   ├── product_context_service.py
│   ├── requirement_resolution_service.py
│   ├── task_commit_service.py
│   ├── task_input_reader.py
│   ├── agent_run_scheduler.py
│   ├── title/
│   │   ├── evidence_service.py
│   │   ├── keyword_plan_normalizer.py
│   │   ├── rule_knowledge_service.py
│   │   ├── hard_rule_validator.py
│   │   ├── round_reducer.py
│   │   └── result_service.py
│   ├── attribute/
│   │   ├── peer_normalizer.py
│   │   ├── category_resolver.py
│   │   ├── peer_candidate_resolver.py
│   │   ├── item_property_resolver.py
│   │   ├── sale_property_resolver.py
│   │   └── initial_attribute_resolver.py
│   ├── dynamic_schema/
│   │   ├── engine.py
│   │   ├── schema_merger.py
│   │   ├── form_reconciler.py
│   │   ├── probe_manager.py
│   │   ├── convergence.py
│   │   └── validators.py
│   └── pricing_sku_protocol.py
│
├── orchestration/
│   ├── listing_agent_graph.py
│   ├── title_subgraph.py
│   ├── attribute_subgraph.py
│   ├── dynamic_schema_subgraph.py
│   ├── draft_assembly_workflow.py      # 过渡保留
│   ├── payload_workflow.py             # 保留
│   └── publish_workflow.py             # 强保留
│
├── adapters/
│   ├── alibaba1688_client.py            # 保留
│   ├── jushuitan_client.py              # 保留
│   ├── coze_client.py                   # 保留
│   ├── peer_title_browser_client.py
│   ├── peer_attribute_browser_client.py
│   ├── sycm_keyword_client.py
│   └── langchain_model_factory.py
│
├── storage/
│   ├── sqlite_task_repository.py        # 保留
│   ├── artifact_store.py                # 保留
│   ├── draft_store.py                   # 保留
│   ├── sqlite_agent_session_repository.py
│   └── session_asset_store.py
│
└── web/
    ├── task_v2_routes.py                # 保留
    ├── input_upload_routes.py           # Legacy/高级表单
    └── agent_routes.py                  # 新
```

---

# 20. 当前文件级迁移表

| 当前模块 | 目标处理 |
|---|---|
| `domain/task.py` | 保留 |
| `domain/task_input.py` | 保留 V1 + 新增 V2 |
| `domain/draft.py` | 保留并强化核心地位 |
| `domain/ai_workflows.TitleResult` | Legacy，退出正式标题业务 Contract |
| `domain/ai_workflows.ImageGroups` | 保留 |
| `domain/attribute_workflows.py` | 强复用并演进成 canonical attribute contract |
| `services/title_service.py` | Legacy parser 退出 canonical path |
| `services/category_service.py` | 直接复用并修异常语义 |
| `services/schema_service.py` | 复用 |
| `services/workflow_progress_service.py` | 新主链退出 |
| `services/workflow_progress_coordinator.py` | 拆 Runtime 与业务 Brain |
| `orchestration/ai_workflow.py` | 最终主要保留 Image/Legacy |
| `orchestration/attribute_ai_workflow.py` | 被 AttributeSubgraph 替代 |
| `orchestration/directory_ai_workflow.py` | 固定三路合同逐步 Legacy |
| `orchestration/draft_assembly_workflow.py` | 第一阶段保留，最终瘦身 |
| `orchestration/payload_workflow.py` | 保留 |
| `orchestration/publish_workflow.py` | 强保留 |
| `adapters/bailian_client.py` | 标题/属性主链退出 |
| `adapters/coze_client.py` | 保留 |
| `adapters/alibaba1688_client.py` | 保留 |
| `adapters/jushuitan_client.py` | 保留 |
| `storage/sqlite_task_repository.py` | 保留，不强塞 Session/Checkpoint 表 |
| `app.py` | 扩展 DI Builder |
| `web/server.py` | 生命周期切换到 AgentRunScheduler |
| `web/input_upload_routes.py` | 高级表单/Legacy 保留 |
| `frontend/NewTask.js` | V1 暂不重写，后续增加 AI 入口 |

---

# 21. 分阶段实施计划

## Phase 0：冻结真实可发布基线

### 目标

不是安装 LangGraph，而是先锁住不能回归的业务行为。

### 工作

1. 创建重构分支/副本，不修改 baseline；
2. 记录当前 `git status`、HEAD、运行依赖；
3. 从成功 Artifact 提取脱敏 Golden fixtures；
4. 修订明显过时的测试真值（不一定删除历史测试，可标 legacy）；
5. 建 characterization tests；
6. 建立 `NON_NEGOTIABLE_CONTRACTS.md` 或等价测试说明。

### Gate

必须覆盖本设计第 22 节 Golden Cases。

---

## Phase 1：Agent 基础设施

### 新增

- AgentSession domain/repository/service；
- Agent DB；
- LangGraph checkpoint；
- `ListingGoal`；
- `ProductContext`；
- `PendingInteraction`；
- `ListingExecutionInput`；
- `TaskInputSnapshotV2`；
- `SessionAssetStore`；
- `TaskCommitService` + commit intent；
- 基础 `ListingAgentGraph` 骨架；
- Agent API；
- AgentRunScheduler 骨架。

### 不做

- 不替换 Title；
- 不替换 Attribute；
- 不改 Payload/Publish 业务协议。

### Gate

- Session create/message/assets/commit 可恢复；
- Snapshot V2 SHA 稳定；
- Session CAS；
- commit 中途崩溃可恢复；
- checkpointer 与 session DB 不混。

---

## Phase 2：Title 本地化

### 工作

- 外部同行标题 Port/Adapter；
- SYCM Adapter；
- evidence normalization；
- Keyword Planner Structured Output；
- RuleKnowledgeService；
- Title Generator；
- hard validator；
- semantic reviewer；
- 4 轮 slot repair loop；
- `TitleCapabilityResult`；
- `TitleResultStore/Artifact`；
- DraftAssembly Reader 适配。

### Gate

- “暂无合格标题”不可进入 ProductDraft；
- 60字符规则代码校验；
- failure_codes/previous_title 不丢；
- hard pass 空 → semantic checks 空；
- 4轮最大业务预算；
- title business failure 与 execution failure 区分。

---

## Phase 3：Attribute 本地化

### 工作

- CategoryService 直调；
- JST typed facts；
- PeerAttribute browser adapter；
- PeerAttributeNormalizer；
- LLM peer relevance evaluator；
- ListingPolicyConfig；
- InitialAttributeResolver；
- 初版 DynamicSchemaSubgraph；
- 输出 `AttributeWorkflowOutputV2`；
- 保留 assembler 防御逻辑。

### Gate

- 不再调用百炼 Attribute 主链；
- 类目/Schema/JST 使用原 Service，不 HTTP 自调；
- real SKU 不由 LLM/peer 生成；
- Golden Attribute fixtures 通过；
- 新 output 可被旧 DraftAssembly 消费。

---

## Phase 4：Canonical Dynamic Schema / Pricing Protocol

### 工作

- 完整迁移 dynamic probe / merger / reconcile / convergence；
- full reload recovery；
- 修异步子属性 silent swallow；
- 抽 `PricingSkuCompatibilityProtocol`；
- DraftAssembly 删除重复属性推理；
- assembler 百炼补丁逐步降级。

### Gate

- 二级、三级级联；
- reload 后强制下一轮确认；
- quantity bootstrap；
- quantity final payload；
- no false convergence；
- old/new payload contract diff 通过。

---

## Phase 5：ListingAgentGraph 接管主控制流

### 工作

- capability plan；
- title/attribute/image fan-out/join；
- HITL；
- WAITING_EXTERNAL；
- DraftAssembly；
- PayloadWorkflow；
- PublishDecision；
- PublishWorkflow；
- AgentRunScheduler 替代 Coordinator canonical path。

### Gate

完整 Chat/Form Agent runtime 从目标输入跑到：

```text
Draft only / Ready for Publish / Published
```

服务重启可以恢复。

---

## Phase 6：Legacy 清理 + 真实发布验收

### 删除条件

只有满足：

- 单测/Golden 全过；
- Draft核心语义一致；
- Payload关键 contract 一致；
- 至少一次真实1688发布成功；
- Browser waiting_for_human resume 成功；
- 服务重启恢复成功；
- PUBLISH_UNKNOWN保护验证；

才能删除 Legacy。

### 目标删除/降级

- Bailian Title 主链；
- `AttributeAiWorkflow`；
- 固定三路 `WorkflowProgressService`；
- `DirectoryAiWorkflow` 中标题/属性固定分支；
- Object/String 百炼 wrapper；
- Attribute V1 canonical path；
- 已证明无用的百炼错误纠偏。

---

# 22. Golden Tests / 验收矩阵

## 22.1 平台与发布

### G-001 数量报价最终 Payload

必须：

```text
quotationType = 2
priceRange 非空且起订量递增
unit price 正且不升高
skuTable 非空
totalSales 合法
```

### G-002 数量报价 Schema Bootstrap

调用序列必须保留：

```text
quantity baseline
→ forced specification
→ quantity
```

强制规格阶段不含 `priceRange`，sku price 占位不成为最终业务事实。

### G-003 规格报价

- quotationType=1；
- skuTable；
- 无 priceRange。

### G-004 自定义销售属性负 ID

同一自定义 value 的负 ID 在：

- saleProp；
- skuTable；
- officialLogistics；

严格一致。

### G-005 SKU 图片 Binding

- 多 SKU 必须显式绑定；
- 不按位置猜；
- 每 SKU 恰好一图；
- 同一销售属性值不得多图冲突。

### G-006 Dynamic Schema

- 二级字段；
- 三级字段；
- 本地合法值不被 response null 清掉；
- pending/completed probe 正确。

### G-007 Full Reload

- reload=true → full getSchema；
- full refresh 完成后不允许直接 completed；
- 必须再 getSubSchema 确认。

### G-008 officialLogistics

每 SKU 重/长/宽/高合法，sku props 与 sale values 一致。

### G-009 买家保障

多个单选承诺不能自动猜。

### G-010 Publish Unknown

未知结果不得自动重发。

### G-011 Publish Rejected

允许回到 Draft 修正并重新 prepare，而不是当 Unknown。

### G-012 Input Snapshot

同 task 相同输入幂等；不同输入禁止覆盖。

## 22.2 Title

### T-001 business failure truth

`publishable=false` 的任何文本都不能写入 confirmed Draft。

### T-002 60字符单位

代码真实计算，不能相信 LLM 自报。

### T-003 hard vs semantic

Hard failed 不进入 semantic。

### T-004 slot repair

失败 candidate 保留真实 `previous_title` / `failure_codes` / `failure_reasons`。

### T-005 locked candidate

已通过候选后续轮次不可被修改。

### T-006 max 4 rounds

`done=true` 可提前结束，否则业务上最多4轮；`no_progress_rounds` 只记录。

### T-007 candidate pool gate

未达到当前目标候选池通过条件 → `publishable=false`。

### T-008 unplanned term coverage

需要覆盖合法重叠词/长尾，不能误杀。

## 22.3 Attribute

### A-001 peer normalization

矩阵边界、同行频次、同产品去重、跨同行保留。

### A-002 source priority

JST/fixed/peer 按字段策略。

### A-003 schema legality

LLM 候选必须经过实时 Schema resolve。

### A-004 SKU truth

销售属性和 SKU 组合来自真实 JST，不由 peer 创建。

### A-005 dynamic convergence

Schema/Form/Modules/Probes/Completeness 全部稳定才 completed。

### A-006 business failure envelope

execution completed 不得覆盖 needs_input/failed。

---

# 23. 质量门禁

每个 Phase 都必须：

1. 先读现有实现和相关测试；
2. 先写/更新测试再做高风险重构；
3. 运行 targeted tests；
4. 再运行全量 `pytest`；
5. `ruff`；
6. `mypy`；
7. 输出 changed files / tests / known failures；
8. 不允许用 broad `Any` / silent except / 无说明 ignore 绕门禁。

注意：当前仓库本身存在旧测试/文档漂移，所以 Phase 0 先确定哪些是历史错误契约。不能为了“全绿”把当前真实业务代码倒退。

---

# 24. 安全与敏感数据

- Secret 只存在 Settings / env / secret provider；
- 不写 Prompt/Checkpoint/Artifact；
- Data URL 大对象继续只在必要范围内存活；
- Agent State 不保存完整 Secret / browser cookie；
- Browser 服务账号、profile、代理均在服务端；
- Checkpoint DB 视为敏感数据，需要 retention 与访问控制；
- 外部 service auth 参数由 Runtime 注入，不让 LLM 构造。

---

# 25. 可观测性

至少记录：

```text
session_id
thread_id
task_id
capability
subgraph/node
external_task_id
attempt
iteration/schema_round
execution_status
business_status
latency
retry reason
error_code
artifact_ref
```

Title 额外：

```text
planner version
rule version
title iteration
valid_count / target_count
failure code distribution
```

Attribute 额外：

```text
category_id
schema_hash
schema round
reload count
pending probes
blocking unresolved
```

发布层继续使用现有 manifest/hash/intent 证据。

---

# 26. 开发过程中禁止的做法

1. 新建一个与 `auto_listing` 平行的 Agent 项目重写全部能力；
2. Agent 通过 localhost HTTP 调本项目已有 Category/Schema/JST Service；
3. 把现有业务 Service 全部暴露为 model-visible Tool；
4. LLM 直接生成 PublishPayload；
5. LLM 决定 property ID、SKU 库存、报价数值、官方 option ID；
6. 让 Agent绕过 `PublishWorkflow` 写1688；
7. 把浏览器自动化代码迁进主项目；
8. 用 Checkpoint 代替 remote intent / external_task_id 幂等；
9. 在 Dynamic Schema Node 内写长 `while sleep poll`；
10. 将 `recursion_limit` 当 Title round / Schema max iteration；
11. `except Exception: return failed` 吞编程错误；
12. 为了清理代码而修改数量报价真实兼容行为；
13. 根据旧 README 恢复“数量报价无 skuTable”；
14. 删除 Legacy 后再发现没有 Golden fallback；
15. 同时大规模重写前端与后端 Agent 核心。

---

# 27. 实施前仍需从环境确认但不阻塞 Phase 0/1 的信息

以下信息不应在本文中猜测，进入对应 Phase 前从真实服务/配置确认：

1. `1688_AItitle` 浏览器服务正式 base URL / auth / submit-poll-resume 契约；
2. 属性同行浏览器服务正式 base URL / auth / status payload；
3. SYCM 当前正式接口与“最多3个查询词”的上游 Contract；
4. 目标 LLM Provider / model ID；
5. 当前最终标题规则知识文件的存放方式；
6. LangChain/LangGraph 在实际实施日期的兼容版本锁定。

Claude 可以先完成 Phase 0/1；到 Phase 2/3 如果缺少真实外部服务 Contract，应停止相应集成点并提出精确问题，不能自己发明接口。

---

# 28. V1 最终完成定义

V1 Agent 重构完成必须满足：

```text
用户通过 AgentSession 描述一次上架目标
        ↓
系统自动解析/获取可获取事实
        ↓
必要时 Human-in-the-loop
        ↓
TitleSubgraph 本地完成
        ↓
AttributeSubgraph 本地完成
        ↓
Coze 图片保持现状
        ↓
ProductDraft 正确形成
        ↓
1688 特殊 Pricing/SKU/Schema 协议不回归
        ↓
PayloadWorkflow 正常
        ↓
自动发布 / 确认发布 / 仅草稿
        ↓
PublishWorkflow 正常
        ↓
服务重启可恢复
        ↓
用户能够问“现在到哪一步/为什么停住”并得到业务真实解释
```

不是“有一个聊天框”即完成。

---

# 29. 附录 A：当前源码关键事实索引

当前重要文件：

```text
src/auto_listing/domain/task.py
src/auto_listing/domain/task_input.py
src/auto_listing/domain/draft.py
src/auto_listing/domain/ai_workflows.py
src/auto_listing/domain/attribute_workflows.py

src/auto_listing/services/workflow_progress_coordinator.py
src/auto_listing/services/workflow_progress_service.py
src/auto_listing/services/input_upload_service.py
src/auto_listing/services/category_service.py
src/auto_listing/services/schema_service.py
src/auto_listing/services/attribute_result_v2_assembler.py
src/auto_listing/services/payload_service.py
src/auto_listing/services/payload_validation_service.py

src/auto_listing/orchestration/ai_workflow.py
src/auto_listing/orchestration/attribute_ai_workflow.py
src/auto_listing/orchestration/directory_ai_workflow.py
src/auto_listing/orchestration/draft_assembly_workflow.py
src/auto_listing/orchestration/payload_workflow.py
src/auto_listing/orchestration/publish_workflow.py

src/auto_listing/storage/sqlite_task_repository.py
src/auto_listing/app.py
src/auto_listing/web/server.py
src/auto_listing/web/input_upload_routes.py
src/auto_listing/web/task_v2_routes.py
frontend/src/pages/NewTask.js
```

---

# 30. 附录 B：Git / Artifact 必须保留的历史证据

以下历史用于解释“为什么代码这样写”，不要求恢复旧 commit：

```text
b46d408  数量报价生成 skuTable 以支持多 SKU 展示（reflog历史）
e00b877  多SKU尝试强制规格定价（后被回退）
2220bd8  回退强制规格定价
f629db3  数量报价两阶段动态 Schema 预检
23194c0  实际把最终 quantity payload 改为同时带 skuTable + priceRange
3b22370  DraftAssembly 多级级联属性补偿
6be2456  属性 business failure truth
1bb7663  任务绑定店铺实验
9130fad  完整回滚任务绑定店铺
55cb94c  聚水潭默认 exact match
```

这些历史说明：

- 不能只看 commit 标题；
- 不能只看 README；
- 业务协议应由 current behavior + Golden Artifact 共同锁定。

---

# 31. 附录 C：开发决策摘要

最终采用：

```text
1 Listing Agent
2 专业 Subgraphs（Title / Attribute）
1 Image external capability
所有浏览器自动化独立服务
1 Canonical Dynamic Schema Engine
1 Deterministic Pricing/SKU Compatibility Protocol
现有 ProductDraft / Payload / Publish 作为下层执行平面
```

新增 LangGraph 的目的，是获得：

- 可解释状态；
- 循环；
- 并行；
- durable resume；
- Human-in-the-loop；
- 专业 Subgraph 隔离；

而不是为了把确定性代码改成“AI决定一切”。

---

**文档结束。**
