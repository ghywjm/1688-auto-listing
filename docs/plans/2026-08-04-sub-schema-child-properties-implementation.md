# 无状态 SubSchema 子属性增强 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use test-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让无状态 SubSchema 接口自动查询并合并已填写父属性的下一层属性定义。

**Architecture:** `CategoryService` 负责远程调用编排；`schema_service` 提供发现、解析、合并的纯函数；FastAPI 路由只保留输入输出和异常映射。现有 `Alibaba1688Client.query_async_info()` 作为唯一异步查询适配器。

**Tech Stack:** Python 3.11+、FastAPI、Pydantic、httpx、pytest。

---

### Task 1: 锁定 CategoryService 的增强行为

**Files:**
- Modify: `tests/unit/test_category_service.py`

- [ ] **Step 1: 写入已填写父属性的失败测试**

测试网关返回带 `async.childPropUrl` 的父属性，并让 `query_async_info()` 返回一个子属性；断言服务传入 `cbuRender` 和原始 `data_body`，最终 `dataSource` 同时包含父、子属性。

- [ ] **Step 2: 运行测试确认失败**

Run: `pytest -q tests/unit/test_category_service.py -k child_property`

Expected: FAIL，原因是 `CategoryService.get_sub_schema()` 尚未调用 `query_async_info()`。

- [ ] **Step 3: 写入未填写父属性测试**

将父属性值改为空字符串，断言不发生异步调用且结果保持原样。

### Task 2: 实现子属性发现和合并

**Files:**
- Modify: `src/auto_listing/services/schema_service.py`
- Modify: `src/auto_listing/services/category_service.py`

- [ ] **Step 1: 扩展 CategoryGateway**

增加：

```python
def query_async_info(
    self,
    opt_type: str,
    data_json: Mapping[str, object],
) -> dict[str, object]: ...
```

- [ ] **Step 2: 在 schema_service 增加纯函数**

实现：

```python
def collect_child_property_queries(
    sub_schema: Mapping[str, object],
    data_body: Mapping[str, object],
) -> list[str]: ...

def merge_child_property_schema(
    sub_schema: dict[str, object],
    async_result: Mapping[str, object],
) -> dict[str, object]: ...
```

第一项返回去重且保持顺序的 `optType`；第二项复制输入 Schema、解析异步子属性并按 `name/propertyId` 合并。

- [ ] **Step 3: 在 CategoryService 编排远程查询**

```python
result = self.gateway.get_sub_schema(category_id, scene, data_body)
for opt_type in collect_child_property_queries(result, data_body):
    async_result = self.gateway.query_async_info(opt_type, data_body)
    result = merge_child_property_schema(result, async_result)
return result
```

- [ ] **Step 4: 运行定向测试确认通过**

Run: `pytest -q tests/unit/test_category_service.py -k 'sub_schema or child_property'`

Expected: PASS。

### Task 3: 补齐纯函数和 HTTP 接口回归测试

**Files:**
- Modify: `tests/unit/test_schema_service.py`
- Modify: `tests/unit/test_workflow_routes.py`
- Modify: `tests/unit/test_alibaba1688_client.py`

- [ ] **Step 1: 测试合并去重和错误结构**

覆盖同名覆盖、`propertyId` 去重、缺少 `optType`、异步响应缺少子属性数组。

- [ ] **Step 2: 测试真实服务装配后的路由结果**

在 `create_app()` 中注入 `CategoryService(FakeGateway)`，调用 `/workflow/1688/schema/subschema`，断言响应已包含子属性。

- [ ] **Step 3: 覆盖现有 query_async_info 适配器**

断言 OpenAPI 路径、`optType`、JSON 编码的 `dataJson` 以及字符串/对象 `result` 解码行为。

- [ ] **Step 4: 运行相关测试**

Run: `pytest -q tests/unit/test_schema_service.py tests/unit/test_category_service.py tests/unit/test_workflow_routes.py tests/unit/test_alibaba1688_client.py`

Expected: PASS。

### Task 4: 验证并提交

**Files:**
- Modify: `src/auto_listing/services/schema_service.py`
- Modify: `src/auto_listing/services/category_service.py`
- Modify: `src/auto_listing/web/workflow_routes.py`
- Modify: `tests/unit/test_schema_service.py`
- Modify: `tests/unit/test_category_service.py`
- Modify: `tests/unit/test_workflow_routes.py`
- Modify: `tests/unit/test_alibaba1688_client.py`

- [ ] **Step 1: 更新接口注释**

把“原样代理、不解释”改为“返回已展开当前已填写父属性下一层定义的 SubSchema”。

- [ ] **Step 2: 执行完整验证**

Run:

```bash
ruff format --check src tests
ruff check src tests
mypy src
pytest -q
```

Expected: 新增和相关测试全部通过；若仓库既有质量门禁仍失败，明确区分既有失败与本次变更。

- [ ] **Step 3: 仅暂存本功能文件并提交**

```bash
git add docs/specs/2026-08-04-sub-schema-child-properties-design.md \
  docs/plans/2026-08-04-sub-schema-child-properties-implementation.md \
  src/auto_listing/services/schema_service.py \
  src/auto_listing/services/category_service.py \
  src/auto_listing/web/workflow_routes.py \
  tests/unit/test_schema_service.py \
  tests/unit/test_category_service.py \
  tests/unit/test_workflow_routes.py \
  tests/unit/test_alibaba1688_client.py
git commit -m "feat: 增强无状态 SubSchema 子属性解析"
```

