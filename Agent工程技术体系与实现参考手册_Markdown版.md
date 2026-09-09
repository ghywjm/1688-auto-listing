---
title: "Agent 工程技术体系与实现参考手册"
subtitle: "Agent + LangChain + LangGraph + Skill：从运行机制到企业实现"
version: "2026-08-29"
document_type: "技术参考手册"
format: "Markdown"
---

# Agent 工程技术体系与实现参考手册

**Agent + LangChain + LangGraph + Skill：从运行机制到企业实现的技术参考书**

版本：2026-08-29 整理版  
定位：本手册不是项目开发流程文档，也不是单纯的 Code Review Checklist。它负责解释 Agent 系统中各技术对象的**定义、运行机制、数据结构、API 使用方式、执行生命周期、工程实现模式、失败语义、组合关系与企业化边界**。你的开发文档可以负责需求、阶段、研发流程和业务方案；本手册作为实现时的技术依据和约束参考。

---

## 快速目录

- 第一篇：Agent 工程基础
- 第二篇：LangChain 能力层
- 第三篇：LangGraph Runtime
- 第四篇：Skill 工程
- 第五篇：Agent 数据与知识体系
- 第六篇：企业运行时
- 第七篇：Agent 架构模式
- 第八篇：可直接用于自己项目的技术模板
- 附录 A：上传源码学习台账与版本勘误
- 附录 B：高频源码反模式索引
- 附录 C：当前 API 版本敏感点
- 附录 D：资料来源

> 本 Markdown 版保留完整版正文内容，并按代码仓库/知识库使用场景整理，适合直接放入项目 `docs/` 目录、Git 仓库或作为 Agent/RAG 的技术参考语料。


# 0. 如何使用本手册

## 0.1 资料层级与事实边界

本手册把资料结论分成三层：

| 标记 | 含义 | 使用原则 |
| --- | --- | --- |
| `[SRC]` | 上传的 Agent 讲义、LangChain/LangGraph 源码、综合项目和 Skill PDF 直接支持 | 用于理解课程/源码本身，不自动代表最新版 API |
| `[CUR]` | 学习过程中对当前官方 LangChain/LangGraph 语义做的版本校准 | 新项目优先参考；版本敏感代码仍应在实际依赖版本上复核 |
| `[ENG]` | 在源码事实基础上推导出的工程设计结论 | 用于自己的 Agent 架构、编码、测试和上线治理 |

LangGraph 上传资料中的 `07_interrupt_resume` 缺少真实 Python/README 源文件，只存在 macOS `._` 资源叉文件。因此本手册涉及 Interrupt 的框架机制时会显式标为 `[CUR]` 或 `[ENG]`，不会把外部资料伪装成上传源码。

## 0.2 建议的查阅方式

当你在项目里遇到一个具体问题时，可以按对象查，而不是按“课程顺序”查。例如：

- 不知道某字段应该放 State、Context、Config、Store 还是 Checkpoint：查第 10、15、24 章。
- 不知道一个能力应该做 Tool、Skill、Subgraph 还是 Agent：查第 2、8、17、22 章。
- Tool Call 已生成但为什么没执行：查第 7、19 章。
- 并行分支为什么报 concurrent update：查第 11、16 章。
- 为什么 Checkpoint 不能替代幂等：查第 14、26 章。
- 想做 Supervisor/Multi-Agent：先查第 20、31 章，而不是先堆多个 Prompt。
- 想做企业级长期运行 Agent：查第 24~30 章。

---

# 第一篇 Agent 工程基础

# 1. Agent 的工程定义与运行系统

## 1.1 从 LLM 调用到 Agent Runtime

一个普通 LLM 调用通常是：

```text
Input
  ↓
Prompt / Messages
  ↓
Model
  ↓
Output
```

它不天然拥有长期状态、工具执行、恢复、循环、审批、任务完成判定或失败恢复。Agent 的核心变化不是“Prompt 更复杂”，而是出现了一个**围绕模型构建的运行系统**：

```text
User / Goal
    ↓
Agent Harness / Planner / Router
    ↓
State + Context
    ↓
Model Decision
    ↓
Action / Tool / Skill / Subgraph
    ↓
Observation / Evidence
    ↓
State Update
    ↓
Evaluate / Route
 ┌──┼───────────────┐
 ↓  ↓               ↓
End Replan/Loop  Human/Recovery
```

因此可以把 Agent 的工程定义写成：

```text
Agent = Model
      + State
      + Context
      + Control Flow
      + Capabilities(Tool/Skill/RAG)
      + Observation
      + Termination
      + Reliability/Security/Observability
```

模型负责开放语义判断，Runtime 负责确定性的系统约束。越接近生产环境，越不能把 Runtime 应承担的职责退化成 Prompt 里的自然语言请求。

## 1.2 Agent 的五个核心循环阶段

一个可控 Agent Loop 可以统一理解为：

1. **Observe**：读取用户输入、State、Memory、RAG Evidence、Tool Observation。
2. **Reason / Plan**：模型判断目标、下一动作、是否需要更多信息。
3. **Act**：调用 Tool、Skill、Subagent 或执行确定性 Workflow Node。
4. **Update / Evaluate**：将结果写入 State，验证成功条件、证据、预算和风险。
5. **Route / Terminate**：继续、重试、降级、人工、失败或完成。

ReAct、Plan-and-Execute、Reflection、Supervisor 等模式只是这五步的不同组织方式。

## 1.3 为什么确定性逻辑应从模型中拿出来

以下逻辑通常应由代码/Workflow 实现：

- 权限与认证；
- 金额、枚举、范围等硬校验；
- 是否允许执行高风险 Tool；
- Retry 次数、并发度、预算上限；
- 审批是否完成；
- 是否达到最大修订次数；
- 状态机流转；
- 数据持久化和幂等；
- Evidence 是否满足最小覆盖标准。

模型适合承担：自然语言理解、开放分类、规划候选方案、信息抽取、总结、推理、文本生成、模糊决策等。成熟架构不是“把所有业务逻辑交给模型”，而是**只把不确定性的部分交给模型**。

# 2. Chain、Workflow、Agent、Tool、Skill、Subgraph 与 Microservice

## 2.1 各对象的职责边界

| 对象 | 工程职责 | 是否拥有控制权 | 典型输入输出 |
| --- | --- | --- | --- |
| Function | 普通确定性代码 | 否 | Python 参数 → 返回值 |
| Runnable / Chain | 固定处理管线 | 很少 | 输入 → 顺序转换 → 输出 |
| Tool | 对外可调用能力接口 | 不应拥有全局控制权 | Typed Args → Tool Result |
| Node | Graph Runtime 的执行单元 | 局部 | State → Partial Update / Command |
| Workflow / Graph | 显式状态机与控制流 | 是 | State + Edges + Policies |
| Subgraph | 可复用复杂 Workflow 模块 | 模块内 | Parent/Child State Contract |
| Skill | 受控的可复用认知业务能力 | 任务内 | Contract + Reasoning + Tools + Result |
| Agent | 根据目标动态选择动作/能力 | 是 | Goal/Context → Actions → Final Result |
| Multi-Agent | 多个独立或半独立控制主体的协作系统 | 分布式 | Router/Supervisor/Handoff |
| Microservice | 部署与网络边界 | 取决于服务内容 | API/RPC Contract |

一个 Subgraph 可以不是 Agent，一个 Agent 可以内部包含多个 Subgraph，一个 Skill 可以用 Subgraph 实现，一个 Agent 可以被部署为 Microservice。名称必须描述真实工程边界，而不是只描述目录名。

## 2.2 选择原则

```text
完全固定 A→B→C
    → Chain / Runnable

有条件、循环、并行、人工、恢复
    → Workflow / StateGraph

模型需要自主选择下一动作
    → Agent Loop

一个可复用的业务认知能力
    → Skill

复杂 Workflow 需要模块复用/状态隔离
    → Subgraph

需要专业上下文隔离、独立 Tools/Policy/Ownership
    → Multi-Agent

需要独立部署、扩缩容、网络治理
    → Microservice
```

“复杂”本身不是 Multi-Agent 的理由；很多所谓 Multi-Agent 其实只是同一个模型换不同 System Prompt 的多角色 Workflow。

# 3. Prompt、Messages 与 Structured Output

## 3.1 Prompt 是协议，不是运行时

Prompt 适合承载四类内容：

```text
System / Policy
Task Instruction
Context / Evidence
Output Contract
```

它不应该承担权限系统、持久化、Retry、状态机、幂等、资源预算或事实证明。诸如“请最多重试两次”“重要操作先确认用户”“禁止幻觉”可以作为模型行为提示，但若业务真的依赖这些规则，必须由 Runtime 再执行一次确定性约束。

## 3.2 Message Protocol

Tool-calling Agent 的消息不是普通聊天文本，而是一套执行协议：

```text
HumanMessage
    ↓
AIMessage(content?, tool_calls=[...])
    ↓
ToolMessage(tool_call_id=...)
    ↓
AIMessage(final / new tool_calls)
```

`tool_call_id` 是调用和结果的关联键。裁剪消息历史时必须保留 `AIMessage(tool_calls)` 与对应 `ToolMessage` 的协议完整性；简单 `messages[-N:]` 可能截断配对关系。

## 3.3 Structured Output 的四层验证

```text
Syntax valid JSON
      ↓
Schema valid
      ↓
Business rules valid
      ↓
Evidence / factual validity
```

模型能输出 JSON 不等于业务有效。生产系统应把自然语言和机器控制字段分开，例如：

```python
class DecisionResult(BaseModel):
    status: Literal["success", "failed", "need_human"]
    result: dict | None = None
    user_message: str | None = None
    error_code: str | None = None
    retryable: bool = False
    evidence_ids: list[str] = []
```

上层控制流不应通过 `if "失败" in text` 判断状态。

---

# 第二篇 LangChain 能力层

# 4. Model、Prompt、Runnable 与 Chain

## 4.1 Chat Model 的职责

LangChain 的模型层负责把不同 Provider 的调用方式统一成 Message/Runnable 接口。工程上需要关心的不只是 `model="..."`，还包括：

- Provider endpoint 和认证来源；
- temperature / max tokens / reasoning 参数；
- timeout / retry；
- streaming；
- usage metadata；
- tool calling / structured output 支持；
- model version 与兼容性。

源码学习中多次出现“模型名和 Provider endpoint 不匹配”或密钥硬编码问题。模型配置应通过环境/Secret Manager/配置层注入，不把凭据写入源码、Notebook、`.pyc` 或 ZIP。

## 4.2 Runnable 是统一组合协议

Runnable 的价值是让 Prompt、Model、Parser、Retriever、Tool 等对象拥有统一调用接口：

```text
invoke / ainvoke
stream / astream
batch / abatch
```

固定流程可以组合为：

```python
chain = prompt | model | parser
result = chain.invoke(input_data)
```

注意：`asyncio.gather` 多个独立请求属于并发调用，不等于 Provider 真正的 Batch API。`batch()` 也不应被理解成“天然更快”；是否提升吞吐取决于下游实现、并发限制和 Provider 配额。

## 4.3 Chain 适合什么

Chain 的强项是**执行拓扑固定**。如果业务只是：

```text
Prompt → LLM → Parser
Retriever → Prompt → LLM → Parser
Load → Split → Embed → Store
```

没有必要一开始就使用 Agent。需要显式分支、循环、Checkpoint、Human-in-the-loop 或动态任务时，再进入 LangGraph。

# 5. Memory：会话历史不是全部记忆

## 5.1 工作记忆、长期记忆与执行状态

应区分：

```text
Conversation Memory
= 当前会话中模型需要看的消息/摘要

Graph State
= 当前 Workflow 的业务执行状态

Checkpoint
= State + Runtime execution snapshot

Long-term Store
= 跨 Thread/Session 持久数据

RAG Knowledge
= 可检索知识证据
```

把全部信息都塞进 Messages 会造成 Token 膨胀、角色污染、无法结构化路由和难以恢复。常见做法是同时保存：

```python
class State(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    task: str
    plan: list[str]
    facts: list[Fact]
    current_step: int
    status: str
```

长期记忆写入需要来源、时间、版本、权限和纠错机制。模型生成内容不能未经验证就自动成为长期“事实”，否则会产生 Memory Poisoning 和自强化幻觉。

# 6. Loader、Splitter、Embedding、Vector Store 与 Retriever

## 6.1 RAG 的数据面链路

```text
Source
  ↓
Loader
  ↓
Document + Metadata
  ↓
Splitter
  ↓
Chunks
  ↓
Embedding
  ↓
Vector / Keyword Index
  ↓
Retriever
  ↓
Candidate Evidence
  ↓
Rerank / Filter
  ↓
Context
```

Loader 的职责是读取与规范化，不应混入摘要/问答等高层语义任务。Metadata 应在入口就保留 `source/page/title/version/tenant/permission/timestamp`，并贯穿 Chunk、索引、检索和最终引用。

