# 1688 自动上架第一阶段基础能力 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在独立项目目录中建立可测试的 Python 工程、中文注释质量门禁、配置模型、任务状态机、原子任务存储和本地 FastAPI 健康页，为后续类目、Schema、百炼、Coze 和 Payload 模块提供稳定基础。

**Architecture:** 采用 `src` 布局和 Pydantic 领域模型，任务以每个 `job_id` 独立目录持久化，所有状态迁移经过显式状态机。FastAPI 只依赖抽象的 `JobStore`，第一阶段不调用任何外部 API，不产生 Token 费用或 1688 写操作。

**Tech Stack:** Python 3.13、FastAPI、Uvicorn、Pydantic v2、pydantic-settings、httpx、PyYAML、Jinja2、pytest。

---

## 范围边界

第一阶段只实现基础设施，不实现类目、Schema、百炼、Coze、图片上传和 Payload。阶段结束时必须能够：

1. 从 `D:\自动上架\1688-auto-listing` 安装并运行项目；
2. 自动检查所有 Python 模块、类和函数是否包含中文文档字符串；
3. 创建、读取和更新本地任务；
4. 拒绝非法状态迁移和旧 revision 覆盖；
5. 启动本地 FastAPI，并通过 `/health` 和 `/api/jobs/{job_id}` 查询状态；
6. 通过全部测试，且不访问外网。

## 文件职责图

```text
pyproject.toml                                      项目元数据、依赖和 pytest 配置
.gitignore                                         忽略虚拟环境、密钥和运行输出
.env.example                                       环境变量名称示例，不含真实凭证
README.md                                          中文安装、测试和运行说明
src/auto_listing/__init__.py                       包说明和版本
src/auto_listing/app.py                            CLI 入口和 FastAPI 启动入口
src/auto_listing/config.py                         环境配置和项目路径
src/auto_listing/domain/errors.py                  领域异常
src/auto_listing/domain/states.py                  顶层状态、分支状态和迁移表
src/auto_listing/domain/models.py                  JobRecord 等领域模型
src/auto_listing/orchestration/state_machine.py    状态迁移校验
src/auto_listing/storage/job_store.py              任务目录和原子 JSON 持久化
src/auto_listing/quality/comment_checker.py        中文注释静态检查
src/auto_listing/web/server.py                     FastAPI 工厂
src/auto_listing/web/routes.py                     健康检查和任务查询路由
tests/quality/test_chinese_comments.py              中文注释门禁测试
tests/unit/test_config.py                          配置测试
tests/unit/test_state_machine.py                   状态机测试
tests/unit/test_job_store.py                       原子持久化和 revision 测试
tests/unit/test_web.py                             本地 API 测试
```

### Task 1: 初始化独立工程和依赖

**Files:**
- Create: `pyproject.toml`
- Create: `.gitignore`
- Create: `.env.example`
- Create: `README.md`
- Create: `src/auto_listing/__init__.py`
- Create: package `__init__.py` files under `domain`, `orchestration`, `storage`, `quality`, `web`

- [ ] **Step 1: 初始化 Git 仓库**

Run:

```powershell
git init
```

Expected: 输出 `Initialized empty Git repository`，仓库根目录为 `D:\自动上架\1688-auto-listing`。

- [ ] **Step 2: 创建 `pyproject.toml`**

```toml
[build-system]
requires = ["setuptools>=75"]
build-backend = "setuptools.build_meta"

[project]
name = "1688-auto-listing"
version = "0.1.0"
description = "1688 商品自动上架准备与人工审核工具"
readme = "README.md"
requires-python = ">=3.11"
dependencies = [
  "fastapi>=0.115,<1",
  "uvicorn>=0.30,<1",
  "pydantic>=2.10,<3",
  "pydantic-settings>=2.7,<3",
  "httpx>=0.28,<1",
  "PyYAML>=6,<7",
  "Jinja2>=3.1,<4"
]

[project.optional-dependencies]
dev = ["pytest>=8,<10"]

[project.scripts]
auto-listing = "auto_listing.app:main"

[tool.setuptools.packages.find]
where = ["src"]

[tool.pytest.ini_options]
addopts = "-q --import-mode=importlib"
testpaths = ["tests"]
pythonpath = ["src"]
```

