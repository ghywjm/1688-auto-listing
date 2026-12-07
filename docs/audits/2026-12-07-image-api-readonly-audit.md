# 生图 API 接入只读审查

审查日期：2026-12-07。目标是为 API 接入提供实际证据，本轮没有实现接入。

## 1. 范围与基线

- 上架仓库：`/Users/bln/1688商品发布/1688上架`，审查前 HEAD `5bd614a`，工作区干净。
- 生图仓库：`/Volumes/Untitled/需求拆解/生图Agent/image-agent`，HEAD `3018e43`，审查时存在 131 项未提交记录。结论依据当前磁盘源码，不将 HEAD 当作完整代码版本。
- 已读生图 AGENTS、问题台账、模块地图、相关需求／技术／实施文档、Schema、API、执行器、记录包装器、存储与审核测试。
- 先用 CodeGraph 定位，再查磁盘源码。索引有时未返回点名文件，相关结论以实际文件为准；未执行索引同步或写入生图仓库。
- 没有运行 API lifespan、初始化／迁移数据库、创建任务、调用模型、同行采集或正式发布。8080 保持关闭。

## 2. 当前实际已有的能力

| 能力 | 代码证据 | 结论 |
|---|---|---|
| API 鉴权 | `src/image_agent/api/app.py:69–76` | 配置令牌，Bearer 比较；未配置返回 503 |
| 素材上传／读取 | 同文件 `125–139` | 上传返回图片 ID，读取返回原始字节，需要鉴权 |
| 异步创建 | 同文件 `141–147` | 创建数据库任务后提交线程池，立即返回 202 |
| 状态与节点查询 | 同文件 `149–157,186–203` | 能读 task、图位、素材、checkpoint、未决请求、节点和历史尝试 |
| 终审与续跑 | 同文件 `159–184`；`flow/runner.py` | 已有通过、返工、选择历史图、放弃和 checkpoint 恢复能力 |
| 交付 | `flow/nodes/finish.py` | 按创意 sequence 组织 approved／accepted 成品，返回 dropped 和 complete |
| 持久化 | `store/db.py`、`sql/schema.sql` | PostgreSQL 保存任务、图位、尝试、审核、外部请求、原始图片 bytes |
| 内部恢复保护 | `flow/runner.py:105–108` | 已由父图接管的任务禁止独立服务重新启动 |

“有 HTTP 入口”不等于“跨系统契约已完备”，也未验证该服务当前已对外部署可用。

## 3. 接入前必须处理的缺口

### A. 创建结果丢失可能重复计费

`api/app.py:144` 每次创建随机任务 ID。没有调用方请求键、按调用方键查找任务或同键参数冲突检查。请求已创建任务但响应丢失时，上架无法可靠找回原任务；重提会生成新任务。

`store/db.py:69–84` 以摘要复用 blob，但每次上传仍生成新的 image 记录，不构成上传请求幂等。图片又被 `create_task` 绑定单个任务，不能将同一逻辑 image ID 任意复用到多个新品任务。

### B. 审核缺少跨页面／跨轮次的提交约束

API 审核只收 decision，校验任务处于 waiting_review 后再排队。没有 expected run、审核 token、目标版本或幂等命令键。线程池 active 集合只能阻止同进程正在执行的任务，不能证明旧页面的决定仍对应当前待审图片。

`recorded.py:76–82` 有内部审核执行记录复用，但它不能替代 HTTP 提交的版本约束。

### C. 历史版本返工的真实字段缺口

`records/recorded.py:89–93` 给终审的 attempts 只投影 `id/exported_image_id/qc_pass`。

`flow/nodes/final_review.py:92–100` 在 reject + attempt_id 时读取 `copy_layout/prompt/qc`。

离线使用该生产投影调用当前终审函数，复现 `KeyError: 'copy_layout'`。现有 `tests/test_review_version_binding.py` 直接给终审完整字典，不能覆盖包装器丢字段的路径。此处应在生图仓库修复并增加通过真实包装器的回归，而非由上架补造历史数据。

### D. 审查快照中的品牌卡残留（用户已确认废弃）

`frontend/src/pages/CreatePage.tsx:82–90` 发送 `brand_design_card_md`，但 `schemas/inputs.py:25–42` 没有该字段并禁止 extra。

离线校验结果：基本新品入参通过；加该品牌字段后得到 extra_forbidden。这是本次读取快照的结果，不代表品牌卡属于当前业务需求。

用户随后确认生图已移除品牌卡，本项从接入需求与阻塞清单中排除；不增加品牌卡参数、页面或兼容逻辑。实施时以最新代码核对残留是否已清理，不能照抄旧前端请求。内部设计 Skill 仍由生图自身管理。

