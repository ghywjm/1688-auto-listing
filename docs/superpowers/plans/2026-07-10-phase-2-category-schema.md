# 1688 动态类目与 Schema Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 接入 1688 类目搜索、类目确认、实时 getSchema/getSubSchema，并把平台 Schema 标准化为可供本地人工属性与 SKU 表单使用的稳定数据契约。

**Architecture:** `Alibaba1688Client` 只负责签名、HTTP 和官方响应解析；`CategoryService` 负责编排类目业务；`SchemaParser` 负责无网络的纯数据转换；`ArtifactStore` 保存原始和标准化证据。所有网络测试使用 `httpx.MockTransport`，默认测试不访问 1688。

**Tech Stack:** Python 3.13、httpx、Pydantic v2、PyYAML、FastAPI、pytest。

---

## 文件职责

```text
src/auto_listing/domain/marketplace.py              类目、Schema、属性和选择结果模型
src/auto_listing/adapters/alibaba1688_client.py     签名、HTTP、类目和 Schema 官方接口
src/auto_listing/services/category_service.py       类目过滤、scene 映射和选择
src/auto_listing/services/schema_service.py         hierarchy、属性、销售属性和增量合并
src/auto_listing/storage/artifact_store.py           原始响应、标准化 JSON 和 YAML 原子保存
src/auto_listing/orchestration/category_workflow.py  任务状态、类目和 Schema 的持久化编排
src/auto_listing/web/category_routes.py              搜索和选择类目的本地 API
tests/fixtures/parsed_schema.json                    已成功 getSchema 的只读测试夹具
tests/fixtures/sub_schema.json                       已成功 getSubSchema 的只读测试夹具
tests/unit/test_alibaba1688_client.py                签名、请求和响应解析测试
tests/unit/test_category_service.py                  类目过滤与 scene 测试
tests/unit/test_schema_service.py                    Schema 解析和合并测试
tests/unit/test_artifact_store.py                    任务产物原子写入测试
tests/unit/test_category_workflow.py                 类目任务编排测试
tests/unit/test_category_routes.py                   本地类目 API 测试
```

### Task 1: 固化官方夹具和领域模型

**Files:**
- Create: `tests/fixtures/parsed_schema.json`
- Create: `tests/fixtures/sub_schema.json`
- Create: `src/auto_listing/domain/marketplace.py`
- Modify: `src/auto_listing/domain/errors.py`
- Test: `tests/unit/test_category_service.py`

- [ ] **Step 1: 复制成功响应作为只读 fixture**

```powershell
Copy-Item -LiteralPath 'D:\自动上架\新品发布\parsed_schema.json' -Destination 'tests\fixtures\parsed_schema.json'
Copy-Item -LiteralPath 'D:\自动上架\新品发布\sub_schema.json' -Destination 'tests\fixtures\sub_schema.json'
```

复制后计算 SHA-256 并记录在测试中，防止测试夹具被误改为示例数据。

- [ ] **Step 2: 编写类目模型和 scene 映射失败测试**

```python
"""验证类目标准模型和 1688 场景映射规则。"""

import pytest

from auto_listing.domain.errors import UnsupportedCategoryTypeError
from auto_listing.domain.marketplace import CategoryCandidate
from auto_listing.services.category_service import scene_for_category_type


def test_category_candidate_accepts_official_aliases() -> None:
    """验证官方 categoryID 和 isLeaf 字段可以转换为标准字段。"""
    candidate = CategoryCandidate.model_validate(
        {"categoryID": 125748004, "name": "烘焙用纸", "isLeaf": True}
    )
    assert candidate.category_id == 125748004
    assert candidate.is_leaf is True


@pytest.mark.parametrize("category_type,scene", [(1, "cbu"), (2, "industry"), (3, "popular")])
def test_scene_for_category_type(category_type: int, scene: str) -> None:
    """验证官方三种类目类型映射到正确发布场景。"""
    assert scene_for_category_type(category_type) == scene
```

- [ ] **Step 3: 运行 RED 测试**

