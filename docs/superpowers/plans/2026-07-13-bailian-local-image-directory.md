# 百炼标题本地图片目录 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让百炼标题工作流从任务图片目录的 `main/` 自动读取图片、上传到 1688 相册并复用 URL。

**Architecture:** 在 YAML 输入模型中增加 `bailian.input_directory`，并以独立服务完成本地图片发现、SHA-256 映射恢复与相册上传。编排层在提交百炼任务前准备 URL；Coze 与百炼在各自提交后继续并行轮询。

**Tech Stack:** Python 3.12、Pydantic、httpx、PyYAML、pytest。

---

### Task 1: 扩展百炼 YAML 输入契约

**Files:**
- Modify: `src/auto_listing/domain/job_input.py`
- Modify: `tests/unit/test_job_input.py`
- Modify: `inputs/job.example.yaml`

- [ ] **Step 1: 写入失败测试，要求目录输入生效且与 URL 互斥。**

```python
def test_load_job_input_resolves_bailian_input_directory(tmp_path: Path) -> None:
    path = tmp_path / "job.yaml"
    path.write_text("""
job_id: JOB-1
category: {keyword: 遮阳帽}
bailian:
  enabled: true
  input_directory: ./images
  product_info: 遮阳帽
""", encoding="utf-8")
    result = load_job_input(path)
    assert result.bailian.input_directory == (tmp_path / "images").resolve()


def test_bailian_rejects_directory_and_manual_urls_together() -> None:
    with pytest.raises(YamlRunnerError, match="input_directory 不能同时与 image_url"):
        load_job_input_from_text(...)
```

- [ ] **Step 2: 运行目标测试，确认因缺少字段或解析逻辑而失败。**

Run: `python -m pytest tests/unit/test_job_input.py -q`

- [ ] **Step 3: 最小实现。**

在 `BailianYamlInput` 加入 `input_directory: Path | None = None`。验证启用状态时，目录模式不调用现有 URL 输入校验；目录与非空 `image_url` 同时存在时报错。`load_job_input` 以 YAML 父目录解析该路径，和 Coze 路径使用同一解析规则。

- [ ] **Step 4: 运行目标测试，确认通过。**

Run: `python -m pytest tests/unit/test_job_input.py -q`

### Task 2: 实现标题图片发现与相册映射存储

**Files:**
- Modify: `src/auto_listing/services/input_image_service.py`
- Create: `src/auto_listing/storage/title_image_store.py`
- Create: `src/auto_listing/services/title_image_asset_service.py`
- Create: `tests/unit/test_title_image_asset_service.py`

- [ ] **Step 1: 写入失败测试。**

```python
def test_prepare_title_images_uploads_main_images_and_persists_mapping(tmp_path: Path) -> None:
    main = tmp_path / "images" / "main"
    main.mkdir(parents=True)
    (main / "a.jpg").write_bytes(b"first-image")
    client = FakeAlbumClient(url="https://cbu01.alicdn.com/a.jpg")
    service = TitleImageAssetService(ArtifactStore(tmp_path / "output"), client, "1688自动上架")
    assert service.prepare("JOB-1", main.parent) == ["https://cbu01.alicdn.com/a.jpg"]
    assert client.calls == 1


def test_prepare_title_images_reuses_matching_sha256_without_upload(tmp_path: Path) -> None:
    # 首次准备后，以同一服务再次准备
    assert service.prepare("JOB-1", image_root) == first_urls
    assert client.calls == 1
```

- [ ] **Step 2: 运行新测试，确认导入失败。**

Run: `python -m pytest tests/unit/test_title_image_asset_service.py -q`

- [ ] **Step 3: 最小实现。**

`discover_bailian_main_images(root)` 只读取 `root/main`，沿用现有格式、空文件、可读性和稳定排序规则。`TitleImageStore` 在任务目录写入 `title_image_uploads.json`。`TitleImageAssetService.prepare(job_id, root)` 读取字节、计算 SHA-256、复用已有同哈希记录、上传缺失图片，并在每张成功后保存 `image_id` 与 `image_url`；返回非空 HTTP(S) URL 数组。

- [ ] **Step 4: 运行新测试，确认通过。**

Run: `python -m pytest tests/unit/test_title_image_asset_service.py -q`

### Task 3: 接入任务编排及进度日志

**Files:**
- Modify: `src/auto_listing/orchestration/yaml_job_runner.py`
- Modify: `src/auto_listing/app.py`
- Modify: `tests/unit/test_yaml_job_runner.py`
- Modify: `tests/unit/test_app.py`

- [ ] **Step 1: 写入失败测试，验证目录模式使用相册 URL 提交百炼。**

```python
def test_runner_prepares_bailian_directory_images_before_submitting_title(...) -> None:
    runner.prepare(value)
    assert fake_album.uploaded_files == ["a.jpg"]
    assert fake_bailian.submitted_inputs[0].image_url == ["https://cbu01.alicdn.com/a.jpg"]


def test_runner_does_not_submit_bailian_when_title_image_upload_fails(...) -> None:
    with pytest.raises(ExternalWorkflowError, match="标题图片上传失败"):
        runner.prepare(value)
    assert fake_bailian.submitted_inputs == []
```

- [ ] **Step 2: 运行目标测试，确认因尚未注入标题图片服务而失败。**

Run: `python -m pytest tests/unit/test_yaml_job_runner.py tests/unit/test_app.py -q`

- [ ] **Step 3: 最小实现。**

在运行器依赖中注入标题图片资产服务。仅当 `bailian.enabled` 且 `bailian.input_directory` 存在时执行准备，并以返回 URL 复制出 `TitleWorkflowInput`。通过既有 `RunProgressService` 记录发现、上传、复用和失败。保留手工 URL 模式的既有行为。应用入口构造真实的 1688 相册客户端并传入同一配置相册名。

- [ ] **Step 4: 运行目标测试，确认通过。**

Run: `python -m pytest tests/unit/test_yaml_job_runner.py tests/unit/test_app.py -q`

### Task 4: 更新示例、说明和全量验证

**Files:**
- Modify: `inputs/TEST-001.yaml`
- Modify: `inputs/job.example.yaml`
- Modify: `README.md`
- Modify: `docs/superpowers/plans/2026-07-13-bailian-local-image-directory.md`

- [ ] **Step 1: 更新 YAML 示例。**

将 `bailian.image_url` 替换为：

```yaml
bailian:
  enabled: true
  input_directory: ./TEST-001-images
  product_info: 遮阳帽
```

- [ ] **Step 2: 更新 README 的输入约束与运行说明。**

明确百炼目录模式读取 `main/`，首轮会上传 1688 相册但不发布商品，`title_image_uploads.json` 用于重跑复用；保留手工 HTTP(S) URL 的兼容模式。

- [ ] **Step 3: 执行全量验证。**

Run: `python -m pytest -q --basetemp C:\tmp\auto-listing-bailian-directory`

Run: `python -m compileall -q src tests`

- [ ] **Step 4: 检查变更范围。**

Run: `git diff --check`

说明：工作区已有用户未提交的改动，本任务不执行 `git commit`，也不清理无关文件。
