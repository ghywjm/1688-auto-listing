"""验证核心编排层只依赖应用端口，不反向依赖具体文件或数据库存储。"""

import ast
from pathlib import Path
import re
import tomllib


PROJECT_ROOT = Path(__file__).resolve().parents[2]
SOURCE_ROOT = PROJECT_ROOT / "src/auto_listing"


def _python_files(layer: str) -> list[Path]:
    """返回指定源码层内全部 Python 文件。"""
    return sorted((SOURCE_ROOT / layer).glob("*.py"))


def test_orchestration_does_not_import_storage_adapters() -> None:
    """编排模块不得直接导入 storage，实现替换 SQLite 时无需改业务流程。"""
    violations: list[str] = []
    for path in _python_files("orchestration"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith(
                "auto_listing.storage"
            ):
                violations.append(f"{path.name}:{node.lineno}")

    assert violations == []


def test_inner_layers_do_not_import_infrastructure_or_web() -> None:
    """领域、契约和业务服务不得反向依赖适配器、存储、编排或 Web 层。"""
    forbidden = (
        "auto_listing.adapters",
        "auto_listing.storage",
        "auto_listing.orchestration",
        "auto_listing.web",
    )
    violations: list[str] = []
    for layer in ("domain", "application", "services"):
        for path in _python_files(layer):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and (node.module or "").startswith(forbidden):
                    violations.append(f"{layer}/{path.name}:{node.lineno}")

    assert violations == []


def test_obsolete_runtime_stays_removed_and_core_workflows_remain() -> None:
    """退役执行路径保持删除，标题、属性及人工图片管理保持可用。"""
    removed_paths = {
        "domain/states.py",
        "storage/job_store.py",
        "orchestration/yaml_job_runner.py",
        "web/page_routes.py",
        "web/draft_routes.py",
        "orchestration/ai_workflow.py",
        "adapters/coze_client.py",
        "services/image_agent_integration.py",
    }
    required_core_paths = {
        "domain/ai_workflows.py",
        "agent/title_capability_graph.py",
        "agent/attribute_capability_graph.py",
        "services/listing_review_service.py",
        "adapters/bailian_client.py",
    }

    assert all(not (SOURCE_ROOT / relative_path).exists() for relative_path in removed_paths)
    assert all((SOURCE_ROOT / relative_path).is_file() for relative_path in required_core_paths)

    dependencies = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]["dependencies"]
    normalized = {
        re.split(r"[<>=!~\s\[]", str(value), maxsplit=1)[0].lower() for value in dependencies
    }
    assert "pyyaml" not in normalized
    assert "cozepy" not in normalized
    assert "pillow" in normalized