## 6.2 Chunking 是检索参数，不是固定常量

`chunk_size` 和 `overlap` 影响召回范围、上下文完整度、Embedding 成本和重复度。它们应进入离线评估矩阵，而不是只凭“1000/200”之类经验值永久写死。

## 6.3 Embedding 与向量空间

Embedding Cache Key 至少与以下变量绑定：

```text
text
embedding model
model/version
dimension
normalization
```

更换模型、维度或归一化方式后，旧索引不应和新索引静默混用。

## 6.4 Retriever 决定的是召回行为

Vector Store 只是存储/查询基础设施；Retriever 决定 `top-k`、metadata filter、hybrid、multi-query、rerank、compression 等策略。向量检索、BM25/keyword、精确 ID/编号搜索解决的是不同问题。

# 7. Tool 与 Tool Calling Runtime

## 7.1 Tool 不是普通函数的新名字

Tool 是对模型可见或对 Agent Runtime 可调度的能力契约，至少包含：

```text
name
purpose / when to use
input schema
output semantics
error semantics
side-effect class
permission requirements
version
```

`@tool` 或 `StructuredTool` 负责把 Python callable 暴露成带 Schema 的 Tool。Schema 能约束参数形状，但不能让不安全实现自动安全。例如：

```python
@tool
def calculator(expression: str):
    return eval(expression)  # 仍然危险
```

如果表达式来自模型，仍是任意 Python Expression 风险。生产计算器应用受限 AST/Parser。

## 7.2 bind_tools 只让模型“知道工具”，不代表工具被执行

完整 Tool Calling 链：

```text
model.bind_tools(tools)
       ↓
AIMessage.tool_calls
       ↓
Dispatcher / ToolNode
       ↓
Tool execution
       ↓
ToolMessage(tool_call_id)
       ↓
Model
```

源码中存在“`bind_tools()` 后直接 END”的 Multi-Agent 例子：模型能提出 Tool Call，但 Graph 没有 ToolNode，工具实际上从未执行。

## 7.3 Tool Error 的三类语义

```text
Business Error
  例如库存不足、订单不存在
  → 结构化 Tool Result，让 Agent 重新计划

Expected Transient Failure
  例如 429、网络暂时失败
  → Retry/ToolException/Fallback

Unexpected Programming Error
  例如 AttributeError / invariant broken
  → raise，进入 Runtime Trace，不应伪装成业务结果
```

高风险副作用 Tool 必须有后端 Authorization 和 Idempotency Key。不能靠 System Prompt 说“先确认用户”来保护退款、支付、删除、发邮件等操作。

# 8. RAG：Evidence-first 的知识增强

## 8.1 RAG 不等于“把向量库接到 LLM”

完整 RAG 需要：

```text
Ingestion → Index → Retrieval → Context Construction
    → Generation → Claim/Evidence Validation → Citation
```

RAG 的目的不是让模型“知道更多”，而是让答案建立在可回溯 Evidence 上。

## 8.2 Evidence Schema

```python
class EvidenceItem(BaseModel):
    id: str
    source: str
    title: str | None = None
    page: int | None = None
    text: str
    score: float | None = None
    retrieved_at: datetime
    version: str | None = None
    tenant_id: str | None = None
```

最终答案最好做 Claim-level 检查：

```text
Draft
  ↓
Claim Extraction
  ↓
Claim ↔ Evidence Matching
  ↓
Unsupported Claim?
  ├─ remove / revise
  └─ need more evidence / human
```

这样可以避免 Tool/RAG 没有给出某个指标，模型却在最终报告中自行补数字。

# 9. Callback、Tracing、Error 与性能

Callbacks/Tracing 应记录模型、Tool、Retriever、Graph Node 等运行事件，而不是只在控制台 `print`。生产指标至少关心：

- latency P50/P95/P99；
- time-to-first-token；
- token/cost；
- Tool error/timeout/retry；
- retrieval hit/score/source；
- Agent steps/loops；
- fallback/human escalation；
- task success；
- cache hit；
- queue depth/concurrency。

不要把 `len(text)//4` 当精确 Token，更不能用于计费；使用 Provider usage metadata。

---

# 第三篇 LangGraph Runtime

# 10. StateGraph 与 Pregel/BSP 运行模型

## 10.1 Builder 与 Executable Graph

```python
builder = StateGraph(State, context_schema=Context)
builder.add_node("plan", plan_node)
builder.add_edge(START, "plan")
app = builder.compile(checkpointer=checkpointer)
```

`StateGraph` 是构建器，不是直接执行对象。`compile()` 后才得到支持 `invoke/ainvoke/stream/astream` 的可执行 Graph。

## 10.2 Node 的真实契约

概念上：

```text
State (+ Runtime/Context/Config)
      ↓
Node
      ↓
Partial State Update / Command
```

Node 不需要返回完整 State。`return {**state, ...}` 会无意中重写所有 Key，在并行 Graph 中尤其容易制造冲突。

## 10.3 Pregel Superstep

LangGraph 的并行首先应从 BSP/Pregel 理解：

```text
Step N: Plan
  ↓
选择本轮可运行 Tasks
  ↓
Execution (可并行)
  A        B        C
  │        │        │
  └── Updates ──────┘
        ↓
Barrier / Update Channels
        ↓
New State
        ↓
Step N+1
```

同一 Superstep 中，一个并行 Node 的写入不会立刻被另一个并行 Node 读取；它们在 Barrier 后合并，下一轮才可见。

# 11. State、Channel 与 Reducer

## 11.1 TypedDict 不是运行时验证器

```python
class State(TypedDict):
    task: str
    messages: Annotated[list[AnyMessage], add_messages]
    evidence: Annotated[list[EvidenceItem], operator.add]
```

TypedDict 主要给静态类型工具使用。`Optional[T]` 表示 Key 仍然存在但值可为 None；`NotRequired[T]` 表示 Key 可以缺失。需要边界验证时使用 Pydantic/dataclass 等运行时 Schema。

## 11.2 Reducer 解决“多个 Update 如何合并”

没有 Reducer 的 Key 常表现为 LastValue 语义：同一 Superstep 多个并行节点同时写它时，Runtime 无法安全决定谁覆盖谁，可能触发 concurrent update error。

```python
class State(TypedDict):
    results: Annotated[list[str], operator.add]
```

允许：

```text
A → ["A"]
B → ["B"]
Barrier → merge
```

但 `operator.add` 对 List/String 不满足交换律，**结果顺序不能成为业务 Contract**。需要稳定顺序时输出 `{index, result}` 后显式排序。

## 11.3 State ≠ Routing

写：

```python
return {"status": "failed"}
```

不会自动结束 Graph。必须有：

```python
def route(state):
    return END if state["status"] == "failed" else "next"
```

这解释了上传源码里多个“写 failed 但后续节点仍继续运行”的 Bug。

# 12. Node：执行单元、策略边界与副作用边界

## 12.1 Node 内部适合放什么

Node 应该是一个具有清晰输入、输出和 Runtime Policy 的执行单元：

```text
Input contract
Action
Partial update
Retry/timeout/cache/error policy
Observability
```

纯函数风格通常更容易测试，但并非强制。真正关键的是不要让类实例字段、模块全局变量、文件系统临时状态偷偷替代 Graph State/Store。

## 12.2 Node 内部并发与 Graph 并行不同

```text
Graph Parallel
= 多个 Graph Task 同一 Superstep 执行

Node-internal concurrency
= 一个 Node 内 asyncio.gather / thread pool
```

二者的 Checkpoint、可观测和失败边界不同。把大量外部调用藏在一个 Node 的 for-loop/gather 里，Graph 只能把整个 Node 当成一个恢复单元。

## 12.3 当前 Node Policy

[CUR] 当前 StateGraph `add_node()` 已支持 `retry_policy`、`timeout`、`error_handler`、`cache_policy`、`defer` 等策略。对于新的 Graph，优先把可复用的 Runtime Policy 放到 Node 配置，而不是每个 Node 手写 `while retry: sleep()`。

同步 Node 的强制 Timeout 仍有本质限制：同步 Python 代码无法在进程内安全取消。Async Node 更适合可取消的 wall-clock timeout。

# 13. Edge、Conditional Edge、Command 与 Send

## 13.1 普通 Edge

```python
graph.add_edge("A", "B")
```

表示 A 完成后调度 B。一个 Node 可以拥有多个普通 outbound edge，形成静态 fan-out。

## 13.2 显式 ALL-of Join

```python
graph.add_edge(["A", "B", "C"], "aggregate")
```

语义是等待 A/B/C 全部完成再调度 `aggregate`。它比分别写 `A→aggregate`、`B→aggregate` 更明确表达固定 Barrier。

## 13.3 Conditional Edge

```python
graph.add_conditional_edges("classify", router, {
    "search": "search",
    "answer": "answer",
})
```

Router 决定后继。不要把 `return {}` 当成“跳过节点”；如果节点已经被调度，返回空 Update 仍然意味着节点执行过。

## 13.4 Command

`Command` 将状态更新和控制跳转组合：

```python
return Command(
    update={"status": "approved"},
    goto="execute",
)
```

它适合工具、节点、handoff、补偿等需要同时改变 State 与下一步的场景。

## 13.5 Send：运行时动态 Fan-out

```python
return Command(goto=[
    Send("worker", {"item": item, "index": i})
    for i, item in enumerate(items)
])
```

`Send` 不是动态创建新拓扑，而是向已存在的 Node 生成运行时 Task，并且每个 Task 可携带不同输入状态。典型用途是 Map-Reduce、批量研究、并行子任务。

# 14. Loop、Recursion Limit 与 Termination

## 14.1 Graph Cycle 不是 Python 递归

```text
A → B → A
```

属于 Graph Loop。`recursion_limit` 是 Graph/Pregel step budget，不是 Python 调用栈深度，也不应被当成精确业务“最大思考次数”。

生产 Loop 应同时拥有：

```text
progress metric
max business iterations
max tool calls
max time
max cost
no-progress detection
duplicate tool-call detection
recursion_limit final fuse
```

## 14.2 No-progress Detection

仅设置最大循环次数只能防无限运行，不能说明 Agent 为什么卡住。可以建立稳定签名：

```text
(tool_name, canonical_json(args))
```

检测重复动作；或比较连续多轮关键 State 是否没有变化。业务层终止应该比 Runtime Fuse 更早发生。

# 15. Streaming：Runtime 事件与传输协议

## 15.1 流的层级

```text
Model token/message stream
Graph updates/values/messages/custom/tasks/checkpoints
        ↓
Application Event Adapter
        ↓
SSE / WebSocket / other transport
        ↓
Frontend
```

状态流、Token 流、HTTP SSE 是三层不同概念。完成后按字符 `sleep` 的“打字机效果”不是 Streaming。

## 15.2 常用 Stream Mode

- `updates`：Node/Task 的 Partial Update；
- `values`：Step 后完整 State；
- `messages`：LLM message/token + metadata；
- `custom`：业务自定义事件；
- `tasks/checkpoints/debug`：诊断型 Runtime 事件。

[CUR] 当前 Compiled StateGraph 默认 stream mode 以 `updates` 为基线，不应按旧资料默认 `values` 来解析。

## 15.3 稳定事件协议

生产系统不要把框架原始 chunk 直接暴露给前端，建议适配成：

```json
{
  "event": "tool.started",
  "request_id": "...",
  "run_id": "...",
  "node": "tools",
  "tool": "search_orders",
  "timestamp": "...",
  "payload": {}
}
```

并定义 `error/completed/heartbeat`。SSE 已经开始响应后，后续 Runtime 错误无法通过改 HTTP status 为 500 表达，只能通过事件协议传递。

# 16. Parallel：静态并行、动态并行与并发治理

## 16.1 Static Fan-out

```text
       START
      /  |  \
     A   B   C
      \  |  /
       Join
```

A/B/C 同一 Superstep 运行，Barrier 后合并 Update。

## 16.2 Dynamic Fan-out

使用 `Send` 根据运行时列表创建 Task。需要显式定义 0、1、N Task 三种边界；空 Fan-out 时如果 Reduce 只能由 Worker Edge 触发，Finalizer 可能完全不执行。

## 16.3 Batch Size ≠ Max Concurrency

```text
Batch Size
= 每个 Task 处理多少 Item

max_concurrency
= 同时允许多少 Task
```

`1000 items / batch_size=3` 仍可能创建 334 个 Task。企业系统必须额外设置 Runtime `max_concurrency`、Provider rate limit、fan-out budget、queue depth、cost/time budget。

## 16.4 BSP Pipeline 与真正时间重叠

LangGraph 可以形成 Stage1→Stage2→Stage3 的 Pipeline 拓扑，但由于 Superstep Barrier，多个 Item 默认更接近：

