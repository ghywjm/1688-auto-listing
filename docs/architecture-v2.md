# v2 架构与依赖规则

## 目标

v2 以单一任务聚合、版本化工作流契约和可替换端口为核心。业务规则不依赖 FastAPI、
SQLite、具体工作流厂商或 1688 HTTP 实现，使各层可以独立测试和迁移。

## 分层

```text
web / app
    ↓ 只调用应用端口与编排服务
orchestration
    ↓ 组合领域状态、业务服务与端口
services
    ↓ 纯转换、解析和校验
domain + application/contracts

adapters ─┐
storage ──┴─ 实现 application/ports，不被领域层反向依赖
```

| 层 | 职责 | 不允许承担的职责 |
| --- | --- | --- |
| `domain` | 任务状态、草稿、Payload、异常和保留规则 | HTTP、文件、数据库或厂商 SDK |
| `application` | 版本化跨进程契约与依赖倒置端口 | 流程编排和平台实现 |
| `services` | Schema 解析、结果组装、图片校验、Payload 映射 | 任务状态持久化和路由 |
| `orchestration` | 幂等、恢复、状态推进和发布安全边界 | FastAPI 请求对象 |
| `adapters` | 1688、聚水潭和属性工作流 HTTP 实现 | 任务生命周期决策 |
| `storage` | SQLite 元数据、JSON 审计产物和原子文件写入 | 业务状态跳转规则 |
| `web` | HTTP 契约、认证和错误码映射 | 直接实现业务规则 |

跨层依赖以 `application/ports.py` 中的 `Protocol` 表达。替换数据库、远程工作流或发布
映射器时，应新增端口实现，不应把供应商字段扩散进领域模型。

## 主流程与状态

```text
CREATED
  → CONTEXT_READY
  → WORKFLOWS_RUNNING
  → RESULTS_READY
  → DRAFT_READY
  → ASSET_PREPARING
  → READY_FOR_PUBLISH
  → PUBLISHING
      ├─→ PUBLISHED
      ├─→ PUBLISH_REJECTED → DRAFT_READY
      └─→ PUBLISH_UNKNOWN
```

- 属性工作流输入与输出保存在 `pipeline/*.v1.json`，重复调用必须与已锁定输入一致。
- 草稿通过 `revision` 乐观锁保护；属性结果组装成功后由流水线自动确认。
- 图片只在 `TemporaryImageWorkspace` 中短暂存在，正常和异常路径都会释放。
- 发布参数由草稿 revision、Schema hash 和 Payload SHA-256 三重绑定。
- 发布前写入意图，成功、明确拒绝和未知结果分别保存独立回执。
- `PUBLISH_UNKNOWN` 需由运维人工核对远程结果；普通发布入口不会重发，当前不提供自动恢复 API。

## 持久化边界

```text
output/
  .state/tasks.sqlite3       # 任务元数据、revision、状态事件、保留期限
  <task-id>/
    pipeline/                # v1 输入与输出契约快照
    draft.json               # 平台无关商品草稿
    schema*.json             # Schema 审计快照
    image_upload_plan.json   # 可恢复上传计划
    image_uploads.json       # 1688 相册引用
    publish_payload.json     # 最终参数
    publish_manifest.json    # 版本与摘要绑定
    publish_*.json           # 发布意图与结果
```

SQLite 是任务状态的唯一真相来源；JSON 文件只保存草稿、可恢复业务产物和审计证据。清理
必须先由数据库筛选已过期任务，再删除经过任务 ID 校验的对应目录。

## 扩展规则

1. 新外部系统先在 `application/ports.py` 定义最小能力，再在 `adapters/` 实现。
2. 跨进程 JSON 契约必须带版本并使用 `extra="forbid"`。
3. 新状态只能在 `domain/task.py` 声明，并为合法和非法迁移补测试。
4. 任何远程写操作必须先持久化意图，并区分“明确失败”和“结果未知”。
5. 临时二进制数据不得写入任务长期目录；需要恢复的信息只保存摘要、远程 ID 或引用。
6. 新配置集中加入 `Settings` 和 `.env.example`，禁止在路由或服务中直接读取环境变量。

## 质量门禁

合并前必须同时通过格式检查、ruff、全量 mypy、全量 pytest 和不低于 80% 的覆盖率。
禁止用宽泛 `Any`、无说明的 `type: ignore` 或捕获后静默吞掉异常来绕过门禁。
