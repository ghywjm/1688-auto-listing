# 输入目录工作流恢复实施计划

> 执行方式：当前任务内按 TDD 逐层实施；每层测试通过后独立提交。

**目标：** 恢复本地图片入参，并通过安全目录引用把百炼标题和 Coze 图片工作流接回 v2 API；
百炼本地主图只在内存中转成 Base64 Data URL，不经过 1688 相册且不落盘 Base64。

**架构：** 配置层限定项目内输入根目录；输入服务负责安全解析、扫描和内存编码；独立目录编排
把目录请求转换成现有 AI 工作流输入；v2 路由只依赖目录编排协议。现有直接 JSON 接口和
`AiWorkflow` 的远程平台职责保持不变。

**技术栈：** Python 3.11+、Pydantic v2、FastAPI、Pillow、pytest、Ruff、MyPy。

---

## 文件结构

- 恢复：`inputs/TEST-001-images/**`——可手工联调的本地图片输入。
- 修改：`src/auto_listing/config.py`——配置并安全解析输入根目录。
- 修改：`src/auto_listing/services/input_image_service.py`——安全目录引用与百炼 Data URL 编码。
- 新建：`src/auto_listing/domain/directory_workflows.py`——两个目录提交请求契约。
- 修改：`src/auto_listing/orchestration/ai_workflow.py`——允许显式审计快照，避免 Base64 落盘。
- 新建：`src/auto_listing/orchestration/directory_ai_workflow.py`——目录到现有 AI 输入的适配编排。
- 新建：`src/auto_listing/web/directory_ai_routes.py`——两个 v2 目录提交接口。
- 修改：`src/auto_listing/web/server.py`——注入目录编排器并注册路由。
- 修改：`src/auto_listing/app.py`——装配目录编排器。
- 修改：相关单元测试和 README——覆盖行为并提供手工调用命令。

## 第一层：恢复图片输入资产

### 任务 1：恢复已跟踪图片目录

**文件：**

- 恢复：`inputs/TEST-001-images/comimage/*.jpg`
- 恢复：`inputs/TEST-001-images/detail_image/*.jpg`
- 恢复：`inputs/TEST-001-images/main/*.jpg`
- 恢复：`inputs/TEST-001-images/moban/*.jpg`
- 恢复：`inputs/TEST-001-images/sku/*.jpg`

- [ ] 从 `1c123545^` 恢复 `inputs/TEST-001-images/**`，不恢复 YAML 文件。
- [ ] 运行：

```bash
pytest tests/unit/test_input_image_service.py -q
```

预期：全部通过。

- [ ] 使用 `discover_coze_input_images(Path("inputs/TEST-001-images"))` 验证真实目录。
- [ ] 提交：

```bash
git commit -m "fix: restore local workflow input assets"
```

## 第二层：安全目录解析与内存编码

### 任务 2：配置受限输入根目录

**文件：**

- 修改：`src/auto_listing/config.py`
- 修改：`tests/unit/test_config.py`

- [ ] 先添加失败测试：

```python
def test_settings_resolve_input_under_project(tmp_path: Path) -> None:
    settings = Settings(project_root=tmp_path, input_dir=Path("inputs"))
    assert settings.resolved_input_dir == tmp_path / "inputs"


def test_settings_reject_input_outside_project(tmp_path: Path) -> None:
    settings = Settings(project_root=tmp_path, input_dir=tmp_path.parent / "outside")
    with pytest.raises(ValueError, match="输入目录"):
        _ = settings.resolved_input_dir
```

- [ ] 运行测试并确认因 `input_dir`/`resolved_input_dir` 缺失而失败。
- [ ] 添加：

```python
input_dir: Path = Path("inputs")

@property
def resolved_input_dir(self) -> Path:
    project_root = self.project_root.resolve()
    candidate = self.input_dir
    if not candidate.is_absolute():
        candidate = project_root / candidate
    resolved = candidate.resolve()
    if not resolved.is_relative_to(project_root):
        raise ValueError("工作流输入目录必须位于当前项目根目录内")
    return resolved
```

- [ ] 重跑 `tests/unit/test_config.py`，预期通过。

### 任务 3：安全解析目录并编码本地标题图片

**文件：**

- 修改：`src/auto_listing/services/input_image_service.py`
- 修改：`tests/unit/test_input_image_service.py`