```text
所有 Stage1 并行
  ↓ barrier
所有 Stage2 并行
  ↓ barrier
所有 Stage3 并行
```

不能未经验证就宣称实现了传统 CPU Pipeline 那种不同 Stage 跨 Item 时间重叠。

# 17. Subgraph：模块、状态与持久化边界

## 17.1 两种集成方式

### 不同 Schema：Wrapper Mapping

```python
def call_child(parent_state):
    child_input = {"amount": parent_state["total"]}
    child_result = child.invoke(child_input)
    return {"payment_status": child_result["status"]}
```

它形成显式 Anti-Corruption Layer，适合 Parent/Child Schema 不同的模块。

### 共享 State Keys：Compiled Subgraph 直接作为 Node

当 Parent/Child 共享部分 Channel 时，可以把编译后的 Subgraph 直接加入 Parent Graph，让共享 Key 自然流转。

## 17.2 Subgraph 是 Runtime 模块，不是 Microservice

```text
Subgraph
= 同一应用/Runtime 内的 workflow/state/persistence module

Microservice
= 独立部署、网络、认证、超时、版本、扩缩容边界
```

把多个 Subgraph 放在同一个 Python 进程里并不等于微服务架构。

## 17.3 Persistence Policy

[CUR] Subgraph 的 persistence/checkpointer 语义决定它是：

- 每次调用独立的临时内部状态；
- 同一 Thread 跨多次调用持续存在；
- 完全不持久；
- 使用显式 Saver。

这直接影响 Subagent 是否“记得上一次调用”。Stateful Subgraph 并行调用还需要 Namespace 隔离，避免写同一 Checkpoint namespace。

# 18. Checkpoint、Thread、Pending Writes 与 Time Travel

## 18.1 Checkpoint 是 Durable Execution

一个 Thread 可以理解为：

```text
thread_id
  ├─ checkpoint 0
  ├─ checkpoint 1
  ├─ checkpoint 2
  └─ ...
```

StateSnapshot 不只是 `values`，还包含 next/config/metadata/tasks 等运行信息。Checkpoint 按 Superstep 边界理解，而不是简单“每个 Node 后存一次”。

## 18.2 Pending Writes 与并行恢复

如果同一 Superstep：

```text
A ✓
B ✓
C ✗
```

在有 Checkpointer 的情况下，成功 Task 的 writes 可以保存为 pending writes；恢复时避免 A/B 被无意义重跑，只处理失败分支。这是 LangGraph Durable Execution 比“外层重新 invoke 整张图”更重要的能力之一。

## 18.3 Checkpoint 不能代替幂等

外部副作用：

```text
支付成功
   ↓
进程在 checkpoint 前崩溃
```

恢复后 Runtime 可能再次执行支付。正确设计需要：

```text
checkpoint
+ idempotency key
+ external status/query
+ transactional/outbox strategy
```

## 18.4 Time Travel：读历史、Replay 与 Fork

- 读取历史 StateSnapshot ≠ Replay；
- Replay 通常使用历史 checkpoint config；
- Fork 通常基于历史快照 `update_state` 后启动新分支；
- Parent-level Time Travel 和 Subgraph 内部粒度受 checkpoint/persistence 边界影响。

# 19. Config、Runtime Context 与 Store

## 19.1 四类数据不要混

```text
State
= 当前 Graph 可变业务状态

RunnableConfig
= thread/checkpoint coordinates、recursion、concurrency、callbacks、tags、metadata 等执行参数

Runtime Context
= 本次 Run 的可信只读环境/依赖，例如 tenant/user/db connection

Store
= 跨 Thread 持久数据/长期记忆
```

用户身份、tenant、role 等可信属性不应由模型通过 Tool Args 自报，优先由服务认证层写入 Runtime Context，再由 Node/Tool Runtime 注入。

## 19.2 Config 不是 Feature Flag 平台或权限系统

把 `environment/tenant/quota/feature` 塞进 configurable 可以传值，但不自动获得版本治理、审计、授权、动态热更新和租户隔离。真正 Feature Flag/Policy 应有外部治理系统，LangGraph 只接收已解析的决定。

# 20. Interrupt 与 Human-in-the-loop

[SRC] 上传归档的 `07_interrupt_resume` 源码缺失，因此本章机制以 `[CUR]` 当前官方语义和前面其他章节暴露的 Interrupt 示例勘误为基础。

动态 Human-in-the-loop 的核心流程：

```text
Node starts
  ↓
interrupt(payload)
  ↓
Graph pauses + checkpoint
  ↓
human / external decision
  ↓
Command(resume=value)
  ↓
Node re-enters from the beginning
```

关键点：Node 不是从 `interrupt()` 的 Python 下一行“原地继续”；恢复时会重新执行该 Node 到 interrupt 点。因此 interrupt 前的副作用必须幂等或移动到决策之后。

真正审批至少需要：

```text
request context
allowed actions
human decision
identity / audit
resume value
approved/rejected route
```

“打印需要人工审核然后 END”或自动规则判断不算 Human-in-the-loop。

# 21. ToolNode、ToolRuntime 与 Agent Harness

## 21.1 自定义 ReAct Graph

```text
START
  ↓
Model Node
  ↓ tools_condition
 ┌───────────────┐
 │ tool_calls    │ no calls
 ↓               ↓
ToolNode          END
 ↓
Model Node
```

`ToolNode` 负责 Tool lookup、执行、多个 Tool Call 并行、错误处理、State/Store 注入、ToolMessage 构造以及 Tool 返回 `Command` 的传播。

## 21.2 ToolRuntime

[CUR] Tool 可以通过注入的 `ToolRuntime` 获得：

```text
state
context
config
store
stream_writer
tool_call_id
available tools
```

这些 Runtime 信息不需要暴露为模型可填写的 Tool 参数。尤其认证身份、tenant、授权上下文应该走 Runtime 注入，而不是 `@tool def delete(..., role: str)` 让模型自己写 `role="admin"`。

## 21.3 create_agent 与手工 Graph

[CUR] 标准 ReAct-style Agent 优先使用 LangChain `create_agent`；需要细粒度 Tool Routing、特殊 State、HITL、复杂 Workflow 或非标准 Agent 架构时，可以直接使用 `StateGraph + ToolNode + tools_condition`。

旧资料中的 `langgraph.prebuilt.create_react_agent` 已属于版本迁移路径，理解其 Loop 原理仍有价值，但新项目不应机械复制旧 API。

# 22. Multi-Agent：Context Engineering 比 Agent 数量更重要

## 22.1 从多角色到真正 Multi-Agent

```text
Level 1  Multi-role Nodes
         同模型 + 不同 Prompt

Level 2  Router + Specialists
         一次/少量分发

Level 3  Main Agent / Supervisor + Subagents
         Main Agent 持有主上下文，Subagent 做专业任务

Level 4  Handoff
         控制权从 Agent A 转移给 Agent B

Level 5  Hierarchical Multi-Agent
         Supervisor → Domain Supervisor → Specialized Agents
```

## 22.2 Context Isolation

不应默认把完整 `MessagesState` 给所有 Agent。更可靠：

```text
Parent Context
   ↓ projection
Research Agent: query + evidence need
Coding Agent: task + repo context
Review Agent: artifact + criteria
```

每个 Agent 明确 private/shared State、Tools、Context、Memory、Persistence 和 Failure Contract。

## 22.3 Router 与 Supervisor

Router 通常是：

```text
input → classify → one/many specialists → synthesize
```

Supervisor/Main Agent 则是持续存在的 Agent，可以多轮选择 Subagent、综合结果、继续追问和决定结束。上传源码中很多“Supervisor”实际只是一次 LLM Router。

## 22.4 Handoff

Handoff 需要明确：

```text
control ownership
state projection
message history
ToolMessage pairing
who produces final answer
how to return / stop
```

在多个独立 Agent/Subgraph 中，`Command`/parent navigation 可用于表达控制权转移，而不是只靠字符串 `next_agent="x"`。

# 23. Fault Tolerance：错误是分层模型，不是一个 try/except

## 23.1 Failure Taxonomy

| Failure | 例子 | 首选处理 |
| --- | --- | --- |
| Business | 库存不足、订单不存在 | Structured State/Tool Result，重新计划 |
| Validation | 参数/Schema 不合法 | 返回可修复错误，让调用者/模型改参数 |
| Provider transient | 429、网络错误 | RetryPolicy + backoff/jitter |
| Timeout | 依赖超时 | 按幂等和副作用等级决定重试/查状态 |
| Dependency down | 上游不可用 | Circuit Breaker + Fallback |
| Policy denied | 权限/安全拒绝 | fail closed + audit |
| Budget exhausted | 步数/Token/成本超限 | 受控终止/降级/人工 |
| Programming bug | AttributeError/invariant | raise + trace，不自动重试 |

## 23.2 Retry 与 Fallback

```text
Retry
= 同一个能力再次尝试

Fallback
= 换能力/服务/模型/路径
```

变量应优先表达 `max_attempts`，明确是否包含第一次调用。手写 `for attempt... time.sleep()` 会把所有重试隐藏在一个 Node 内，降低 Graph 层的可观测、Checkpoint 和策略复用能力。

[CUR] 当前 LangGraph `RetryPolicy` 支持 `initial_interval/backoff_factor/max_interval/max_attempts/jitter/retry_on`。

## 23.3 Error Handler 与补偿

Node Retry 耗尽后，可进入 Error Handler/Compensation。业务可处理错误可以转为 State/Command；程序 Bug 不要一律 `except Exception: return "失败"`。

## 23.4 Saga

真正 Saga 应把每个外部副作用做成独立、可 checkpoint、可幂等、可补偿步骤：

```text
Reserve Hotel
  ↓ checkpoint
Reserve Flight
  ↓ checkpoint
Charge
  ↓
Success

failure:
Compensate Flight
  ↓
Compensate Hotel
```

把所有副作用放在一个 Node 的 Python for-loop 中，进程中断时 Graph 无法知道内部做到哪一步。

---

# 第四篇 Skill 工程

# 24. Skill 的工程本质

[SRC] Skill PDF 给出的核心定义：Skill 是 Agent 系统中对一类**可复用认知任务**的工程封装，把 LLM 的不确定推理能力约束在确定的输入、上下文、策略和输出之内。

```text
Agent
= 决定使用哪个能力、如何协调

Skill
= 在受控边界内完成一个认知业务任务

Tool
= 执行一个确定职责的操作
```

可以把 Skill 看成 Agent 与低层 Tool 之间的业务能力层：

```text
Business Goal
   ↓
Agent
   ↓ selects
Skill
   ↓
Subgraph / Workflow
  ├─ LLM
  ├─ Tool
  ├─ Retriever
  └─ Validator
```

# 25. Skill Contract 六要素

## 25.1 Input Contract

定义字段、类型、必填、合法约束，使 Skill 不依赖“当前对话里大概有这些信息”。

## 25.2 Context Boundary

明确 Skill 能看到哪些：

```text
conversation history
long-term memory
RAG evidence
business state
runtime identity
```

采用最小上下文原则，避免把整个 Agent State/所有 Secrets/所有历史无差别暴露给 Skill。

## 25.3 Reasoning Policy

定义：

```text
max rounds
reflection/critic
allowed tools
tool-call budget
time/token/cost budget
```

这等于为模型建立 Cognitive Sandbox。

## 25.4 Output Contract

必须机器可验证：

```text
status
result
error_code
retryable
need_human
user_message
evidence
```

自然语言可以是字段，但不能是唯一控制协议。

## 25.5 Failure Strategy

定义失败是什么、是否重试、降级、人工、终止、补偿。

## 25.6 Observability Hooks

至少统计 Skill 调用量、成功率、P95 latency、token/cost、Tool Calls、失败原因、人工升级率。

# 26. Skill Manifest 与 Runtime 实现

一个可落地的 Manifest 示例：

```yaml
skill:
  id: refund_assessment
  version: 1.2.0
  purpose: assess whether a refund can proceed

  input_schema: RefundAssessmentInput
  output_schema: RefundAssessmentResult

  context:
    allow:
      - customer_profile
      - order
      - refund_policy

  tools:
    allow:
      - get_order
      - get_refund_policy
      - calculate_refund
    deny:
      - execute_refund

  reasoning:
    max_rounds: 4
    reflection: true

  budget:
    max_tool_calls: 8
    max_tokens: 12000
    max_cost_usd: 0.25

  failure:
    retryable:
      - TOOL_TIMEOUT
    human_required:
      - POLICY_CONFLICT

  observability:
    - latency
    - token_usage
    - failure_reason
```

Skill 可以用普通函数、Runnable、StateGraph/Subgraph、独立 Agent 或远程服务实现；Manifest 描述的是能力 Contract，而不是绑定某个框架。

## 26.1 为什么顶层 Agent 不应看到所有内部 Tool

如果顶层 Agent 同时看到：

