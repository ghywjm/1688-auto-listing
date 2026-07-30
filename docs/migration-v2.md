# 从旧版迁移到 v2

## 保持删除的旧运行方式

v2 不再提供以下兼容入口：

- `inputs/*.yaml`、`attributes.yaml` 和 `product_draft.yaml`
- 终端“等待填写后按 Enter”与停止等待逻辑
- `/jobs/{id}` 本地审核页面及静态资源
- `/api/jobs/*` 的旧类目、人工草稿和页面路由
- `JobStore`、`JobState`、分支状态和 `job.json`
- 永久保存的图片下载副本、逐轮文本日志等历史专属产物

任务状态与 Payload 的四个旧路径只保留轻量兼容别名，业务实现统一使用 v2：

```text
GET  /api/jobs/{id}
POST /api/jobs/{id}/prepare-payload
GET  /api/jobs/{id}/payload
GET  /api/jobs/{id}/validation
```

其中旧任务状态路径返回当前 `ListingTask` 结构，不再伪造已经删除的 `branches`
和 `remote_ids`。新接入统一使用 `/api/v2/tasks/*`。

百炼标题与 Coze 图片是自动上架核心能力，不属于旧运行方式。四个既有异步接口继续保留：

```text
POST /api/jobs/{id}/workflows/title/submit
POST /api/jobs/{id}/workflows/title/refresh
POST /api/jobs/{id}/workflows/images/submit
POST /api/jobs/{id}/workflows/images/refresh
```

旧任务目录不会被自动导入。其状态模型和中间产物无法证明与当前 v1 契约、实时 Schema
及发布摘要一致，静默迁移会破坏发布安全边界。

## 入口映射

| 旧入口 | v2 替代 |
| --- | --- |
| CLI `create` / `status` | `POST/GET /api/v2/tasks` |
| YAML `run` / `continue` | 三路异步接口后调用 `POST /api/v2/tasks/{id}/assemble-draft` |
| 百炼/Coze 异步接口 | 路径保持兼容，底层改用 v2 任务与产物存储 |
| 人工属性文件与审核页 | 外部属性工作流 v1 契约 |
| 旧“准备发布参数”路由 | 保留兼容别名；规范入口为 `POST /api/v2/tasks/{id}/prepare-payload` |
| 旧 Payload 与校验读取路由 | 保留兼容别名；规范入口为 `GET /api/v2/tasks/{id}/payload` 和 `/validation` |
| 旧手工发布命令 | `POST /api/v2/tasks/{id}/publish` |
| 手工删除输出目录 | 预演优先的 `cleanup` CLI 或维护 API |

## 配置迁移

新增或保留：

```dotenv
AUTO_LISTING_API_KEY=
BAILIAN_API_KEY=
BAILIAN_APP_ID=
BAILIAN_ATTRIBUTE_API_KEY=
BAILIAN_ATTRIBUTE_APP_ID=
COZE_ACCESS_TOKEN=
COZE_WORKFLOW_ID=
AUTO_LISTING_OPERATIONS_WORKBOOK=config/operations.xlsx
ALIBABA_APP_KEY=
ALIBABA_APP_SECRET=
ALIBABA_ACCESS_TOKEN=
AUTO_LISTING_ALIBABA_ALBUM_NAME=1688自动上架
```

## 任务迁移步骤

1. 升级前备份旧任务目录和任何现存状态库；不要把旧 `job.json` 复制到 v2 状态目录。
2. 使用 `/api/v2/tasks` 为仍需处理的商品创建新任务 ID。
3. 提交并查询百炼标题、Coze 图片和百炼属性任务，直到三条分支完成。
4. 属性开始节点使用 `AttributeWorkflowTaskInputV2`，完成输出使用严格
   `AttributeWorkflowOutputV2`。
5. 准备固定三表运营 Excel；重量和长宽高不得写入运营表。
6. 调用 `assemble-draft`，确认配置已锁定且任务到达 `DRAFT_READY`。
7. 调用 `prepare-payload`，让系统上传图片、收敛最终 Schema 并生成四摘要 manifest。
8. 人工核对最终 Payload 后，使用 `PUBLISH-<task-id>` 确认词正式发布。
9. 对旧任务目录完成业务核对后再离线归档或删除。

## 部署检查

- 运行 `mypy src` 和完整测试门禁。
- 验证输出目录位于项目根目录内，服务用户对其具有读写权限。
- 单实例 SQLite 可直接运行；多实例部署前应实现共享数据库版 `TaskRepository`。
- `AUTO_LISTING_API_KEY` 和平台密钥必须由部署环境注入，不能写入任务输入或镜像。
- 先调用清理预演，确认列表后再使用固定确认词执行。
- `PUBLISHING` 或 `PUBLISH_UNKNOWN` 任务必须完成远程核对，不能靠删除目录解除阻塞。