Run: `pytest tests/unit/test_category_service.py -v`  
Expected: FAIL，领域模型和服务尚不存在。

- [ ] **Step 4: 实现领域模型和异常**

模型至少包含：

```python
class CategoryCandidate(BaseModel):
    """表示关键词搜索返回的标准化叶子类目候选。"""

    category_id: int = Field(validation_alias="categoryID")
    name: str
    is_leaf: bool = Field(validation_alias="isLeaf")


class CategoryInfo(CategoryCandidate):
    """表示 category.get 返回并用于决定发布场景的完整类目信息。"""

    category_type: int = Field(validation_alias="categoryType")


class CategorySelection(BaseModel):
    """记录人工选择并通过 category.get 验证后的类目。"""

    category_id: int
    name: str
    scene: str
```

新增 `AlibabaApiError`、`AlibabaResponseError`、`UnsupportedCategoryTypeError` 和 `ArtifactPathError`，全部使用中文类文档字符串。

- [ ] **Step 5: 实现 scene 映射并验证 GREEN**

`scene_for_category_type` 只接受 1、2、3，其他值抛出 `UnsupportedCategoryTypeError`。

Run: `pytest tests/unit/test_category_service.py tests/quality/test_chinese_comments.py -v`  
Expected: PASS。

### Task 2: 实现可注入 HTTP 的 1688 签名客户端

**Files:**
- Create: `src/auto_listing/adapters/__init__.py`
- Create: `src/auto_listing/adapters/alibaba1688_client.py`
- Create: `tests/unit/test_alibaba1688_client.py`

- [ ] **Step 1: 编写固定签名向量测试**

```python
def test_generate_signature_matches_verified_vector() -> None:
    """验证新客户端与已跑通脚本使用相同的 HMAC-SHA1 大写签名。"""
    signature = generate_signature(
        "param2/1/com.alibaba.product/alibaba.category.searchByKeyword/123456",
        {"access_token": "token", "keyword": "hat", "_aop_timestamp": "1700000000000"},
        "secret",
    )
    assert signature == "76B648BB47909BDBA643E07320200FFD7949B533"
```

- [ ] **Step 2: 运行 RED 并实现签名函数**

签名规则：过滤 `_aop_signature` 和 `None`，全部转字符串，按 key 排序，拼接 `url_path + key + value`，使用 HMAC-SHA1，输出十六进制大写。

Run: `pytest tests/unit/test_alibaba1688_client.py::test_generate_signature_matches_verified_vector -v`  
Expected: PASS。

- [ ] **Step 3: 编写 MockTransport 请求测试**

测试 `search_categories("帽子")` 发往：

```text
https://gw.open.1688.com/openapi/param2/1/com.alibaba.product/alibaba.category.searchByKeyword/{app_key}
```

并断言表单包含 `keyword`、`access_token`、`_aop_timestamp`、`_aop_signature`，不包含 Secret。

- [ ] **Step 4: 实现通用 `_call` 和四个公开方法**

```python
class Alibaba1688Client:
    """统一完成 1688 开放平台签名、HTTP 请求和业务响应解析。"""

    def search_categories(self, keyword: str) -> list[CategoryCandidate]:
        """按关键词查询并标准化类目候选。"""

    def get_category(self, category_id: int) -> CategoryInfo:
        """获取单个类目的类型和叶子状态。"""

    def get_schema(self, category_id: int, scene: str) -> dict[str, object]:
        """获取并解码新版商品发布 Schema。"""

    def get_sub_schema(
        self, category_id: int, scene: str, data_body: dict[str, object]
    ) -> dict[str, object]:
        """获取并解码当前填写值触发的增量 Schema。"""
```

构造函数接收 `httpx.Client` 和 `timestamp_ms: Callable[[], int]`，测试不得 patch 全局时间或执行真实网络。

- [ ] **Step 5: 覆盖业务失败和双层 JSON**

测试：HTTP 非 2xx、顶层 `errorCode/errorMsg`、`result.success=false`、`bizData` 非法 JSON，以及 getSchema/getSubSchema 成功双层 JSON。所有失败抛出包含 `bizCode/bizMsg` 的中文领域异常。