```text
refund_skill
execute_refund
change_order_status
risk_override
```

它可能绕过 Skill 内部的 Policy、Approval 和 Validation。更安全的是：

```text
Top Agent
   ↓
Refund Skill
   ↓ private capability surface
Internal Tools
```

---

# 第五篇 Agent 数据与知识体系

# 27. State、Memory、Store、RAG、Checkpoint 的统一模型

```text
                       Agent Runtime Data
                              │
        ┌───────────────┬─────┼───────────────┐
        ↓               ↓     ↓               ↓
      State          Context Config        Checkpoint
   mutable run       trusted  execution    durable run
        │
        ├──────── Conversation Memory
        │
        └──────── Business working data

Long-term Store / DB / Vector DB
        │
        ├─ user memory
        ├─ business facts
        └─ knowledge/evidence
```

设计每个字段前问三个问题：

1. 它是否应该被模型修改？
2. 它是否需要随当前 Workflow 恢复？
3. 它是否需要跨 Thread/Session 长期存在？

这三个问题通常能决定它应该进入 State、Context、Checkpoint 还是 Store。

# 28. Evidence 与事实治理

Agent 的最终答案应尽量区分：

```text
Model inference
Business fact from Tool
Knowledge fact from RAG
User-provided fact
Policy decision
```

推荐使用 Evidence ID，把事实来源和最终 Claim 建立映射。报告型 Agent尤其需要：

```text
claim
source/evidence_id
freshness
confidence/validation
```

避免“工具没提供数据，LLM 自己补上一个看起来合理的指标”。

---

# 第六篇 企业运行时

# 29. Security：模型不是信任边界

## 29.1 Trusted vs Untrusted Data

以下都应视为不可信：

```text
user input
web pages
RAG documents
Tool-returned free text
subagent natural language
```

System/Policy、认证身份和权限只能来自受控 Runtime。Prompt Injection 的本质就是不可信数据试图越权进入指令层。

## 29.2 Tool Security

- 后端再次鉴权；
- ACL 默认 fail closed；
- model-visible args 与 Runtime identity 分离；
- 高风险 Side Effect 使用审批 + idempotency；
- SQL 使用 allowlist/typed filter/parameter binding/read-only/limit；
- 记录 Audit，但先脱敏。

## 29.3 Secret 生命周期

源码学习中真实出现过密钥被硬编码进 `.py`，并残留到 `.pyc`/ZIP 的情况。Secret 泄露后，仅删除源码不够，必须轮换/吊销，并清理源码历史、缓存、构建产物和归档。

# 30. Reliability：幂等、预算、熔断与限流

## 30.1 Idempotency

```text
request_id / operation_id / idempotency_key
       ↓
external system atomic dedup
       ↓
repeat request returns same result
```

单进程 `dict[operation_id]` 只是 Dedup Cache，无法覆盖“外部动作成功但本地标记尚未写入就崩溃”的窗口。

## 30.2 Circuit Breaker

只应统计能反映依赖健康度的失败。用户参数错误或权限失败不能算下游服务故障。Circuit Breaker/RateLimiter 的状态生命周期必须跨请求存在；每次 Node 调用重新 new 一个对象会让阈值永远积累不起来。

## 30.3 Budget

Agent 至少考虑：

```text
max graph steps
max business iterations
max tool calls
max parallel children
max concurrency
max time
max tokens
max cost
```

预算是 Runtime 约束，不是写在 Prompt 里希望模型记住。

# 31. Observability、Evaluation 与 Audit

## 31.1 Trace Model

```text
Trace(request_id)
  ├─ API
  ├─ Router/Planner
  ├─ Retriever
  ├─ Model
  ├─ Tool
  ├─ Graph Node
  ├─ Checkpoint/Resume
  ├─ Human
  └─ Final Validation
```

Audit 与 Debug Log 要分开。Audit 关注 actor/action/resource/result/decision，不可抵赖；Debug 可采样，但必须脱敏。

## 31.2 Evaluation

### Agent

```text
task_success
steps/tool calls
loop rate
human escalation
cost
latency
```

### RAG

```text
Recall@K / Precision@K
MRR / NDCG
retrieval relevance
citation/evidence coverage
```

### Skill

```text
contract validity
success rate
failure distribution
tool policy compliance
budget compliance
```

离线 Eval 负责发布前比较版本，在线 Monitoring 负责发现真实流量漂移，二者缺一不可。

# 32. Performance、Cache、Async 与成本

## 32.1 Async

Async 主要提升 I/O 并发吞吐，不会让一次 LLM 推理本身变快，也不自动绕过 GIL。同步 CPU-heavy 工作需要不同执行策略。

## 32.2 Cache

Cache Key 是语义 Contract。模型结果缓存通常需要：

```text
input
model + version
prompt + version
tenant/session if relevant
knowledge/index version
tool/config version
```

只用 `query` 作为 Cache Key 很容易跨用户/版本错误复用。TTL 也不等于容量治理，还需要 max size/eviction/invalidation/single-flight。

## 32.3 Fan-out 与 Provider Capacity

`Send`/`gather` 能创建任务不代表 Provider 能承受。通过 Semaphore、`max_concurrency`、rate limit、queue、admission control 管理容量。

# 33. Deployment 与长任务架构

昂贵/长时间任务不应阻塞 Web 请求线程：

```text
API
 ↓ create job
Queue / Broker
 ↓
Worker
 ↓
LangGraph / Agent
 ↓
Checkpoint / Result Store
 ↓
SSE/WS/Poll status
```

生产镜像应自包含，不依赖 Compose 本地源码 mount 掩盖 Dockerfile 缺失；健康检查分 Liveness/Readiness；前端不硬编码 localhost；依赖使用 `requirements/pyproject/lockfile` 可复现。

---

# 第七篇 Agent 架构模式

# 34. ReAct、Plan-and-Execute 与 Reflection

## 34.1 ReAct

适合“每一步需要基于最新 Tool Observation 决定下一动作”的任务：

```text
Reason → Act → Observe → Reason → ... → Answer
```

优点是适应性强；缺点是 Loop 成本和不稳定性高，需要预算与终止约束。

## 34.2 Plan-and-Execute

```text
Goal
 ↓
Planner → explicit plan
 ↓
Executor steps
 ↓
Replan if needed
```

适合较长任务、希望计划可见和可审计的场景。计划不是静态真理，执行观察可以触发 Replan。

## 34.3 Reflection / Critic

```text
Draft
 ↓
Critic / Evaluator
 ↓
Revise
```

必须有最大修订次数和质量判定，不能无限依赖“直到模型满意”。

# 35. Router、Supervisor 与 Handoff

## 35.1 Router

```text
Input
 ↓
Classify / Route
 ├─ Research
 ├─ Coding
 └─ Support
 ↓
Synthesis
```

适合领域可分、路由相对稳定的系统。

## 35.2 Supervisor

Main Agent 持有完整任务上下文，把子任务作为 Tool/Agent 能力动态调用。Subagent 默认只收到完成任务所需的最小 Context，返回 concise result。

## 35.3 Handoff

适合“当前对话/任务控制权真正转移给另一个 Agent”的架构。需定义谁拥有用户交互、谁维护 History、什么时候返回、是否共享 Tool Calls。

# 36. RAG Agent 与企业 Skill Agent

## 36.1 RAG Agent

当 Agent 能决定：

```text
是否检索
检索什么
是否改写 query
是否再次检索
是否调用其他 Tool
```

它已经不只是普通 RAG Chain，而是 Retrieval Agent。仍需要 Evidence Validator 和预算。

## 36.2 Enterprise Skill Agent

推荐的企业分层：

```text
API / UI
  ↓
Auth / Policy / Request Context
  ↓
Orchestrator / Main Agent
  ↓
Skills / Subagents
  ↓
LangGraph Workflows
  ↓
Typed Tools / RAG / External Services
  ↓
Durable State + Store

横切：Security / Observability / Eval / Cost / Audit
```

---

# 第八篇 可直接用于自己项目的技术模板

# 37. 推荐项目结构

```text
src/
├─ api/
│  ├─ routes.py
│  └─ schemas.py
├─ agent/
│  ├─ state.py
│  ├─ context.py
│  ├─ graph.py
│  ├─ prompts/
│  └─ policies.py
├─ skills/
│  ├─ refund/
│  │  ├─ manifest.yaml
│  │  ├─ state.py
│  │  ├─ graph.py
│  │  ├─ tools.py
│  │  └─ tests/
│  └─ research/
├─ tools/
│  ├─ registry.py
│  ├─ contracts.py
│  └─ implementations/
├─ rag/
│  ├─ ingest.py
│  ├─ retriever.py
│  ├─ evidence.py
│  └─ eval/
├─ persistence/
│  ├─ checkpointer.py
│  └─ store.py
├─ security/
│  ├─ auth.py
│  ├─ authorization.py
│  └─ redaction.py
├─ observability/
│  ├─ tracing.py
│  ├─ metrics.py
│  └─ audit.py
└─ tests/
   ├─ unit/
   ├─ integration/
   ├─ eval/
   └─ failure/
```

# 38. Agent State / Context 模板

```python
from typing import Annotated, Literal, TypedDict
from langgraph.graph.message import add_messages

class AgentState(TypedDict):
    messages: Annotated[list, add_messages]
    task: str
    plan: list[str]
    evidence: Annotated[list, list.__add__]
    current_step: int
    status: Literal[
        "planning",
        "running",
        "waiting_human",
        "completed",
        "failed",
    ]
    error_code: str | None

class RuntimeContext(TypedDict):
    tenant_id: str
    user_id: str
    locale: str
    policy_version: str
```

实际代码中应根据并行语义选择更安全的 reducer；示例只表达字段职责。

# 39. Tool Contract 模板

```python
class ToolError(BaseModel):
    code: str
    category: Literal["business", "transient", "policy", "internal"]
    message: str
    retryable: bool = False

class ToolResult(BaseModel):
    success: bool
    data: dict | None = None
    error: ToolError | None = None
    evidence: list[EvidenceItem] = []
    meta: dict = {}
```

Side-effect Tool 额外定义：

```text
operation_id
idempotency semantics
authorization scope
timeout semantics
status-query API
compensation capability
audit fields
```

# 40. Skill Definition 模板

每个 Skill 文档至少回答：

```text
Purpose
Input Schema
Output Schema
Context Boundary
Allowed/Denied Tools
Reasoning Loop/Budget
Failure Contract
Human Escalation
Persistence
Idempotency
Observability
Evaluation Dataset
Version/Compatibility
```

# 41. LangGraph Runtime Skeleton

```python
from langgraph.graph import StateGraph, START, END
from langgraph.types import RetryPolicy

builder = StateGraph(AgentState, context_schema=RuntimeContext)

builder.add_node(
    "plan",
    plan_node,
    retry_policy=RetryPolicy(max_attempts=3),
)
builder.add_node("execute", execute_node)
builder.add_node("finalize", finalize_node)

builder.add_edge(START, "plan")
builder.add_conditional_edges("plan", route_plan)
builder.add_edge("execute", "finalize")
builder.add_edge("finalize", END)

app = builder.compile(checkpointer=checkpointer)

result = app.invoke(
    input_state,
    config={
        "configurable": {"thread_id": thread_id},
        "recursion_limit": 100,
        "max_concurrency": 8,
    },
    context={
        "tenant_id": tenant_id,
        "user_id": user_id,
        "locale": "zh-CN",
        "policy_version": "2026-08",
    },
)
```

版本敏感参数应以项目锁定版本的官方 Reference 为准。

# 42. Failure Decision Matrix 模板

| 信号 | 分类 | 是否重试 | Graph 动作 |
| --- | --- | --- | --- |
| 429 / transient network | transient | 是 | RetryPolicy |
| Tool args schema invalid | validation | 通常不原样重试 | ToolMessage/Agent 修参数 |
| Order not found | business | 否 | 重新计划/询问用户 |
| 401/403 | policy/auth | 否 | fail + audit |
| Dependency unavailable | dependency | 有限 | retry → circuit/fallback |
| Side effect timeout | ambiguous | 条件式 | query status/idempotent retry |
| Max budget | budget | 否 | controlled stop / human |
| Programming bug | internal | 否 | raise / alert |

# 43. Streaming Event Schema 模板

```json
{
  "event": "agent.progress",
  "version": "1",
  "request_id": "req_...",
  "thread_id": "thread_...",
  "run_id": "run_...",
  "node": "research",
  "timestamp": "2026-08-29T10:00:00+08:00",
  "payload": {
    "stage": "retrieval",
    "progress": 0.45
  }
}
```

常见 event：

```text
run.started
node.started / node.completed
model.started / model.delta / model.completed
tool.started / tool.completed / tool.failed
retrieval.completed
human.required
checkpoint.saved
run.failed
run.completed
```

# 44. 上线前技术基线（作为附录使用，而不是正文主线）