- [ ] **Step 3: 创建安全的忽略和环境变量示例**

`.gitignore`：

```gitignore
.venv/
__pycache__/
*.py[cod]
.pytest_cache/
.coverage
.env
output/*
!output/.gitkeep
```

`.env.example`：

```dotenv
# 本文件仅说明项目所需环境变量，禁止填写真实密钥后提交。
AUTO_LISTING_OUTPUT_DIR=output
AUTO_LISTING_HOST=127.0.0.1
AUTO_LISTING_PORT=8765
BAILIAN_API_KEY=
BAILIAN_APP_ID=
COZE_ACCESS_TOKEN=
COZE_WORKFLOW_ID=
ALIBABA_APP_KEY=
ALIBABA_APP_SECRET=
ALIBABA_ACCESS_TOKEN=
```

- [ ] **Step 4: 创建带中文顶部说明的包文件**

每个 `__init__.py` 使用对应中文模块文档字符串。根包内容：

```python
"""提供 1688 商品自动上架准备、审核和任务恢复能力。"""

__version__ = "0.1.0"
```

同时创建第一版 `README.md`：

```markdown
# 1688 商品自动上架准备工具

本项目在本地生成、审核并校验 1688 商品发布数据。第一阶段只建设任务状态、持久化和本地服务，不调用百炼、Coze 或 1688 外部接口。

## 项目位置

所有安装、测试和运行命令均从 `D:\自动上架\1688-auto-listing` 执行。
```

- [ ] **Step 5: 安装项目并验证导入**

Run:

```powershell
python -m pip install -e ".[dev]"
python -c "import auto_listing; print(auto_listing.__version__)"
```

Expected: 输出 `0.1.0`。

- [ ] **Step 6: 提交工程骨架**

```powershell
git add pyproject.toml .gitignore .env.example README.md src
git commit -m "chore: 初始化自动上架独立项目"
```

### Task 2: 建立中文注释质量门禁

**Files:**
- Create: `src/auto_listing/quality/comment_checker.py`
- Create: `tests/quality/test_chinese_comments.py`

- [ ] **Step 1: 编写检查器行为的失败测试**

测试必须覆盖：无模块文档、英文模块文档、类无中文文档、同步函数无中文文档、异步函数无中文文档，以及完整中文文档通过。

```python
"""验证中文模块、类和函数文档字符串质量门禁。"""

from pathlib import Path

from auto_listing.quality.comment_checker import collect_python_violations


def test_collect_python_violations_reports_missing_chinese_docs(tmp_path: Path) -> None:
    """验证检查器能够报告缺少中文说明的模块、类和函数。"""
    source = tmp_path / "bad.py"
    source.write_text(
        '"""English only."""\nclass Demo:\n    def run(self):\n        return 1\n',
        encoding="utf-8",
    )

    violations = collect_python_violations(source)

    assert any("模块" in item for item in violations)
    assert any("类 Demo" in item for item in violations)
    assert any("函数 run" in item for item in violations)
```

- [ ] **Step 2: 运行测试并确认失败**

Run:

```powershell
pytest tests/quality/test_chinese_comments.py -v
```

Expected: FAIL，原因是 `auto_listing.quality.comment_checker` 尚不存在。

- [ ] **Step 3: 实现最小 AST 检查器**

检查器必须：

- 用正则 `r"[\u4e00-\u9fff]"` 判断是否包含中文；
- 检查模块、`ClassDef`、`FunctionDef`、`AsyncFunctionDef`；
- 返回包含文件相对位置、对象类型和名称的错误列表；
- 提供 `collect_repository_violations(project_root: Path)` 扫描 `src/**/*.py` 和 `tests/**/*.py`；
- 跳过 `.venv`、缓存目录和第三方代码。

