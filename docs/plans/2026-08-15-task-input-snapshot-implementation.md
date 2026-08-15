# 任务输入快照与可恢复创建流程实施计划

> **执行方式：** 当前任务内按 TDD 逐项执行，不使用子代理。每个生产代码变更前先写失败测试，并在阶段完成后创建独立 Git 提交。

**目标：** 把原有参数、四类图片和两个视频一次性保存为可校验、可重复读取且不可覆盖的任务输入快照，为后续三路工作流和前端恢复提供唯一输入来源。

**架构：** 扩展现有 `InputUploadService`，先在内存中校验所有参数和文件，再计算稳定 SHA-256，通过临时目录原子物化输入目录。重复提交相同内容返回已有快照，重复提交不同内容返回冲突。新增幂等 `PUT /api/v2/tasks/{task_id}/input-snapshot`，负责创建或恢复任务并推进到 `CONTEXT_READY`。

**技术栈：** Python 3.12、FastAPI、Pydantic v2、pytest、SQLite、原子文件替换

---

## 文件结构

- 新增 `src/auto_listing/domain/task_input.py`：输入文件、输入快照和稳定摘要模型
- 修改 `src/auto_listing/services/input_upload_service.py`：图片与视频统一校验、原子写入和幂等判断
- 修改 `src/auto_listing/web/input_upload_routes.py`：新增任务输入快照接口并保留旧上传接口兼容
- 修改 `src/auto_listing/web/server.py`：如路由状态依赖尚未装配，补齐所需 app state
- 新增 `tests/unit/test_task_input_snapshot.py`：快照模型与服务行为
- 新增 `tests/unit/test_input_upload_routes.py`：multipart 接口、幂等恢复和冲突响应
- 修改 `tests/unit/test_app.py`：验证生产应用装配新接口

### Task 1：定义稳定输入快照

**文件：**

- 新增：`src/auto_listing/domain/task_input.py`
- 新增：`tests/unit/test_task_input_snapshot.py`

- [ ] **Step 1：写入摘要稳定性失败测试**

```python
def test_snapshot_sha_is_independent_from_dictionary_order() -> None:
    left = build_task_input_snapshot(
        task_id="TASK-001",
        workflow_parameters={"title": {"top_k": 10, "max_results": 10}},
        files=[],
    )
    right = build_task_input_snapshot(
        task_id="TASK-001",
        workflow_parameters={"title": {"max_results": 10, "top_k": 10}},
        files=[],
    )
    assert left.snapshot_sha256 == right.snapshot_sha256
```

- [ ] **Step 2：运行并确认因模块不存在而失败**

运行：

```bash
pytest -q tests/unit/test_task_input_snapshot.py
```

预期：`ModuleNotFoundError: auto_listing.domain.task_input`

- [ ] **Step 3：实现快照模型与规范化摘要**

```python
class TaskInputFile(BaseModel):
    slot: str
    relative_path: str
    original_name: str
    media_type: str
    size_bytes: int = Field(gt=0)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class TaskInputSnapshot(BaseModel):
    version: Literal[1] = 1
    task_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    workflow_parameters: dict[str, object]
    files: list[TaskInputFile]
    snapshot_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
```

`build_task_input_snapshot` 使用排序后的 JSON 和按 `slot/relative_path/sha256` 排序的文件清单计算摘要，摘要内容不包含自身字段。

- [ ] **Step 4：补充文件顺序不影响摘要、内容变化会改变摘要的测试**

- [ ] **Step 5：运行单元测试直至通过**

运行：

```bash
pytest -q tests/unit/test_task_input_snapshot.py
```

预期：全部通过。

### Task 2：图片和双视频原子物化

**文件：**

- 修改：`src/auto_listing/services/input_upload_service.py`
- 修改：`tests/unit/test_task_input_snapshot.py`

- [ ] **Step 1：写入双视频物化失败测试**

```python
def test_materialize_saves_main_and_intro_video(tmp_path: Path) -> None:
    service = InputUploadService(tmp_path)
    result = service.materialize(
        "TASK-001",
        valid_images(),
        valid_workflow_parameters(),
        videos=[
            UploadedInputVideo(slot="main_video", filename="main.mp4", content=valid_mp4()),
            UploadedInputVideo(slot="intro_video", filename="intro.mp4", content=valid_mp4()),
        ],
    )
    assert (tmp_path / "TASK-001/videos/main.mp4").is_file()
    assert (tmp_path / "TASK-001/videos/intro.mp4").is_file()
    assert result.snapshot.files[-1].slot in {"main_video", "intro_video"}
```

- [ ] **Step 2：运行并确认 `UploadedInputVideo` 不存在而失败**

- [ ] **Step 3：实现视频模型与严格校验**

允许的槽位只有 `main_video` 和 `intro_video`，每个最多一个；拒绝空文件和不支持的媒体类型。扩展名从验证后的媒体类型产生，不信任原始文件名。

- [ ] **Step 4：写入相同输入重复提交的失败测试**

```python
def test_materialize_returns_existing_snapshot_for_identical_replay(tmp_path: Path) -> None:
    service = InputUploadService(tmp_path)
    first = service.materialize("TASK-001", valid_images(), valid_workflow_parameters())
    second = service.materialize("TASK-001", valid_images(), valid_workflow_parameters())
    assert second.snapshot.snapshot_sha256 == first.snapshot.snapshot_sha256
    assert second.created is False
```

