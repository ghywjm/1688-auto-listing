# 1688 相册与发布参数实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在内容人工确认后，严格校验图片、生成可恢复的上传计划和 1688 发布参数文件，使任务进入 `READY_FOR_PUBLISH`，但绝不调用 `alibaba.new.product.add`。

**Architecture:** 本阶段将“内容确认”“图片校验”“相册上传”“Payload 生成”拆为可恢复步骤。用户在本地页面显式点击“准备发布参数”后，才调用 `alibaba.photobank.photo.add` 上传图片；每张成功上传后立即把 SHA-256、相册图片 ID、URL 写入 `image_uploads.json`，恢复时复用相同摘要，避免重复上传。PayloadBuilder 只消费相册引用，生成 `publish_payload.json` 和 `validation.json`，不保存凭证、签名或请求地址，且项目中不存在 `alibaba.new.product.add` 调用。

**Tech Stack:** Python 3.11+、Pydantic 2、httpx、FastAPI、Jinja2、pytest

---

## 文件结构

- `src/auto_listing/domain/payload.py`：定义相册图片引用、上传计划、发布参数和结构化校验问题。
- `src/auto_listing/services/asset_service.py`：下载并校验远程图片、计算摘要、创建稳定上传计划并逐张调用相册上传器。
- `src/auto_listing/adapters/alibaba1688_client.py`：增加受限的相册获取、创建和图片上传方法；不增加商品发布方法。
- `src/auto_listing/services/payload_service.py`：将已确认草稿、实时 Schema 和相册引用映射为发布参数。
- `src/auto_listing/services/payload_validation_service.py`：执行图片、草稿、映射和 Payload 的最终本地校验。
- `src/auto_listing/storage/upload_store.py`：原子读写上传计划、相册引用和发布参数产物。
- `src/auto_listing/orchestration/payload_workflow.py`：协调内容确认检查、资产计划、Payload 生成、状态迁移和恢复。
- `src/auto_listing/web/payload_routes.py`：提供准备、读取 Payload 与读取校验结果的本地接口。
- `src/auto_listing/web/page_routes.py`、`templates/job_review.html`、`static/job_review.js`：显示“准备发布参数”动作和结构化校验结果。

### Task 1: 相册与 Payload 领域契约

**Files:**
- Create: `src/auto_listing/domain/payload.py`
- Modify: `src/auto_listing/domain/errors.py`
- Test: `tests/unit/test_payload_models.py`

- [ ] **Step 1: 写失败测试**

```python
def test_upload_plan_entry_uses_sha256_and_fixed_image_role() -> None:
    """验证上传计划条目保存图片角色、来源 URL 与 SHA-256。"""
    entry = UploadPlanEntry(
        role=ImageRole.MAIN,
        position=0,
        source_url="https://example.com/main.jpg",
        sha256="a" * 64,
        size_bytes=123,
    )
    assert entry.role is ImageRole.MAIN
```

- [ ] **Step 2: 运行测试确认失败**

Run: `pytest tests/unit/test_payload_models.py -q`  
Expected: FAIL，提示 `auto_listing.domain.payload` 尚不存在。

- [ ] **Step 3: 实现最小领域模型**

定义 `ImageRole(main/detail/sku)`、`UploadPlanEntry`、`UploadedImageReference`、`PublishPayload` 和 `PayloadValidationIssue`。`UploadedImageReference` 必须包括来源摘要、相册图片 ID 和 URL；`PublishPayload` 只包含 `cat_id`、`scene`、`data_body`，不允许 Token 或签名字段。

- [ ] **Step 4: 运行测试确认通过**

Run: `pytest tests/unit/test_payload_models.py -q`  
Expected: PASS。

### Task 2: 下载校验和可恢复上传计划

**Files:**
- Create: `src/auto_listing/services/asset_service.py`
- Create: `src/auto_listing/storage/upload_store.py`
- Test: `tests/unit/test_asset_service.py`
- Test: `tests/unit/test_upload_store.py`