核心接口：

```python
"""扫描项目代码是否具备符合规范的中文文档字符串。"""

from pathlib import Path


def contains_chinese(text: str | None) -> bool:
    """判断文本是否至少包含一个中文字符。"""


def collect_python_violations(path: Path) -> list[str]:
    """检查单个 Python 文件并返回中文文档违规信息。"""


def collect_repository_violations(project_root: Path) -> list[str]:
    """扫描项目源码和测试目录并汇总中文文档违规信息。"""
```

- [ ] **Step 4: 增加整个仓库的门禁测试**

```python
def test_repository_python_files_have_chinese_documentation() -> None:
    """验证仓库中的全部 Python 文件符合中文文档规范。"""
    project_root = Path(__file__).resolve().parents[2]

    violations = collect_repository_violations(project_root)

    assert violations == [], "\n".join(violations)
```

- [ ] **Step 5: 运行质量测试**

Run:

```powershell
pytest tests/quality/test_chinese_comments.py -v
```

Expected: 所有测试 PASS。

- [ ] **Step 6: 提交质量门禁**

```powershell
git add src/auto_listing/quality tests/quality
git commit -m "test: 增加中文注释质量门禁"
```

### Task 3: 实现安全配置模型

**Files:**
- Create: `src/auto_listing/config.py`
- Create: `tests/unit/test_config.py`

- [ ] **Step 1: 编写配置默认值和路径解析失败测试**

```python
"""验证应用配置的默认值、路径和敏感字段行为。"""

from pathlib import Path

from auto_listing.config import Settings


def test_settings_resolve_output_under_project(tmp_path: Path) -> None:
    """验证相对输出目录会解析到指定项目根目录下。"""
    settings = Settings(project_root=tmp_path, output_dir=Path("output"))

    assert settings.resolved_output_dir == tmp_path / "output"


def test_settings_default_server_is_loopback(tmp_path: Path) -> None:
    """验证本地审核服务默认只监听回环地址。"""
    settings = Settings(project_root=tmp_path)

    assert settings.host == "127.0.0.1"
    assert settings.port == 8765
```

- [ ] **Step 2: 运行测试并确认失败**

Run: `pytest tests/unit/test_config.py -v`  
Expected: FAIL，原因是 `Settings` 尚不存在。

- [ ] **Step 3: 实现 `Settings`**

要求：

- 使用 `pydantic_settings.BaseSettings`；
- 环境变量前缀为 `AUTO_LISTING_`；
- `project_root` 默认通过当前包路径向上解析；
- `resolved_output_dir` 确保结果位于项目根目录内，否则抛出中文 `ValueError`；
- API 密钥字段使用 `SecretStr | None`，repr 不显示明文；
- 配置文件顶部、类、属性方法均有中文文档字符串。

核心接口：

```python
class Settings(BaseSettings):
    """集中管理本地服务、任务目录和外部平台凭证。"""

    project_root: Path
    output_dir: Path = Path("output")
    host: str = "127.0.0.1"
    port: int = 8765

    @property
    def resolved_output_dir(self) -> Path:
        """返回位于项目根目录内的绝对输出目录。"""
```

- [ ] **Step 4: 运行配置和质量测试**

Run:

```powershell
pytest tests/unit/test_config.py tests/quality/test_chinese_comments.py -v
```

Expected: 所有测试 PASS。

- [ ] **Step 5: 提交配置模型**

```powershell
git add src/auto_listing/config.py tests/unit/test_config.py
git commit -m "feat: 增加安全配置模型"
```

### Task 4: 实现任务领域模型和状态机

