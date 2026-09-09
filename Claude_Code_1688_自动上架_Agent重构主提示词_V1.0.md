# Claude Code 主提示词：1688 自动上架 Agent 重构 V1.0

你现在负责对一个**已经真实跑通 1688 自动上架**的现有 Python 项目进行 Agent 架构重构。

你的任务不是重新开发一个新的自动上架系统，也不是把现有代码翻译成 LangGraph 节点。你必须在当前 `1688-auto-listing` 源码之上进行**演进式重构**：复用成熟领域逻辑、平台协议、持久化与发布安全边界，替换固定编排和外部百炼标题/属性黑盒，最终形成一个可通过聊天/Form/API 驱动的真正上架 Agent。

你必须把当前仓库中的源码与同目录的：

```text
1688_自动上架_Agent重构详细开发设计文档_V1.0.md
Agent工程技术体系与实现参考手册_Markdown版.md
```

视为本次工作的主要工程依据和Agent工程技术体系技术参考（Agent工程技术体系技术参考仅参考其中的过程体系以及技术逻辑，其中的代码不能参考）。

---

# 1. 最高优先级规则

## 1.1 不允许推倒重写

禁止新建另一套独立 Agent 项目并重新实现：

- ListingTask；
- Schema；
- Jushuitan；
- ProductDraft；
- Payload；
- Publish；
- 相册/视频；
- 运营配置；
- 买家保障。

Agent 必须长在现有 `src/auto_listing/` 架构中。

## 1.2 真值优先级

若源码、测试、README、历史文档冲突，按以下优先级判断：

```text
真实成功发布 Artifact
> 当前生效代码
> Git diff/reflog 所揭示的真实行为演进
> 当前有效测试
> README/历史设计文档
> 已 revert/reset/stash 的历史方案
```

不要为了让旧测试变绿而倒退当前已验证的真实平台行为。

## 1.3 每个 Phase 必须先读再改

在修改任何模块前：

1. 打开对应源码；
2. 打开对应测试；
3. 查看相关 Git history/diff；
4. 确认当前真实调用路径；
5. 先写/冻结测试；
6. 再修改实现。

不要根据文件名猜职责。

---

# 2. 第一次进入仓库必须执行的动作

在写代码以前完成以下审计，并把结果保存成开发记录：

```bash
git status --short
git branch --show-current
git log --oneline -30
```

然后：

1. 阅读 `docs/architecture-v2.md`；
2. 阅读 `src/auto_listing/domain/task.py`；
3. 阅读 `domain/task_input.py`；
4. 阅读 `domain/draft.py`；
5. 阅读 `domain/attribute_workflows.py`；
6. 阅读 `workflow_progress_coordinator.py` / `workflow_progress_service.py`；
7. 阅读 `draft_assembly_workflow.py`；
8. 阅读 `payload_workflow.py`；
9. 阅读 `publish_workflow.py`；
10. 阅读 `attribute_result_v2_assembler.py`；
11. 阅读 `payload_service.py` / `payload_validation_service.py`；
12. 阅读 `category_service.py` / `schema_service.py`；
13. 阅读 `app.py` / `web/server.py`；
14. 阅读 `frontend/src/pages/NewTask.js`；
15. 定位 `BLST-004020` 成功 Artifact 并检查 publish payload/response。

禁止在没有完成这一步时先创建一大堆 `agent/*.py`。

---

# 3. NON-NEGOTIABLE CONTRACTS

以下规则禁止自行“优化”、简化或改语义。

## 3.1 数量报价 / SKU 协议

数量报价不是简单 `priceRange without skuTable`。

当前真实协议：

```text
Quantity baseline
quotationType=2 + priceRange
        ↓
Specification bootstrap
quotationType=1 + skuTable
数量第一档价格可临时作为 bootstrap sku_price
        ↓
Quantity convergence
quotationType=2 + priceRange
        ↓
Final publish
quotationType=2 + priceRange + skuTable + totalSales
```

真实成功 Artifact 已证明这种最终 Payload 可发布。

不得恢复旧 README/旧测试中的：

```text
数量报价禁止 skuTable
```

