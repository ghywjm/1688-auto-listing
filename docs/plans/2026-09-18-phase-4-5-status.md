# Phase 4-5 实施状态与后续计划

## 当前结论

Phase 3 属性本轮真实验收已通过。定时开售字段暂不作为后续主链阻塞项，保留为独立平台契约专项。

Phase 4 的核心代码已经接入，并完成离线 Golden 与定向回归。Canonical Dynamic Schema 本轮补齐了 `reload=true` 后的强制确认：当调用方只提供一轮 probe 时，完整 Schema reload 后会复用同一组提交值再请求一轮，不把第一次局部响应误判为收敛。

2026-09-19 已补齐贝雷帽的真实标题和图片结果，并完成真实 DraftAssembly/Payload 端到端验收。综合任务 `phase4-beret-assembly-20260919b` 已进入 `READY_FOR_PUBLISH`，21 张图片上传至 1688 相册，最终 Payload 校验问题为 0；任务设置 `auto_publish=false`，未调用正式发布。

2026-09-19 已用同一综合任务完成主 Agent 真实验收。持久 Session `phase5-beret-agent-20260919a` 从同一任务读取正式标题、属性 V2 和图片产物，三路汇合后复用既有 Draft/Payload，最终停在 `publish_decision=CONFIRM`、`waiting_for=USER`；注入的发布函数未被调用，`published_item_id` 仍为空。

2026-09-18 复测已补齐辅助关键词来源的降级契约：SYCM 和搜索下拉词分别隔离失败，每个查询把 `source/query/error` 写入 `KeywordPool.source_failures`，其他成功来源和同行核心词继续进入下游。商品名与核心词相同时先去重，避免重复调用同一外部接口。同行图搜解析仍是标题核心证据，失败时不会被辅助来源降级伪装成成功。

## Phase 4 验收门

- [x] `DynamicSchemaSubgraph` 增量合并、完整 reload 和相邻哈希收敛。
- [x] `reload=true` 后强制下一轮确认。
- [x] 二级、三级级联 Schema 的测试覆盖。
- [x] `PricingSkuCompatibilityProtocol` 统一 DraftAssembly 与 Payload 的报价校验。
- [x] 数量报价三档阶梯、起订量递增、单价不升高和库存校验。
- [x] 数量报价 bootstrap：规格报价形态初始化 SKU，再切回数量报价。
- [x] 最终数量报价 Payload 的 `quotationType=2`、`priceRange`、`skuTable`、`totalSales` 契约测试。
- [x] SYCM/搜索下拉词辅助来源失败时结构化降级，不中断关键词池。
- [x] 同一 seed 去重，单个下拉词 seed 失败不影响其他 seed 的成功结果。
- [x] 贝雷帽真实 DraftAssembly：标题、属性、图片三路汇合。
- [x] 贝雷帽真实 PayloadWorkflow：相册上传、最终 Schema 预检和 READY_FOR_PUBLISH。

## Phase 5 执行顺序

1. [x] 恢复标题外部服务的 1688 登录态，运行贝雷帽标题能力图，保存真实 `title_result.v1.json`。
2. [x] 运行 Coze 图片分支，保存主图、详情图、SKU 图和精确 SKU binding key。
3. [x] 将 Phase 3 的真实属性结果与标题、图片结果交给 `DraftAssemblyWorkflow`。
4. [x] 核对运营 Excel、实时运费模板、三档报价、4 个真实 SKU、库存 57897 和件重尺。
5. [x] 运行 `PayloadWorkflow.prepare`，完成图片相册上传和 asset-bound Schema 收敛，只生成发布参数，不自动发布。
6. [x] 用同一任务验证 `ListingAgentGraph` 的三路 fan-out/join、外部等待、人工确认和服务重启恢复。
7. [x] 完成 `PublishDecision`、`PUBLISH_UNKNOWN` 和发布状态机保护测试。

## 当前真实阻塞

Phase 4 当前无真实阻塞。首次 Payload 预检发现属性解析器丢弃了实时 Schema 自带的默认发货地址，导致 `SCHEMA_REQUIRED`；现已保留 Schema 默认值 `34061084` 并增加回归测试。

Phase 5 已按权威开发文档完成，当前无业务阻塞。真实发布验收和 Legacy 删除属于 Phase 6；Phase 5 验收本身没有调用发布接口。LangGraph checkpoint 重载会提示未来严格 msgpack 模式需要注册项目领域模型，这是后续兼容性技术债，不影响当前恢复与验收结果。

2026-09-19 已取得真实发布授权并完成一次 1688 发布。商品 ID `1084305610578`、状态 `PUBLISHED`、质量分 `65`，详情页返回 HTTP 200；任务数据库已进入 `PUBLISHED`，`published_item_id` 和固定 Payload SHA 均与远端回执一致。定制服务已由属性工作流选择“包装定制 / opp袋”，并通过发布后按 `offerId` 查询返回的 `offerCustomServiceValueIds=[5769363]` 确认绑定成功。

## 后续 Phase 6

- [x] 至少一次真实 1688 发布成功。
- [x] Browser `waiting_for_human` 恢复完成真实验收。
- [x] 满足删除条件后清理 Bailian Title、旧 Attribute/Coordinator/Directory canonical 路径。

### 2026-09-21 人工等待恢复实施进度

