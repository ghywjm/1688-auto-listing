# 任务与中间产物保留策略

新流水线以 SQLite 中的 `retention_until` 作为唯一自动清理依据。每次创建或保存任务时，
仓储会根据当前状态重新计算期限，避免不同入口各自实现生命周期规则。

| 数据或状态 | 默认期限 | 清理规则 |
| --- | ---: | --- |
| 本轮下载图片 | 0 天 | 仅存在于临时工作区，成功或异常退出后立即删除 |
| `CREATED` 至 `READY_FOR_PUBLISH` | 最后更新后 7 天 | 可配置；过期后可清理 |
| `PUBLISHED` | 最后更新后 30 天 | 可配置；保留发布审计窗口 |
| `PUBLISH_REJECTED` | 最后更新后 14 天 | 可配置；留出修正和重试时间 |
| `PUBLISHING` | 不自动删除 | 防止远程写入过程中丢失状态 |
| `PUBLISH_UNKNOWN` | 不自动删除 | 必须先人工核对并迁移到确定状态 |
| 状态事件 | 随任务 | SQLite 外键级联删除 |
| 任务目录内草稿、响应和日志产物 | 随任务 | 元数据条件删除成功后删除整个安全任务目录 |

清理接口 `POST /api/v2/maintenance/cleanup` 默认只预演。实际删除必须同时传入：

```json
{
  "dry_run": false,
  "confirmation": "DELETE_EXPIRED_TASKS",
  "limit": 100
}
```

保留天数由 `AUTO_LISTING_TASK_ACTIVE_RETENTION_DAYS`、
`AUTO_LISTING_TASK_PUBLISHED_RETENTION_DAYS` 和
`AUTO_LISTING_TASK_REJECTED_RETENTION_DAYS` 配置。单批最多处理 1000 个任务。