中间 bootstrap price 只是 Schema/SKU 结构初始化值，不得写回为商品真实 SKU 价格事实。

## 3.2 SKU 图片

- 多 SKU 必须显式 `sku_image_bindings`；
- 禁止按图片数组位置猜；
- 每个 SKU 必须唯一绑定；
- 销售属性图片在 saleProp value 的 imgUrl；
- skuTable 建立 SKU ↔ 销售属性结构；
- 同一销售属性值不能在多个 SKU 上绑定不同图片。

## 3.3 自定义销售属性 ID

自定义值使用稳定负 ID，并在：

```text
saleProp
skuTable
officialLogistics
```

等所有引用处保持一致。

## 3.4 类目和数据源

```text
用户明确目标类目 > 同行类目推断
Jushuitan = 真实商品/SKU事实
Peer + LLM = 软属性证据
最新1688 Schema = 合法性/编码边界
```

不得让同行覆盖用户类目；不得让 LLM 创造真实 SKU。

## 3.5 买家保障

多个单选/阶梯履约承诺时不得自动猜；需要明确配置或用户确认。

## 3.6 发布安全

Agent 绝不能直接调用真实商品发布 API。

所有发布必须经过当前 `PublishWorkflow`。

```text
explicit reject → PUBLISH_REJECTED
result unknown → PUBLISH_UNKNOWN
```

`PUBLISH_UNKNOWN` 严禁自动重发，服务重启也不能通过 reconcile 再发一次写请求。

## 3.7 浏览器自动化

所有浏览器自动化都是独立外部服务。

主项目不得加入：

- Playwright；
- browser profile；
- Cookie；
- Proxy；
- DOM selector；
- CAPTCHA 内部处理。

主项目只实现 typed HTTP Port/Adapter，处理 task_id/status/result。

---

# 4. 目标架构

你需要把项目演进为：

```text
Chat / Form / API
       ↓
AgentSession
       ↓
ListingAgentGraph
  ┌────┼──────────────┐
  ▼    ▼              ▼
Title Attribute      Image
Graph Graph           Coze
  └────┼──────────────┘
       ▼
ProductDraft
       ↓
Existing Deterministic Execution Plane
       ↓
PayloadWorkflow
       ↓
PublishWorkflow
```

产品层面是一个总 Agent + 两个专业子 Agent；工程上使用主 StateGraph + 两个 Subgraph。

不要做三个独立自治 Agent/Memory/Planner。

---

# 5. LangGraph / LangChain 工程规则

## 5.1 State 与 Runtime Context

Graph State 只放任务状态和小型结构化结果。

禁止把以下对象放 State：

- Service/Client；
- API Key；
- Browser Client；
- DB connection；
- 完整 raw schema history；
- 完整同行 raw result；
- PublishPayload 大对象；
- 大段 prompt/debug。

这些进入 Runtime Context/DI 或 ArtifactStore。

## 5.2 Node 返回 Partial State Update

不要 `return {**state, ...}` 重写整个 State。

并行写同一 key 时必须明确 reducer 或避免共享写冲突。

## 5.3 Checkpoint 不等于业务 DB

保持三层：

```text
AgentSession DB = 会话业务真值
ListingTask DB  = 上架任务业务真值
LangGraph checkpoint = runtime durable snapshot
```

Checkpoint 不能代替：

- remote submission intent；
- external task id；
- publish intent；
- ProductDraft/Publish manifest。

## 5.4 Interrupt

人工信息/确认/浏览器验证码使用 LangGraph Interrupt/Resume。

`WAITING_EXTERNAL` 和 `WAITING_USER` 必须区分。

## 5.5 循环预算

- Title 最大 4 业务轮；
- Dynamic Schema 使用显式 `max_iterations`；
- LLM retry 与 browser remote retry 单独管理；
- `recursion_limit` 只是 Graph runtime fuse，不能当业务轮数。

## 5.6 不做自由 ReAct 统管一切

主 Listing Agent 不应该看到几十个低层 Tool。

主能力只暴露：

```text
TitleCapability
AttributeCapability
ImageCapability
DraftCapability
PublishCapability
```

