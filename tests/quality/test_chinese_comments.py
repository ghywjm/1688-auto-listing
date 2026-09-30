"""验证中文模块、类和函数文档字符串质量门禁。"""

import re
from pathlib import Path

from auto_listing.quality.comment_checker import (
    collect_python_violations,
    collect_repository_violations,
)


PROJECT_ROOT = Path(__file__).resolve().parents[2]
BASELINE_PATH = Path(__file__).with_name("chinese_docs_baseline.txt")


def _stable_violation(value: str) -> str:
    """移除行号，让历史基线不因新增代码行而漂移。"""
    value = value.replace(f"{PROJECT_ROOT}/", "", 1)
    return re.sub(r":\d+(?=: (?:类|函数) )", "", value)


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


def test_collect_python_violations_reports_async_function(tmp_path: Path) -> None:
    """验证检查器不会遗漏缺少中文说明的异步函数。"""
    source = tmp_path / "async_bad.py"
    source.write_text(
        '"""中文模块说明。"""\nasync def run():\n    return 1\n',
        encoding="utf-8",
    )

    violations = collect_python_violations(source)

    assert any("函数 run" in item for item in violations)


def test_collect_python_violations_accepts_complete_chinese_docs(tmp_path: Path) -> None:
    """验证完整中文说明的模块、类和函数可以通过检查。"""
    source = tmp_path / "good.py"
    source.write_text(
        '"""中文模块说明。"""\n'
        "class Demo:\n"
        '    """说明示例类的职责。"""\n'
        "    def run(self):\n"
        '        """执行示例动作。"""\n'
        "        return 1\n",
        encoding="utf-8",
    )

    assert collect_python_violations(source) == []


def test_repository_python_files_have_chinese_documentation() -> None:
    """验证本次新增的 Python 代码没有扩大历史中文文档缺口。"""
    baseline = {
        line.strip()
        for line in BASELINE_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    }
    violations = [
        _stable_violation(item)
        for item in collect_repository_violations(PROJECT_ROOT)
    ]

    unexpected = sorted(set(violations) - baseline)
    assert unexpected == [], "\n".join(unexpected)
