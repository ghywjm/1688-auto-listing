# 标题、属性与图片能力

## 总体结构

Agent Run 同时启动三路能力：

- `title`：本地代码化标题图，调用图搜、生意参谋、搜索建议和模型节点。
- `attributes`：本地代码化属性图，调用同行属性服务、聚水潭、1688 类目和 Schema。
- `images`：Coze 图片工作流，由内部适配器提交、查询并验证输出。

三路能力独立保存执行账本和 checkpoint。任一能力等待外部服务或人工处理时，其他能力可以继续；
恢复操作不得再次提交已经获得远端 ID 的任务。

## 标题能力

标题链路按代码节点完成来源采集、关键词标准化、图片相关性过滤、关键词规划、标题生成、校验、
语义审核和必要修复。模型调用统一使用超时、指数退避和备用模型策略。

标题图搜、生意参谋和搜索建议是外部数据源。单一来源失败会记录降级证据；只有缺少继续生成所需
的核心证据时才阻断整个标题能力。

### 生意参谋接入

通过 `SYCM_BASE_URL` 和 `SYCM_API_TOKEN` 连接独立 HTTP 采集服务，沿用
`POST /api/sycm/search-terms/jobs` 提交及 `GET /api/sycm/search-terms/jobs/{job_id}/wait`
长轮询。查询固定为 `date_range=30d`，实际日期以返回的 `data_date_range` 为准。

可选 `SYCM_SHOP_ID` 必须填写采集服务配置中的店铺标识；留空则使用采集服务默认店铺。
它与上架授权店铺 ID 分别配置，不自动互相转换。提交后校验任务 ID、绑定店铺和每项结果的店铺，
不自动切换店铺或重复提交。

每次最多查询 3 个去重词，优先商品词及前两个核心词；超过上限的词会记录为未查询。
轮询状态为 `partial_ok` 不代表全部成功。只有 `success=true`、`status=ok`、`complete=true`
的子结果进入正常关键词池；逐项失败、跳过项、登录刷新动作和上游警告保留在采集证据中。
排名、分数、六项原始指标、null/真实零、查询词、店铺、实际日期和 job_id 一直保留到候选词来源记录。

SYCM 调用在线程中等待，避免阻塞标题图所在的事件循环。提交和长轮询共用 120 秒等待预算，
每次 HTTP 超时受剩余预算限制；本地超时不会取消远端任务，错误包含已取得的 job_id，便于核查。
HTTP 客户端在节点退出时关闭。该改动不涉及图搜或搜索下拉的采集实现。

使用当前上架配置进行真实接口验证（不调用模型或发布商品）：

```bash
.venv/bin/python scripts/verify_sycm_integration.py \
  --product-name 雷锋帽 --core-keyword 贝雷帽 \
  --output docs/audits/2026-10-19/sycm-integration.json
```

脚本输出任务终态、每项完整性、实际窗口、缓存标识和适配器调用总时长（含响应解析），
部分成功或失败会以非零退出码结束，不将 HTTP 200 直接判为通过。

## 属性能力

属性链路使用商品名称、目标类目、主图和 SKU 颜色。主要节点为：

1. 校验输入并提交同行属性异步任务。
2. 查询聚水潭商品事实和 1688 类目候选。
3. 用目标类目匹配唯一叶子类目 ID。
4. 获取完整 Schema，解析普通属性、销售属性和动态组件。
5. 清洗同行属性并统计跨同行频次。
6. 多模态模型只判断同行属性与当前商品的相关性。
7. 按固定策略、聚水潭事实和同行证据填写表单。
8. 循环获取 SubSchema，直到动态 Schema 稳定。
9. 输出属性结果、真实 SKU、库存、报价和定制服务选择。

同行属性不能覆盖 SKU、库存、价格或官方 ID；没有证据的必填项必须明确阻断，不能虚构。

## 图片能力

图片输入按 Session 素材槽位上传：`main`、`sku`、`detail_image`、`moban`、`main_video` 和
`intro_video`。Coze 内部执行器上传所需文件并提交工作流，完成后必须返回有效图片分组；平台
状态为成功但图片字段为空仍按本地失败处理。

图片能力支持单独刷新、恢复和重试。标题或属性完成后无需等待图片才能展示结果；最终草稿汇合
仍要求三个分支都达到可用状态。

## 状态与操作

前端读取：

```text
GET /api/v2/agent/sessions/{session_id}/capabilities
```

每个能力返回技术状态、业务状态、远端 ID、已用次数、剩余次数、最近错误和可用操作。可用操作
由统一 `CapabilityStateService` 从 Agent Run、执行账本和规范化产物生成。工作台、AI 助手事实
快照和命令权限读取同一结果，前端不复制恢复规则。

```text
POST /api/v2/agent/sessions/{session_id}/capabilities/{capability}/refresh
POST /api/v2/agent/sessions/{session_id}/capabilities/{capability}/resume
POST /api/v2/agent/sessions/{session_id}/capabilities/{capability}/retry
```

验证码、登录态或人工确认通过 pending interaction 暴露。用户完成外部操作后，工作台提交
`interaction_id` 和服务端给出的选项，再从原 checkpoint 继续。

## AI 助手

创建页右侧助手复用当前 Agent Session，不建立独立任务链。每轮对话先保存用户消息，再读取
Session、素材、最新 Run、能力状态、事件和 pending interaction，最后生成事实回复或待确认动作。

无需模型的高频查询会确定性处理，包括输入缺口、任务进度和失败原因。其余消息由主模型按统一
重试策略解析为白名单意图；主模型超时、无额度或返回无效结构时切换备用模型，再失败则降级为
通用指导，不能阻断创建页。

副作用动作包含修改草稿、创建任务、重试能力、恢复能力和停止任务。动作携带 Session revision、
任务 revision、参数摘要和十分钟有效期；相同参数的重复确认幂等，不同参数不会误复用旧动作。
发布、删除任务和运营配置不在第一版助手权限内。