专业内部 Client/Service 留在 Subgraph Runtime。

---

# 6. 新核心模型

按开发设计文档实现并测试：

```text
AgentSession
ListingGoal
ProductContext
EvidenceRef
PendingInteraction
ListingExecutionInput
TaskInputSnapshotV2
CapabilityOutcome
TitleCapabilityResult
AttributeCapabilityResult
ExternalTaskRef/Status
```

## 6.1 AgentSession != ListingTask

AgentSession 在用户聊天/补资料阶段可变；ListingTask 在 Commit 后进入现有严格状态机。

不要修改 ListingTask 让它兼任聊天 Session。

## 6.2 ProductContext != ProductDraft

```text
ProductContext = 已知事实 + 用户意图
ProductDraft   = 准备发布的业务聚合
```

用户说“按数量报价”，更新 pricing intent；不要由 LLM 直接写 quotationType/skuTable。

---

# 7. 持久化要求

新增：

```text
output/.state/agent_sessions.sqlite3
output/.state/langgraph_checkpoints.sqlite3
```

不要把所有新表塞进 `tasks.sqlite3`。

Agent DB 至少含：

```text
agent_sessions
agent_messages
agent_interactions
agent_session_tasks
agent_task_commit_intents
agent_session_events（可选但推荐）
```

AgentSession repository 也使用 revision/CAS。

## 7.1 Task Commit

实现 `TaskCommitService`：

```text
write commit intent
→ materialize TaskInputSnapshotV2
→ create/verify ListingTask
→ CONTEXT_READY
→ link session/task
→ mark intent complete
```

中途崩溃后必须可以使用同一 intent 恢复，不能重复创建任务。

## 7.2 Session Assets

聊天阶段素材存在 `SessionAssetStore`，可增删改；Commit 时再冻结到正式 input snapshot。

必须复用现有 `InputUploadService` 中：

- 文件校验；
- SHA256；
- 安全路径；
- atomic move；
- 相同 snapshot 幂等；
- 不同 snapshot 冲突。

不要复制一套弱化版本。

---

# 8. Main ListingAgentGraph

实现受控图，不实现自由 Planner。

建议节点：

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

`resolve_requirements` 优先确定性：

```text
MISSING_BUT_TOOL_RESOLVABLE
MISSING_AND_USER_REQUIRED
```

能自己查 JST/Category/Browser 时不要马上问用户。

`plan_capabilities` 是受限计划：

```text
run_title
run_attributes
run_images
```

用户只要求重做标题时，不等属性/图片。

---

# 9. AgentRunScheduler

把当前 `WorkflowProgressCoordinator` 拆成：

```text
AgentRunScheduler = runtime wakeup/lock/recovery
ListingAgentGraph = business brain
```

Scheduler 负责：

- 扫描 runnable session；
- per-session non-blocking lock；
- 定时唤醒；
- 服务启动恢复；
- 单 session 失败不影响其他 session。

Scheduler 不允许硬编码：

```text
RESULTS_READY → assemble
DRAFT_READY → payload
```

这些属于 Graph。

外部任务每次 Tick 只 poll 一次，禁止 node 内长 `while sleep`。

---

# 10. TitleSubgraph 实施要求

完整迁移当前标题工作流真实职责，不重新发明一套标题策略。

## 10.1 流程

```text
collect_title_evidence
normalize_title_evidence
build_candidate_terms
load_keyword_planning_rules
plan_keywords
normalize_keyword_plan
load_title_writing_rules
initialize_title_loop

generate_title_slots
hard_validate_titles
semantic_review_titles
merge_title_round
route_title_round

finalize_title_result
```

## 10.2 Browser

同行标题 `1688_AItitle` 是独立服务，只通过 `PeerTitleCollectorPort`。

状态至少兼容：

```text
QUEUED/RUNNING/WAITING_FOR_HUMAN/COMPLETED/FAILED
```

submit 前/后 external id 持久化，resume 不得重复 submit。

## 10.3 SYCM

TitleSubgraph 不负责重新挑选查询词；只使用上游已选好的最多3个查询词。