上线前至少确认：State/Context 分层正确；Tool 权限和幂等闭合；Loop 有终止/预算；RAG 有 Evidence/权限/时效；Checkpointer 与外部副作用一起验证恢复；错误分类和 Retry/Fallback 不混；Streaming 有稳定事件协议；Trace/Metric/Audit 可定位问题；Secret 未进入源码/日志/缓存/Checkpoint；依赖和镜像可复现。

---

# 附录 A：上传源码学习台账与版本勘误

本附录保留前面逐文件学习得到的 LangChain、LangGraph、工程项目和 Skill 细节。它的作用是**追溯为什么正文会形成这些技术结论**，不是把 Code Review Checklist 当正文。


## 第二部分：LangChain 技术参考（全部前期资料收敛）

本部分保留前期 LangChain 01–17 源码的逐章事实和工程结论。主文只提炼硬约束；完整学习细节在附录 A 原样收录。

#### 01 Chat Models

- ChatOpenAI 本身不保存多轮历史；消息列表由应用重建。
- stream chunk 不等于严格 tokenizer token。
- ainvoke/gather 提升 I/O 吞吐，不让单次推理变快；生产需 Semaphore/限流/超时/退避。

#### 02 Prompts

- PromptTemplate.format 只渲染；prompt|llm|parser 才执行。
- partial 不是 Memory；MessagesPlaceholder 不是存储。
- Few-shot 是 in-context learning，不更新权重。
- Prompt 是协议，不是状态/权限/业务校验。

#### 03 Output Parsers

- 区分生成、解析、Schema、业务合法四层。
- 格式说明需放进 Prompt；Parser 不自动替 Prompt。
- 字符串 strip 代码围栏等示例存在脆弱实现。
- Field(description) 不是硬 range 约束。

#### 04 Chains

- 源码主要是 LCEL；固定链适合 A→B→C。
- LLM 分类 + Python 路由不等于真正完整 Workflow。
- 宣称 Retry/Final 但未实现的例子说明 README 必须与控制边核对。

#### 05 Memory

- 教程 Python Demo 多为自建内存列表/摘要/KG。
- 单实例无 session/tenant 会串线。
- 摘要流程存在当前消息重复风险。
- KG 把 AI 回答自动写事实会形成记忆投毒。

#### 06 Agents

- Agent 决策与 AgentExecutor 循环分开理解。
- agent_scratchpad 是单 Run Action/Observation，不是 Conversation Memory。
- eval(model output) 禁止生产使用。
- StructuredTool Schema 不等于 description 自然语言约束。

#### 07 Tools

- bind_tools 只暴露 Schema，不执行。
- 完整协议必须 ToolMessage(tool_call_id) 再回模型。
- 手写 if/elif dispatch 应演进 Tool/Skill Registry。
- 错误字符串协议应改结构化。

#### 08 Loaders

- Loader → Document(page_content, metadata)，不混摘要/QA。
- 源码存在截断冒充分割、前 N chunk 冒充检索、PDF 页码追踪问题。
- Web/file 输入要考虑 SSRF、本地文件读取、文档 Prompt Injection。

#### 09 Splitters

- Chunk 决定一个向量代表什么；split_documents 保 metadata。
- 中文/代码/Markdown 分隔策略需按数据类型。
- Semantic splitter 成本更高且源码存在初始化/缩进问题；不默认最优。

#### 10 Embeddings

- 环境变量命名存在 OpenAI/DeepSeek 不一致。
- 固定 cosine 阈值只是 Demo。
- Batch/concurrent/retry 仍需 Provider 限流与部分失败。
- Embedding cache key 不能只有 md5(text)。

#### 11 Vector Stores

- FAISS/Chroma 是基础设施；换库不自动提升 RAG。
- 所谓 hybrid 实际只是 vector + metadata filter。
- Compression 增加 LLM 成本。
- score 语义与具体距离函数绑定；经验规模阈值非硬标准。

#### 12 Retrievers

- Vector/MMR/threshold/multiquery/compression 是策略层。
- 自定义 keyword filter 是向量后 Python 过滤。
- MultiQuery 增 Recall 但增成本；Compression 可能删必要信息。

#### 13 RAG

- BasicRAG 是 loader/split/FAISS/retriever/context/LLM。
- Advanced multi-query 无 reranker。
- HybridSearch keyword 只是空格 token 集合交集，vector_weight 未融合。
- ConversationalRAG 进程内 history 无 session/持久化。

#### 14 Callbacks

- Callback 是 instrumentation，不是决策。
- 完整 Prompt/Output 写 JSONL 有敏感数据风险。
- 共享 start_time 不适合并发。
- Queue streaming end/error 未 task_done 可能 queue.join 死锁。

#### 15 Error Handling

- Retry 与 Fallback 分开。
- max_retries 多处其实是 max attempts。
- 外层 retry 与模型内置 retry 可叠加。
- 同模型同 Provider 不能证明真实 fallback；Circuit Breaker 只是单进程 Demo。

#### 16 Performance

- run_in_executor 包装 sync invoke 不等于原生 async。
- gather 无 Semaphore/partial failure。
- 所谓 pipeline parallel 实际文档级并行。
- Cache key 多数缺模型/版本/上下文；SQLite/LRU 可形成隐式多级缓存。

#### 17 Enterprise Projects

- QASystem cache key 只有 question，与 conversation history 冲突；cache hit 不更新 memory。
- DocumentChatbot 实际无 PDF/MD loader/Gradio/Memory。
- MultiAgentWorkflow 本质角色化 LLM + Python 调度，所谓并行实际 for-loop。
- 异常字符串仍会被上层标 COMPLETED，形成虚假成功率。

## 第三部分：LangGraph 逐章技术参考与源码审查台账

原则：每章同时记录 [SRC] 上传源码真正实现、[CUR] 当前官方语义、[ENG] 生产约束。07 目录源文件缺失，不能伪造源码结论。

### 01 StateGraph Core

- StateGraph builder = State schema + nodes + edges；compile 后成为可执行图。Node 读取 State，返回 Partial State Update。
- 正确底层模型：State → Node → Partial Update → per-key Channel/Reducer → New State → Routing；Pregel/BSP 以 superstep 执行，并行节点在 barrier 后合并写入。
- TypedDict 不提供运行时验证/默认值。Node 当前可接收 runtime/context/config，也可返回 Command，不限于单参数 state→dict。
- 基础例子在 Node 内每次重建 LLM；生产应复用依赖。广泛捕获 Exception 并转业务字符串会隐藏真实基础设施故障。
- 源码对 compile validation/optimization/immutability 有过度宣称；有些路径问题是 add_edge/运行时而非 compile 全面发现。
- 静态 fan-out 示例存在 unused router；更严重的并行示例多个节点同时写非 Reducer 的 current_step/data，当前会触发 INVALID_CONCURRENT_GRAPH_UPDATE，而不是 last-write-wins。
- “superstep 计数”示例每节点固定返回 superstep=1，不能累计到 5。
- operator.add 的 list 顺序在并行中不保证；不是交换律 Reducer。
- 源码使用 graph.compile(recursion_limit=...) 已过时；当前 recursion_limit 放 invoke config。
- 静态 interrupt resume 示例过时；现代 dynamic interrupt 使用 Command(resume=...)。
- SimplePregelSimulator 只是教学模型；deep merge reducer 实际浅合并；自定义 checkpointer protocol 过时；监控可变计数器非线程安全；distributed/custom executor 多为伪代码。

### 02 State System

- Optional[T] 与 NotRequired[T] 必须区分；State ≠ Routing。
- Pydantic 示例主要手工实例化/赋值，没有真正把 Pydantic StateGraph 流程演示完整；不要假定每个 Node Update 都自动重新 Pydantic validate。
- 资料混用 Pydantic v1/v2 术语，固定性能数字无依据。
- operator.add list/string 不可交换；截断 reducer 示例把 last100 append 到旧值而不是替换，语义错误。
- config_merge conflict reducer 非交换；in-place reducer 风险高。
- 把 Annotated add 直接叫 Topic 不准确；概念上是 BinaryOperatorAggregate，Topic 是独立 pub/sub channel。
- “LastValue fix”实际把语义改成累计 list，且定义 reducer 未使用。
- 所谓 time travel 只读取旧 snapshot，不是真 replay/fork；真正 replay 用 historical snapshot config/checkpoint_id，fork 常 update_state 后 invoke。
- metadata.source 不等于 Node 名，writes 更能说明谁写了什么。
- approval 模拟不是 HITL。必须区分 State≠Memory、Reducer≠generic merge、Channel≠field、Checkpoint≠Memory。

### 03 Nodes

- Node 是执行单元 + 输入契约 + runtime policy（retry/timeout/cache/error handler），不是单纯函数。
- 当前 Node 可返回 Command，接收 Runtime/Context/Config。纯函数是工程偏好而非框架强制。
- token_count 用 split() 不是真 tokenizer token。
- 订单折扣例子有业务 Bug：volume discount 被后续节点覆盖/最终 reset 0。
- async 示例区分 Node 内并发与 Graph 并行；所谓 LLM batch 实际 gather 多个独立调用，无 provider batch/semaphore。
- 类 Node 的对象 cache/counter 是进程隐藏状态，不属于 Graph State/checkpoint/thread isolation；cache 也不是 LRU/TTL。
- SimpleProcessor chain 两步都读 original input；Runnable Sequence 内部状态不等于 Graph State；heuristic confidence 不是真置信度。
- module-level ChatOpenAI 强耦合；catch-all exception 返回 state 会让 RetryPolicy 看不到 transient failure。
- 手写 retry 的 max_retries 实际 max attempts，存在不可达条件与固定阻塞 sleep。当前 Node-level RetryPolicy/error_handler 更合适。
- ThreadPoolExecutor timeout 检测不等于取消，context manager 会等 worker；当前 sync Node 不能安全进程内强杀，async timeout 更合理。
- cleanup_done 始终 False；batch slicing 本身不提速，threadpool 才是并发；partial failure handling 没真正实现。

### 04 Edges

- Edges 是 scheduling/control rules。源码说一个 Node 只能一个普通出边是错误的：当前 StateGraph 支持多个普通 Edge 静态 fan-out。
- 源码说普通 Edge 与 Conditional Edge 不能共存也过度绝对；Builder 分开存储，技术上可共存但可读性差。
- 多 entry 示例只 START→path_a，path_b 死路。静态 fan-out 要配 Reducer。
- 当前 validate 检查已知 src/target/entry/interrupt，不等于完整 reachability/END 验证；invalid edge 可能 add_edge 时即失败。
- “normal edge 零开销/预分配优化”等无源码依据。
- LLM workflow 把 failure 字符串继续保存并报告 saved=True，业务失败被伪成功。
- add_conditional_edges 的 router 可返回 Hashable/Sequence，async/Runnable；Literal 有助 visualization。缺 route 常见 KeyError。
- 管理审批自动判断，不是 HITL。环境未知默认 prod 是 fail-open 风险。
- 动态 path_map 示例只覆盖部分组合，default 缺失；identity path_map 不能演示 alias/redirect。
- Send 是运行时对已有 Node 动态发 Task，不是改变图拓扑；每个 Task 可有不同 State。
- 当前 add_edge 可用多个 start nodes 表达 ALL-of join；Command 可同时 update + goto/Send。Router purity 是建议而非强制。

### 05 Streaming

- 当前 CompiledStateGraph 默认 stream mode 是 updates，不是 values。StreamMode 包含 values/updates/checkpoints/tasks/debug/messages/custom。
- values 是每 step 完整 state；updates 是 task/node + partial updates，parallel updates 可分开 emit。
- custom 由 StreamWriter 产生；messages 是 LLM messages/token chunks + metadata；可以同时多种 stream mode。
- 源码 README 把 values 当默认、values 数据格式当 node_name→output，存在版本/语义错误。
- 生产不应默认 values：payload 大、PII/State 泄露风险高。
- 某例 list reducer 在 updates 模式下拿到的是 Node update，不是累积完整 list；[-1] 的行为依赖这个语义。
- async consumption 示例节点仍 sync def + sleep，只证明 async consumer/多 run 并发，不是 native async Node。
- 所谓 custom streaming 只是 consumer-side transform，没有 stream_mode=custom/StreamWriter。
- 所谓 token streaming 无 LLM，仅对完成字符串逐字符 sleep，是 fake typewriter。真正 LLM token 使用 messages。
- LangGraph Stream 是事件源，SSE/WebSocket 是传输层；源码没有 backpressure、disconnect cancellation、稳定 event schema。
- Consumer handler error ≠ producer/node error；HTTP streaming 开始后不能再切 500，应发 error event。性能 <5% 等说法无依据。

### 06 Loops & Recursion