- [ ] 先添加失败测试：

```python
def test_resolve_input_directory_stays_under_root(tmp_path: Path) -> None:
    directory = tmp_path / "inputs" / "product"
    directory.mkdir(parents=True)
    assert InputDirectoryResolver(tmp_path / "inputs").resolve("product") == directory


@pytest.mark.parametrize("value", ["../escape", "/tmp/escape", r"C:\escape"])
def test_resolve_input_directory_rejects_escape(tmp_path: Path, value: str) -> None:
    with pytest.raises(WorkflowInputError, match="输入目录引用"):
        InputDirectoryResolver(tmp_path / "inputs").resolve(value)


def test_encode_bailian_images_as_data_urls(tmp_path: Path) -> None:
    root = tmp_path / "product"
    path = root / "main" / "main.png"
    path.parent.mkdir(parents=True)
    Image.new("RGB", (1, 1), "white").save(path)
    assert encode_bailian_main_images(root)[0].startswith("data:image/png;base64,")


def test_encode_bailian_images_rejects_invalid_content(tmp_path: Path) -> None:
    root = tmp_path / "product"
    _write_image(root / "main" / "main.jpg", b"not-an-image")
    with pytest.raises(WorkflowInputError, match="有效图片"):
        encode_bailian_main_images(root)


def test_encode_bailian_images_rejects_oversize(tmp_path: Path) -> None:
    root = tmp_path / "product"
    _write_image(root / "main" / "main.jpg", b"x" * (20 * 1024 * 1024 + 1))
    with pytest.raises(WorkflowInputError, match="20 MiB"):
        encode_bailian_main_images(root)
```

- [ ] 运行测试并确认缺少新符号而失败。
- [ ] 实现：

```python
class InputDirectoryResolver:
    def __init__(self, root: Path) -> None:
        self.root = Path(root).resolve()

    def resolve(self, input_ref: str) -> Path:
        value = input_ref.strip()
        relative = Path(value)
        windows = PureWindowsPath(value)
        if (
            not value
            or relative.is_absolute()
            or windows.is_absolute()
            or windows.drive
            or ".." in relative.parts
            or ".." in windows.parts
        ):
            raise WorkflowInputError("输入目录引用必须是输入根目录内的安全相对路径")
        resolved = (self.root / relative).resolve()
        if resolved == self.root or not resolved.is_relative_to(self.root):
            raise WorkflowInputError("输入目录引用不能逃逸输入根目录")
        if not resolved.is_dir():
            raise WorkflowInputError(f"工作流输入目录不存在：{input_ref}")
        return resolved


def encode_bailian_main_images(root: Path) -> list[str]:
    """读取 main 图片，使用 Pillow 验证 JPEG/PNG/WebP，并返回内存 Data URL。"""
    result: list[str] = []
    for path in discover_bailian_main_images(root):
        content = path.read_bytes()
        if len(content) > 20 * 1024 * 1024:
            raise WorkflowInputError(f"百炼标题图片超过 20 MiB：{path.name}")
        try:
            with Image.open(BytesIO(content)) as image:
                image_format = (image.format or "").upper()
                image.verify()
        except (OSError, UnidentifiedImageError) as exc:
            raise WorkflowInputError(f"百炼标题输入不是有效图片：{path.name}") from exc
        mime_type = {
            "JPEG": "image/jpeg",
            "PNG": "image/png",
            "WEBP": "image/webp",
        }.get(image_format)
        if mime_type is None:
            raise WorkflowInputError(f"百炼标题图片格式不受支持：{path.name}")
        encoded = base64.b64encode(content).decode("ascii")
        result.append(f"data:{mime_type};base64,{encoded}")
    return result
```

安全要求：

- 拒绝空引用、绝对路径、Windows 盘符和任何 `..` 分段。
- `resolve()` 后必须仍位于输入根目录内并且是目录。
- 每张图片最大 20 MiB。
- MIME 类型必须与 Pillow 检测格式一致。
- 不写文件、不记录 Base64。

- [ ] 运行：

```bash
pytest tests/unit/test_input_image_service.py tests/unit/test_config.py -q
```

预期：全部通过。

- [ ] 提交：

```bash
git commit -m "feat: resolve and encode local workflow inputs"
```

## 第三层：目录输入契约和编排

### 任务 4：定义目录提交契约

**文件：**