## 10.4 Keyword Planner

使用 LangChain Structured Output。

输出必须包含：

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

约束：

- candidate_terms 是唯一候选词主表；
- 不凭空造词；
- 不跨词拼接；
- 不做无依据同义改写；
- 词必须来自候选完整文本或连续合法片段；
- 唯一 P0；
- P0 属于 core keyword。

## 10.5 Keyword Plan Normalizer

确定性计算：

- keyword_id；
- char count / char unit；
- priority/state mapping；
- validation；
- 精简 planner view。

不要重复 `usable_terms` 全量拷贝。

## 10.6 Rule Knowledge

V1 不上 LlamaIndex/复杂 RAG。

实现轻量 `RuleKnowledgeService`，按规则分区/条件尽量全召回，记录 rule version。

## 10.7 Generator

模型只生成：

```text
candidate_index
title
title_direction
used_template_name
difference_tags
risk_notes
```

不信其自报 length/used keywords/platform rule pass。

首轮完整候选；后续只重生成失败 slots；不得改 locked slots。

## 10.8 Hard Rule Validator

必须由代码检查：

- 严格 60 字符单位，中文=2，英数字=1；
- primary core；
- core 重复/位置；
- secondary core；
- blocked term；
- long-tail 组成词重复；
- candidate slot；
- title duplicates；
- 真实 used keywords；
- 词池外业务表达。

词池外校验不能写成幼稚 substring 差集，需要处理合法重叠词/长尾。

## 10.9 Semantic Review

只消费 Hard PASS；Hard PASS 为空时返回空 checks，不能当错误。

只判断自然度/语义一致/堆砌/可读性，不覆盖硬规则。

## 10.10 Loop

每个失败 slot 保留：

```text
candidate_index
previous_title
previous_title_direction
previous_template_name
failure_codes
failure_reasons
```

当前最终规则：

```text
done=true → early stop
否则最多4轮
no_progress_rounds只记录，不作为stop条件
```

## 10.11 Final Result

实现 `TitleCapabilityResult`，至少：

```text
execution_status
business_status
publishable
target_count
valid_count
selected_title
best_available_title
valid_candidates
failed_candidates
iterations
rule_version
stop_reason
artifact_ref
```

只有 `publishable=true` 的 `selected_title` 可进入 Draft。

`best_available_title` 只用于展示/人工选择。

必须添加 regression：

```text
“暂无合格标题”永远不能自动发布
```

---

# 11. AttributeSubgraph 实施要求

## 11.1 不 HTTP 自调项目

百炼属性工作流以前调用：

```text
/workflow/1688/category/search
/workflow/1688/schema/get
/workflow/1688/schema/subschema
/workflow/1688/customization/query
/workflow/jushuitan/sku/query
```

本地化后必须直接复用：

```text
CategoryService
SchemaService
CustomizationService
JushuitanClient
```

禁止 `httpx localhost` 调自己的 FastAPI Route。

## 11.2 开头并行事实流

```text
resolve category/schema
query jushuitan
collect peer attributes
```

可以并行，在 join 后做 initial resolver。

## 11.3 Category

用户明确 category intent 优先。

候选策略：

```text
full path exact
> leaf exact
> unique path-compatible containment
> NEEDS_INPUT
```

单个候选名称矛盾时不能无条件采用。

## 11.4 Jushuitan

按当前默认 exact match；归一为 typed product/sku facts。

JST 是真实 SKU/商品事实来源。

## 11.5 Peer Browser

浏览器独立服务，统一 external task contract。

`WAITING_FOR_HUMAN` 转主 Agent HITL。

## 11.6 PeerAttributeNormalizer

把已验证 JS 规则完整迁为 Python pure deterministic Service，并建立 Golden tests：

- wrapper parse；
- empty/placeholder remove；
- same-product exact dedupe；
- cross-peer duplicate keep；
- multi-value split；
- price/sales/table header filter；
- packaging/weight/measurement boundary；
- SKU matrix boundary；
- boundary 后 attrs 丢弃；
- peer_id；
- occurrence_count 按同行数；
- attribute_row_count 单独；
- value statistics / source ids / coverage。

