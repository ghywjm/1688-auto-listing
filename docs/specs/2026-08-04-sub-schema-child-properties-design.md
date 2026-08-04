# 无状态 SubSchema 子属性增强设计

## 目标

增强 `POST /workflow/1688/schema/subschema`：在正常调用 1688 `getSubSchema` 后，识别本次已填写且声明 `async.childPropUrl` 的普通属性，通过现有 `product.asyncQueryInfo.getInfo` 能力取得下一层属性定义，并把子属性合并回 `data.catProp.fields.dataSource` 后返回给百炼。

本次只改变无状态工作流接口，不改变草稿组装、Payload 准备和发布阶段直接使用的 `Alibaba1688Client.get_sub_schema()` 行为。

## 方案比较

### 方案一：在 FastAPI 路由中直接扫描和合并

改动最少，但会把 1688 Schema 结构、异步查询和错误处理塞进 HTTP 层，难以复用和单元测试，不采用。

### 方案二：CategoryService 编排，schema_service 负责纯数据处理

由 `CategoryService.get_sub_schema()` 先获取原始 SubSchema，再调用纯函数发现查询、解析异步响应并合并属性。路由保持薄层，1688 客户端保持单次远程调用职责。本次采用该方案。

### 方案三：直接增强 Alibaba1688Client.get_sub_schema()

所有调用者都会自动得到子属性，但会同时改变草稿组装和最终 Payload 的 Schema 收敛行为，超出本次“只增强无状态接口”的范围，不采用。

## 数据流

1. 路由把 `category_id`、`scene` 和 `data_body` 交给 `CategoryService`。
2. `CategoryService` 调用 `gateway.get_sub_schema()` 取得原始结果。
3. 扫描 `result.data.catProp.fields.dataSource` 中的属性定义。
4. 按属性 `name` 对照 `data_body.data.catProp`。只有对应值非空且存在 `async.childPropUrl` 时才触发查询。
5. 从 `childPropUrl` 查询参数解析 `optType`（真实类目中多个父属性通常同为 `cbuRender`）。相同 `optType` 只查询一次，并把完整 `data_body` 作为 `dataJson` 传给 `query_async_info()`，让 1688 根据本轮全部表单上下文一次性计算所有联动字段。
6. 从异步结果支持的 Schema 结构中提取子属性数组，合并到原 SubSchema 的 `catProp.fields.dataSource`。
7. 合并按属性 `name` 优先、`propertyId` 兜底去重；异步结果中的同身份定义覆盖旧定义，新增定义保持远程返回顺序追加。
8. 返回增强后的原始 Schema，不新增响应包装字段。

## 边界与错误处理

- 空字符串、`null`、空数组和空对象视为未填写，不触发异步查询；数字零和布尔假保留为合法值。
- `childPropUrl` 缺少唯一 `optType` 时，视为 1688 Schema 结构错误并映射为 HTTP 502。
- 异步响应不包含可识别的子属性数组时，抛出 `AlibabaResponseError`，避免静默返回不完整 Schema。
- 本轮只展开一层。下一层若仍带 `childPropUrl`，由百炼填值后再次调用现有接口触发，避免单次请求内无界递归。
- 不直接请求相对 `childPropUrl`，统一使用已签名、已测试的 OpenAPI `query_async_info()`。

## 测试

- CategoryService：已填写父属性触发查询并合并子属性。
- CategoryService：未填写父属性不触发查询。
- Schema 处理：重复子属性按身份覆盖且顺序稳定。
- 错误路径：缺失 `optType`、异步响应结构非法。
- 路由：通过真实 CategoryService 验证接口返回增强后的 Schema，并保持 1688 错误为 502。

