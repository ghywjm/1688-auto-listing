# 属性工作流 V2 实施计划

> **执行要求：** 按任务顺序在隔离 worktree 中执行；每个生产代码改动之前先写失败测试并确认失败原因。

**目标：** 接入百炼异步属性工作流，合并标题和图片结果，使用运营 Excel 补齐报价与运费，并在图片绑定正式 1688 URL 后完成最终 `getSubSchema` 和 Payload 校验。

**架构：** 标题、图片、属性三条异步分支独立持久化，全部完成后由新的草稿组装服务建立上传前草稿。运营配置解析成任务级快照；Payload 准备阶段按报价模式生成互斥组件、上传图片，并用正式 URL 驱动最终 Schema 收敛。

**技术栈：** Python 3.11、Pydantic 2、FastAPI、httpx、openpyxl、SQLite、pytest、mypy、ruff。

---

## 文件结构

新增文件：

- `src/auto_listing/domain/attribute_workflows.py`：属性工作流 V2 输入、输出和 SKU 结果模型。
- `src/auto_listing/domain/operations.py`：运营配置、数量报价和物流 profile 领域模型。
- `src/auto_listing/services/attribute_workflow_output_service.py`：Responses `output_text` 严格 JSON 解析。
- `src/auto_listing/services/operations_workbook_service.py`：Excel 加载、精确匹配、校验和快照摘要。
- `src/auto_listing/services/attribute_result_v2_assembler.py`：V2 属性结果到平台无关草稿的转换。
- `src/auto_listing/orchestration/attribute_ai_workflow.py`：百炼属性分支提交、刷新和恢复。
- `src/auto_listing/orchestration/draft_assembly_workflow.py`：三路结果屏障、完整 Schema 预检和草稿创建。
- `src/auto_listing/web/attribute_workflow_routes.py`：属性分支 submit/refresh API。
- `tests/fixtures/attribute_workflow_output_v2.json`：已提供的真实脱敏结果。
- 对应的 `tests/unit/test_*.py` 单元测试。

修改文件：

- `pyproject.toml`、`uv.lock`：加入 `openpyxl`。
- `src/auto_listing/config.py`、`.env.example`：属性百炼应用和运营工作簿配置。
- `src/auto_listing/application/ports.py`：异步属性、运营配置和草稿组装端口。
- `src/auto_listing/domain/draft.py`：报价模式、数量区间和逐 SKU 件重尺。
- `src/auto_listing/domain/payload.py`：最终 Schema 和运营配置摘要绑定。
- `src/auto_listing/domain/ai_workflows.py`：SKU 图片确定性绑定结果。
- `src/auto_listing/services/image_service.py`：解析 `SKU图:<sku_code>` 或绑定键。
- `src/auto_listing/services/payload_service.py`：报价模式互斥映射和逐 SKU 物流。
- `src/auto_listing/services/payload_validation_service.py`：报价互斥、数量区间和正式 URL 校验。
- `src/auto_listing/orchestration/payload_workflow.py`：图片上传后的最终 Schema 收敛。
- `src/auto_listing/orchestration/publish_workflow.py`：最终 Manifest 前置条件。
- `src/auto_listing/web/server.py`、`src/auto_listing/web/task_v2_routes.py`、`src/auto_listing/app.py`：运行时装配。
- README 和架构文档。

### 任务 1：属性工作流 V2 契约与 Responses 输出解析

**文件：**

- 新建：`src/auto_listing/domain/attribute_workflows.py`
- 新建：`src/auto_listing/services/attribute_workflow_output_service.py`
- 新建：`tests/fixtures/attribute_workflow_output_v2.json`
- 新建：`tests/unit/test_attribute_workflow_v2_contracts.py`
- 新建：`tests/unit/test_attribute_workflow_output_service.py`

- [ ] **步骤 1：加入真实结果 fixture**

将用户提供的脱敏 JSON 原样保存到 fixture。fixture 必须保留：