- 新建：`src/auto_listing/domain/directory_workflows.py`
- 新建：`tests/unit/test_directory_workflow_contracts.py`

- [ ] 先添加失败测试，验证未知字段拒绝、别名和必填字段。
- [ ] 定义：

```python
class DirectoryTitleWorkflowInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    input_ref: str = Field(min_length=1)
    product_info: str = Field(min_length=1)
    current_title: str = ""
    task_type: str = Field(min_length=1)
    max_results: int = Field(default=10, ge=1)
    top_k: int = Field(default=8, ge=1)
    candidate_count: int = Field(default=8, ge=1)
    brand_name: str = ""


class DirectoryImageWorkflowInput(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")
    input_ref: str = Field(min_length=1)
    category: str = Field(min_length=1)
    parameters: str = ""
    platform: str = "1688"
    product_name: str = Field(alias="Product_Name", min_length=1)
    filename: str = Field(min_length=1)
```

- [ ] 运行契约测试，预期通过。

### 任务 5：允许远程输入和审计输入分离

**文件：**

- 修改：`src/auto_listing/orchestration/ai_workflow.py`
- 修改：`tests/unit/test_ai_workflow.py`

- [ ] 先添加失败测试：

```python
def test_submit_title_persists_explicit_snapshot_instead_of_remote_data(tmp_path: Path) -> None:
    workflow, _, _ = _workflow(tmp_path)
    remote_value = _title_input().model_copy(
        update={"image_url": ["data:image/png;base64,AAAA"]}
    )
    snapshot = DirectoryTitleWorkflowInput(
        input_ref="TEST-001-images",
        product_info="保温杯",
        task_type="generate",
    )

    workflow.submit_title("JOB-1", remote_value, input_snapshot=snapshot)

    saved = workflow.artifact_store.read_json("JOB-1", "title/input.json")
    assert saved == snapshot.model_dump(mode="json", by_alias=True)
    assert "base64" not in json.dumps(saved)
```

- [ ] 对 `submit_title` 和 `submit_images` 添加仅限关键字的
  `input_snapshot: BaseModel | None = None`；未提供时保持原行为。
- [ ] 重跑 `tests/unit/test_ai_workflow.py`，预期通过且原兼容行为不变。

### 任务 6：实现目录 AI 编排

**文件：**

- 新建：`src/auto_listing/orchestration/directory_ai_workflow.py`
- 新建：`tests/unit/test_directory_ai_workflow.py`

- [ ] 先添加失败测试：

```python
def test_submit_title_encodes_main_images_and_uses_request_snapshot(tmp_path: Path) -> None:
    root = tmp_path / "inputs"
    _write_valid_image_tree(root / "product")
    target = FakeAiWorkflow()
    request = DirectoryTitleWorkflowInput(
        input_ref="product",
        product_info="保温杯",
        task_type="generate",
    )

    DirectoryAiWorkflow(target, root).submit_title("JOB-1", request)

    _, remote, snapshot = target.title_calls[0]
    assert remote.image_url[0].startswith("data:image/")
    assert snapshot == request


def test_submit_images_discovers_all_directories_and_delegates(tmp_path: Path) -> None:
    root = tmp_path / "inputs"
    _write_valid_image_tree(root / "product")
    target = FakeAiWorkflow()
    request = DirectoryImageWorkflowInput(
        input_ref="product",
        category="杯子",
        Product_Name="保温杯",
        filename="cup-1",
    )

    DirectoryAiWorkflow(target, root).submit_images("JOB-1", request)

    _, remote, snapshot = target.image_calls[0]
    assert remote.main_image == [str(root / "product" / "main" / "main.png")]
    assert remote.moban == str(root / "product" / "moban" / "template.png")
    assert snapshot == request


def test_directory_workflow_rejects_escaping_input_ref(tmp_path: Path) -> None:
    target = FakeAiWorkflow()
    request = DirectoryTitleWorkflowInput(
        input_ref="../escape",
        product_info="保温杯",
        task_type="generate",
    )
    with pytest.raises(WorkflowInputError, match="输入目录引用"):
        DirectoryAiWorkflow(target, tmp_path / "inputs").submit_title("JOB-1", request)
```

- [ ] 实现 `DirectoryAiWorkflow`：

