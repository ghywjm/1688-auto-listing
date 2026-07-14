# 纯文件续跑与正式发布 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 通过 YAML 文件和命令行完成商品审核、相册上传和显式确认后的 1688 商品发布。

**Architecture:** 以 `product_draft.yaml` 取代网页编辑，新增命令行阶段控制器与任务产物审计。发布适配器独立于 Payload 工作流，只有 `publish` 命令确认后可调用 `alibaba.new.product.add`。

**Tech Stack:** Python、Pydantic、PyYAML、httpx、pytest。

---

### Task 1: 可读商品草稿文件

**Files:**
- Create: `src/auto_listing/services/file_draft_service.py`
- Modify: `src/auto_listing/orchestration/yaml_job_runner.py`
- Test: `tests/unit/test_file_draft_service.py`

- [ ] 写失败测试，给定现有 Draft/Schema 后断言生成 `product_draft.yaml`，含中文字段、标题、普通属性、销售属性、SKU、交易和物流区块，不含属性 ID。
- [ ] 执行 `pytest tests/unit/test_file_draft_service.py -q`，确认失败。
- [ ] 实现 YAML 导出与读取校验，标题/属性/SKU 映射回内部 Draft；错误写入 `product_draft.validation.json`。
- [ ] 在 `run` 的 AI 完成后生成该文件并暂停。
- [ ] 重新执行测试，确认通过。

### Task 2: continue 命令与动态规则

**Files:**
- Modify: `src/auto_listing/app.py`
- Modify: `src/auto_listing/orchestration/file_job_runner.py`
- Test: `tests/unit/test_file_job_runner.py`

- [ ] 写失败测试，断言 `continue --job` 读取 product_draft、校验缺失字段并停止；无错误时更新草稿确认状态。
- [ ] 运行测试确认失败。
- [ ] 实现 continue 命令、实时 Schema 哈希比对和 `product_draft.required.yaml` 补充文件。
- [ ] 重新执行测试，确认通过。

### Task 3: 上传审计与本地图片上传

**Files:**
- Modify: `src/auto_listing/services/asset_service.py`
- Modify: `src/auto_listing/orchestration/payload_workflow.py`
- Create: `src/auto_listing/storage/upload_event_store.py`
- Test: `tests/unit/test_upload_event_store.py`

- [ ] 写失败测试，断言每张图片开始、成功或失败均追加 `upload_events.jsonl`，成功后立即保存 imageId/URL。
- [ ] 运行测试确认失败。
- [ ] 改为从 `images/original/` 读取字节，逐张写审计事件和引用，复用 SHA-256 已上传图片。
- [ ] 重新执行测试，确认通过。

### Task 4: prepare-payload 命令

**Files:**
- Modify: `src/auto_listing/app.py`
- Modify: `src/auto_listing/orchestration/payload_workflow.py`
- Test: `tests/unit/test_app.py`

- [ ] 写失败测试，断言命令只上传相册并生成 Payload，绝不调用发布客户端。
- [ ] 运行测试确认失败。
- [ ] 实现命令、阶段日志和 `READY_FOR_PUBLISH` 输出。
- [ ] 重新执行测试，确认通过。

### Task 5: 发布客户端、确认和结果恢复

**Files:**
- Modify: `src/auto_listing/adapters/alibaba1688_client.py`
- Create: `src/auto_listing/orchestration/publish_workflow.py`
- Modify: `src/auto_listing/domain/states.py`
- Modify: `src/auto_listing/app.py`
- Test: `tests/unit/test_publish_workflow.py`

- [ ] 写失败测试，断言未输入精确确认词时不调用发布；成功响应解析 itemId/offerStatus；网络异常写 intent 后拒绝自动重发。
- [ ] 运行测试确认失败。
- [ ] 实现签名发布、request/response/result 产物、PUBLISHING/PUBLISHED/PUBLISH_UNKNOWN/PUBLISH_FAILED 状态与商品链接生成。
- [ ] 重新执行测试，确认通过。

### Task 6: 文档与全量验证

**Files:**
- Modify: `README.md`

- [ ] 记录纯文件命令、人工文件、上传审计和发布确认词。
- [ ] 执行 `pytest -q --basetemp C:\tmp\auto-listing-file-publish`。
- [ ] 执行 `python -m compileall -q src tests`。