Run: `pytest tests/unit/test_alibaba1688_client.py -v`  
Expected: PASS 且无网络访问。

### Task 3: 实现类目过滤和人工选择服务

**Files:**
- Create: `src/auto_listing/services/__init__.py`
- Create: `src/auto_listing/services/category_service.py`
- Modify: `tests/unit/test_category_service.py`

- [ ] **Step 1: 编写候选过滤测试**

输入包含重复 ID、非叶子类目和空名称，期望只保留按首次出现顺序排列的有效叶子类目。

- [ ] **Step 2: 实现 `CategoryService.search`**

服务依赖以下 Protocol，不依赖具体 HTTP 客户端：

```python
class CategoryGateway(Protocol):
    """声明类目服务所需的 1688 查询能力。"""

    def search_categories(self, keyword: str) -> list[CategoryCandidate]: ...
    def get_category(self, category_id: int) -> CategoryInfo: ...
    def get_schema(self, category_id: int, scene: str) -> dict[str, object]: ...
```

关键词去除首尾空格后不能为空，否则抛出中文 `ValueError`。

- [ ] **Step 3: 编写人工选择验证测试**

只允许选择本次候选列表中的 ID；`category.get` 返回非叶子时拒绝；成功时生成 `CategorySelection` 并取得实时 Schema。

- [ ] **Step 4: 实现 `CategoryService.select` 并运行测试**

Run: `pytest tests/unit/test_category_service.py -v`  
Expected: PASS。

### Task 4: 解析 hierarchy、普通属性和销售属性

**Files:**
- Create: `src/auto_listing/services/schema_service.py`
- Create: `tests/unit/test_schema_service.py`

- [ ] **Step 1: 编写 hierarchy 递归测试**

使用小型 Schema 证明根布局可以递归展开 block，最终只返回存在于 `data` 的组件 ID，并保持页面顺序、去除重复项。

- [ ] **Step 2: 实现 `collect_active_component_ids`**

函数必须防止 structure 环引用；遇到环时抛出中文 `SchemaStructureError`，不得无限递归。

- [ ] **Step 3: 编写真实 fixture 解析测试**

断言：

```text
catId = 125748004
scene = popular（由调用方传入）
title.maxLength = 60
primaryPicture.maxItems = 5
catProp 属性数量 = 14
catProp 必填数量 = 10
saleProp 包含 p-1234 规格和 p-3216 颜色
```

- [ ] **Step 4: 实现标准化模型和解析器**

`NormalizedSchema` 包含 `category_id`、`scene`、`context_path`、`active_component_ids`、`components`、`item_properties`、`sale_properties`、`schema_hash`。属性选项保留原始 `value` 类型和中文 `text`。

`schema_hash` 使用排序键、紧凑 JSON 和 SHA-256 生成，重复解析结果必须一致。

- [ ] **Step 5: 运行 Schema 和中文注释测试**

Run: `pytest tests/unit/test_schema_service.py tests/quality/test_chinese_comments.py -v`  
Expected: PASS。

### Task 5: 实现 getSubSchema 增量合并和属性草稿

**Files:**
- Modify: `src/auto_listing/services/schema_service.py`
- Create: `src/auto_listing/services/attribute_service.py`
- Modify: `tests/unit/test_schema_service.py`
- Create: `tests/unit/test_attribute_service.py`

- [ ] **Step 1: 编写增量合并测试**

将真实 `sub_schema.json` 合并进 `parsed_schema.json`，断言 `skuTable` 被更新，`title`、`catProp` 和 `global` 保留，输入字典没有被原地修改。

- [ ] **Step 2: 实现 `merge_sub_schema`**

`reload=false` 时按组件 ID 深拷贝更新 `data`；`reload=true` 返回 `requires_full_reload=True`，由调用方重新执行 getSchema，不能把不完整增量当完整 Schema。

- [ ] **Step 3: 编写属性草稿测试**

从标准化 Schema 生成：