**Files:**
- Create: `src/auto_listing/domain/errors.py`
- Create: `src/auto_listing/domain/states.py`
- Create: `src/auto_listing/domain/models.py`
- Create: `src/auto_listing/orchestration/state_machine.py`
- Create: `tests/unit/test_state_machine.py`

- [ ] **Step 1: 编写合法和非法迁移测试**

```python
"""验证任务状态机只允许设计规格定义的迁移。"""

import pytest

from auto_listing.domain.errors import InvalidStateTransitionError
from auto_listing.domain.states import JobState
from auto_listing.orchestration.state_machine import transition_job_state


def test_transition_created_to_waiting_category() -> None:
    """验证新任务可以进入等待类目选择状态。"""
    assert transition_job_state(
        JobState.CREATED,
        JobState.WAITING_CATEGORY_SELECTION,
    ) is JobState.WAITING_CATEGORY_SELECTION


def test_transition_created_to_ready_is_rejected() -> None:
    """验证新任务不能跳过全部阶段直接准备发布。"""
    with pytest.raises(InvalidStateTransitionError):
        transition_job_state(JobState.CREATED, JobState.READY_FOR_PUBLISH)
```

- [ ] **Step 2: 运行测试并确认失败**

Run: `pytest tests/unit/test_state_machine.py -v`  
Expected: FAIL，原因是领域状态尚不存在。

- [ ] **Step 3: 实现状态、异常和迁移表**

顶层枚举必须包含：`CREATED`、`WAITING_CATEGORY_SELECTION`、`WORKFLOWS_RUNNING`、`WAITING_ATTRIBUTES`、`DRAFT_REVIEW`、`ASSET_PREPARING`、`READY_FOR_PUBLISH`、`FAILED`。

分支枚举必须包含：`NOT_STARTED`、`RUNNING`、`WAITING_USER`、`SUCCEEDED`、`FAILED`。

`transition_job_state(current, target)` 在非法迁移时抛出 `InvalidStateTransitionError`，异常消息包含中文当前状态和目标状态。

- [ ] **Step 4: 实现 `JobRecord`**

```python
class JobRecord(BaseModel):
    """记录单个商品任务的顶层状态、分支状态和持久化版本。"""

    job_id: str
    state: JobState = JobState.CREATED
    branches: dict[str, BranchState]
    revision: int = 0
    created_at: datetime
    updated_at: datetime
    remote_ids: dict[str, str] = Field(default_factory=dict)
    last_error: str | None = None
```

提供 `create_job_record(job_id: str, now: datetime | None = None)`，初始化设计规格中的七个分支。

- [ ] **Step 5: 增加模型初始化测试并运行全部测试**

Run:

```powershell
pytest tests/unit/test_state_machine.py tests/quality/test_chinese_comments.py -v
```

Expected: 所有测试 PASS。

- [ ] **Step 6: 提交领域模型**

```powershell
git add src/auto_listing/domain src/auto_listing/orchestration tests/unit/test_state_machine.py
git commit -m "feat: 增加任务领域模型和状态机"
```

### Task 5: 实现原子 JobStore 和 revision 并发保护

**Files:**
- Create: `src/auto_listing/storage/job_store.py`
- Create: `tests/unit/test_job_store.py`

- [ ] **Step 1: 编写创建、读取和旧 revision 冲突测试**

```python
"""验证任务目录持久化、原子更新和并发版本保护。"""

from pathlib import Path

import pytest

from auto_listing.domain.errors import RevisionConflictError
from auto_listing.storage.job_store import JobStore


def test_create_and_load_job(tmp_path: Path) -> None:
    """验证任务创建后可以从独立目录完整读取。"""
    store = JobStore(tmp_path)
    created = store.create("JOB-001")

    loaded = store.load("JOB-001")

    assert loaded == created
    assert (tmp_path / "JOB-001" / "job.json").is_file()


def test_save_rejects_stale_revision(tmp_path: Path) -> None:
    """验证旧页面不能覆盖已经更新的任务记录。"""
    store = JobStore(tmp_path)
    original = store.create("JOB-001")
    first_copy = store.load("JOB-001")
    second_copy = store.load("JOB-001")
    store.save(first_copy, expected_revision=original.revision)

    with pytest.raises(RevisionConflictError):
        store.save(second_copy, expected_revision=original.revision)
```