## 11.7 Attribute LLM

只做：

> target image + peer real candidates → relevance ranking

不能输出/决定：

- property id；
- enum id；
- sku；
- stock；
- price；
- logistics；
- component id。

## 11.8 Initial Resolver

按现有真实优先级实现：

```text
固定策略字段：fixed > JST > peer
商品事实：JST > fixed > peer
sale properties：JST real SKU > fixed fallback
没有可靠值：empty
```

特殊字段保持当前业务规则。

字段 canonical identity：Schema `name`/key 优先，property_id 次之，label 只兼容 fallback。

每个 field decision 最好保存 provenance / rejected reason。

## 11.9 Output

继续使用 `AttributeWorkflowOutputV2` 作为内部 canonical output 核心，不新造完全不兼容结构。

外包 `AttributeCapabilityResult`，区分 execution/business/publishable/needs_input。

第一阶段保留 `attribute_result_v2_assembler` 的防御逻辑；Golden 证明稳定后才降级百炼纠错补丁。

---

# 12. Dynamic Schema Engine

## 12.1 目标

建立唯一业务 `DynamicSchemaEngine`。

```text
orchestration/dynamic_schema_subgraph.py
= graph cycle/routes

services/dynamic_schema/*
= algorithm
```

不要把几千行算法塞一个 Graph node。

## 12.2 Flow

```text
initialize
→ prepare round
→ getSubSchema
→ process incremental
   ├ reload → get full schema → process full refresh → prepare
   ├ continue → prepare
   ├ completed
   ├ needs_input
   └ failed
```

## 12.3 Convergence

必须同时满足：

```text
schema structure stable
form stable
business modules stable
probes stable
no blocking unresolved
```

命名 `is_converged`，不要沿用误导性的 `schema_stable`。

## 12.4 Probe

必须保存 pending/completed/signature/current submitted probe。

成功请求即完成 probe，不依赖 `fields.value` echo。

## 12.5 Local values

1688 response `fields.value=null` 不得清除仍合法的本地值。

## 12.6 reload=true

是 Recovery/Rebase，不是普通 child expansion。

full refresh 后即使 schema 一样，也必须再一轮 `getSubSchema` 确认。

禁止直接 completed。

## 12.7 Silent Exception

修复现有 async child prop broad swallow。外部失败不能伪装成“没有更多字段”。

---

# 13. PricingSkuCompatibilityProtocol

先用 characterization tests 锁住当前行为，再抽 Service。

它必须成为 Draft/Schema/Payload 共用的唯一数量报价协议实现。

不要 Phase 1 就大拆 `payload_service.py`。

必须覆盖：

- quantity baseline；
- specification bootstrap；
- quantity convergence；
- placeholder price isolation；
- final quantity skuTable + priceRange + totalSales；
- specification skuTable only；
- validator 与 mapper contract 一致。

---

# 14. DraftAssembly 迁移

Phase 2/3 先保留现有 `DraftAssemblyWorkflow`。

目标第一步：

```text
new TitleResultStore
new AttributeCapabilityResult
existing ImageGroups
→ existing DraftAssembly
```

拆 Reader：

```text
TitleResultReader
ImageResultReader
AttributeResultReader
```

不再让一个 `ai_reader` 同时代表 title/images。

标题必须检查 `publishable`，禁止 `candidates[0]`。

后续 Phase 4 再删除 DraftAssembly 中重复的 attribute dynamic inference。

新增 `TaskInputReader`，消除内部硬编码 `Path("output")/Path("inputs")` 和 V1 文件路径知识。

---

# 15. Payload / Publish 约束

第一版 Agent 重构不要重写 `PayloadWorkflow` / `PublishWorkflow`。

Payload 继续：

- asset upload；
- final asset-bound Schema；
- logistics；
- buyer protection；
- video；
- mapper；
- validation；
- manifest。

Publish 继续：

- confirmation/auto policy；
- intent before write；
- manifest/hash；
- rejected/unknown；
- reconcile；
- attach/bind。