- 属性图对同行任务每次只查询一轮。`WAITING_FOR_HUMAN` 保留原 `peer_task_id` 和 SQLite checkpoint；未经明确恢复不会继续查询，也不会重新 POST 创建图搜任务。
- 本地属性网关、执行账本和 v2 属性状态均可持久表达 `WAITING_USER`；后台刷新不会越过人工门槛。`POST /api/v2/tasks/{job_id}/workflows/attributes/resume-human` 需要传入与等待快照一致的 `peer_task_id`。
- 原同行服务实际提供 `POST /api/v1/tasks/{task_id}/resume`。恢复前先调用 `browser/prepare` 确认 `ready`，再恢复原任务；连接中断或平台返回冲突时只核对原任务状态。Agent Session 的 `HUMAN_ACTION` 可以经 `GET /api/v2/agent/sessions/{session_id}/interactions` 查询，并通过 `POST .../{interaction_id}/resolve` 处理及安排同一 checkpoint 续跑。
- 人工恢复的 Agent run 在后台刷新属性任务，等到完整属性产物、再次人工等待或明确失败后才恢复主图，避免主图先于属性线程醒来而永久停在外部等待。已批准的恢复标记在属性图写入结果后才消费；进程在批准与执行之间退出时可从原 checkpoint 继续。
- 离线测试覆盖了人工等待、网关/主图跨实例恢复、任务 ID 校验、状态持久化和恢复响应丢失；`tests/unit` 与 `tests/golden` 全部通过，既有 1 项跳过。
- 真实同行服务任务 `c47851ff-bb6a-4b87-bd86-be592af6f62a` 使用贝雷帽主图与“成人帽”筛选完成采集，状态为 `completed`，但该轮没有进入 `waiting_for_human`，因此当时不能作为人工恢复验收。
- 2026-09-21 用独立 Edge profile 和 8501 端口触发了真实 `verification_required`：同行任务 `a1de306e-f04d-427c-b80d-de67bdc6335f` 返回 `waiting_for_human`。属性图在此前先读到 `RUNNING`，下一轮读到人工等待时误入 `clean_peer_data` 并因缺少 `peer_raw` 失败；已将轮询和中断拆为独立节点，新增 `RUNNING → WAITING_FOR_HUMAN → RUNNING → COMPLETED` checkpoint 回归，离线全量测试通过。原失败 checkpoint 不计入成功验收。
- 修复后新同行任务 `cdf61549-29f9-4702-9a88-242bba2cb440` 因专用 Edge 上下文在两次任务之间关闭而返回 `failed`（`BrowserContext.new_page: Target page, context or browser has been closed`）；该轮仍未通过，随后由最终任务完成真实验收。
- 主 Agent 的进程重启恢复已有独立测试与验收。按开发设计第 8 节上下文，Phase 6 的“服务重启恢复”指 `AgentRunScheduler` 与主 Agent checkpoint；同行服务 `TaskQueue` 自身仍为内存队列，外部同行服务进程重启会丢失待人工任务，这是独立的可靠性改进项，不计入本轮 Legacy 删除门槛。
- 2026-09-21 修复同行服务 multipart 生命周期：任务处于 `waiting_for_human` 时保留服务管理的主图，恢复完成、失败或服务关闭后再清理。真实任务 `72819403-ff51-4aa6-8259-3af264754d91` 经人工登录后以同一 task ID 从 `waiting_for_human` 恢复为 `completed`，产出 8 个同行；清洗保留 8 个同行，生成 259 个候选值和 37 个属性统计。1688 类目、Schema 和动态属性阶段因不属于此门槛而未调用。

### Legacy 删除门槛

设计文档列出的删除前置条件已经全部满足。2026-09-21 完成 canonical runtime 清理：`run_server` 不再装配 `AttributeAiWorkflow`、`DirectoryAiWorkflow` 或 `WorkflowProgressService/Coordinator`；`ListingAgentGraph` 直接运行 `TitleCapabilityGraph` 和 `AttributeCapabilityGraph`，Coze 图片由独立 `ImageDirectoryCapability` 按单次 tick 提交或查询。`AgentRunScheduler` 对 `WAITING_EXTERNAL` 持久化后自动唤醒同一 run，服务重启也会恢复该状态。

`DraftAssemblyWorkflow` 的正式入口现直接接收 `TitleCapabilityResult`、`AttributeCapabilityResult` 和 `ImageGroups`。标题必须同时满足 `publishable=true` 与 `selected_title` 非空，属性必须携带通过门禁的完整 `AttributeWorkflowOutputV2`；正式路径不再从百炼标题、旧属性工作流或三路总 Reader 读取结果。旧 AI/属性/目录 HTTP 路由仍保留稳定兼容响应，但服务启动不会为它们创建旧主链依赖，统一三路刷新接口返回未配置，不再推进业务状态。

本轮没有再次调用 1688 发布接口。真实发布、定制服务绑定、`PUBLISH_UNKNOWN`、Browser 人工恢复和既有贝雷帽 Draft/Payload 证据均保持不变；Legacy 清理通过完整 `tests/unit` 与 `tests/golden` 回归、服务生命周期恢复测试和 typed DraftAssembly 回归验收。

## 证据

- Phase 3：`data/audits/phase3-beret-20260918f/acceptance-report.json`
- Phase 4 Golden 与定向测试：`tests/golden/`、`tests/unit/test_dynamic_schema_subgraph.py`、`tests/unit/test_pricing_sku_compatibility.py`
- 辅助来源降级测试：`tests/unit/test_keyword_flow_logic.py`
- 贝雷帽 Phase 4-5 验收：`output/phase4-beret-assembly-20260919b/acceptance-report.json`
- 主 Agent 三路汇合验收：`output/phase4-beret-assembly-20260919b/agent/phase5-acceptance.json`
- Phase 6 真实发布验收：`output/phase4-beret-assembly-20260919b/phase6-publish-acceptance.json`
- Phase 6 Browser 恢复验收：`data/audits/phase6-browser-resume-20260921/acceptance-report.json`
- 最终发布参数：`output/phase4-beret-assembly-20260919b/publish_payload.json`
- 本轮全量离线回归：`tests/unit` 与 `tests/golden` 全部通过，1 项按既有条件跳过。
