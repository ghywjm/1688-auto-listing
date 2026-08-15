"""验证幽灵工作流尝试修复命令默认只检查，显式确认才修改。"""

import subprocess
import sys
from pathlib import Path

from auto_listing.domain.ai_workflows import RemoteRunResult, RemoteRunStatus
from auto_listing.services.workflow_execution_budget import WorkflowExecutionBudget
from auto_listing.storage.artifact_store import ArtifactStore


def _phantom_budget(output_root: Path) -> WorkflowExecutionBudget:
    """创建一次真实失败和一次无远程 ID 幽灵尝试。"""
    budget = WorkflowExecutionBudget(ArtifactStore(output_root))
    budget.reserve("TASK-1", "title")
    budget.mark_result(
        "TASK-1",
        "title",
        RemoteRunResult(
            remote_id="remote-1",
            status=RemoteRunStatus.FAILED,
            raw_response={},
        ),
    )
    budget.reserve_retry("TASK-1", "title", "remote-1")
    return budget


def _run_script(project_root: Path, output_root: Path, *extra: str):
    """运行真实修复命令。"""
    return subprocess.run(
        [
            sys.executable,
            "scripts/repair_phantom_workflow_attempt.py",
            "--output-root",
            str(output_root),
            "--task-id",
            "TASK-1",
            "--branch",
            "title",
            *extra,
        ],
        cwd=project_root,
        text=True,
        capture_output=True,
        check=False,
    )


def test_command_defaults_to_dry_run(tmp_path: Path) -> None:
    """未传 --apply 时只报告可修复性，不得改写账本。"""
    output_root = tmp_path / "output"
    budget = _phantom_budget(output_root)
    project_root = Path(__file__).resolve().parents[2]
    before = sorted(path.relative_to(output_root) for path in output_root.rglob("*"))

    completed = _run_script(project_root, output_root)

    assert completed.returncode == 0, completed.stderr
    assert "DRY-RUN" in completed.stdout
    assert budget.load("TASK-1", "title").attempts_used == 2
    assert sorted(path.relative_to(output_root) for path in output_root.rglob("*")) == before


def test_missing_task_dry_run_does_not_create_task_directory(tmp_path: Path) -> None:
    """检查不存在的任务应给出稳定错误，不能因文件锁反向创建任务目录。"""
    output_root = tmp_path / "output"
    output_root.mkdir()
    project_root = Path(__file__).resolve().parents[2]

    completed = _run_script(project_root, output_root)

    assert completed.returncode == 2
    assert "不存在可修复" in completed.stderr
    assert not (output_root / "TASK-1").exists()


def test_command_requires_apply_to_repair(tmp_path: Path) -> None:
    """显式 --apply 后才移出幽灵记录并写入修复审计。"""
    output_root = tmp_path / "output"
    budget = _phantom_budget(output_root)
    project_root = Path(__file__).resolve().parents[2]

    completed = _run_script(project_root, output_root, "--apply")

    assert completed.returncode == 0, completed.stderr
    assert "APPLIED" in completed.stdout
    assert budget.load("TASK-1", "title").attempts_used == 1
    assert budget.artifacts.exists(
        "TASK-1", "title/repair_history/phantom-attempt-02.json"
    )
