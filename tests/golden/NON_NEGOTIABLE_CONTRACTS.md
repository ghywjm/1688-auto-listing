# 不可协商的业务契约

**版本**: 1.0
**基准日期**: 2026-09-04
**验证来源**: BLST-004020 真实成功发布 Artifact

---

## 真值优先级

当 README、旧测试、旧设计文档、Git 标题和当前实现发生冲突时，采用以下优先级：

```
真实成功发布 Artifact (BLST-004020)
  > 当前生效代码行为
  > Git diff / reflog 对行为演进的解释
  > 当前有效测试
  > README / 历史设计文档
  > 已 revert / reset / stash 的历史实验
```

---

## 1. 数量报价协议 (Quantity Pricing Protocol)

### 1.1 最终 Payload 格式

**规则 G-001**: 数量报价的最终发布 Payload 必须同时包含：

```python
{
    "formValues": {
        "quotationType": {"value": 2},
        "priceRange": [
            {"pricerange_beginAmount": 1, "pricerange_price": "3.03"},
            {"pricerange_beginAmount": 500, "pricerange_price": "2.94"},
            {"pricerange_beginAmount": 2000, "pricerange_price": "2.86"}
        ],
        "skuTable": [
            # 6 rows of SKU data
        ],
        # totalSales will be added
    }
}
```

**关键点**:
- `quotationType = 2` (数量报价)
- `priceRange` 非空，起订量递增，单价正且不升高
- `skuTable` **非空**（这与某些旧文档冲突）
- `totalSales` 存在且合法

**验证来源**: BLST-004020 itemId=1076150903224 已成功发布

### 1.2 Schema Bootstrap 序列

**规则 G-002**: 数量报价必须经过以下阶段：

```
Phase 1: Quantity Baseline
  quotationType=2 + priceRange

Phase 2: Specification Bootstrap (仅用于 Schema 初始化)
  quotationType=1 + skuTable
  SKU price 可用第一档数量价作为临时占位

Phase 3: Quantity Convergence
  quotationType=2 + priceRange

Phase 4: Final Publish Payload
  quotationType=2 + priceRange + skuTable + totalSales
```

**关键约束**:
- Phase 2 的 bootstrap price 仅用于 Schema/前端初始化
- bootstrap price **不是**最终商品事实
- bootstrap price **不能**污染真实 SKU price/cost 字段

### 1.3 与旧文档的冲突

❌ **已废弃的假设**（不能恢复）:
```
"数量报价模式下禁止 skuTable"
"quotationType=2 时必须 skuTable 为空"
```

✅ **真实协议**:
```
数量报价 = quotationType:2 + priceRange + skuTable + totalSales
```

---

## 2. SKU 与销售属性协议

### 2.1 自定义销售属性负 ID

**规则 G-004**: 自定义销售属性值使用稳定负 ID，必须在以下所有位置保持一致：

```
1. formValues.saleProp
2. formValues.skuTable
3. formValues.officialLogistics
```

**示例**:
```python
# 自定义颜色 "玫瑰金"
saleProp["颜色"][0] = {"value": -1, "text": "玫瑰金", "custom": True}
skuTable[0]["sku_props"][0] = {"value": -1, ...}
officialLogistics[0]["sku_props"][0] = {"value": -1, ...}

# 所有位置的 -1 必须指向同一个自定义值
```

### 2.2 SKU 图片绑定

**规则 G-005**: 多 SKU 必须显式绑定图片

❌ **禁止**: 按图片数组位置猜测
✅ **必须**: 使用 `sku_image_bindings` 或 `image_binding_key`

**约束**:
- 每个 SKU 必须唯一绑定一张图片
- 同一销售属性值不能在多个 SKU 上绑定不同图片
- 销售属性图片在 `saleProp.values[].imgUrl`

### 2.3 真实 SKU 来源优先级

**规则 A-004**: SKU 组合只能来自真实数据源

```
Jushuitan 真实 SKU > 固定 fallback 规则

禁止: LLM 或同行数据创造不存在的 SKU 维度
```

**示例**:
```python
# ✅ 正确：Jushuitan 返回 3 个真实 SKU
skus = [
    {"sku_code": "CUP-W", "properties_value": "白色"},
    {"sku_code": "CUP-B", "properties_value": "黑色"},
    {"sku_code": "CUP-R", "properties_value": "红色"}
]

# ❌ 错误：LLM 看到同行有 "玫瑰金"，自己添加第 4 个 SKU
# 这会导致库存/成本数据缺失
```