Agent 只调用 Workflow，不暴露底层写 Client。

---

# 16. 错误分类

至少使用：

```text
BUSINESS
VALIDATION
TRANSIENT_EXTERNAL
AUTH_CONFIGURATION
BUDGET_EXHAUSTED
SIDE_EFFECT_UNKNOWN
PROGRAMMING
```

禁止将所有 `Exception` 转成 `business failed`。

程序 Bug 必须 raise/trace。

业务缺失 → typed result / interaction。

外部瞬时 → bounded retry。

授权配置 → nonretryable。

副作用 unknown → 禁止自动重复。

---

# 17. Phase 顺序与 Gate

严格按以下 Phase 开发，不允许直接跳到“完成全图”。

## Phase 0 — Golden Baseline

先锁业务契约。

必须创建/修正 Golden tests，至少覆盖：

```text
BLST-004020 quantity payload
quantity bootstrap
custom negative sale IDs
SKU image binding
dynamic schema 2/3 levels
full reload extra confirmation
officialLogistics per SKU
buyer protection ambiguity
PUBLISH_UNKNOWN no retry
input snapshot idempotency
title business failure truth
attribute business failure truth
payload asset-bound schema
```

旧测试若与真实成功行为冲突，不得通过改生产代码倒退；先明确标记/修订测试 contract。

Phase 0 Gate 不通过，不进入 LangGraph。

## Phase 1 — Agent Infrastructure

实现：

- AgentSession；
- SQLite repo/CAS；
- Messages/Interactions；
- SessionAssetStore；
- ListingGoal/ProductContext；
- ListingExecutionInput；
- TaskInputSnapshotV2；
- TaskCommitService + intent；
- LangGraph checkpoint；
- ListingAgentGraph skeleton；
- Agent API；
- AgentRunScheduler skeleton。

Gate：session / commit / restart recovery / snapshot tests。

## Phase 2 — Title

实现完整 TitleSubgraph。

Gate：Title Golden 全过；“暂无合格标题”不可能进入 Draft。

## Phase 3 — Attribute

实现 AttributeSubgraph，先产出 canonical V2 output，并继续经过旧 DraftAssembly。

Gate：Attribute Golden + DraftAssembly compatibility。

## Phase 4 — Canonical Dynamic Schema / Pricing

完成唯一业务 Dynamic Schema、Pricing/SKU protocol；瘦 DraftAssembly。

Gate：所有动态级联、quantity contract、payload diff。

## Phase 5 — Main Agent Control Plane

Graph 接管 Title/Attribute/Image、HITL、Draft、Payload、Publish；AgentRunScheduler 成 canonical runtime。

Gate：服务重启恢复、external wait、人机 resume、full flow。

## Phase 6 — Legacy Cleanup / Real Publish

只有 Golden + 真实发布验证后才能删除 Legacy。

---

# 18. Legacy 删除门槛

以下条件全部满足前，不删除旧实现，只标 Deprecated：

```text
new path unit tests pass
Golden contract pass
ProductDraft semantics match
payload critical fields match
at least one real 1688 publish succeeds
waiting_for_human resume succeeds
process restart recovery succeeds
PUBLISH_UNKNOWN protection verified
```

之后才可清：

- Bailian Title canonical path；
- AttributeAiWorkflow；
- 固定三路 WorkflowProgressService；
- DirectoryAiWorkflow title/attribute fixed branches；
- 百炼 wrapper parser；
- 已无用 Attribute V1；
- 已证实不需要的百炼纠错补丁。

---

# 19. 代码质量要求

## 19.1 类型

- Pydantic v2 / TypedDict 用于稳定合同；
- 外部 JSON contract `extra="forbid"`；
- 不用大面积 `dict[str, Any]`；
- 不用 broad `Any` 绕类型。

## 19.2 服务依赖

保持项目既有分层：

```text
web/app
→ orchestration
→ services
→ domain/application

adapters/storage 实现 ports
```

不要新增 services → storage 的反向硬依赖；如现有技术债存在，在相关 Phase 修复，不复制。

## 19.3 路径/配置