```json
{
  "category_id": 1033061,
  "scene": "popular",
  "schema_hash": "DYN-525FC05A",
  "pricing_values": {
    "mode": "quantity_pending_backend",
    "quotation_type": {"value": 2, "text": "按产品数量报价"}
  }
}
```

- [ ] **步骤 2：写 V2 契约失败测试**

```python
def test_real_attribute_output_normalizes_workflow_fingerprint() -> None:
    raw = json.loads(FIXTURE.read_text(encoding="utf-8"))

    result = AttributeWorkflowOutputV2.model_validate(raw)

    assert result.category_id == 1033061
    assert result.workflow_schema_fingerprint == "DYN-525FC05A"
    assert result.pricing_values.quotation_type.value == 2
    assert result.sku_table[0].weight_g == Decimal("27")
```

另写测试验证重复 `sku_code`、非正件重尺、缺少类目和未知根字段被拒绝。

- [ ] **步骤 3：运行契约测试并确认失败**

运行：

```bash
pytest tests/unit/test_attribute_workflow_v2_contracts.py -v
```

预期：导入 `auto_listing.domain.attribute_workflows` 失败。

- [ ] **步骤 4：实现最小 V2 模型**

模型根配置使用 `extra="forbid"`。核心模型签名：

```python
class AttributeWorkflowTaskInputV2(StrictModel):
    contract_version: Literal["2.0"] = "2.0"
    job_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    product_code: str = Field(min_length=1)
    product_name: str = Field(min_length=1)
    input_ref: str = ""
    facts: dict[str, JsonValue] = Field(default_factory=dict)


class AttributeSkuResultV2(StrictModel):
    sku_code: str = Field(min_length=1)
    sku_id: str = Field(min_length=1)
    image_binding_key: str = Field(min_length=1)
    style_code: str = Field(min_length=1)
    stock: int = Field(ge=0)
    weight_g: Decimal = Field(validation_alias="weight", gt=0)
    length_cm: Decimal = Field(validation_alias="length", gt=0)
    width_cm: Decimal = Field(validation_alias="width", gt=0)
    height_cm: Decimal = Field(validation_alias="height", gt=0)
    sale_attributes: list[SaleAttributeResultV2] = Field(min_length=1)
    reference_price: Decimal | None = Field(default=None, ge=0)
    cost_price: Decimal | None = Field(default=None, ge=0)
    source_pic: str = ""
    image_url: str = ""
    price_usage: str = ""
    source: str = ""
    price_source: str = ""
    volume: Decimal | None = Field(default=None, ge=0)
    properties_value: str = ""


class AttributeWorkflowOutputV2(StrictModel):
    category_id: int = Field(gt=0)
    category_name: str = Field(min_length=1)
    scene: Literal["cbu", "industry", "popular"]
    workflow_schema_fingerprint: str = Field(alias="schema_hash", min_length=1)
    cat_prop: dict[str, CategoryPropertyResultV2]
    sale_prop: dict[str, SalePropertyResultV2]
    sku_table: list[AttributeSkuResultV2] = Field(min_length=1)
    component_values: dict[str, JsonValue]
    pricing_values: PricingResultV2
    inventory_values: InventoryResultV2
    title: str = ""
    images: WorkflowImagePlaceholderV2
    trade_values: dict[str, JsonValue] = Field(default_factory=dict)
    logistics_values: dict[str, JsonValue] = Field(default_factory=dict)
    product_values: dict[str, JsonValue] = Field(default_factory=dict)
```

模型验证器拒绝重复 SKU 和非唯一销售属性组合。

- [ ] **步骤 5：运行契约测试并确认通过**

```bash
pytest tests/unit/test_attribute_workflow_v2_contracts.py -v
```

预期：全部通过。

- [ ] **步骤 6：写 Responses 文本解析失败测试**

```python
def test_extracts_single_json_document_from_output_text() -> None:
    result = parse_attribute_response(
        {"output": [{"type": "message", "content": [
            {"type": "output_text", "text": FIXTURE.read_text(encoding="utf-8")}
        ]}]}
    )
    assert result.category_id == 1033061
```

