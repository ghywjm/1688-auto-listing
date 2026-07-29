"""验证核心编排层只依赖应用端口，不反向依赖具体文件或数据库存储。"""

import ast
from pathlib import Path


def test_orchestration_does_not_import_storage_adapters() -> None:
    """编排模块不得直接导入 storage，实现替换 SQLite 时无需改业务流程。"""
    project_root = Path(__file__).resolve().parents[2]
    violations: list[str] = []
    for path in sorted((project_root / "src/auto_listing/orchestration").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith(
                "auto_listing.storage"
            ):
                violations.append(f"{path.name}:{node.lineno}")

    assert violations == []
