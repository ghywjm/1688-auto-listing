# Phase 3 属性工作流迁移审计（2026-09-12）

## 当前结论

属性分支已迁移为本地 LangGraph 图，并接入任务级 `submit/retrieve` 与
`AttributeWorkflowOutputV2` 契约。贝雷帽的真实同行采集、1688 类目/Schema
和定制服务已验证；完整属性生产验收仍被聚水潭出口 IP 白名单错误 110
及定时开售字段格式阻断。模型节点的输入已按同行筛选职责限制为清洗后的
同行证据和开始节点主图；该版模型筛选结果尚未真实验收。

## 已完成节点与作用

1. `prepare_input`：校验商品名称、类目名称和与标题共用的主图；不接受用类目 ID 替代类目名称。
2. `submit_peer_data`：向独立同行属性服务 `POST /api/v1/tasks`，只提交一次并落盘 task ID。
3. `poll_peer_data`：轮询同一 task ID；等待人工或超时通过 LangGraph interrupt 暂停，恢复后继续查询，不重新提交。
4. `clean_peer_data`：移植附件清洗逻辑，处理 JSON/wrapper、空值、同行内去重、表格边界和跨同行频次；保留完整 products 证据。
5. `search_category`：复用 `CategoryService.search` 按类目名称查官方候选。
6. `query_jushuitan`：复用聚水潭客户端精确查商品；聚合全部分页 SKU，提取价格、成本、库存、尺寸、重量和货号。
7. `resolve_category`：只接受唯一叶子类目，支持完整路径、叶名和唯一兼容路径匹配；不会随意取第一项。
8. `query_schema`：复用真实 `get_schema_for_category` 获取完整 Schema。
9. `split_schema`：解析为 category/raw/normalized/attribute table，并校验 category、scene、schema hash 一致。
10. `query_customization`：按 Schema 的一级/二级/三级路径查询定制服务，在合法值中随机选择一个并保存 snapshot。
11. `fixed_config`：加载版本化固定策略；真实 SKU 库存固定为 **57897**，并解析供货、交易、库存扣减、定时开售、混批等官方选项。
12. `evaluate_peer_relevance`：仅接收清洗后的同行属性和开始节点主图，按同行属性统计的原始字段顺序筛选每个字段 1～5 个真实原文值并排序；本地校验完整率与每个属性自己的值来源。不读取 Schema、固定配置、聚水潭或商品类目。
13. `fill_attributes`：按“固定策略 > 聚水潭事实 > 合法同行候选”填写基础属性；销售属性来自真实 SKU，不生成虚假笛卡尔积。
14. `dynamic_schema`：提交 `getSubSchema`，必要时完整 reload；reload 后强制再次探测，直到 Schema、表单、业务组件和 probe 都稳定且无未解决必填字段。
15. `finalize`：输出 V2 结果和阻断原因；只有动态 Schema 收敛才 `publishable=true`。

连接顺序为：

```text
prepare_input → submit_peer_data → poll_peer_data → clean_peer_data
→ search_category → query_jushuitan → resolve_category → query_schema
→ split_schema → query_customization → fixed_config
→ evaluate_peer_relevance → fill_attributes → dynamic_schema → finalize
```

## 外部配置

```dotenv
PEER_ATTRIBUTE_BASE_URL=http://同行服务主机:端口
PEER_ATTRIBUTE_API_KEY=...
ATTRIBUTE_RELEVANCE_MODEL=...
```

同行服务协议是 `GET /healthz`、`POST /api/v1/tasks`、`GET /api/v1/tasks/{task_id}`。它和标题图搜的 `/api/collect` 完全分开。

## 已验证证据

- Phase 3 离线专项测试：41 passed。
- SQLite checkpoint 恢复测试通过：恢复同一个 task ID，同行提交调用次数为 1。
- `ruff check`、`compileall`、`git diff --check` 通过。
- 最初一次真实类目搜索曾返回 `401 Unauthorized`；随后已通过类目、
  Schema、定制服务和同行采集的真实接口，聚水潭仍被 IP 白名单阻断。
- 数量报价的 baseline → specification bootstrap → quantity convergence 和定时窗口仍依赖实时 Schema/运营规则；当前缺失时会阻断，不会伪造成功。

## 真实商品验证：贝雷帽（2026-09-15）

输入：

