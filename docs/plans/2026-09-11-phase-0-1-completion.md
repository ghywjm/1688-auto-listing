# Phase 0/1 完成实施计划

**目标：** 按 Agent 重构开发文档关闭 Phase 0 Golden Gate 与 Phase 1 基础设施 Gate，并用真实测试结果验收。

**架构：** Agent Session、Task 与 LangGraph checkpoint 使用独立 SQLite 数据库。Session 素材在 commit 前由 SessionAssetStore 管理，TaskCommitService 通过持久化 commit intent 把素材固化、Snapshot V2、Task 创建、状态推进和 Session 关联组成可恢复的幂等流程。Scheduler 只恢复持久化标记为可运行的 Session，主 Graph 使用稳定的 `session_id` 作为 checkpoint thread id。

**技术栈：** Python 3.12、Pydantic v2、SQLite、FastAPI、LangGraph、pytest。

---

## 任务 1：恢复 Phase 0 基线

- [x] 修正 `officialLogistics.skuInfo[].sku_props` 的 Golden 断言，覆盖 `saleProp`、`skuTable` 与物流 SKU 的负 ID 一致性。
- [x] 恢复 `auto_listing.config` 的公共导入契约，使全量测试可收集。
- [x] 运行 `tests/golden`，要求无失败、无跳过。

## 任务 2：实现稳定的 TaskInputSnapshotV2

- [x] 先写文件顺序、字段顺序和重复构建不影响 SHA-256 的失败测试。
- [x] 保留 V1 模型和 builder，新增 V2 模型、canonical JSON 与 builder。
- [x] 验证 V1 兼容测试与 V2 稳定性测试。

## 任务 3：实现 SessionAssetStore

- [x] 先写素材新增、列出、删除、同内容幂等、路径安全和重启读取测试。
- [x] 使用 SHA-256 标识内容、临时文件加原子替换，并保存每个 Session 的素材元数据。
- [x] 图片和视频验证复用 InputUploadService 的校验规则；commit 时转换为其 materialize 输入。

## 任务 4：重写可恢复 TaskCommitService

- [x] 先写正常提交、重复提交与“Task 已创建但尚未关联”故障恢复测试。
- [x] 固定执行顺序：intent、素材固化、Snapshot V2、Task 创建或校验、`CONTEXT_READY`、Session 关联、intent 完成。
- [x] Repository 增加 intent 查询/更新、待恢复 intent、Session Task 查询与事件接口。

## 任务 5：补齐 Agent API 与真实依赖注入

- [x] 先写 Session create/message/assets/commit/events 的 API 行为与重启恢复测试。
- [x] 路由依赖全部从 `request.app.state` 读取，不实例化 Protocol。
- [x] `create_app` 和 CLI builder 注入 Session Repository、Asset Store、Commit Service 与 Scheduler。

## 任务 6：补齐 Scheduler 与主 Graph 恢复

- [x] 先写 Scheduler 重启扫描与节点失败后从 checkpoint 继续的测试。
- [x] 持久化 run 状态，在应用启动时恢复可运行 Session 和未完成 commit intent。
- [x] 主 ListingAgentGraph 通过 SQLite checkpointer 编译，固定 `thread_id=session_id`。

## 任务 7：Gate 验收

- [x] 运行 Phase 0 Golden、Phase 1 定向测试和全量 pytest。
- [x] 运行 Ruff、MyPy 与 `git diff --check`。
- [x] 逐项对照开发文档 Gate，只报告有新鲜命令证据的完成项和剩余问题。

## 2026-09-11 实时验收记录

- Phase 0 Golden：`45 passed`，无跳过。
- Phase 1 定向 Gate：`48 passed`。
- 全量 pytest：进度 100%，退出码 0，4 个预期跳过项。
- Ruff：`All checks passed!`。
- MyPy：`Success: no issues found in 144 source files`。
- `git diff --check`：退出码 0。