- Settings/DI；
- 不在 Service/Graph 里 `Path("output")`；
- 不在 route 直接读 env；
- Secret 不进日志/Artifact/Checkpoint。

## 19.4 远程副作用

任何创建 remote job / 正式 write：

- intent first；
- stable external ID；
- resume uses existing ID；
- unknown result is protected。

---

# 20. 依赖版本规则

当前项目未安装 LangChain/LangGraph。

实际添加前必须查**实施当天官方文档**，选择兼容当前 Python/FastAPI/Pydantic 的正式版本，并锁定到 `pyproject.toml` + lockfile。

不要从旧博客复制过时 API。

特别注意：

- StateGraph builder / compile / runtime config；
- checkpointer package；
- Interrupt/Command resume；
- context schema/runtime injection；
- Subgraph persistence；
- Structured Output API。

如果 API 与设计文档示例写法有差异，以实施当天官方 API 为准，但不能改变本文定义的业务语义。

---

# 21. 每个 Phase 结束时必须向用户汇报

输出以下结构：

```text
Phase X 完成情况

1. 修改文件
2. 新增文件
3. 删除/Deprecated 文件
4. 关键行为变化
5. 保持不变的关键 Contract
6. Targeted tests
7. Full pytest / ruff / mypy
8. 当前失败项及原因
9. Golden cases 状态
10. 进入下一 Phase 前是否需要用户提供外部服务信息
```

不允许只回复“已完成”。

---

# 22. 什么时候必须停下来问用户

仅在真实信息无法从仓库/配置/外部 Service 文档获得时提问，例如：

- title browser 服务真实 base URL / auth / API contract；
- attribute browser 服务真实 base URL / auth / API contract；
- SYCM 当前正式 endpoint；
- 用户想变更既有业务规则，而不是单纯重构；
- 真实发布测试是否获准执行。

不要询问仓库中已经能查到的问题。

不要自己发明外部 API 契约。

---

# 23. 明确禁止的实现捷径

禁止：

```text
重新建 Agent 项目
自己 HTTP 调 localhost 的 Category/Schema/JST route
把全系统做成 ReAct 50 Tools
LLM生成PublishPayload
LLM决定SKU/价格/property ID/平台enum ID
浏览器代码进主项目
用图片顺序猜SKU binding
用旧README删掉quantity skuTable
用checkpoint代替remote idempotency
node里while sleep长轮询
recursion_limit代替业务迭代
except Exception: pass
通过修改业务代码让错误旧测试变绿
第一天删除Legacy fallback
同时重写整个前端
```

---

# 24. 最终完成标准

项目 V1 Agent 重构最终应实现：

```text
用户创建 AgentSession
→ 自然语言或结构化输入目标
→ 系统自动获取可以获取的信息
→ 无法可靠决定时 Interrupt 用户
→ TitleSubgraph 本地运行
→ AttributeSubgraph 本地运行
→ Coze图片保持当前能力
→ ProductDraft
→ PayloadWorkflow
→ 用户确认/自动策略
→ PublishWorkflow
→ PUBLISHED / REJECTED / UNKNOWN 正确语义
→ 服务重启可恢复
→ 用户可询问为什么停住、缺什么、现在到哪一步
```

同时：

- 原有成功上架平台 Contract 不回归；
- Title 不再把业务 fail 当成功；
- Attribute 不再依赖百炼黑盒；
- 浏览器服务始终独立；
- Dynamic Schema 业务引擎唯一化；
- Publish safety 不被 Agent 弱化。

---

# 25. 现在开始执行

现在不要一次性开始 Phase 1。

**首先执行 Phase 0。**

第一条回复/开发记录必须包括：

1. 你读到的当前仓库架构；
2. 当前 HEAD / working tree；
3. 你定位到的 `BLST-004020` 关键 Payload / Response；
4. 当前 quantity 旧测试/README 与代码的冲突；
5. 当前 Title business-failure 漏洞；
6. 你准备新增的 Golden tests 清单；
7. Phase 0 计划修改的具体测试/fixture 文件。

在 Phase 0 Gate 通过前，不安装/引入 LangGraph，不开始大规模重构。