- [ ] **Step 2: 运行测试并确认失败**

Run: `pytest tests/unit/test_job_store.py -v`  
Expected: FAIL，原因是 `JobStore` 尚不存在。

- [ ] **Step 3: 实现原子存储**

要求：

- 校验 `job_id` 只允许字母、数字、短横线和下划线，拒绝路径穿越；
- `create` 使用独立任务目录并拒绝重复 ID；
- `load` 使用 Pydantic 验证 JSON；
- `save` 比较 expected revision，成功时 revision 加一；
- 写入同目录临时文件，`flush`、`os.fsync` 后使用 `os.replace`；
- 使用每任务 `threading.RLock` 保护进程内并发；
- 所有异常使用中文消息。

核心接口：

```python
class JobStore:
    """通过每任务独立目录原子保存和读取商品任务。"""

    def create(self, job_id: str) -> JobRecord:
        """创建新的任务目录和初始任务记录。"""

    def load(self, job_id: str) -> JobRecord:
        """读取并验证指定任务记录。"""

    def save(self, record: JobRecord, expected_revision: int) -> JobRecord:
        """在 revision 匹配时原子保存任务并返回新版本。"""
```

- [ ] **Step 4: 增加非法 ID 和残留临时文件测试**

覆盖 `../escape` 被拒绝、保存后没有 `.tmp` 残留、JSON 文件可被新 `JobStore` 实例加载。

- [ ] **Step 5: 运行存储和质量测试**

Run:

```powershell
pytest tests/unit/test_job_store.py tests/quality/test_chinese_comments.py -v
```

Expected: 所有测试 PASS。

- [ ] **Step 6: 提交任务存储**

```powershell
git add src/auto_listing/storage tests/unit/test_job_store.py
git commit -m "feat: 增加原子任务存储"
```

### Task 6: 实现本地 FastAPI 健康页和任务查询

**Files:**
- Create: `src/auto_listing/web/routes.py`
- Create: `src/auto_listing/web/server.py`
- Create: `tests/unit/test_web.py`

- [ ] **Step 1: 编写健康检查和任务查询失败测试**

```python
"""验证本地审核服务的健康检查和任务只读接口。"""

from pathlib import Path

from fastapi.testclient import TestClient

from auto_listing.storage.job_store import JobStore
from auto_listing.web.server import create_app


def test_health_endpoint(tmp_path: Path) -> None:
    """验证健康检查返回明确的服务状态。"""
    client = TestClient(create_app(JobStore(tmp_path)))

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "1688-auto-listing"}


def test_get_job_endpoint_returns_persisted_job(tmp_path: Path) -> None:
    """验证任务查询接口返回持久化任务内容。"""
    store = JobStore(tmp_path)
    store.create("JOB-001")
    client = TestClient(create_app(store))

    response = client.get("/api/jobs/JOB-001")

    assert response.status_code == 200
    assert response.json()["job_id"] == "JOB-001"
```

- [ ] **Step 2: 运行测试并确认失败**

Run: `pytest tests/unit/test_web.py -v`  
Expected: FAIL，原因是 Web 工厂尚不存在。

- [ ] **Step 3: 实现依赖注入和路由**

`create_app(job_store: JobStore) -> FastAPI` 不读取全局 Store。路由通过 `app.state.job_store` 获取实例。任务不存在返回 HTTP 404 和中文 detail，非法 job ID 返回 HTTP 400。

核心接口：

```python
def create_app(job_store: JobStore) -> FastAPI:
    """创建注入任务存储后的本地审核 FastAPI 应用。"""


def create_api_router() -> APIRouter:
    """创建健康检查和任务查询路由集合。"""
```