- [ ] **Step 1: 写失败测试**

```python
def test_build_upload_plan_hashes_each_image_before_uploading() -> None:
    """验证图片下载后按主图、详情图、SKU 图生成带 SHA-256 的上传计划。"""
    plan = build_upload_plan(draft_images, http_client)
    assert [entry.role.value for entry in plan.entries] == ["main", "detail", "sku"]
    assert plan.entries[0].sha256 == hashlib.sha256(image_bytes).hexdigest()
```

另测 HTTP 非 2xx、空文件、非图片 Content-Type、超出主图数量和相同图片重复出现时的错误或摘要复用；存储测试覆盖原子写入、读取和不安全 job ID 拒绝。

- [ ] **Step 2: 运行测试确认失败**

Run: `pytest tests/unit/test_asset_service.py tests/unit/test_upload_store.py -q`  
Expected: FAIL，提示服务或存储不存在。

- [ ] **Step 3: 实现最小下载校验与存储**

通过注入的 `httpx.Client` 下载每个 URL，检查状态码、非空内容、图片 MIME 类型和 SHA-256。将已下载的相同 URL 在一次准备中复用字节结果。以临时文件和 `os.replace` 写入 `image_upload_plan.json`、`image_uploads.json`、`publish_payload.json`、`validation.json`。在独立的相册上传测试中使用 FakeAlbumClient 验证：按 SHA-256 查找已有引用、图片不超过官方 2MB 限制、每张图片成功后立即持久化；真实客户端调用 `alibaba.photobank.album.getList`、必要时 `album.add` 和 `photo.add`，但测试不得发出真实请求。

- [ ] **Step 4: 运行测试确认通过**

Run: `pytest tests/unit/test_asset_service.py tests/unit/test_upload_store.py -q`  
Expected: PASS。

### Task 3: 发布参数映射与最终本地校验

**Files:**
- Create: `src/auto_listing/services/payload_service.py`
- Create: `src/auto_listing/services/payload_validation_service.py`
- Test: `tests/unit/test_payload_service.py`
- Test: `tests/unit/test_payload_validation_service.py`

- [ ] **Step 1: 写失败测试**

```python
def test_build_payload_maps_uploaded_main_and_detail_images() -> None:
    """验证相册主图进入 primaryPicture，详情图进入 description，且 SKU 图保留给销售属性映射。"""
    payload = build_publish_payload(draft, schema, uploaded_images)
    assert payload.data_body["primaryPicture"]["imageList"] == ["https://album/main.jpg"]
    assert payload.data_body["description"]["detailList"][0]["content"] == "https://album/detail.jpg"
```

另测：未确认草稿、缺少任何主图、上传计划未转为相册引用、Schema 外属性、必填属性、SKU 价格库存、重复相册引用和含 Token/Secret 的不安全 payload 均产生结构化错误。

- [ ] **Step 2: 运行测试确认失败**

Run: `pytest tests/unit/test_payload_service.py tests/unit/test_payload_validation_service.py -q`  
Expected: FAIL，提示目标模块不存在。

- [ ] **Step 3: 实现最小映射和校验**

Payload 顶层固定为 `catId`、`scene`、`dataBody`；普通属性只映射当前草稿中存在且通过实时 Schema 的项。主图按顺序写入 `primaryPicture.imageList`，详情图逐张写入 `description.detailList`；SKU 图先形成可审计 `skuImageReferences`，只有草稿已绑定到销售属性值时才写入相应销售属性。映射前后分别调用结构化校验，禁止任何凭证键出现在递归数据中。

- [ ] **Step 4: 运行测试确认通过**

Run: `pytest tests/unit/test_payload_service.py tests/unit/test_payload_validation_service.py -q`  
Expected: PASS。

### Task 4: Payload 编排、状态和本地 API