另写测试拒绝代码围栏、解释文字、多个 JSON 对象和空 `output`。

- [ ] **步骤 7：运行解析测试并确认失败**

```bash
pytest tests/unit/test_attribute_workflow_output_service.py -v
```

预期：`parse_attribute_response` 尚不存在。

- [ ] **步骤 8：实现严格解析器并确认通过**

```python
def parse_attribute_response(raw_response: Mapping[str, object]) -> AttributeWorkflowOutputV2:
    output = raw_response.get("output")
    if not isinstance(output, list):
        raise WorkflowOutputError("百炼属性响应缺少 output 数组")
    texts = [
        str(content["text"])
        for item in output
        if isinstance(item, Mapping) and item.get("type") == "message"
        for content in item.get("content", [])
        if isinstance(content, Mapping) and content.get("type") == "output_text"
    ]
    text = "".join(texts).strip()
    if not text.startswith("{") or not text.endswith("}"):
        raise WorkflowOutputError("属性工作流必须只输出一个 JSON 对象")
    try:
        return AttributeWorkflowOutputV2.model_validate_json(text)
    except (ValueError, ValidationError) as exc:
        raise WorkflowOutputError(f"属性工作流 V2 输出非法：{exc}") from exc
```

运行：

```bash
pytest tests/unit/test_attribute_workflow_output_service.py -v
```

预期：全部通过。

- [ ] **步骤 9：提交**

```bash
git add src/auto_listing/domain/attribute_workflows.py \
  src/auto_listing/services/attribute_workflow_output_service.py \
  tests/fixtures/attribute_workflow_output_v2.json \
  tests/unit/test_attribute_workflow_v2_contracts.py \
  tests/unit/test_attribute_workflow_output_service.py
git commit -m "feat: define attribute workflow v2 contract"
```

### 任务 2：百炼属性异步编排

**文件：**

- 修改：`src/auto_listing/application/ports.py`
- 新建：`src/auto_listing/orchestration/attribute_ai_workflow.py`
- 新建：`tests/unit/test_attribute_ai_workflow.py`

- [ ] **步骤 1：写提交和恢复失败测试**

测试要求：

```python
result = workflow.submit("TASK-1", attribute_input)
assert result.remote_id == "resp-attr-1"
assert artifacts.exists("TASK-1", "attributes/submission_intent.json")
assert artifacts.exists("TASK-1", "attributes/submission.json")
assert gateway.calls[0][1]["product_code"] == "ADXPC"
```

覆盖相同输入复用 ID、不同输入拒绝覆盖、只有提交意图时禁止重提。

- [ ] **步骤 2：运行测试并确认失败**

```bash
pytest tests/unit/test_attribute_ai_workflow.py -v
```

预期：`AttributeAiWorkflow` 尚不存在。

- [ ] **步骤 3：新增异步属性端口**

```python
class AttributeWorkflowAsyncGateway(Protocol):
    def submit(self, prompt: str, biz_params: dict[str, object]) -> RemoteRunResult: ...
    def retrieve(self, task_id: str) -> RemoteRunResult: ...
```

- [ ] **步骤 4：实现提交、刷新和产物恢复**

固定产物：

```python
INPUT_PATH = "attributes/input.v2.json"
INTENT_PATH = "attributes/submission_intent.json"
SUBMISSION_PATH = "attributes/submission.json"
STATUS_PATH = "attributes/status.json"
RAW_RESPONSE_PATH = "attributes/raw_response.json"
NORMALIZED_PATH = "attributes/normalized.v2.json"
```

`refresh` 在 `COMPLETED` 时先保存原始响应，再调用
`parse_attribute_response`，最后保存规范化结果。

- [ ] **步骤 5：运行测试并确认通过**

```bash
pytest tests/unit/test_attribute_ai_workflow.py -v
```

- [ ] **步骤 6：提交**

```bash
git add src/auto_listing/application/ports.py \
  src/auto_listing/orchestration/attribute_ai_workflow.py \
  tests/unit/test_attribute_ai_workflow.py
git commit -m "feat: orchestrate async attribute workflow"
```

