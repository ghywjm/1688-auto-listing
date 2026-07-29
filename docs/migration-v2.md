# 从旧版迁移到 v2

## 已删除能力

v2 不再提供以下兼容入口：

- `inputs/*.yaml`、`attributes.yaml` 和 `product_draft.yaml`
- 终端“等待填写后按 Enter”与停止等待逻辑
- `/jobs/{id}` 本地审核页面及静态资源
- `/api/jobs/*` 旧任务、类目、AI、草稿和 Payload 路由
- 百炼标题客户端、Coze 图片客户端及其异步任务状态
- `JobStore`、`JobState`、分支状态和 `job.json`
- 标题图片、原图缓存、逐轮日志等历史专属产物

旧任务目录不会被自动导入。其状态模型和中间产物无法证明与当前 v1 契约、实时 Schema
及发布摘要一致，静默迁移会破坏发布安全边界。

## 入口映射

| 旧入口 | v2 替代 |
| --- | --- |
| CLI `create` / `status` | `POST/GET /api/v2/tasks` |
| YAML `run` / `continue` | `POST /api/v2/tasks/{id}/attribute-workflow/run` |
| 人工属性文件与审核页 | 外部属性工作流 v1 契约 |
| 旧“准备发布参数”路由 | `POST /api/v2/tasks/{id}/prepare-payload` |
| 旧手工发布命令 | `POST /api/v2/tasks/{id}/publish` |
| 手工删除输出目录 | 预演优先的 `cleanup` CLI 或维护 API |

## 配置迁移

删除旧变量：

```text
BAILIAN_*
COZE_*
AUTO_LISTING_BAILIAN_*
AUTO_LISTING_COZE_*
```

新增或保留：

```dotenv
AUTO_LISTING_API_KEY=
AUTO_LISTING_ATTRIBUTE_WORKFLOW_URL=
ATTRIBUTE_WORKFLOW_API_KEY=
ALIBABA_APP_KEY=
ALIBABA_APP_SECRET=
ALIBABA_ACCESS_TOKEN=
AUTO_LISTING_ALIBABA_ALBUM_NAME=1688自动上架
```

## 任务迁移步骤

1. 升级前备份旧任务目录和任何现存状态库；不要把旧 `job.json` 复制到 v2 状态目录。
2. 使用 `/api/v2/tasks` 为仍需处理的商品创建新任务 ID。
3. 从业务源重新生成 `AttributeWorkflowInputV1`，其中必须包含当前 Schema 快照及 hash。
4. 让属性工作流返回严格 `AttributeWorkflowOutputV1`；未决项必须显式返回，不能留空猜测。
5. 调用属性流水线并确认任务到达 `DRAFT_READY`。
6. 调用 `prepare-payload`，让系统重新校验和上传图片并生成新 manifest。
7. 人工核对最终 Payload 后，使用 `PUBLISH-<task-id>` 确认词正式发布。
8. 对旧任务目录完成业务核对后再离线归档或删除。

## 部署检查

- 运行 `mypy src` 和完整测试门禁。
- 验证输出目录位于项目根目录内，服务用户对其具有读写权限。
- 单实例 SQLite 可直接运行；多实例部署前应实现共享数据库版 `TaskRepository`。
- `AUTO_LISTING_API_KEY` 和平台密钥必须由部署环境注入，不能写入任务输入或镜像。
- 先调用清理预演，确认列表后再使用固定确认词执行。
- `PUBLISHING` 或 `PUBLISH_UNKNOWN` 任务必须完成远程核对，不能靠删除目录解除阻塞。