**Files:**
- Create: `src/auto_listing/orchestration/payload_workflow.py`
- Create: `src/auto_listing/web/payload_routes.py`
- Modify: `src/auto_listing/web/server.py`
- Modify: `src/auto_listing/app.py`
- Test: `tests/unit/test_payload_workflow.py`
- Test: `tests/unit/test_payload_routes.py`

- [ ] **Step 1: 写失败测试**

```python
def test_prepare_uploads_missing_images_then_writes_payload() -> None:
    """验证准备动作只上传图片并写入 Payload，不会调用商品发布接口。"""
    result = workflow.prepare("JOB-001")
    assert result.state is JobState.READY_FOR_PUBLISH
    assert upload_store.load_payload("JOB-001").data_body
```

再测：部分成功后重试只上传缺失图片；重复调用复用已有相册引用和 payload；草稿未确认返回 422；路由读取接口不暴露敏感数据；FakeAlbumClient 断言从未收到 `new.product.add`。

- [ ] **Step 2: 运行测试确认失败**

Run: `pytest tests/unit/test_payload_workflow.py tests/unit/test_payload_routes.py -q`  
Expected: FAIL，提示编排器或路由不存在。

- [ ] **Step 3: 实现最小编排与 API**

提供 `POST /api/jobs/{job_id}/prepare-payload`、`GET /api/jobs/{job_id}/payload`、`GET /api/jobs/{job_id}/validation`。首次请求将任务迁移至 `ASSET_PREPARING`，生成并保存上传计划，调用相册上传器上传缺失图片，再以相册引用生成 Payload；只有零 error 时迁移到 `READY_FOR_PUBLISH`。此路由不提供、也不间接调用商品发布接口。

- [ ] **Step 4: 运行测试确认通过**

Run: `pytest tests/unit/test_payload_workflow.py tests/unit/test_payload_routes.py -q`  
Expected: PASS。

### Task 5: 本地审核页与文档

**Files:**
- Modify: `src/auto_listing/templates/job_review.html`
- Modify: `src/auto_listing/static/job_review.js`
- Modify: `src/auto_listing/static/job_review.css`
- Modify: `README.md`
- Test: `tests/unit/test_review_page.py`

- [ ] **Step 1: 写失败测试**

```python
def test_review_page_has_payload_prepare_control() -> None:
    """验证本地审核页提供准备发布参数按钮，并明确不是发布按钮。"""
    response = client.get("/jobs/JOB-001")
    assert "准备发布参数" in response.text
    assert "new.product.add" not in response.text
```

- [ ] **Step 2: 运行测试确认失败**

Run: `pytest tests/unit/test_review_page.py -q`  
Expected: FAIL，提示页面未提供准备参数控件。

- [ ] **Step 3: 实现页面反馈和 README**

页面显示上传计划条目、逐张相册上传结果、最终 payload 和校验结果入口；按钮文字必须为“准备发布参数”，禁止出现“发布”。README 明确按钮会上传图片到用户授权的 1688 相册，但不会创建商品或调用商品发布接口。

- [ ] **Step 4: 运行测试确认通过**

Run: `pytest tests/unit/test_review_page.py -q`  
Expected: PASS。

### Task 6: 全量质量门禁

**Files:**
- Verify: `tests/quality/test_chinese_comments.py`

- [ ] **Step 1: 执行新模块测试**

Run: `pytest tests/unit/test_payload_models.py tests/unit/test_asset_service.py tests/unit/test_upload_store.py tests/unit/test_payload_service.py tests/unit/test_payload_validation_service.py tests/unit/test_payload_workflow.py tests/unit/test_payload_routes.py -q`  
Expected: PASS。

- [ ] **Step 2: 执行全量验证**

Run: `pytest -q`  
Expected: 全部 PASS。

Run: `python -m compileall -q src tests`  
Expected: 退出码 0。

Run: `git diff --check`  
Expected: 无错误。

Run: `rg -n "new\\.product\\.add" src tests`  
Expected: 无匹配。
