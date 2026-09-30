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
由服务端决定，前端不复制恢复规则。

```text
POST /api/v2/agent/sessions/{session_id}/capabilities/{capability}/refresh
POST /api/v2/agent/sessions/{session_id}/capabilities/{capability}/resume
POST /api/v2/agent/sessions/{session_id}/capabilities/{capability}/retry
```

验证码、登录态或人工确认通过 pending interaction 暴露。用户完成外部操作后，工作台提交
`interaction_id` 和服务端给出的选项，再从原 checkpoint 继续。
