# 商品草稿与本地审核页实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把已选择类目、实时 Schema、百炼标题和 Coze 三类图片组装为可编辑、可恢复、有 revision 防覆盖的内部商品草稿，并提供本地审核链接。

**Architecture:** `draft.json` 是平台无关的唯一草稿真相，既不等同于 1688 发布参数，也不调用发布接口。DraftService 只从现有任务产物初始化一次；之后所有编辑通过带 revision 的 API 原子保存。Jinja2 页面服务端首屏渲染，原生 JavaScript 只负责保存局部修改和刷新。

**Tech Stack:** Python 3.11+、Pydantic 2、FastAPI、Jinja2、原生 JavaScript、pytest

---

### Task 1: 草稿领域模型与初始化

**Files:**
- Create: `src/auto_listing/domain/draft.py`
- Create: `src/auto_listing/services/draft_service.py`
- Test: `tests/unit/test_draft_service.py`

- [ ] **Step 1: 先写失败测试**

验证草稿首次从 `selected_category.json`、`schema.normalized.json`、`attributes.yaml`、`title/normalized.json` 和 `images/groups.json` 组装；缺少 AI 结果时仍生成等待中的空区域；再次初始化不得覆盖人工编辑。

- [ ] **Step 2: 运行失败测试**

Run: `pytest tests/unit/test_draft_service.py -q`
Expected: FAIL，提示草稿模块不存在。

- [ ] **Step 3: 实现最小草稿模型和组装服务**

草稿包含独立 `revision`、类目快照、标题候选与已选标题、普通属性值、销售属性、SKU、三类图片、物流交易占位和人工确认标记。所有未知商业值保持空，不由程序虚构。

- [ ] **Step 4: 运行测试并确认通过**

Run: `pytest tests/unit/test_draft_service.py -q`
Expected: PASS。

### Task 2: 草稿原子存储与 revision 冲突

**Files:**
- Create: `src/auto_listing/storage/draft_store.py`
- Test: `tests/unit/test_draft_store.py`

- [ ] **Step 1: 先写失败测试**

验证创建、读取、原子保存、revision 自增、过期 revision 冲突和不安全 job ID 拒绝。

- [ ] **Step 2: 运行失败测试**

Run: `pytest tests/unit/test_draft_store.py -q`
Expected: FAIL，提示 DraftStore 不存在。

- [ ] **Step 3: 实现与 JobStore 一致的安全存储**

保存目标固定为 `output/{job_id}/draft.json`；revision 只由存储层递增，客户端不能自行跳号。

- [ ] **Step 4: 运行测试并确认通过**

Run: `pytest tests/unit/test_draft_store.py -q`
Expected: PASS。

### Task 3: 动态属性与 SKU 规则

**Files:**
- Create: `src/auto_listing/services/draft_validation_service.py`
- Create: `src/auto_listing/services/sku_service.py`
- Test: `tests/unit/test_draft_validation_service.py`
- Test: `tests/unit/test_sku_service.py`

- [ ] **Step 1: 先写失败测试**

验证属性 ID 必须存在于实时 Schema、枚举值必须来自合法选项、必填属性不能为空；验证销售属性笛卡尔积稳定生成 SKU，且价格、库存和 SKU 图默认保持空。

- [ ] **Step 2: 运行失败测试**

Run: `pytest tests/unit/test_draft_validation_service.py tests/unit/test_sku_service.py -q`
Expected: FAIL。

- [ ] **Step 3: 实现纯验证和 SKU 生成服务**

属性同时保存 `value` 和 `text`；自定义销售属性使用任务内稳定负数 ID；组合键由排序后的属性 ID/值 ID 生成，重新生成时保留相同组合的人工价格和库存。

- [ ] **Step 4: 运行测试并确认通过**

Run: `pytest tests/unit/test_draft_validation_service.py tests/unit/test_sku_service.py -q`
Expected: PASS。

### Task 4: 草稿编辑与确认 API

**Files:**
- Create: `src/auto_listing/web/draft_routes.py`
- Modify: `src/auto_listing/web/server.py`
- Modify: `src/auto_listing/app.py`
- Test: `tests/unit/test_draft_routes.py`

- [ ] **Step 1: 先写失败测试**

覆盖 `GET /api/jobs/{job_id}/draft`、初始化、标题保存、属性保存、图片分组保存、SKU 保存和内容确认；所有 PUT/POST 编辑请求必须携带当前草稿 revision，冲突返回 409。

- [ ] **Step 2: 运行失败测试**

Run: `pytest tests/unit/test_draft_routes.py -q`
Expected: FAIL。

- [ ] **Step 3: 实现局部编辑接口**

每个写接口读取最新 Schema 校验后才保存；确认内容时要求类目、标题、必填属性和 SKU 商业字段满足规则，再把任务推进到 `DRAFT_REVIEW`，但不上传图片、不生成发布参数。

- [ ] **Step 4: 运行测试并确认通过**

Run: `pytest tests/unit/test_draft_routes.py -q`
Expected: PASS。

### Task 5: Jinja2 本地审核页面

**Files:**
- Create: `src/auto_listing/web/page_routes.py`
- Create: `src/auto_listing/templates/job_review.html`
- Create: `src/auto_listing/static/job_review.js`
- Create: `src/auto_listing/static/job_review.css`
- Modify: `src/auto_listing/web/server.py`
- Test: `tests/unit/test_review_page.py`

- [ ] **Step 1: 先写失败页面测试**

验证 `GET /jobs/{job_id}` 返回任务、远程 ID、类目、标题、属性、SKU 和三类图片区域；不存在任务返回 404；页面脚本保存时携带 revision。

- [ ] **Step 2: 运行失败测试**

Run: `pytest tests/unit/test_review_page.py -q`
Expected: FAIL。

- [ ] **Step 3: 实现服务端页面和少量原生脚本**

页面默认只监听回环地址，显示明确暂停原因和下一步动作。HTML/Jinja、CSS 文件顶部写中文用途说明，JavaScript 每个函数写中文 JSDoc；页面不展示任何 API Key、Token 或 Secret。

- [ ] **Step 4: 运行测试并确认通过**

Run: `pytest tests/unit/test_review_page.py -q`
Expected: PASS。

### Task 6: 文档与全量验收

**Files:**
- Modify: `README.md`
- Verify: `tests/quality/test_chinese_comments.py`

- [ ] **Step 1: 文档说明本地审核链接和保存顺序**

明确 `draft.json` 是内部草稿，不是店铺链接；页面修改刷新和重启后不丢失；冲突时刷新后重新提交。

- [ ] **Step 2: 执行全量检查**

Run: `pytest -q`
Expected: 全部 PASS。

Run: `python -m compileall -q src tests`
Expected: 退出码 0。

Run: `git diff --check`
Expected: 无错误。

Run: `rg -n "new\.product\.add" src tests`
Expected: 无匹配。