```python
class AiWorkflowSubmitter(Protocol):
    def submit_title(
        self,
        task_id: str,
        value: TitleWorkflowInput,
        *,
        input_snapshot: BaseModel | None = None,
    ) -> RemoteRunResult:
        pass

    def submit_images(
        self,
        task_id: str,
        value: ImageWorkflowInput,
        *,
        input_snapshot: BaseModel | None = None,
    ) -> RemoteRunResult:
        pass


class DirectoryAiWorkflow:
    def __init__(self, ai_workflow: AiWorkflowSubmitter, input_root: Path) -> None:
        self.ai_workflow = ai_workflow
        self.input_resolver = InputDirectoryResolver(input_root)

    def submit_title(
        self, task_id: str, value: DirectoryTitleWorkflowInput
    ) -> RemoteRunResult:
        input_root = self.input_resolver.resolve(value.input_ref)
        remote_input = TitleWorkflowInput(
            image_url=encode_bailian_main_images(input_root),
            **value.model_dump(exclude={"input_ref"}),
        )
        return self.ai_workflow.submit_title(
            task_id,
            remote_input,
            input_snapshot=value,
        )

    def submit_images(
        self, task_id: str, value: DirectoryImageWorkflowInput
    ) -> RemoteRunResult:
        input_root = self.input_resolver.resolve(value.input_ref)
        remote_input = ImageWorkflowInput(
            **discover_coze_input_images(input_root),
            **value.model_dump(exclude={"input_ref"}, by_alias=True),
        )
        return self.ai_workflow.submit_images(
            task_id,
            remote_input,
            input_snapshot=value,
        )
```

- [ ] 标题把编码后的 Data URL 仅放入远程 `TitleWorkflowInput`，把目录请求作为
  `input_snapshot`。
- [ ] 图片把扫描路径放入远程 `ImageWorkflowInput`，把目录请求作为 `input_snapshot`。
- [ ] 运行：

```bash
pytest tests/unit/test_directory_workflow_contracts.py \
  tests/unit/test_ai_workflow.py \
  tests/unit/test_directory_ai_workflow.py -q
```

预期：全部通过。

- [ ] 提交：

```bash
git commit -m "feat: orchestrate directory based ai inputs"
```

## 第四层：v2 HTTP 接口和运行时装配

### 任务 7：新增 v2 目录提交路由

**文件：**

- 新建：`src/auto_listing/web/directory_ai_routes.py`
- 修改：`src/auto_listing/web/server.py`
- 新建：`tests/unit/test_directory_ai_routes.py`

- [ ] 先添加失败测试，覆盖标题成功、图片成功、未配置 503、非法目录 400、认证 401。
- [ ] 新增：

```text
POST /api/v2/tasks/{task_id}/workflows/title/submit-from-directory
POST /api/v2/tasks/{task_id}/workflows/images/submit-from-directory
```

- [ ] 路由只读取 `app.state.directory_ai_workflow`，委托领域动作并返回
  `RemoteRunResult`。
- [ ] 使用现有 AI 错误状态语义，不复制业务逻辑。
- [ ] 运行：

```bash
pytest tests/unit/test_directory_ai_routes.py tests/unit/test_web_security.py -q
```

预期：全部通过。

### 任务 8：装配应用并补充操作文档

**文件：**

- 修改：`src/auto_listing/app.py`
- 修改：`tests/unit/test_app_ai_workflow.py`
- 修改：`README.md`

- [ ] 先添加失败测试，确认 AI 工作流存在时装配 `DirectoryAiWorkflow`，未配置时返回空。
- [ ] 新增 `build_directory_ai_workflow`，注入 `settings.resolved_input_dir`。
- [ ] `run_server` 把目录编排器传给 `create_app`。
- [ ] README 添加 `AUTO_LISTING_INPUT_DIR`、目录结构和两个 curl 示例。
- [ ] 运行应用装配与路由测试，预期全部通过。
- [ ] 提交：

```bash
git commit -m "feat: expose v2 directory workflow inputs"
```

## 最终验证

- [ ] 运行：

```bash
pytest --cov=auto_listing --cov-report=term-missing --cov-fail-under=80
ruff check .
ruff format --check .
mypy src
git diff --check
git status --short
```

- [ ] 确认 Base64 未进入产物代码路径：

```bash
rg -n "data:image|base64" output/REAL-AI-001 || true
```

- [ ] 提供新的手工真实链路命令，由用户自行调用外部百炼和 Coze。
