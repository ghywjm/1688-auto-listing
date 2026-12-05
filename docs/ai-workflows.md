# 标题、属性与图片能力

## 总体结构

Agent Run 同时启动三路能力：

- `title`：本地代码化标题图，调用图搜、生意参谋、搜索建议和模型节点。
- `attributes`：本地代码化属性图，调用同行属性服务、聚水潭、1688 类目和 Schema。
- `images`：独立 image-agent 构建的同进程原生子图，父图管理 checkpoint。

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

源码通过 `AUTO_LISTING_IMAGE_AGENT_SOURCE_DIR` 引用，不复制到上架仓库、不调用独立 HTTP 生成服务。该目录必须包含 src、提示词、brand_skills 等完整资源，并以只读方式部署。`AUTO_LISTING_IMAGE_AGENT_CONFIG` 指向其配置文件，未指定则读取源码根目录 config.yaml。模型及 PostgreSQL 配置沿用生图模块配置，不在上架项目复制生成规则。

Session 素材支持 `main`（1–6 张商品原图）、`sku`、`detail_image`、`main_video` 和 `intro_video`。视频只用于发布。创建页为每种 SKU 颜色明确指定原图，关联写入不可变执行输入；相同内容的 SKU 图引用已上传的商品原图，不重复充当不同角色。

嵌入使用 `build_graph(runtime).compile()`，不使用独立 TaskRunner。子图不配置独立 checkpointer，继承上架父图的线程和持久断点。生图模块继续保存原始图片及图位、质检和审核记录。成品按交付顺序保存到上架任务 `image_agent/media/`，SKU 按图位规格索引映射颜色，再绑定官方销售属性；不按返回图片顺序猜配。

图片终审接口：

```text
GET  /api/v2/tasks/{task_id}/image-agent
GET  /api/v2/tasks/{task_id}/image-agent/images/{image_id}
POST /api/v2/tasks/{task_id}/image-agent/review
```

审核请求包含当前 `interrupt_id` 和 `decision.items`。逐图选择 approve、reject（reason 和 target）、use_attempt（attempt_id）或 drop，覆盖全部待审交付图。生图模块负责审核规则校验，上架父图按该 interrupt ID 恢复。结果未决时禁止审核推进。放弃的图记录为缺项，汇合表单仍可手动补全，不伪造完整交付。

## 状态与操作

`GET /api/v2/agent/sessions/{session_id}/capabilities` 汇总三路状态。标题和属性保留 resume；图片使用上述逐图终审入口。图片没有通用 refresh、retry 或远程结果注入入口。

父图中的图片终审不会自动收到 `True`。标题和属性仍在外部等待时继续轮询；成功兄弟节点不重新生成。三路结束后进入统一商品表单，补全或修改产物，再准备发布。
