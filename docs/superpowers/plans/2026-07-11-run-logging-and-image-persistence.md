# 运行日志与图片资产持久化 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让终端任务能定位每个执行节点，并在 Coze 完成后立即将临时图片保存为本地可审核、可上传资产。

**Architecture:** 新建轻量运行日志组件，由 YAML Runner 在阶段边界调用。新建图片持久化服务，将远程 URL 下载为任务目录文件并写入本地分组映射；审核服务通过任务受限的静态路由展示这些文件。

**Tech Stack:** Python 3.12、FastAPI、httpx、pytest。

---

### Task 1: 运行日志组件

**Files:**
- Create: `src/auto_listing/services/run_progress_service.py`
- Create: `tests/unit/test_run_progress_service.py`

- [ ] 先写失败测试，断言一次 `info("03/06", "百炼标题", "第 2 次查询")` 同时写入终端和 `output/TEST-001/run.log`，且任务 ID 被缩写。
- [ ] 运行 `pytest tests/unit/test_run_progress_service.py -q`，确认因模块不存在失败。
- [ ] 实现带中文注释的 `RunProgressLogger`，提供 `info`、`failure`、`short_id`；文件追加写入且不记录密钥。
- [ ] 再运行该测试，确认通过。

### Task 2: YAML Runner 阶段与轮询日志

**Files:**
- Modify: `src/auto_listing/orchestration/yaml_job_runner.py`
- Modify: `src/auto_listing/app.py`
- Modify: `tests/unit/test_yaml_job_runner.py`

- [ ] 先写失败测试，断言命中图片缓存、标题提交、轮询第 N 次及失败操作均包含阶段/分支文本。
- [ ] 运行对应 YAML Runner 测试，确认失败。
- [ ] 注入 `RunProgressLogger`；在任务开始、属性确认、缓存、提交、每轮轮询、成功和异常边界写日志，不改变现有轮询顺序。
- [ ] 运行 YAML Runner 测试，确认通过。

### Task 3: Coze 图片即时本地化

**Files:**
- Create: `src/auto_listing/services/image_persistence_service.py`
- Create: `tests/unit/test_image_persistence_service.py`
- Modify: `src/auto_listing/orchestration/yaml_job_runner.py`

- [ ] 先写失败测试：给定主图 2、详情图 1、SKU 图 1，模拟图片 HTTP 响应，断言创建 `images/original/` 文件和 `images/local_groups.json`；对 404 与非图片响应断言抛出中文校验错误。
- [ ] 运行图片持久化测试，确认失败。
- [ ] 实现下载、尺寸/类型校验、按角色编号命名、原子写入和本地分组 JSON；在图片任务完成后、草稿初始化前执行。
- [ ] 运行图片持久化与 YAML Runner 测试，确认通过。

### Task 4: 审核页本地图片路由与预览

**Files:**
- Modify: `src/auto_listing/api.py`
- Modify: `src/auto_listing/templates/job_review.html`
- Modify: `tests/unit/test_review_page.py`

- [ ] 先写失败测试：存在 `local_groups.json` 时，审核页 HTML 的自动图片 `src` 指向任务图片路由；缺失时不暴露任意文件路径。
- [ ] 运行审核页测试，确认失败。
- [ ] 增加只允许当前任务 `images/original/` 下文件的响应路由，并在模板优先使用本地预览 URL。
- [ ] 运行审核页测试，确认通过。

### Task 5: 回归验证

**Files:**
- Modify: `README.md`

- [ ] 补充 `run.log`、临时 URL 与本地图片资产的说明。
- [ ] 运行 `pytest -q --basetemp C:\tmp\auto-listing-pytest-logging`。
- [ ] 运行 `python -m compileall -q src tests`。