### 任务 3：配置、运行时装配和 API

**文件：**

- 修改：`src/auto_listing/config.py`
- 修改：`src/auto_listing/app.py`
- 修改：`src/auto_listing/web/server.py`
- 新建：`src/auto_listing/web/attribute_workflow_routes.py`
- 修改：`.env.example`
- 新建：`tests/unit/test_attribute_workflow_routes.py`
- 修改：`tests/unit/test_config.py`
- 修改：`tests/unit/test_app.py`

- [ ] **步骤 1：写配置和路由失败测试**

```python
def test_attribute_app_credentials_are_exposed() -> None:
    settings = Settings(_env_file=None)
    assert settings.bailian_attribute_app_id is None
    assert settings.bailian_attribute_api_key is None


def test_submit_and_refresh_attribute_workflow(tmp_path: Path) -> None:
    response = client.post(
        "/api/v2/tasks/TASK-1/workflows/attributes/submit",
        json=attribute_input.model_dump(mode="json"),
    )
    assert response.status_code == 200
    assert response.json()["status"] == "QUEUED"
```

- [ ] **步骤 2：运行测试并确认失败**

```bash
pytest tests/unit/test_config.py tests/unit/test_attribute_workflow_routes.py -v
```

- [ ] **步骤 3：实现配置和 builder**

新增：

```python
bailian_attribute_api_key: SecretStr | None
bailian_attribute_app_id: SecretStr | None
bailian_attribute_prompt: str = "执行商品属性工作流"
operations_workbook: Path = Path("config/operations.xlsx")
```

`build_attribute_ai_workflow` 复用 `BailianAsyncClient`，但使用属性 App ID。凭证半配置时抛出
`ExternalConfigurationError`。

- [ ] **步骤 4：实现属性路由并装配到 FastAPI**

路由协议只暴露：

```python
def submit(job_id: str, value: AttributeWorkflowTaskInputV2) -> RemoteRunResult: ...
def refresh(job_id: str) -> RemoteRunResult: ...
```

异常映射复用 `raise_ai_workflow_http_error`。

- [ ] **步骤 5：运行测试并确认通过**

```bash
pytest tests/unit/test_config.py tests/unit/test_attribute_workflow_routes.py \
  tests/unit/test_app.py -v
```

- [ ] **步骤 6：提交**

```bash
git add src/auto_listing/config.py src/auto_listing/app.py \
  src/auto_listing/web/server.py src/auto_listing/web/attribute_workflow_routes.py \
  .env.example tests/unit/test_config.py tests/unit/test_attribute_workflow_routes.py \
  tests/unit/test_app.py
git commit -m "feat: expose async attribute workflow api"
```

### 任务 4：运营 Excel 和任务级快照

**文件：**

- 修改：`pyproject.toml`
- 修改：`uv.lock`
- 新建：`src/auto_listing/domain/operations.py`
- 新建：`src/auto_listing/services/operations_workbook_service.py`
- 新建：`tests/unit/test_operations_workbook_service.py`

- [ ] **步骤 1：加入 openpyxl 依赖**

```toml
"openpyxl>=3.1,<4",
```

运行：

```bash
uv lock
```

- [ ] **步骤 2：写 Excel 匹配失败测试**

用 `openpyxl.Workbook` 在临时目录生成三张表。测试：

```python
profile = resolver.resolve(
    workbook_path,
    category_id=1033061,
    style_codes={"按动橡皮擦"},
    explicit_profile_id=None,
)
assert profile.pricing.rule_id == "ERASER-01"
assert profile.pricing.ranges[0].begin_amount == 1
assert profile.logistics.freight_template_id == 11864709
```

另写测试覆盖无匹配、多匹配、价格递增但单价上升、重复起订量和多个 style code。

- [ ] **步骤 3：运行测试并确认失败**

```bash
pytest tests/unit/test_operations_workbook_service.py -v
```

- [ ] **步骤 4：实现模型和解析器**

