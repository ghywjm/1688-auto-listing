# 百炼与 Coze 异步工作流实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在不真实消耗正式工作流 Token 的前提下，实现百炼标题与 Coze 图片任务的异步提交、状态查询、断点恢复和严格结果解析。

**Architecture:** 两个平台分别由适配器封装外部 SDK/HTTP 契约，再由统一的 AI 工作流编排器保存远程任务 ID、原始响应和标准化结果。每次 HTTP 请求只提交一次或查询一次，不在 Web 请求内持续轮询；进程退出后可依据 `job.json` 中的远程 ID 继续查询。

**Tech Stack:** Python 3.11+、Pydantic 2、httpx、cozepy、FastAPI、pytest

---

## 文件结构

- `src/auto_listing/domain/ai_workflows.py`：定义标题、图片输入输出和远程运行状态模型。
- `src/auto_listing/adapters/bailian_client.py`：通过百炼 OpenAI 兼容 Responses API 提交和查询后台任务。
- `src/auto_listing/adapters/coze_client.py`：上传 Coze 文件、提交异步工作流并查询运行历史。
- `src/auto_listing/services/title_service.py`：校验百炼入参并保留原始输出、解析标题候选。
- `src/auto_listing/services/image_service.py`：构造 Coze 参数并按三段字符串计数切分图片 URL。
- `src/auto_listing/orchestration/ai_workflow.py`：实现幂等提交、单次查询和持久化恢复。
- `src/auto_listing/web/ai_routes.py`：暴露两个工作流的提交与查询接口。
- `src/auto_listing/app.py`、`src/auto_listing/web/server.py`：按配置装配适配器和路由。
- `tests/unit/test_*`：通过假客户端和 MockTransport 覆盖全部行为，不进行真实外部调用。

### Task 1: 领域模型与结果解析

**Files:**
- Create: `src/auto_listing/domain/ai_workflows.py`
- Create: `src/auto_listing/services/title_service.py`
- Create: `src/auto_listing/services/image_service.py`
- Test: `tests/unit/test_title_service.py`
- Test: `tests/unit/test_image_service.py`

- [ ] **Step 1: 先写失败测试**

测试标题输入八个字段的完整保留、Responses API 多层 `output_text` 汇总、JSON 标题数组和纯文本标题的兼容解析；测试 `image_urls_id=["5","10","3"]` 严格保持字符串类型、数量必须为三项、总和必须等于 URL 数，并按主图/详情图/SKU 图连续切分。

- [ ] **Step 2: 验证测试因模块不存在而失败**

Run: `pytest tests/unit/test_title_service.py tests/unit/test_image_service.py -q`
Expected: FAIL，提示目标模块不存在。

- [ ] **Step 3: 实现最小模型和纯解析服务**

`TitleWorkflowInput` 固定包含 `image_url`、`product_info`、`current_title`、`task_type`、`max_results`、`top_k`、`candidate_count`、`brand_name`。`ImageWorkflowInput` 固定包含 `category`、四个图片数组、`parameters`、`platform`、`Product_Name`、`filename` 和单图 `moban`。解析器不得丢弃原始输出。

- [ ] **Step 4: 运行测试并确认通过**

Run: `pytest tests/unit/test_title_service.py tests/unit/test_image_service.py -q`
Expected: PASS。

### Task 2: 百炼 Responses API 异步适配器

**Files:**
- Create: `src/auto_listing/adapters/bailian_client.py`
- Modify: `src/auto_listing/domain/errors.py`
- Test: `tests/unit/test_bailian_client.py`

- [ ] **Step 1: 先写 MockTransport 失败测试**

验证 POST 路径为 `/api/v2/apps/agent/{app_id}/compatible-mode/v1/responses`，请求体包含 `input`、`background=true` 和 `biz_params`；验证 GET 使用返回的 Response ID，且 queued/running/completed/failed/cancelled 被标准化。

- [ ] **Step 2: 验证测试因适配器不存在而失败**

Run: `pytest tests/unit/test_bailian_client.py -q`
Expected: FAIL，提示目标模块不存在。

- [ ] **Step 3: 使用 httpx 实现提交和查询**