- [ ] **Step 5：实现临时目录写入与幂等判断**

处理顺序：

1. 全量校验参数、图片和视频。
2. 生成目标相对路径与 SHA-256。
3. 构建快照并计算 `snapshot_sha256`。
4. 若目标已有 `input_snapshot.v1.json`，相同摘要直接返回 `created=False`，不同摘要抛出 `WorkflowInputError`。
5. 若目标不存在，在同一父目录创建临时目录，写入文件、`workflow.json` 和快照。
6. 使用原子目录重命名发布正式输入目录，清理残留临时目录。

- [ ] **Step 6：增加不同内容重放冲突、每槽视频最多一个和空视频测试**

- [ ] **Step 7：运行服务测试直至通过**

运行：

```bash
pytest -q tests/unit/test_task_input_snapshot.py tests/unit/test_attribute_workflow_v2_end_to_end.py
```

预期：全部通过。

### Task 3：新增幂等任务输入接口

**文件：**

- 修改：`src/auto_listing/web/input_upload_routes.py`
- 新增：`tests/unit/test_input_upload_routes.py`

- [ ] **Step 1：写入 multipart 创建任务和输入快照的失败测试**

```python
def test_put_task_input_snapshot_creates_task_and_context(client: TestClient) -> None:
    response = client.put(
        "/api/v2/tasks/TASK-001/input-snapshot",
        data={
            "album_name": "1688自动上架",
            "workflow_json": json.dumps(valid_workflow_parameters()),
        },
        files=valid_multipart_files(),
        headers=api_headers(),
    )
    assert response.status_code == 201
    body = response.json()
    assert body["task"]["state"] == "CONTEXT_READY"
    assert body["snapshot"]["task_id"] == "TASK-001"
```

- [ ] **Step 2：运行并确认接口返回 404/405 而失败**

- [ ] **Step 3：实现请求读取、总大小限制和服务调用**

接口接收：

- `album_name: str | None`
- `workflow_json: str`
- `sku_images[]`
- `moban_image[]`
- `detail_images[]`
- `main_images[]`
- `main_video[]`
- `intro_video[]`

图片和视频合计大小使用配置化上限；第一版默认 300 MiB。接口通过 `request.app.state.task_repository` 创建或加载任务。

- [ ] **Step 4：实现可恢复状态规则**

- 任务不存在：创建任务，保存快照，推进到 `CONTEXT_READY`。
- 任务为 `CREATED` 且快照不存在：保存快照并推进。
- 快照存在且摘要相同：返回当前任务与已有快照，不回退状态。
- 快照存在但摘要不同：返回 409。
- 任务已经进入后续状态且快照不存在：返回 409，禁止伪造输入。

- [ ] **Step 5：补充相同请求返回 200、不同内容返回 409、超限返回 413 的测试**

- [ ] **Step 6：运行路由测试直至通过**

运行：

```bash
pytest -q tests/unit/test_input_upload_routes.py tests/unit/test_task_v2_routes.py
```

预期：全部通过。

### Task 4：兼容旧上传接口并验证应用装配

**文件：**

- 修改：`src/auto_listing/web/input_upload_routes.py`
- 修改：`tests/unit/test_app.py`

- [ ] **Step 1：写入旧 `/api/v2/inputs/upload` 仍可用的回归测试**

- [ ] **Step 2：运行并确认当前兼容差异**

- [ ] **Step 3：让旧接口复用新的原子物化服务**

旧接口不接收视频、不创建任务，响应继续保留 `input_ref`、`counts` 和 `message`，避免破坏现有脚本。

- [ ] **Step 4：验证生产应用可以访问新旧接口**

运行：

```bash
pytest -q tests/unit/test_app.py tests/unit/test_input_upload_routes.py
```

预期：全部通过。

### Task 5：阶段验证与提交

- [ ] **Step 1：运行质量检查和相关测试**

```bash
pytest -q \
  tests/unit/test_task_input_snapshot.py \
  tests/unit/test_input_upload_routes.py \
  tests/unit/test_task_v2_routes.py \
  tests/unit/test_app.py \
  tests/unit/test_attribute_workflow_v2_end_to_end.py \
  tests/quality/test_chinese_comments.py
```

- [ ] **Step 2：检查差异中没有凭证、绝对开发路径和无关文件**

```bash
git diff --check
git status --short
```

- [ ] **Step 3：只暂存本阶段文件并提交**

```bash
git add \
  src/auto_listing/domain/task_input.py \
  src/auto_listing/services/input_upload_service.py \
  src/auto_listing/web/input_upload_routes.py \
  tests/unit/test_task_input_snapshot.py \
  tests/unit/test_input_upload_routes.py \
  tests/unit/test_app.py
git commit -m "feat: persist immutable task input snapshots"
```

## 自检结果

- 计划覆盖设计文档中的统一入参、四类图片、双视频、不可变快照、重复请求恢复和旧接口兼容。
- 严格三次重试、前端迁移、智能详情和部署属于后续独立计划，不与本阶段混合。
- 所有新增行为均有明确失败测试、实现步骤、验证命令和提交边界。
- 计划中没有未定义的占位任务。