```python
class QuantityPriceRange(BaseModel):
    begin_amount: int = Field(gt=0)
    unit_price: Decimal = Field(gt=0, decimal_places=4)


class EffectiveOperationsProfile(BaseModel):
    profile_id: str
    pricing: QuantityPricingRule
    logistics: LogisticsProfile
    common: CommonDefaults
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
```

解析器严格检查固定 sheet 和列名，按显式 profile 或
`category_id + style_code` 精确匹配。校验成功后返回可序列化 profile。

- [ ] **步骤 5：运行测试并确认通过**

```bash
pytest tests/unit/test_operations_workbook_service.py -v
```

- [ ] **步骤 6：提交**

```bash
git add pyproject.toml uv.lock src/auto_listing/domain/operations.py \
  src/auto_listing/services/operations_workbook_service.py \
  tests/unit/test_operations_workbook_service.py
git commit -m "feat: resolve versioned operations profiles"
```

### 任务 5：V2 草稿模型和上传前组装

**文件：**

- 修改：`src/auto_listing/domain/draft.py`
- 新建：`src/auto_listing/services/attribute_result_v2_assembler.py`
- 新建：`src/auto_listing/orchestration/draft_assembly_workflow.py`
- 修改：`src/auto_listing/web/task_v2_routes.py`
- 新建：`tests/unit/test_attribute_result_v2_assembler.py`
- 新建：`tests/unit/test_draft_assembly_workflow.py`

- [ ] **步骤 1：写草稿模型和组装失败测试**

```python
draft = assemble_attribute_result_v2(
    attribute_result,
    normalized_schema,
    title_result,
    image_groups,
    operations_profile,
)
assert draft.selected_title == title_result.candidates[0]
assert draft.pricing.mode == "quantity"
assert draft.pricing.quantity_ranges[0].begin_amount == 1
assert draft.skus[0].weight_g == Decimal("27")
```

测试普通属性按 `p-*` name 匹配、销售属性自定义值、库存合计和 `totalSales` 一致。

- [ ] **步骤 2：运行测试并确认失败**

```bash
pytest tests/unit/test_attribute_result_v2_assembler.py -v
```

- [ ] **步骤 3：扩展草稿领域模型**

```python
class DraftPricingMode(StrEnum):
    SPECIFICATION = "specification"
    QUANTITY = "quantity"


class DraftPricing(BaseModel):
    mode: DraftPricingMode
    quantity_ranges: list[QuantityPriceRange] = Field(default_factory=list)
    total_sales: int | None = Field(default=None, ge=0)
    matched_rule_id: str = ""
    rule_version: str = ""


class DraftSku(BaseModel):
    # 保留既有字段
    weight_g: Decimal | None = Field(default=None, gt=0)
    length_cm: Decimal | None = Field(default=None, gt=0)
    width_cm: Decimal | None = Field(default=None, gt=0)
    height_cm: Decimal | None = Field(default=None, gt=0)
    image_binding_key: str = ""
```

`ProductDraft` 新增 `pricing: DraftPricing` 和 `operations_sha256`。

- [ ] **步骤 4：实现 V2 assembler**

按 Schema `name` 查找属性，官方选项按文本反查。数量报价使用运营 ranges；规格报价要求工作流
逐 SKU 价格。逐 SKU 件重尺从属性结果复制，不允许运营覆盖。

- [ ] **步骤 5：运行 assembler 测试并确认通过**

```bash
pytest tests/unit/test_attribute_result_v2_assembler.py -v
```

- [ ] **步骤 6：写草稿编排失败测试**

测试三路结果缺任一项时阻断；齐全时重新调用完整 `get_schema`、保存 base/preflight Schema、
保存有效运营快照并推进 `RESULTS_READY → DRAFT_READY`。

- [ ] **步骤 7：实现 `DraftAssemblyWorkflow` 和路由**

`assemble` 流程：