```yaml
# 本文件根据实时 1688 Schema 生成，用户填写后由程序校验。
schema_hash: "..."
cat_prop:
  p-287:
    label: 材质
    required: true
    value: null
    text: null
sale_prop:
  p-1234:
    label: 规格
    values: []
sku_table: []
```

- [ ] **Step 4: 实现 `build_attribute_draft` 和 YAML 序列化**

禁止把 Schema 中不存在的默认值写入草稿。枚举选项保留在标准化 Schema，不重复复制到 `attributes.yaml`。

Run: `pytest tests/unit/test_attribute_service.py tests/unit/test_schema_service.py -v`  
Expected: PASS。

### Task 6: 持久化类目流程和任务状态

**Files:**
- Create: `src/auto_listing/storage/artifact_store.py`
- Create: `src/auto_listing/orchestration/category_workflow.py`
- Create: `tests/unit/test_artifact_store.py`
- Create: `tests/unit/test_category_workflow.py`

- [ ] **Step 1: 编写 ArtifactStore 路径与原子写入测试**

只允许相对文件名，拒绝 `../` 和绝对路径；支持 UTF-8 JSON/YAML；原子替换后无 `.tmp` 残留。

- [ ] **Step 2: 实现 ArtifactStore**

公开方法：`write_json`、`read_json`、`write_yaml`。复用安全 job ID 规则，不把凭证写入产物。

- [ ] **Step 3: 编写类目任务编排测试**

`search_for_job` 保存 `category_candidates.json` 并把状态迁移到 `WAITING_CATEGORY_SELECTION`；`select_for_job` 保存 `selected_category.json`、`schema.raw.json`、`schema.normalized.json`、`attributes.yaml`，并把 category/schema 分支置为成功、attributes 置为等待用户。

- [ ] **Step 4: 实现 CategoryWorkflow**

每次修改任务都使用当前 revision 保存。任一步失败时保留原始产物并写入 `last_error`；不吞掉异常。

Run: `pytest tests/unit/test_artifact_store.py tests/unit/test_category_workflow.py -v`  
Expected: PASS。

### Task 7: 暴露本地类目 API 并完成第二阶段验收

**Files:**
- Create: `src/auto_listing/web/category_routes.py`
- Modify: `src/auto_listing/web/server.py`
- Create: `tests/unit/test_category_routes.py`
- Modify: `README.md`

- [ ] **Step 1: 编写搜索和选择路由测试**

```text
POST /api/jobs/{job_id}/category/search   {"keyword":"空气炸锅纸"}
POST /api/jobs/{job_id}/category/select   {"category_id":125748004}
```

使用 Fake CategoryWorkflow，断言响应模型、中文 400/404/409，测试不需要真实凭证。

- [ ] **Step 2: 实现路由和可选依赖注入**

`create_app(job_store, category_workflow=None)` 保持第一阶段调用兼容。未注入工作流时类目写接口返回 HTTP 503，而 `/health` 和任务查询保持可用。

- [ ] **Step 3: 更新 README**

记录第二阶段 API、所需环境变量，以及 live 调用必须显式运行带 `live` 标记的测试；默认 `pytest` 不访问外网。

- [ ] **Step 4: 运行完整验收**

```powershell
pytest -q
python -m compileall -q src tests
rg -n "new\.product\.add" src tests
```

Expected: 全部测试 PASS、compileall 退出 0、`new.product.add` 无匹配。

## 第二阶段完成定义

- [ ] 1688 签名与已跑通脚本结果一致；
- [ ] 类目四个只读接口具备统一错误模型；
- [ ] 默认测试完全使用 MockTransport/Fake；
- [ ] 人工只能选择本次搜索候选中的叶子类目；
- [ ] `categoryType` 正确映射 scene；
- [ ] 成功夹具解析出 14 个普通属性、10 个必填属性和 2 个销售属性；
- [ ] getSubSchema 增量更新不破坏基础 Schema；
- [ ] 类目、原始 Schema、标准化 Schema 和属性草稿可恢复；
- [ ] 所有新增代码继续通过中文注释质量门禁；
- [ ] 不包含 `new.product.add` 调用。

