#!/usr/bin/env python3
"""只读检查或显式修复未发生远程调用的幽灵工作流尝试。"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from auto_listing.domain.workflow_attempts import WorkflowBranch  # noqa: E402
from auto_listing.domain.errors import AutoListingError  # noqa: E402
from auto_listing.services.workflow_execution_budget import (  # noqa: E402
    WorkflowExecutionBudget,
)
from auto_listing.storage.artifact_store import ArtifactStore  # noqa: E402


def _parse_args() -> argparse.Namespace:
    """解析显式输出目录、任务、分支和执行确认。"""
    parser = argparse.ArgumentParser(
        description="检查幽灵工作流尝试；只有 --apply 才会修改账本。"
    )
    parser.add_argument("--output-root", required=True, type=Path)
    parser.add_argument("--task-id", required=True)
    parser.add_argument(
        "--branch",
        required=True,
        choices=("title", "images", "attributes"),
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="确认移出幽灵尝试并恢复一次未发生的远程执行预算",
    )
    return parser.parse_args()


def main() -> int:
    """先执行严格只读检查，再根据 --apply 决定是否修复。"""
    args = _parse_args()
    branch: WorkflowBranch = args.branch
    budget = WorkflowExecutionBudget(ArtifactStore(args.output_root))
    attempt = budget.inspect_phantom_attempt(args.task_id, branch)
    if not args.apply:
        print(
            "DRY-RUN: 可安全修复 "
            f"task={args.task_id} branch={branch} attempt={attempt.number}; "
            "未修改任何文件"
        )
        return 0

    repaired = budget.repair_phantom_attempt(args.task_id, branch)
    print(
        "APPLIED: 已移出幽灵尝试 "
        f"task={args.task_id} branch={branch} attempt={attempt.number}; "
        f"remaining_attempts={repaired.remaining_attempts}"
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except AutoListingError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(2) from None