### E. 未决生图恢复存在再次发送语义

`flow/runner.py:96–103` 只阻断非生图未决请求；`records/recorded.py:53–71` 与 `store/db.py:220` 允许同输入的 uncertain 生图请求领取一次 replay。

因此“调用 resume 不会再次计费”的说法目前不成立。API 接入必须区分查询原任务、续跑已确认失败节点、人工授权重新生成。首版不能让上架网络重连或服务启动自动触发未决请求重发。

### F. 停止与持久化调度不足

API 中没有 stop／cancel 路由；task 表只允许 running／waiting_review／done／failed。上架停止本地 Run 不会停止另一个服务的图片生成。

执行入口是 4 线程线程池及内存 active 集合；启动时恢复 running 任务。没有独立持久化命令记录。需要覆盖审核已接收但未执行、服务停机／重启、排队任务和停止后的外部调用边界。首版可明确单实例单进程部署，不先引入跨实例分布式执行框架。

### G. 成品不是上架可直接使用的图片列表

finish 保留全局 sequence，但输出行不包含明确 role position、调用方规格键、哈希／MIME／尺寸或交付版本。SKU 对应目前在 `target.plan.sku_index`，从 1 开始；不是商家 SKU ID。

上架 SKU 可能由颜色与尺寸组合而成，不能按颜色文本或图片顺序猜配，更不能把“一条生图颜色规格”硬等同于“一条平台 SKU”。需要稳定的视觉规格键以及一对多的上架 SKU 映射。

生图原始图片读取需要服务令牌。上架通用图片下载器 `services/remote_image_service.py` 明确拒绝私网／本机地址，且不附带生图鉴权；`asset_service.py` 的上传前副本有本地 2MB 限制。直接回填生图 HTTP 地址不可行。应由专用后端客户端下载原始 bytes 并保留，再生成上传副本；本轮没有验证真实平台限制或图片视觉质量。

### H. 原始内部接口不宜直接作为商品工作台接口

任务 GET 暴露完整 checkpoint state，节点明细还包含模型输入输出；回测及 rerun 是带副作用的内部工具。外部接入应提供精简稳定 DTO，不把整个内部 state 当协议，不向浏览器暴露服务令牌、提示词或运维重跑入口。

## 4. 离线校验记录

只读取 Schema 源文件并在隔离 Python 进程校验，无数据库或模型：

| 检查 | 结果 |
|---|---|
| 正常商品名、原图、SKU 入参 | 接受 |
| 当前前端附带 brand_design_card_md | 拒绝，extra_forbidden |
| 将 client_request_id 直接混入 NewTaskInput | 拒绝，extra_forbidden，业务关联键需要外层 envelope |
| 两个 SKU 使用同名颜色 | 当前接受，不能依赖颜色名称唯一性做跨系统绑定 |
| 终审包装器现有投影 + 选历史版本返工 | KeyError copy_layout |
| AST 枚举 HTTP 路由 | 16 项，没有 stop／cancel |

不将以上离线检查称为真实 API／完整图／真实成图验收。

## 5. 关键源码摘要

用于识别本次审查快照；实现前必须重新核对当前代码，不能覆盖并行修改。

| 文件 | SHA-256 |
|---|---|
| api/app.py | 2e065a3585fdb2c6b6101d7861129cc694ea9421099c869c85704cbb69d9db52 |
| schemas/inputs.py | 78df68067019710188377ad2447f5e3fba6b452e8826127d643cb2047efc3ff6 |
| flow/runner.py | 48cc6d90a96281711e8858e3d36f40199073913e2f488a6ab106a0ff0e53d69c |
| records/recorded.py | 6b1760a87302157fe8e6c2e1b7072a3dc278873fcef7610066b06066dbb159f4 |
| flow/nodes/final_review.py | 917593b1838d134d37b17aa20999c272510c042bb16d22cac7ee8cbb3a1e5a0f |
| flow/nodes/finish.py | db22aa75aff108a7268b13303443c62cc9ace60b3b11732a85545620345e84f0 |
| store/db.py | b8ff40794ddf2e88090b66573fb5deafd4071820dcd957839417f1b910092493 |
| sql/schema.sql | cbcaa55aa0ab85f92be44886a9ecaea78c590e1fe41077547ca8f27069dc84b9 |
| frontend/src/pages/CreatePage.tsx | c9c3007784e3581da66e1bf466aade5f769010de44884b02dd7ac5505155359a |

后续方案见 [API 接入设计草案](../design/2026-12-07-image-api-integration-proposal.md)。