```python
attribute = attribute_reader.load(job_id)
title = ai_reader.load_title_result(job_id)
images = ai_reader.load_image_groups(job_id)
raw_schema = schema_gateway.get_schema(attribute.category_id, attribute.scene)
schema = parse_schema(raw_schema, category_id=attribute.category_id, scene=attribute.scene)
profile = operations_resolver.resolve(...)
draft = assemble_attribute_result_v2(attribute, schema, title, images, profile)
preflight = schema_gateway.get_sub_schema(...candidate data body...)
```

初步 `getSubSchema` 只用于动态字段发现，不能生成最终 Manifest。

- [ ] **步骤 8：运行编排和路由测试**

```bash
pytest tests/unit/test_draft_assembly_workflow.py \
  tests/unit/test_task_v2_routes.py -v
```

- [ ] **步骤 9：提交**

```bash
git add src/auto_listing/domain/draft.py \
  src/auto_listing/services/attribute_result_v2_assembler.py \
  src/auto_listing/orchestration/draft_assembly_workflow.py \
  src/auto_listing/web/task_v2_routes.py \
  tests/unit/test_attribute_result_v2_assembler.py \
  tests/unit/test_draft_assembly_workflow.py tests/unit/test_task_v2_routes.py
git commit -m "feat: assemble enriched v2 product drafts"
```

### 任务 6：SKU 图片确定性绑定

**文件：**

- 修改：`src/auto_listing/domain/ai_workflows.py`
- 修改：`src/auto_listing/services/image_service.py`
- 修改：`src/auto_listing/orchestration/attribute_pipeline_service.py` 或其 V2 替代调用点
- 修改：`tests/unit/test_image_service.py`
- 修改：`tests/unit/test_attribute_result_v2_assembler.py`

- [ ] **步骤 1：写带绑定键标签的失败测试**

```python
groups = parse_image_groups({
    "image_urls": ["https://example.com/main.jpg", "https://example.com/sku.jpg"],
    "image_urls_id": ["主图1", "SKU图:ADXPC-001"],
})
assert groups.sku_image_bindings == {"ADXPC-001": "https://example.com/sku.jpg"}
```

另写测试验证多 SKU 只有普通 `SKU图1` 时草稿组装阻断。

- [ ] **步骤 2：运行测试并确认失败**

```bash
pytest tests/unit/test_image_service.py \
  tests/unit/test_attribute_result_v2_assembler.py -v
```

- [ ] **步骤 3：实现绑定模型和解析**

`ImageGroups` 新增：

```python
sku_image_bindings: dict[str, str] = Field(default_factory=dict)
```

标签 `SKU图:<key>` 的冒号后文本作为绑定键；普通 `SKU图1` 仍分组但不产生绑定。
assembler 优先按 `sku_code`，其次按完全相等的 `image_binding_key` 绑定。

- [ ] **步骤 4：运行测试并确认通过**

```bash
pytest tests/unit/test_image_service.py \
  tests/unit/test_attribute_result_v2_assembler.py -v
```

- [ ] **步骤 5：提交**

```bash
git add src/auto_listing/domain/ai_workflows.py \
  src/auto_listing/services/image_service.py \
  src/auto_listing/services/attribute_result_v2_assembler.py \
  tests/unit/test_image_service.py \
  tests/unit/test_attribute_result_v2_assembler.py
git commit -m "feat: bind generated sku images deterministically"
```

### 任务 7：报价模式互斥和逐 SKU 物流 Payload

**文件：**

- 修改：`src/auto_listing/services/payload_service.py`
- 修改：`src/auto_listing/services/payload_validation_service.py`
- 修改：`tests/unit/test_payload_service.py`
- 修改：`tests/unit/test_payload_validation_service.py`

- [ ] **步骤 1：写数量报价互斥失败测试**

```python
payload = build_publish_payload(quantity_draft, schema, plan, references, raw_schema)
form = payload.data_body["formValues"]
assert "skuTable" not in form
assert form["priceRange"] == [
    {"pricerange_beginAmount": 1, "pricerange_price": "0.9000"},
    {"pricerange_beginAmount": 100, "pricerange_price": "0.8200"},
]
assert form["totalSales"] == 4000
```