- LangGraph “recursion”主要指 Graph Cycle/Pregel steps，不是 Python 函数递归栈；recursion_limit 是 max graph steps/supersteps budget。
- 正确模型：Progress Metric + Exit Conditions + Budgets + Runtime Safety；recursion_limit 是最终 fuse，不等于业务 depth/iterations/tool calls。
- Loop/Retry/Checkpoint/Replay 会放大副作用幂等性风险。
- README 反复使用 compile(recursion_limit=25) 已过时，并自相矛盾地把 graph loop 描述成 Python stack frame。
- 32 中 timeout 只在 Node 完成后检查，是 soft loop deadline；阻塞 Node 可超时很久。所谓 while/pre-check 实际 START→process 后才检查，至少执行一次 Node。
- 33 adaptive_process 原地 append processed 且不 return；失败 item 被移除且无 retry/dead-letter。retry_count 实际 attempt count；“exponential backoff”只打印未 sleep；默认概率使 fail branch 不可达。
- 审批 final level 仍 status=pending；control END 与 domain status 不一致；不是 HITL。训练 loss 最低 0.1 但 convergence 要 <0.01，分支不可达。
- 34 factorial n=0、fib(0) 因 node-first 路由得到错误结果；所谓 memoized Fibonacci 实际 rolling iteration。TreeState 类型与实际 frame dict 不一致。
- “recursive vs iterative graph”两者本质都是 self-loop，传统 stack/performance 结论不适用；merge sort 示例用 Python sorted，并非 graph recursion。
- 35 正确展示 invoke config recursion_limit 与 GraphRecursionError。business max_depth 与 runtime recursion_limit 独立；tracked exceeded 分支正常路径不可达。
- 监控 warnings/alerts 全存 State 会膨胀 checkpoint；nested depth 示例理论 9 次实际 7 次，router annotation/path_map 有不可达 route。
- 36 while START conditional 是正确 0-iteration 模式；for loop 空 items 会 process phantom empty item；nested loop 同样 off-by-one。
- MapReduce 是串行 map-one-item-per-step，不代表 LangGraph MapReduce 必然串行；Send 可并行。batch_size=0 会无限无进展直到 recursion_limit，必须校验 >0。

### 07 Interrupt & Resume

- [SRC] ZIP 中没有真实 37–41 Python/README，只存在 macOS `._` resource fork。禁止伪造源码审查。
- [CUR] dynamic interrupt 典型模式：Node 中 `value = interrupt(...)`，恢复时相同 thread/config + `Command(resume=value)`。
- [CUR] Resume 时 Node 从头重新执行到 interrupt，因此 interrupt 前副作用必须幂等/移动到安全边界。
- [ENG] 07 的知识可由当前官方补充，但必须标明不是上传源码。

### 08 Checkpointer

- Checkpoint 应理解为 Superstep Boundary 的 StateSnapshot + Runtime 信息，不简单是“每 Node 后保存 dict”。
- 当前 StateSnapshot 重要字段包括 values/next/config/metadata/created_at/parent_config/tasks。
- 源码几乎没覆盖 pending writes；当前 Fault Tolerance 可保存同一失败 superstep 中成功 task writes，恢复只重试失败任务。
- get_state/get_state_history 主体正确，history newest first；但源码漏 metadata/tasks。
- thread_id 是 checkpoint chain，不建议直接 user_id；更合理 tenant/user/conversation/workflow 分层。
- 高级会话示例每轮重发 message_count=0，LastValue count 基本一直 1，而 messages reducer 累计多个“消息1”，State 自相矛盾。
- 同一 thread 多次 invoke 到 END 后是 existing thread 上的新 Run，不等于 resume existing execution。
- SQLite 跨进程 persistence 演示成立，但所谓从 11 继续又输入 count=20，实际是新 Run。
- 源码 dynamic interrupt 用 app.invoke(None) 恢复已过时且没有真正使用审批值。
- “多线程并发 SQLite”代码实际 for-loop 串行。当前 SqliteSaver 更适合 lightweight/local，不是高并发生产默认。
- 当前 SQLite checkpoints schema 无 created_at column；README `DELETE WHERE created_at` 会失败。checkpoint_ns 是 namespace，不是时间。
- MIN/MAX(checkpoint_ns) 不能表示 first/last；删除 thread 只删 checkpoints 会遗留 writes。应使用 Saver API `delete_thread`/list。
- 多次 DELETE 后 cursor.rowcount 只最后一次；“10×5=50 checkpoints”把 invocation 当 checkpoint count；性能实际上 runs/s。
- Time cleanup 没真正按时间删；Export/Import 只导出 latest state JSON，非完整 checkpoint/import，且标准 json 不能处理所有 serializer 支持类型。
- CheckpointManager cleanup/export 多为 print stub。Checkpoint DB 是敏感状态存储，要权限、加密、retention、serializer safety。
- Checkpointer ≠ Long-term Store；它是 durable execution memory。

### 09 Config

- 现代边界：State=可变业务状态；RunnableConfig=运行控制；Runtime Context=run-scoped可信上下文；Store=跨 thread 持久数据。
- 当前 RunnableConfig 包含 tags/metadata/callbacks/run_name/max_concurrency/recursion_limit/configurable/run_id 等；不要把 configurable 当万能业务 dict。
- 更标准 import 是 langchain_core.runnables.RunnableConfig；现代业务上下文可用 StateGraph(context_schema=...) + Runtime[Context]。
- thread_id 示例第二次输入 value=30 是新 State update，不是从 11→12。
- 多用户示例每轮 count=0 导致 count 一直 1，而 requests reducer 累积重复请求1。
- ConfigManager 把 config profile name 直接当 thread_id，抽象错误。
- 所谓 compile-time config priority 示例没有真正传 compile config；recursion_limit 应运行时设置。
- 默认 recursion_limit 数值存在版本/runtime surface 漂移，不应硬背 25；生产显式设置。
- 46 自定义 config 示例 Node 实际读 State.environment，configurable.environment 完全未使用。
- Feature Flag 关闭时 Node 仍执行，只是内部行为分支；return {} 不等于 topology skip。
- Multi-tenant 只是不同参数，无 checkpointer/auth/store 隔离；quota 只打印超限不 enforce，且客户端可篡改 quota。
- 未知 environment 静默 fallback development 会产生日志/实际配置不一致，应 fail fast。
- 手写 validation 不是 typed config contract，且 isinstance(True,int) 会通过。
- 动态配置是 invoke 前选择，不是 run 中热更新。merge_configs 只 merge configurable 且 shallow，丢标准 RunnableConfig 字段。
- 所谓 config inheritance 只是两个顺序 Node，没有 Subgraph。real-time update 只是两次 run 之间。
- A/B 用 Python `hash(user_id)%3` 跨进程不稳定，无法 sticky assignment；且只分桶，无 outcome/statistics。
- `value: any` 错把内建函数当类型。AdvancedConfigManager 无版本、审计、并发/租户隔离。
- “Config 不持久化”应精确成“不作为业务 State persistence contract”；部分 config/checkpoint coordinates/metadata 可能被记录。

### 10 Parallel

- LangGraph 并行核心是 Pregel BSP superstep，不等于多核线程模型；同 step actors 执行时看不到本 step 其他更新，barrier 后才合并。
- 静态 START→A/B/C 同 superstep 并行成立；sleep 只能证明等待型重叠，不能证明多核 CPU 加速。
- 多个普通 incoming edges 在对称分支表现像 fan-in，但真正固定 ALL-of barrier 更明确用 add_edge([A,B],D)。
- 所谓 conditional fan-out 实际一次只选 number/text/mixed 之一，是 conditional routing。
- MultiStage 示例证明下一个 superstep 看到合并后的 shared state，不是每 branch 独立 state。
- 并行 list reducer 更新顺序 arbitrary，需要 index 后 sort。
- Command(goto=[Send(...)]) 的 dynamic fan-out 主体正确；Send 对同一个 Node 提交不同 state task，典型 MapReduce。
- 空 items 时没有 map worker，因此 reduce/finalizer 可能不执行；需要定义 0-task 语义。batch_size=0 会 ZeroDivision。
- Nested Parallel 空 group/items 可能跳过 finalizer，初始默认值会掩盖控制流缺失。
- 所谓 priority scheduler 实际只是按 priority 路由到不同 worker，所有 Send 同轮，没有优先队列/先后保证。
- Batch Size 控制 task granularity，不等于 max concurrency；源码完全没有真正设置 RunnableConfig.max_concurrency。
- 50 所谓 Pipeline 是 stage-wise BSP：所有 S1 完成→所有 S2→所有 S3，不是经典时间重叠 pipeline。
- 动态负载均衡没有读取 worker_loads，只按 weight 静态分类；enterprise parallelism=4 只打印，不限制任务。
- 错误处理用返回 state 模拟失败，不是真 exception semantics；retry_queue 收集后直接 END，没有实际 retry。
- Cache miss 后不写 cache，重复 miss 仍请求；“optimal batch size”由用户直接给，没有优化算法。
- 整章缺少 concurrency governance：max_concurrency、fanout budget、provider rate limit、backpressure；不同长度分支也没覆盖 defer=True。

### 11 Subgraph

- 源码绝大多数采用 parent wrapper Node 内手动 child_app.invoke + input/output mapping；几乎没真正展示 compiled subgraph 直接 add_node。
- 两种模式必须分开：不同 schema 用 wrapper mapping；共享 keys 时可直接把 compiled subgraph 作为 Node 共享 Channel。README“父状态不会自动传入子图”过度绝对。
- Validation subgraph 只检查非空/长度，却复用到 email，abc 也可能 email_valid=True，说明代码复用≠业务语义复用。
- Payment transaction id 用 int(amount) 生成，金额相近会碰撞；真实支付需 UUID/idempotency/provider transaction id。
- 文档 batch 是 for-loop 串行，不是 Parallel Send。
- 所谓 recursive tree 只手工 child/grandchild 两层，源码注释承认真递归省略；advanced recursion 又只是 self-loop。
- 审批 level 不改变权限阈值，reject 后仍执行后续 level；return {} 不是 skip；全部是规则自动审批，不是真 HITL。
- 组织结构通过 Python for 串行；每个 division 重新 build/compile department graph，热路径重复编译。
- 53 导入 MemorySaver 未使用；共享状态只是 parent sequential handoff；事件驱动是 list+for；callback 是任务完成后一次性事件列表；双向通信实际 A→B。
- 消息队列没有 enqueue/dequeue/ack/durability；High/Normal/Low 只是分类，不是真 priority scheduling。
- 54 dynamic composition/conditional subgraph 都发生在一个 Node Python loop/if 内，Graph topology 未动态；参数化/factory 每次重新 compile。
- ParameterizedState.multiplier 与 closure multiplier 两个 source of truth，实际只读 closure。
- 55 DDD user validation failed 后固定 flow 仍 order/payment，payment 把 final_status failed 覆盖 completed。
- Order total 299.96，但 Payment amount 硬编码 299.99，domain output/input contract 断裂。
- Service discovery 只是 Python dict；service orchestration 串行；version unknown silent fallback；dependency DFS 只有 visited，不能检测 cycle。
- 所谓 microservice 全同一 Python process，没有网络/独立部署边界；service exception 变 error dict 后上层忽略 status。
- 当前 Subgraph persistence 重要但源码没讲：compile(checkpointer=None/True/False/explicit saver) 对 per-invocation/per-thread/no checkpoint 有不同语义。
- per-thread stateful subgraph 并行重复调用可能 checkpoint namespace 冲突；需要 namespace/isolation。
- checkpoint_ns 区分 root/subgraph；可用 get_state(..., subgraphs=True)、stream(..., subgraphs=True) 观察 nested state/events。
- Parent-level time travel 对默认 child 通常把整个 subgraph 当一个 step；需要更细粒度恢复时设计 child persistence。

### 12 Tools