- 商品名称：`贝雷帽`
- 类目名称：`成人帽`
- 主图：`/Users/bln/Desktop/blm12/main/0000.jpg`（JPEG，800×800）

已通过的真实边界：

- 同行服务 `/healthz`：健康，提交前队列为 0；
- 1688 类目搜索：返回两个候选，唯一精确叶子类目为 `成人帽 / 1829`；
- 真实 Schema：`scene=popular`，20 个普通属性、2 个销售属性、47 个组件；
- 定制服务：类目路径 `54 > 127464010 > 1829`，1 组服务、4 个合法值；
- 同行异步任务：`7dec5e1d-9405-47f9-8791-6653cff6ebbc`，真实完成且未重复提交；
- 同行清洗：10 个有效同行、41 个属性统计、262 个属性值候选；
- 旧版多模态审核：262/262 候选 ID 完整，110 keep、131 uncertain、21 remove，保留 241 条；该产物不能作为当前按同行属性分组的排序结果的验收证据；
- 当前同行筛选单节点真实调用：复用清洗产物和原主图，耗时约 56.9 秒；
  41/41 个同行属性均返回，118 个候选值全都可追溯到自己属性的真实统计；
  结果见 `peer.ranked.live.json`；该成功仅验证模型节点，不代表正式图通过；
- 正式图复用同行 task ID 后执行到 `query_jushuitan`，随后按错误门禁停止，`publishable=false`。

旧版相关性过滤在真实测试中修复的模型调用问题：

- 结构化 JSON 提示词缺少 `JSON` 字面协议导致兼容网关返回 400；
- 一次提交约 11 万字符、262 条输出导致模型回显 Schema；
- 网关偶尔把正确对象包装为单元素数组；
- 长模型请求可能在 120 秒超时。

当前模型实现使用 JSON mode，仅输入清洗后的同行完整结果和开始节点主图，
按 `attribute_statistics.attributes` 的原始顺序输出 `attribute_candidates`。
贝雷帽同行统计共 41 个属性、262 个属性值候选。代码检查所有统计属性各出现一次、
每个值必须存在于自己属性的 `value_statistics`、每属性 1～5 个候选且按分数降序；
下游仍保留原同行值的来源和跨同行频次。Schema、固定配置和聚水潭事实只在
`fill_attributes` 用于合法值映射和正式数据源优先级。
清洗同行的紧凑 JSON 约 10 万字符（不含主图）；贝雷帽本次一次真实调用约
56.9 秒，属性数量、候选出处和降序分数均通过校验。该耗时和结果仅代表本商品
单节点调用，不能推断其他商品或正式图会一样快、一样完整。

当前真实验收状态：

- 聚水潭白名单已恢复；本次使用当前 `.env` 真实查询“贝雷帽”返回 4 个 SKU，件重尺、成本价和基础售价字段均可读；
- 同行异步采集已真实完成：任务 `28e6c6dd-a75d-45a1-adb7-8a8b39d83b1b` 返回 20 个候选、7 个评论合格商品、234 个属性候选和 35 个属性统计，任务无错误；
- 本次完整图在 1688 类目搜索节点收到 `401 Request need user authorized`。当前 `.env` 未配置 `ALIBABA_REFRESH_TOKEN`，
  因此不能自动刷新授权；需要更新有效的 `ALIBABA_ACCESS_TOKEN`（或补充可用 refresh token）后从 `search_category` 继续，不能用历史类目或模拟响应替代；
- 成人帽（类目 1829）的实时 `upshelfTime` Schema 只声明 `1=立即上架`、`2=定时开售`，
  `extValue`/`subText` 为空，真实 `getSubSchema` 也没有返回日期或时间字段；
- 历史成功发布载荷 `BLST-004020` 对定时开售只提交 `{"value":2}`。当前实现以此作为
  已证实的平台契约，业务策略中的 `06:00-07:00` 只保留为运营元数据，不写入 1688 请求；
- 属性动态 Schema 不再因缺少未被平台声明的时间窗口阻断，最终 Payload 和 `getSubSchema`
  请求共用同一个 `cbushelftime` 规范化适配器；若平台未来返回非空扩展字段，仅透传真实返回值。

本次原始、清洗、Schema、定制、历史模型审核及当前模型筛选产物位于
`data/audits/phase3-beret-20260915/`。