规格报价测试断言包含 `skuTable` 且不包含 `priceRange`。

- [ ] **步骤 2：运行测试并确认失败**

```bash
pytest tests/unit/test_payload_service.py -v
```

- [ ] **步骤 3：实现报价条件映射**

```python
if draft.pricing.mode is DraftPricingMode.SPECIFICATION:
    form_values["skuTable"] = _build_sku_table(...)
else:
    form_values["priceRange"] = _build_price_ranges(draft.pricing.quantity_ranges)
    if "totalSales" in schema.active_component_ids:
        form_values["totalSales"] = draft.pricing.total_sales
```

从 `_NON_SUBMITTABLE_COMPONENT_IDS` 删除 `priceRange`，并禁止通用动态组件覆盖专用映射。

- [ ] **步骤 4：写逐 SKU 物流失败测试**

构造两个尺寸不同的 SKU，断言 `officialLogistics.skuInfo` 各自使用自己的值，顶层摘要使用
`max_per_dimension`。

- [ ] **步骤 5：实现逐 SKU 物流映射**

遍历 `draft.skus` 构造 `skuInfo`，禁止读取单一全局件重尺复制到全部 SKU。

- [ ] **步骤 6：加入 Payload 校验**

校验：

- 数量报价不能出现 `skuTable`；
- 规格报价不能出现 `priceRange`；
- 数量区间非空且递增；
- 所有最终图片 URL 属于 1688 相册返回引用；
- 逐 SKU 件重尺完整且为正数。

- [ ] **步骤 7：运行测试并确认通过**

```bash
pytest tests/unit/test_payload_service.py \
  tests/unit/test_payload_validation_service.py -v
```

- [ ] **步骤 8：提交**

```bash
git add src/auto_listing/services/payload_service.py \
  src/auto_listing/services/payload_validation_service.py \
  tests/unit/test_payload_service.py tests/unit/test_payload_validation_service.py
git commit -m "feat: map dynamic pricing and sku logistics"
```

### 任务 8：图片绑定后的最终 Schema 和 Manifest

**文件：**

- 修改：`src/auto_listing/domain/payload.py`
- 修改：`src/auto_listing/orchestration/payload_workflow.py`
- 修改：`src/auto_listing/orchestration/publish_workflow.py`
- 修改：`src/auto_listing/storage/upload_store.py`
- 修改：`tests/unit/test_payload_workflow.py`
- 修改：`tests/unit/test_publish_workflow.py`

- [ ] **步骤 1：写最终 Schema 顺序失败测试**

使用记录调用的假客户端，断言：

```python
payload = workflow.prepare("TASK-1")

assert events.index("upload_photo") < events.index("get_sub_schema")
assert all("source.example.com" not in json.dumps(body) for body in sub_schema_bodies)
assert "img/ibank/" in json.dumps(sub_schema_bodies[-1])
```

再断言数量报价的最终 `getSubSchema` 请求不含 `skuTable`。

- [ ] **步骤 2：运行测试并确认失败**

```bash
pytest tests/unit/test_payload_workflow.py -v
```

- [ ] **步骤 3：实现资产绑定后的最终收敛**

保留现有“先上传后 `_refresh_dynamic_schema`”顺序，并强化为：

```python
for _ in range(3):
    candidate = mapper.map_listing(draft, current_schema, plan, references, current_raw)
    assert _contains_only_album_urls(candidate)
    sub = gateway.get_sub_schema(category_id, scene, {
        "global": candidate.data_body["global"],
        "data": candidate.data_body["formValues"],
    })
    next_raw = gateway.get_schema(...) if sub.get("reload") is True else merge_sub_schema(...).merged_schema
    next_schema = parse_schema(next_raw, category_id=category_id, scene=scene)
    if next_schema.schema_hash == current_schema.schema_hash:
        break
    current_raw, current_schema = next_raw, next_schema
else:
    raise PayloadValidationError("最终动态 Schema 三轮后仍未稳定")
```

保存 `schema/final.raw.json`、`schema/final.normalized.json` 和分阶段 trace。