- 整章大部分是 LangChain @tool/StructuredTool + 普通 Graph Node 手工 invoke，几乎没实际使用现代 ToolNode/tools_condition/AIMessage.tool_calls/ToolRuntime。
- @tool 是 schema/description 包装，不意味着当前代码真的由 LLM 选择；很多例子是 Python if deterministic routing。
- Calculator eval 风险重复出现。Portfolio symbols/shares 用逗号字符串，zip 长度不一致会静默截断；unknown stock price=0 掩盖错误。
- Tool 内调用 Tool 会把内部调用隐藏成实现细节，是否需要独立权限/审计需架构决定。
- 57 DateRange 定义后未传 args_schema，验证完全没作用；regex 也不能验证真实日期；Pydantic v1 @validator 风格。
- SQL StructuredTool 暴露 raw table/columns/where 是危险生产模板；create_order 无 idempotency。
- 58 native async 主体成立，但 Semaphore 未校验 >0；batch_fetch gather 所有 URL 无并发限制；thread wrapper timeout 不安全取消。
- PerformanceOptimizer cache 无 TTL/size/single-flight；mixed optimization 的 cache_get 永远 None，缓存分支永不命中。
- 59 大量 Tool 把异常转错误字符串；手写 retry 捕获所有 Exception + blocking sleep；fallback/cache service 多为固定模拟。
- ToolResult 类未使用，所谓 structured error 仍 json string；`data:any` 类型错误；ErrorLogger 保存完整 context/traceback 有敏感风险。
- 60 sequential chain 只是 Python，不是 Graph；所谓并行关键词搜索实际 for-loop 串行；dynamic tool chain 只生成字符串，ETL 只有 print。
- 61 基本没有 LangGraph 运行逻辑，是协议 JSON schema 教程；OpenAI function_call/role=function 已是旧协议，当前 tool_calls/role=tool。
- OpenAI/Anthropic schema builder 把所有字段 required，不能表达 optional/default；converter 只是字段改名，不是完整跨 Provider adapter；simulator 不执行真实 tool。
- 62 企业 Tool Platform 是纯 Python skeleton；Registry latest 用字符串版本排序；ACL 无 policy 默认 allow，fail-open；Audit/monitor 都内存，未脱敏。
- 当前 ToolRuntime 可注入 state/context/config/store/stream_writer/tool_call_id，身份不应让模型提供。
- Tool 可返回 Command(update/goto)，ToolNode 正确传播；如果更新 messages，必须保留对应 ToolMessage(tool_call_id)。

### 13 Prebuilt Agent

- 真正 ReAct 核心：LLM bind_tools → AIMessage.tool_calls → ToolNode → ToolMessage → LLM → final/loop。
- [CUR] `langgraph.prebuilt.create_react_agent` 在 LangGraph v1 已 deprecated；标准新项目优先 `langchain.agents.create_agent`。底层 ToolNode/tools_condition 仍重要。
- README state_modifier 已过时；当前高层 create_agent 使用 system_prompt + middleware，旧 prebuilt 发展为 prompt/pre_model_hook/post_model_hook。
- 63 消息流 ToolCall/ToolMessage 主体正确，但 calculator 仍 eval；deepseek-chat 示例无显式兼容 base_url，provider config 残留。
- “流式思考过程”只是 graph/message/tool runtime events，不是 hidden reasoning。
- 64 MemorySaver 多轮示例正确地同 thread 每轮只传新 HumanMessage；但“自定义 State 必须手工构图”已过时。
- 消息裁剪简单 messages[-N:] 可能重复 SystemMessage 或拆散 AIMessage(tool_call) 与 ToolMessage。
- 数据分析 Tool 把 list[dict] 转 str 再 regex 抓数字，是脆弱字符串协议。
- “最多重试2次”“重要操作需确认”只写 Prompt，没有 runtime constraint/approval。
- 同一 thread 每轮又把 SystemMessage 放进 messages，长期历史会重复系统提示；更适合 Harness/Middleware 注入。
- EnterpriseAgentManager 每轮遍历完整历史累计 tool_calls，重复统计过去调用；外层重试整个 agent 有副作用重复风险。
- 65 ToolNode 基础/多 tool call 主体正确；当前默认 error semantics 更细，真实 tool runtime exception 不一定默认转 error ToolMessage。
- 所谓 CustomToolNode 实际没继承 ToolNode，手写串行 executor，丢官方 parallel/runtime injection/Command；allowed_tools=set() 因 `or` 变成 allow all，是权限 Bug。
- 66 tools_condition 基础正确；step_count 其实 tool-round count；summary_node 没 summary；sensitive/search/error/human_review 多分支不可达或是假动作。
- 67 实际是 custom StateGraph，不是扩展 prebuilt；preprocess 返回新 HumanMessage 会新增而非替换原消息。
- 输入过长 validation 写错误 AIMessage 后 router 只查“违禁”，仍进入 agent；survey Node 注册无 edge 永不执行。
- Multi-stage 没等用户输入；approval 文案+END 不是真审批；custom data analysis State 字段从未更新。
- EnterpriseAgent 同时 agent→audit 普通 Edge + conditional tools/END，导致 audit 在 tool loop 未结束时也被调度。
- 68 cache/trim/retry/monitor 方向正确但实现教学化；CachedToolNode 使官方并行多 tool call 退化串行，cache key 缺 tenant/context/TTL/size。
- ResilientAgent max_retries 实际 max attempts，并重试整个 agent；ProductionAgent 用 MemorySaver、允许 config=None、SIGALRM 非跨平台且异常路径可能残留 alarm。
- Error 被包装 AIMessage 正常返回；avg response time 分母包含失败但 numerator 只成功，指标错误。

### 14 Multi-Agent

- 大量所谓 Agent 实际同一个 ChatOpenAI + 不同 System Prompt 的角色 Node，准确说 Multi-role Workflow。
- 现代 Multi-Agent 核心是 context engineering：需要 Context Isolation、专业 Tool/Policy、独立 ownership，并非“Agent 越多越好”。
- 69 Parallel roles 主体成立；带 tool 的 agent 只 bind_tools 没 ToolNode/tools_condition，模型若产 tool_calls 会直接 END，工具根本不执行。
- 共享 MessagesState 让所有角色看到全部历史，缺 context isolation。Iterative generator 第二轮主要只看到 reviewer last message，缺 task/draft/review 结构化 state。
- Content revision 无 max revisions，只靠 recursion limit；monitor 原地修改 metrics dict。
- 70 task decomposer 拆 3–5 tasks 但 executor 只做 tasks[0]；agent selector 全0默认 coder。
- Priority queue 测试每 invocation 只有一个 task；load balancing 的 load 是累计分配次数，不是 active load。
- Dynamic agent creation 只是创建 metadata dict + 同一 LLM 串行调用；resource pool 不释放资源，“等待中”却固定执行并 END。
- Project manager 只执行第一 phase。Fault tolerance failed_agents 使用 add reducer只增不清，backup 条件不可达，可能无限 retry。
- 71 Pub/Sub/Queue/Event/Chatroom 全是进程内同步拓扑模拟，没有 broker/ack/durability/async；queue 每轮重置，message_id 基本重复 msg_0。
- Priority queue 每轮重置，普通/重要消息无后续消费；event_handlers 字段未使用。
- 72 基础 Supervisor 实际是 LLM Router。多轮 supervisor 下一轮根本不传 worker output，只问“检查进度”，无法真正监督。
- 任务分解硬编码；质量控制到 revision_count>=3 即 END，即使 approved=False，control/domain state 不一致。
- Priority scheduler 只处理 queue[0]，fallback 条件不可达；worker pool 只分配一个 worker 且不 release。
- 73 “Enterprise”很多是骨架：Gateway/Router/Processor 只有一个业务 LLM；Auth 硬编码凭据，token/role/permissions 进 State。
- HA 重复 failed_agents/backup 不可达 Bug；metrics/log/trace 单进程内存；distributed scheduler 只执行一个 task。
- Config 当 State，大部分 timeout/retry/cache 参数只打印；Audit 内存 list；Compliance 全硬编码 True。
- 客服三个 agent 仍只是 persona labels；Cache 有 TTL 但 key 只有 query，缺 tenant/user/model/policy。
- 整章没有真正 Subagent-as-tool、Handoff、Command.PARENT、agent private state/persistence、dynamic Send agent fanout。
- 当前 Router 与 Supervisor 要区分：Router 通常一次分类/分发；Main Agent/Supervisor 持续持有对话并动态调用 Subagents。

### 15 Error Handling

- 源码体系主要是 Python try/except + 手写 Retry/Fallback；当前 LangGraph 已支持 Node RetryPolicy/timeout/error_handler，把可靠性变成 Runtime Policy。
- 74 捕获 Exception 后 return error state 会让 Runtime 认为 Node 成功，RetryPolicy 看不到失败；应按 Business/Transient/Unexpected 分类。
- 多处直接 append state list、return {**state,...}；并行会增加冲突风险。Error context 保存 traceback/input/user，可能把敏感数据放 State/Checkpoint。
- GraphError 保存整个 state；ErrorHandler 只内存 list，Error ID 秒级可能碰撞；is_retriable 只记录没有实际 retry。
- 75 所有 retry 隐藏在一个 node 内；max_retries 实际 max attempts；大量 sync time.sleep；配置不校验。
- RetryBudget check+record 非原子，全局对象无 tenant/distributed scope；最终 attempt 还检查预算可能用 budget error 掩盖原始失败。
- Idempotent retry 只是进程内 completed dict，无法覆盖 side effect 成功后进程崩溃但 marker 未保存。
- 76 fallback 思路有价值，但 catch all exception 会掩盖 bug/auth；default value 可能与正常 None 不可区分。
- Cache fallback 测试“第二次应缓存”不准确：逻辑仍先 primary，失败才 cache；cache 只本地。Dynamic degradation 只选 tier，不会 tier fail 后继续降级。
- 77 checkpoint recovery 示例实际上不会失败，更没有恢复；只是 MemorySaver 正常跑。真正 fault recovery 应依赖 checkpoint/pending writes。
- State repair 用 bare except；Saga operation 永远成功、compensation 不可达且只是 logger；整个 Saga 藏一个 node，无法 durable step recovery。
- 所谓断点续传是手工构造 partial_state，不是真 checkpoint resume；整个剩余 batch 在一个 Node for-loop，中途崩溃无法细粒度续。
- last_processed_id 不存在时 start_idx=0 但保留旧 processed_count，数据一致性错误。
- 78 CircuitBreaker 基本状态形状成立，但 half-open failure 不清 success_count，success threshold 不保证连续；所有 Exception 都计 failure。
- TokenBucket/monitor 无并发保护；health check 无 timeout。综合 FaultTolerantService 每次 Node 调用重新创建 breaker/limiter/monitor，保护状态每请求重置，核心机制基本失效。
- HealthChecker 创建后未使用；文件声称 timeout 但没有 timeout 实现。

## 第四部分：PythonProjectLGDemo 综合项目审查

- 真实主图：START → entrance → llm；llm 有 tool_calls → tools → llm；无 tool → complete → END。它是一个有效最小 ReAct Tool Loop。
- `retry` Node 被注册但没有任何 Edge；`should_retry()` 也未接入，而且逻辑反向：未达最大次数时返回 proceed，达到最大/已完成时反而 retry。
- 自动 `get_graph()` 图与 Mermaid 都显示 retry 为孤立 Node；手工美化图直接隐藏 retry。拓扑事实以真实 wiring/自动图为准。
- 源码硬编码 API credential/base URL/model，而环境变量读取被注释；用户提示却说设置环境变量。Secret 还残留在 `.pyc`，需要轮换与清理。
- Calculator 继续使用 eval(model-generated expression)。
- Node 标注 `-> GraphState` 但实际返回 Partial Update，类型不精确。
- `retry_count: Annotated[int, operator.add]` 用 entrance return 0 不能重置旧 thread 的计数。
- Tool wrapper 无条件写 `tool_call_result="success"`，即使 Tool 返回错误字符串也算 success。
- LLM 和 ToolNode 在热路径反复创建；生产应复用/DI。
- graph.stream 未指定 mode，却注释为“每个节点后的状态快照”；当前默认 updates。
- MemorySaver 只提供 checkpoint 基础；项目没有真正 interrupt/resume/get_state_history，多轮对话 run_example 也只演示一轮。
- `draw_mermaid_png()` 与 Graphviz/PyGraphviz 依赖说明混淆；中文字体所谓“成功设置”只是写 rcParams，不保证字体存在。
- `.idea` 绑定开发机绝对 Python 环境；`.idea/.gitignore` 忽略 workspace.xml 但 ZIP 仍打包。`.pyc`/`__pycache__` 不应进入交付。
- 作为教学原型可用，但 Retry、Secret、Security、Persistence/Resume、状态语义、发布卫生均未达到生产。

## 第五部分：企业项目经验（GPYC-V2 与 LC ReAct Agent）

### 1. GPYC-V2：从普通 ML 服务迁移来的 Agent 工程经验

- GPYC-V2 不是 Agent，而是 LSTM 股票预测 + FastAPI + Docker + Prometheus/Grafana/AlertManager；价值在服务化/长任务/监控。
- 每请求重新训练模型、async endpoint 中同步训练会阻塞 Event Loop；长任务应 Job/Queue/Worker 化。
- Scaler 先 fit 全数据再 split 存在数据泄漏；最终 forecasting model 与评估 model 生命周期也未分离。
- 预测日期 last_date+1 calendar day 不等于下一个交易日。
- 前端 localhost API、CDN、Dockerfile COPY 缺 metrics.py、开发源码 mount、health 只看进程、告警/通知配置漂移，都是部署审查要点。
- API 无 Auth/Rate Limit/Quota，任何访问者可触发高 epoch 训练，形成资源 DoS。

### 2. LC ReAct 股票 Agent：真正 Agent 原型的关键教训

