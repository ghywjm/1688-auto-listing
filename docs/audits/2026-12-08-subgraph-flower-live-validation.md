# 花纹包包帽：原素材真实子图验证

## 输入与边界

使用历史任务 ACCEPTANCE-JUNCTION-20261026-503097 对应 Session sess_junction_4c993d8537 的原始素材，
新建任务、Session、外部同行任务和父图断点，不复用历史标题、SKU 查询结果或能力 checkpoint。
商品为花纹包包帽，类目成人帽，颜色卡其色、米色、黑红色、咖色。
复制主图 1 张、SKU 图 4 张、主图视频与介绍视频；历史已退役 moban 素材未输入新任务。
本轮直连网络；不生图，不确认资料，不组装或发布；策略 DRAFT_ONLY。

因图搜位于 Docker，本轮使用项目已有 PUBLIC_BASE_URL 逻辑：仅在验证进程设置
http://host.docker.internal:8091，并临时提供本任务唯一主图路径的 HTTP 服务。
未改 .env、生产源码或容器挂载。测试结束后 8091 关闭，8080 未启动。

## 本轮标识

- Session：sess_flower_live_20261208T102259Z
- Task：SUBGRAPH_FLOWER_20261208T102259Z
- Run：run_sess_flower_live_20261208T102259Z_20261208102259672522
- 同行远端任务：208f04f4-e471-4a96-9380-9a7a2d6d0ed8
- 开始：2026-12-08 18:22:59（北京时间）
- 耗时：273.32 秒（4 分 33 秒）
- 最终 Run COMPLETED，Session REVIEW_REQUIRED，未发布。

## 真实结果

### 标题

图搜、响应解析、清洗、同行关键词推理与校验、关键词来源采集、标准化、图片筛选、关键词规划、
标题生成、硬规则校验及语义审核均进入真实执行。生成与语义审核节点各执行 4 次。
多个节点的主模型返回 403 insufficient_quota，提示 Free quota exhausted，随后备用模型实际执行并推进。

最终 execution_status=COMPLETED、business_status=FAILED、publishable=false、valid_count=0。
不能把技术执行结束等同于产出合格标题。
最终降级为单条候选，标题为：

> 花纹包包帽秋冬季格子针织可爱女保暖宽松韩版两用护耳包头帽

该候选为 56 字单位，违反当前自动标题必须恰好为 60 的规则（CHAR_UNITS_NOT_60），最终轮无通过硬规则的候选。
人工资料层的标题规则不等同于此自动生成规则，本轮未改动任何校验规则或模型配置。

### 属性

- 聚水潭真实查询成功，保存 4 个真实 SKU；没有收到 IP 白名单错误。
- 1688 search_category 返回 HTTP 401，Request need user authorized；不能据此断言加白就能解决。
- Schema 及依赖字段因缺少官方类目无法完成，缺失依赖记录保留。
- 同行任务只创建一次，远端完成且 error=null；本地第二次轮询在等待预算检查处报告超时，未使用远端结果。

### 本轮复现的恢复时序问题

节点事件与断点显示：属性在首轮 poll 后进入 WAITING_EXTERNAL，标题继续执行模型与修复。
同一次父图 ainvoke 要等标题返回后才整体返回；Scheduler 此时才能发送外部恢复 tick。
属性 peer_started_at 的墙钟等待预算为 60 秒，因此标题执行数分钟后再恢复属性，预算已经耗尽。
远端同行任务其实已完成，仍会在查询前被超时判定拦住。

这是本地编排/等待预算相互影响的问题，不能归因于 IP 白名单，也不能仅凭两个子图原生注册就认为异步推进已充分验证。
本次遵照测试范围记录问题，未修改运行逻辑、扩大预算或使用人工重试掩盖结果。

## 其他证据

- 图搜执行 1 次，聚水潭查询节点 1 次，同行提交 1 次，同行轮询节点 2 次。
- collect_results 1 次，review 1 次，publish 0 次。
- 当前直连出口查询：183.246.106.187。它不是本次接口错误中明确返回的白名单 IP。
- 原始摘要：output/SUBGRAPH_FLOWER_20261208T102259Z/verification/summary.json。
- 最终标题诊断：同目录 verification/title_final_diagnostics.json。
- Session 事件、父子图 SQLite 断点、listing_review.json 均保留。

结论：真实标题链路完整执行到结束，但未生成合格标题；聚水潭查询通过，属性仍受授权与恢复时序问题影响。
两路失败原因已汇流到统一资料处理点，未崩溃、未重复创建同行任务、未自动发布；完整成果成功链路尚未验收通过。