- [ ] **步骤 4：扩展 Manifest**

```python
class PreparedPayloadManifest(BaseModel):
    job_id: str
    draft_revision: int
    schema_hash: str
    operations_sha256: str
    payload_sha256: str
    prepared_at: datetime
```

Manifest 使用最终 asset-bound Schema hash。发布前同时比对草稿 revision、运营摘要和最终
Schema 摘要。

- [ ] **步骤 5：运行 Payload 和发布测试**

```bash
pytest tests/unit/test_payload_workflow.py \
  tests/unit/test_publish_workflow.py -v
```

- [ ] **步骤 6：提交**

```bash
git add src/auto_listing/domain/payload.py \
  src/auto_listing/orchestration/payload_workflow.py \
  src/auto_listing/orchestration/publish_workflow.py \
  src/auto_listing/storage/upload_store.py \
  tests/unit/test_payload_workflow.py tests/unit/test_publish_workflow.py
git commit -m "feat: bind payload to final asset schema"
```

### 任务 9：端到端装配、文档和全量门禁

**文件：**

- 修改：`src/auto_listing/app.py`
- 修改：`src/auto_listing/web/server.py`
- 修改：`README.md`
- 修改：`docs/architecture-v2.md`
- 修改：`docs/attribute-workflow-v1.md` 或替换为 V2 迁移说明
- 修改：`docs/migration-v2.md`
- 新建：`tests/unit/test_attribute_workflow_v2_end_to_end.py`

- [ ] **步骤 1：写端到端失败测试**

使用假百炼、假 Coze、假 1688 和临时 Excel，完成：

```python
create_task()
submit_and_complete_title()
submit_and_complete_images()
submit_and_complete_attributes()
assemble_draft()
payload = prepare_payload()

assert task.state is TaskState.READY_FOR_PUBLISH
assert "skuTable" not in payload.data_body["formValues"]
assert "priceRange" in payload.data_body["formValues"]
assert final_manifest.operations_sha256 == effective_profile.source_sha256
```

- [ ] **步骤 2：运行端到端测试并确认失败**

```bash
pytest tests/unit/test_attribute_workflow_v2_end_to_end.py -v
```

- [ ] **步骤 3：完成运行时装配和文档**

删除同步 HTTP 属性网关的运行时装配，服务启动时分别装配标题和属性百炼客户端。README 写明
新的 submit/refresh/assemble 顺序、运营 Excel 三张表和正式发布前检查。

- [ ] **步骤 4：运行定向测试**

```bash
pytest tests/unit/test_attribute_workflow_v2_end_to_end.py \
  tests/unit/test_app.py tests/unit/test_task_v2_routes.py -v
```

- [ ] **步骤 5：运行完整质量门禁**

```bash
ruff format --check src tests
ruff check src tests
mypy src
pytest --cov=auto_listing --cov-report=term-missing --cov-fail-under=80
```

预期：所有命令退出码为 0，pytest 无失败，覆盖率不低于 80%。

- [ ] **步骤 6：提交**

```bash
git add src/auto_listing/app.py src/auto_listing/web/server.py \
  README.md docs/architecture-v2.md docs/attribute-workflow-v1.md \
  docs/migration-v2.md tests/unit/test_attribute_workflow_v2_end_to_end.py
git commit -m "feat: complete attribute workflow v2 pipeline"
```

## 计划自查

- 设计中的百炼异步提交、恢复和严格输出解析由任务 1 至 3 覆盖。
- 运营 Excel、数量报价和运费模板由任务 4、5、7 覆盖。
- 标题图片后置合并和 SKU 图片确定性绑定由任务 5、6 覆盖。
- 数量报价不提交 `skuTable`、规格报价不提交 `priceRange` 由任务 7 覆盖。
- 图片上传后最终 `getSubSchema` 和最终 Schema Manifest 由任务 8 覆盖。
- 端到端状态、文档和质量门禁由任务 9 覆盖。
- 计划没有未决占位符；所有新增行为均包含先失败、后实现、再验证的测试步骤。