---

## 3. 标题业务契约

### 3.1 业务失败真值

**规则 T-001**: 执行完成 ≠ 业务成功

```python
if title_result.publishable == False:
    # 任何文本都不能进入 ProductDraft.selected_title
    # 包括 "暂无合格标题" 这样的提示文本
    raise DraftValidationError("标题未达到发布条件")
```

**当前存在的漏洞**: 百炼返回 "暂无合格标题" 时，旧系统可能把它当作候选标题自动发布

**必须建立的 Gate**:
```
execution_status = COMPLETED
business_status = FAILED
publishable = False

→ 不能自动进入 Draft
→ 需要人工介入或重新生成
```

### 3.2 60 字符单位硬规则

**规则 T-002**: 标题严格限制 60 字符单位

```
中文/全角字符 = 2 units
英文/数字/半角 = 1 unit

最大允许: 60 units
```

**验证方式**: 代码真实计算，不能信任 LLM 自报

### 3.3 最多 4 业务轮

**规则 T-006**: 标题生成循环约束

```
done == true → 提前结束（任意轮次）
否则 → 最多 4 轮

no_progress_rounds 仅记录，不作为强制退出条件
```

---

## 4. Dynamic Schema 协议

### 4.1 Full Reload 必须再次确认

**规则 G-007**: `reload=true` 触发完整刷新后必须再次验证

```
incremental response reload=true
  → get full schema (getSchema)
  → replace baseline
  → 强制下一轮 getSubSchema 确认

即使 full schema 看起来与 incremental 完全相同，
也必须再确认一轮，不能"优化掉"这个步骤
```

**原因**: 1688 平台行为要求，跳过确认可能导致后续字段缺失

### 4.2 收敛条件

**规则 G-006**: 不能只看 `schema_hash`

必须同时满足：
```
1. schema_structure_stable (字段结构不变)
2. form_stable (表单值稳定)
3. business_modules_stable (业务模块稳定)
4. probes_stable (动态探测完成)
5. no_blocking_unresolved (无阻塞性未解析字段)
```

### 4.3 本地值保护

**规则**: 1688 response `fields.value=null` 不能无条件清除本地值

**只在以下情况清除**:
- 字段已 removed/hidden/disabled
- option 在新 Schema 中失效
- Schema 规则明确不再允许

**不清除**: 当字段仍存在且值通过最新 Schema 合法性验证

---

## 5. 发布安全协议

### 5.1 PUBLISH_UNKNOWN 语义

**规则 G-010**: 结果未知状态的处理

```
PUBLISH_UNKNOWN = 副作用未知状态

严禁行为:
❌ 自动重发
❌ 服务重启时自动 reconcile 再次写请求

必须行为:
✅ 人工核查远程结果
✅ 明确标记任务状态
✅ 禁止自动进入发布流程
```

### 5.2 Intent-before-write

**规则 G-012**: 所有远程写操作的幂等性

```
1. 写 publish_intent.json (包含 payload SHA-256)
2. 执行远程调用
3. 区分 REJECTED (明确失败) vs UNKNOWN (结果不确定)
4. 保存对应回执 (publish_success.json / publish_rejected.json / publish_unknown.json)

恢复时:
- 发现 intent 但无回执 → UNKNOWN
- 发现 UNKNOWN → 不能自动重发
```

### 5.3 发布入口隔离

**规则**: Agent/模型不得直接调用平台写 API

```
Agent → ListingAgentGraph
  → PublishWorkflow (唯一发布入口)
    → PublisherGateway
      → 1688 add_product API

禁止: Agent 绕过 PublishWorkflow 直接写 1688
```

---

## 6. 数据源优先级协议

### 6.1 类目与商品事实

**规则 A-002**:

```
类目决策:
  用户明确指定 > 同行推断

商品事实:
  Jushuitan > 固定策略 > 同行证据

销售属性:
  Jushuitan 真实 SKU > 固定 fallback
```

### 6.2 不同字段的优先级

```
固定策略字段 (如产地、品牌):
  fixed > Jushuitan > peer

商品核心事实 (如 SKU、库存、价格):
  Jushuitan > fixed > peer

销售属性:
  Jushuitan 真实 SKU > fixed fallback > 不使用 peer
```

