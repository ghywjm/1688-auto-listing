"""扫描项目代码是否具备符合规范的中文文档字符串。"""

from __future__ import annotations

import ast
import re
from pathlib import Path


CHINESE_CHARACTER_PATTERN = re.compile(r"[\u4e00-\u9fff]")


def contains_chinese(text: str | None) -> bool:
    """判断文本是否至少包含一个中文字符。"""
    return bool(text and CHINESE_CHARACTER_PATTERN.search(text))


def collect_python_violations(path: Path) -> list[str]:
    """检查单个 Python 文件并返回中文文档违规信息。"""
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    violations: list[str] = []

    if not contains_chinese(ast.get_docstring(tree, clean=False)):
        violations.append(f"{path}: 模块缺少中文用途说明")

    # 统一遍历类、同步函数和异步函数，避免遗漏嵌套定义。
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            if not contains_chinese(ast.get_docstring(node, clean=False)):
                violations.append(f"{path}:{node.lineno}: 类 {node.name} 缺少中文作用说明")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if not contains_chinese(ast.get_docstring(node, clean=False)):
                violations.append(f"{path}:{node.lineno}: 函数 {node.name} 缺少中文作用说明")

    return violations


def collect_repository_violations(project_root: Path) -> list[str]:
    """扫描项目源码和测试目录并汇总中文文档违规信息。"""
    violations: list[str] = []
    ignored_directory_names = {".venv", "__pycache__", ".pytest-tmp"}

    for source_root_name in ("src", "tests"):
        source_root = project_root / source_root_name
        if not source_root.exists():
            continue
        for path in sorted(source_root.rglob("*.py")):
            if any(part in ignored_directory_names for part in path.parts):
                continue
            violations.extend(collect_python_violations(path))

    return violations