- 真实使用 create_react_agent + AgentExecutor + 6 个股票 Tool + FastAPI/SSE/Docker，是完整 Agent 应用原型。
- 设置 parsing error、max_iterations、max_execution_time 至少建立 Loop Bound。
- 重大问题：Secret 进入源码/Compose/测试；没有 Memory；Tool 参数仍用字符串 split；错误自然语言；ReportGenerator 未真正成为代码 Gate。
- 历史/技术/波动率多 Tool 重复抓取 AKShare，应抽 MarketDataService + snapshot/TTL cache。
- Prompt 要求新闻/情绪/资金流但无对应 Tool，能力需求与 Tool Set 不匹配。
- 真实报告出现 Tool 未提供的布林带、6日 RSI、行业估值，证明“Prompt 禁止编造”不能保证 Grounding。
- 数据 freshness 缺 Gate，曾基于旧数据生成新的实时交易计划。
- SSE 主要 analyzing/result/error，是 Job Status Streaming，不是完整 Thought/Tool/Token streaming。
- Agent 初始化失败时 health 仍 200，Readiness Bug。

## 第六部分：Skill 工程化专题完整收敛

### 1. Skill 的工程本质

- 不是高级 Prompt 写法，不等于 Tool，也不是 LangGraph/LangChain 专属概念。
- 它把 LLM 的不确定推理能力约束在确定的输入、上下文、策略、工具、输出、失败与观测边界。
- Agent 决定“用哪个能力”，Skill 在规则下完成一类复杂认知任务，Tool 执行具体操作。
- “Tool 是确定性”更合理地理解为职责/协议确定，而不是内部绝不调用 LLM；关键是 Tool 不拥有上层任务控制权。

### 2. Skill 六要素与扩展八要素

| 维度 | 必须回答的问题 |
| --- | --- |
| Input Contract | 字段、类型、必填、范围、格式、业务合法性 |
| Context Boundary | 可看哪些 History/State/Memory/RAG/tenant data |
| Reasoning Policy | 多轮/Reflection、允许的 Tools、最大 calls、Token/Cost/Time budget |
| Output Contract | 结构化状态、数据、错误、Evidence、用户文案 |
| Failure Strategy | Retry/Fallback/Abort/Need Human/Degraded |
| Observability | calls/success/latency/token/cost/error distribution |
| [ENG] Version & Compatibility | skill_id/version/schema version/policy version/eval suite |
| [ENG] Security & Lifecycle | permission/idempotency/retention/deprecation/rollback |

### 3. Skill 反模式

- 一个 Skill 什么都干：分析、决策、执行、汇总，重新变成 Agent。
- Skill 只是 Prompt Wrapper，没有输入校验、失败策略、输出结构。
- Agent 同时可见 Skill 与所有底层 Tool，导致 Skill Policy 被绕过。
- Skill 输出只有自然语言，上层靠字符串解析状态。
- Skill Context 默认拿整个会话/整个 State，形成隐式耦合与 PII 泄露。

## 第七部分：API 版本漂移与当前行为登记

| 主题 | 上传资料/旧写法 | 当前优先理解 |
| --- | --- | --- |
| 标准 ReAct Agent | `langgraph.prebuilt.create_react_agent` | [CUR] 新项目优先 `langchain.agents.create_agent`；ToolNode/tools_condition 仍用于自定义 Graph |
| Agent Prompt 定制 | `state_modifier` | [CUR] create_agent 使用 `system_prompt` + middleware；旧 prebuilt 演进为 prompt/pre_model_hook/post_model_hook |
| recursion_limit | `graph.compile(recursion_limit=...)` / 固定默认25 | [CUR] invoke/stream config 中设置；语义是 graph step budget；默认值存在版本 surface 漂移，生产显式设置 |
| stream default | values | [CUR] CompiledStateGraph 默认 updates |
| interrupt resume | `app.invoke(None, config)` | [CUR] dynamic interrupt 使用 `Command(resume=value)`；Node 从头 re-execute |
| Context | 大量业务数据塞 configurable | [CUR] StateGraph `context_schema` + `Runtime[Context]` 表达 run-scoped context |
| RunnableConfig import | `langgraph.config.RunnableConfig` | [CUR] 更标准 `langchain_core.runnables.RunnableConfig` |
| SQLite Checkpointer | “生产推荐” | [CUR] lightweight/local/demo/small deployment；高并发生产按需求用 Postgres 等 |
| Checkpoint count | 每 node / 每 invoke 一个 | [CUR] superstep snapshots + task writes；一次 run 可多个 checkpoints |
| Graph recursion | Python 调用栈/业务递归深度 | [CUR] Pregel graph steps/supersteps budget |
| ToolNode Error | 所有 tool exception 自动 error ToolMessage | [CUR] 当前默认更细；真正 runtime exception 不一定吞，按 handle_tool_errors/handler 配置 |
| Pydantic validators | `@validator` | [CUR] Pydantic v2 优先 `@field_validator`/`@model_validator` |

## 第八部分：可直接放入项目的技术模板

### 1. Agent Runtime State 模板

```python
class AgentState(TypedDict):
    request_id: str
    session_id: str
    user_goal: str
    messages: Annotated[list, add_messages]
    plan: list[PlanStep]
    current_step: int
    tool_results: dict[str, ToolResult]
    evidence: list[EvidenceItem]
    approvals: list[ApprovalRecord]
    retry_budget: RetryBudgetState
    errors: list[ErrorRecord]
    final_output: FinalOutput | None
    status: Literal["running", "success", "failed", "need_human"]
```

### 2. Runtime Context 模板

```python
class RuntimeContext(TypedDict):
    tenant_id: str
    user_id: str
    roles: list[str]
    locale: str
    policy_version: str
    tool_scope: list[str]
    # 数据库/HTTP client 等可信依赖可通过 Runtime 注入，不暴露给模型参数
```

### 3. Tool Manifest 模板

```yaml
tool_id: orders.get_status
version: 2.1.0
description: 查询订单当前状态；不修改订单
input_schema: OrderStatusInputV2
output_schema: ToolResult[OrderStatus]
auth_scope: [orders:read]
side_effect: false
timeout_ms: 3000
retry:
  max_attempts: 3
  retry_on: [timeout, rate_limit, connection]
cache:
  ttl_seconds: 15
  scope: tenant
audit: true
evidence_source: orders-api-v3
```

### 4. Skill Manifest 模板

```yaml
skill_id: refund.assessment
version: 1.4.0
input_schema: RefundAssessmentInputV3
output_schema: RefundAssessmentResultV2
context:
  allow: [order_summary, customer_risk, refund_policy]
  deny: [raw_access_token, unrelated_chat_history]
reasoning:
  max_rounds: 3
  max_tool_calls: 6
  max_tokens: 12000
  deadline_seconds: 30
tools:
  allow: [orders.get, policy.search, risk.check]
  deny: [payment.refund.execute]
failure:
  retryable: [dependency_timeout]
  need_human: [policy_conflict, high_risk]
observability:
  metrics: [success_rate, latency, token_cost, error_code]
eval_suite: refund-regression-v5
```

### 5. Evidence 与 Claim 模板

```json
EvidenceItem = {
  "evidence_id": "...",
  "source": "orders-api",
  "source_version": "v3",
  "timestamp": "...",
  "freshness": "fresh",
  "field": "refund_status",
  "value": "eligible",
  "confidence": 1.0,
  "permissions": ["tenant:xxx"]
}

ClaimCheck = {
  "claim": "该订单符合退款条件",
  "evidence_ids": ["..."],
  "supported": true
}
```

### 6. Error Record 模板

```json
{
  "code": "UPSTREAM_TIMEOUT",
  "category": "transient_dependency",
  "retryable": true,
  "attempt": 2,
  "max_attempts": 3,
  "component": "orders.get_status",
  "trace_id": "...",
  "safe_message": "订单服务暂时不可用",
  "internal_detail_ref": "secure-log://..."
}
```

### 7. Streaming Event 模板

```json
{
  "event_id": "...",
  "trace_id": "...",
  "type": "tool.end",
  "component": "orders.get_status",
  "status": "ok",
  "timestamp": "...",
  "duration_ms": 84,
  "data": {"summary": "..."},
  "error": null
}
```

### 8. Multi-Agent / Handoff Contract 模板

```json
handoff = {
  "from_agent": "supervisor",
  "to_agent": "research_agent",
  "task": "核实目标公司的最近财报事实",
  "context_projection": ["company_id", "time_range", "known_claims"],
  "expected_output_schema": "ResearchEvidenceBundleV2",
  "deadline_seconds": 45,
  "return_to": "supervisor",
  "shared_memory": false
}
```


# 附录 B：高频源码反模式索引

## B.1 把“状态文案”误当成控制流

典型形式：

```python
return {"status": "waiting"}
# 但 Graph 固定 edge 仍继续 execute
```

状态字段必须由 Router/Command/Edge 消费，否则它只是数据。

## B.2 把 `return {}` 误当成 Skip

Node 已被调度后返回空 Update 仍算执行；真正跳过必须在前一控制节点决定不调度它。

## B.3 把 Prompt 约束误当 Runtime Enforcement

“最多重试 2 次”“高风险先确认”“只允许某些 Tool”若只写在 System Prompt，不具备确定性保证。

## B.4 把同一 LLM 不同 Prompt 误称独立 Multi-Agent

如果没有独立 Tool/Context/State/Memory/Policy/Ownership，更准确叫 Multi-role Workflow。

## B.5 把 Python for-loop 模拟成动态 Graph

一个 Node 内 `for child_app.invoke()` 不等于 LangGraph Dynamic Fan-out；Graph Runtime 仍只看到一个 Node。

## B.6 把 `eval()` 当计算器

任何 model/user-generated expression 都不能直接进入 Python `eval()`。

## B.7 把本地 dict/list 当生产治理基础设施

进程内 cache、audit、metrics、breaker、rate limiter 在多 Worker/重启/并发环境下都有生命周期和一致性问题。

## B.8 把 README/注释当实现事实

上传源码多次出现“并行/重试/恢复/微服务/人工审核”标题，但真实 Graph 没有 Edge、没有 ToolNode、没有 interrupt 或只是 print。以实际 Wiring、运行图和数据流为准。

# 附录 C：当前 API 版本敏感点

截至整理时的当前官方语义重点：

- LangGraph `StateGraph` 是 Builder，Node 核心签名是 State → Partial State Update；支持 `context_schema`。
- `add_node()` 当前支持 `retry_policy`、`cache_policy`、`error_handler`、`defer`、`timeout` 等 Node Policy。
- `RetryPolicy.max_attempts` 包含第一次调用。
- `ToolNode` 仍用于自定义 Tool-calling Workflow，支持并行 Tool Calls、错误处理、State/Store/Runtime 注入和 `Command`。
- `ToolRuntime` 与普通 Node `Runtime` 不同，额外包含 state/config/tool_call_id 等工具执行上下文。
- 标准 ReAct Agent 当前优先使用 LangChain `create_agent`；旧 `create_react_agent` 属于迁移/弃用方向。
- `recursion_limit` 是 Graph/Pregel step budget，不是 Python 栈深度，也不等于业务最大迭代次数。
- Node 强制 timeout 当前只适合可取消 async 节点；同步函数不能在进程内安全强制取消。
- Subgraph 的 persistence/checkpointer policy、namespace、`subgraphs=True` state/stream inspection 是现代 Subgraph 设计的重要部分。

项目实际编码前应对锁定的 `langchain/langgraph` 版本再次查看官方 Reference，避免将教学资料中的旧签名直接复制到新项目。

# 附录 D：资料来源

本手册综合的上传资料包括：Agent 原理、Agent 架构、Day 1–6 课程、工程化 Agent、企业级 Agent 技术体系、安全实践、Prompt 工程、RAG、向量数据库、评估监控、综合项目设计、LangChain 组件源码归档、LangGraph 源码归档、GPYC-V2 工程项目、LC ReAct 股票 Agent、PythonProjectLGDemo，以及《Skill 的工程化本质、结构设计与落地方法》。

其中 LangGraph `07_interrupt_resume` 在 ZIP 中缺少真实源码文件，相关机制未作为上传源码事实补写。

# 结语：把 Agent 做成软件系统，而不是 Prompt Demo

最终开发自己的 Agent 时，可以不断问四个问题：

1. **这一步的控制权应该属于模型，还是应该属于代码/Workflow？**
2. **这份数据属于 State、Context、Memory、Store、RAG Evidence 还是 Checkpoint？**
3. **这个能力应该是 Tool、Skill、Subgraph、Agent 还是独立 Service？**
4. **如果模型、Tool、网络、进程或人工流程失败，系统如何确定性恢复而不重复副作用？**

只要这四个问题在架构中有清晰答案，Agent 就会从“模型能跑”逐步变成“系统可开发、可测试、可恢复、可治理、可上线”。