适配器直接使用官方 HTTP 契约，避免额外引入 OpenAI SDK。非 2xx、响应缺少 ID、未知状态或 JSON 结构错误均转换为带中文上下文的领域异常；API Key 只进入 Authorization 请求头，不写入任何产物。

- [ ] **Step 4: 运行测试并确认通过**

Run: `pytest tests/unit/test_bailian_client.py -q`
Expected: PASS。

### Task 3: Coze 异步适配器

**Files:**
- Create: `src/auto_listing/adapters/coze_client.py`
- Test: `tests/unit/test_coze_client.py`
- Modify: `pyproject.toml`

- [ ] **Step 1: 先写注入假 SDK 的失败测试**

验证四个数组图片字段逐文件上传、单图模板上传、Coze 所需 JSON 字符串编码、`is_async=True`、`execute_id` 提取和运行历史查询；缺少文件 ID 或 execute ID 时必须失败。

- [ ] **Step 2: 验证测试因适配器不存在而失败**

Run: `pytest tests/unit/test_coze_client.py -q`
Expected: FAIL，提示目标模块不存在。

- [ ] **Step 3: 实现可注入 SDK 的 Coze 适配器**

生产装配使用 `cozepy`，单元测试完全使用假 SDK。输入文件路径先校验存在，再上传；响应通过安全对象转字典函数落盘，禁止持久化 Token。

- [ ] **Step 4: 运行测试并确认通过**

Run: `pytest tests/unit/test_coze_client.py -q`
Expected: PASS。

### Task 4: 幂等编排、断点恢复与 Web API

**Files:**
- Create: `src/auto_listing/orchestration/ai_workflow.py`
- Create: `src/auto_listing/web/ai_routes.py`
- Modify: `src/auto_listing/web/server.py`
- Modify: `src/auto_listing/app.py`
- Modify: `src/auto_listing/config.py`
- Modify: `.env.example`
- Test: `tests/unit/test_ai_workflow.py`
- Test: `tests/unit/test_ai_routes.py`

- [ ] **Step 1: 先写编排和路由失败测试**

验证首次提交保存 `bailian_task_id`/`coze_execute_id`，重复提交不产生第二个远程任务，单次查询保存原始响应，完成后保存标准结果并更新分支；失败状态保存错误；重启后新编排器能从 JobStore 继续查询。

- [ ] **Step 2: 验证测试因编排器不存在而失败**

Run: `pytest tests/unit/test_ai_workflow.py tests/unit/test_ai_routes.py -q`
Expected: FAIL，提示目标模块或路由不存在。

- [ ] **Step 3: 实现提交/查询 API**

提供 `POST /api/jobs/{job_id}/workflows/title/submit`、`POST /api/jobs/{job_id}/workflows/title/refresh`、`POST /api/jobs/{job_id}/workflows/images/submit`、`POST /api/jobs/{job_id}/workflows/images/refresh`。接口不内部 sleep、不无限轮询；客户端或后续调度器按需调用 refresh。

- [ ] **Step 4: 运行测试并确认通过**

Run: `pytest tests/unit/test_ai_workflow.py tests/unit/test_ai_routes.py -q`
Expected: PASS。

### Task 5: 文档、质量门禁和全量回归

**Files:**
- Modify: `README.md`
- Modify: `.env.example`
- Verify: `tests/quality/test_chinese_comments.py`

- [ ] **Step 1: 更新本地测试说明**

说明先创建任务与完成类目选择，再分别提交标题/图片任务，随后按远程状态调用 refresh；明确这不是三次重新运行，而是同一任务的阶段性命令，远程 ID 会持久化。

- [ ] **Step 2: 检查全部代码中文说明**

Run: `pytest tests/quality/test_chinese_comments.py -q`
Expected: PASS。

- [ ] **Step 3: 执行全量验证**

Run: `pytest -q`
Expected: 全部测试 PASS，且没有真实外部 API 调用。

Run: `python -m compileall -q src tests`
Expected: 退出码 0。

Run: `git diff --check`
Expected: 无输出。

Run: `rg -n "new\.product\.add|sk-[A-Za-z0-9]|pat_[A-Za-z0-9]" src tests`
Expected: 不出现发布调用或硬编码密钥。