**关键原则**:
- Jushuitan 是真实商品/SKU 事实的主要来源
- 同行数据 + LLM 属于软证据，不得覆盖真实 SKU 事实
- 最新 1688 Schema 是合法性与编码边界，不是商品事实来源

---

## 7. Input Snapshot 幂等性

**规则 G-012**: TaskInputSnapshot 的 SHA-256 稳定性

```python
# 相同输入 → 相同 SHA-256
snapshot1 = build_task_input_snapshot(
    task_id="T1",
    files=[file_a, file_b],
    workflow_parameters={"category": "杯子"}
)

snapshot2 = build_task_input_snapshot(
    task_id="T1",
    files=[file_a, file_b],
    workflow_parameters={"category": "杯子"}
)

assert snapshot1.snapshot_sha256 == snapshot2.snapshot_sha256

# 不同输入 → 不同 SHA-256
snapshot3 = build_task_input_snapshot(
    task_id="T1",
    files=[file_c],  # 不同文件
    workflow_parameters={"category": "杯子"}
)

assert snapshot1.snapshot_sha256 != snapshot3.snapshot_sha256
```

**约束**:
- 同一 task_id + 相同输入 → 幂等，允许重新创建
- 同一 task_id + 不同输入 → 冲突，禁止覆盖
- SHA-256 计算基于稳定字段排序 + canonical JSON

---

## 8. 违规示例（禁止恢复）

以下是历史上曾存在但已被真实成功 Artifact 证明错误的假设：

### 8.1 ❌ 错误假设 1: 数量报价无 skuTable

```python
# 旧 README 可能声称:
if draft.pricing.mode == DraftPricingMode.QUANTITY:
    assert "skuTable" not in payload.data_body["formValues"]
    # 这是错误的！
```

**正确行为**: 见第 1.1 节

### 8.2 ❌ 错误假设 2: 标题候选池为空时自动填充

```python
# 错误做法:
if not title_result.candidates:
    draft.selected_title = "暂无合格标题"  # 然后继续发布
```

**正确行为**: 见第 3.1 节

### 8.3 ❌ 错误假设 3: LLM 可以决定 SKU 维度

```python
# 错误做法:
if llm_suggests_new_color_variant:
    skus.append(create_new_sku(color=llm_suggestion))
```

**正确行为**: 见第 2.3 节

---

## 9. Phase 0 验收标准

在进入 Phase 1 (Agent 基础设施) 之前，以下所有 Golden Tests 必须通过：

### 9.1 关键阻塞测试（P0）

- [x] **G-001**: 数量报价最终 Payload 格式
- [ ] **T-001**: 标题业务失败不可发布
- [ ] **A-004**: SKU 真值来自 Jushuitan
- [ ] **G-010**: PUBLISH_UNKNOWN 禁止自动重发

### 9.2 完整性测试（P1）

- [ ] G-002 ~ G-012: 平台与发布协议
- [ ] T-002 ~ T-008: 标题业务协议
- [ ] A-001 ~ A-006: 属性与 SKU 协议

### 9.3 文档与标记

- [x] NON_NEGOTIABLE_CONTRACTS.md 创建
- [ ] 与真实行为冲突的旧测试标记为 `@pytest.mark.legacy`
- [ ] Phase 0 审计报告完成

---

## 10. 参考资料

### 10.1 关键 Artifact

- **BLST-004020**: 真实成功发布任务
  - itemId: 1076150903224
  - quotationType: 2
  - 6 SKU rows
  - 3 price ranges
  - offerStatus: PUBLISHED

### 10.2 关键 Git 历史

```
b46d408  数量报价生成 skuTable 以支持多 SKU 展示
2220bd8  回退强制规格定价
f629db3  数量报价两阶段动态 Schema 预检
3b22370  修复多级级联属性在草稿汇合阶段丢失的问题
```

### 10.3 设计文档参考

- 《1688_自动上架_Agent重构详细开发设计文档_V1.0.md》第 2 节
- 《1688_自动上架_Agent重构详细开发设计文档_V1.0.md》第 22 节

---

**文档版本**: 1.0
**最后更新**: 2026-09-04
**维护者**: Agent 重构项目组
**状态**: Phase 0 Baseline