- [ ] **Step 4: 增加 404 测试并运行全部测试**

Run:

```powershell
pytest tests/unit/test_web.py tests/quality/test_chinese_comments.py -v
```

Expected: 所有测试 PASS。

- [ ] **Step 5: 提交本地 API**

```powershell
git add src/auto_listing/web tests/unit/test_web.py
git commit -m "feat: 增加本地任务查询服务"
```

### Task 7: 实现 CLI、中文 README 和阶段验收

**Files:**
- Create: `src/auto_listing/app.py`
- Modify: `README.md`
- Create: `tests/unit/test_app.py`
- Create: `output/.gitkeep`

- [ ] **Step 1: 编写 CLI 解析测试**

```python
"""验证命令行入口能够解析服务和任务状态命令。"""

from auto_listing.app import build_parser


def test_build_parser_accepts_serve_command() -> None:
    """验证命令行可以解析本地服务启动参数。"""
    args = build_parser().parse_args(["serve", "--host", "127.0.0.1", "--port", "8765"])

    assert args.command == "serve"
    assert args.port == 8765


def test_build_parser_accepts_status_command() -> None:
    """验证命令行可以解析任务状态查询参数。"""
    args = build_parser().parse_args(["status", "--job", "JOB-001"])

    assert args.command == "status"
    assert args.job == "JOB-001"
```

- [ ] **Step 2: 运行测试并确认失败**

Run: `pytest tests/unit/test_app.py -v`  
Expected: FAIL，原因是 CLI 尚不存在。

- [ ] **Step 3: 实现 argparse CLI**

命令：

- `serve --host --port`：构造 Settings、JobStore、FastAPI 并调用 Uvicorn；
- `status --job`：读取任务并输出格式化 JSON；
- `create --job`：仅供第一阶段验证，创建空任务；
- 未知命令返回非零退出码。

所有函数包括 `build_parser`、`run_server`、`show_status`、`create_empty_job` 和 `main` 必须有中文文档字符串。

- [ ] **Step 4: 完成 README**

README 必须说明：

```text
cd D:\自动上架\1688-auto-listing
python -m pip install -e ".[dev]"
pytest
python -m auto_listing.app create --job JOB-001
python -m auto_listing.app status --job JOB-001
python -m auto_listing.app serve
```

并明确第一阶段不会调用百炼、Coze 或 1688。

- [ ] **Step 5: 运行全部测试和 CLI 冒烟检查**

Run:

```powershell
pytest -q
python -m auto_listing.app create --job JOB-FOUNDATION-001
python -m auto_listing.app status --job JOB-FOUNDATION-001
python -m auto_listing.app --help
```

Expected:

- pytest 全部 PASS；
- create 输出任务 ID 和 `CREATED`；
- status 输出合法 JSON；
- help 显示 `serve`、`status`、`create`。

- [ ] **Step 6: 运行敏感信息和外部调用扫描**

Run:

```powershell
rg -n "access_token\s*=|app_secret\s*=|api_key\s*=" src tests
rg -n "new\.product\.add|Application\.call|workflow/run" src tests
```

Expected: 两个命令均无匹配输出。

- [ ] **Step 7: 提交第一阶段完成结果**

```powershell
git add README.md src tests output/.gitkeep
git commit -m "feat: 完成自动上架项目基础阶段"
```

## 第一阶段完成检查

- [ ] `git status --short` 无未提交业务文件；
- [ ] `pytest -q` 全部通过；
- [ ] 中文注释质量门禁覆盖源码和测试；
- [ ] `/health` 与任务查询 API 测试通过；
- [ ] 任务 revision 冲突被拒绝；
- [ ] 任务 JSON 原子写入；
- [ ] 没有外部 API 调用和真实凭证；
- [ ] 所有文件都位于 `D:\自动上架\1688-auto-listing`。
