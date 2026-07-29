"""验证 v2 CLI 仅保留服务启动和安全清理入口。"""

import json
from pathlib import Path

import pytest

from auto_listing.app import DELETE_CONFIRMATION, build_parser, main, run_cleanup
from auto_listing.config import Settings
from auto_listing.domain.errors import ExternalConfigurationError


def _settings(tmp_path: Path) -> Settings:
    """创建隔离输出目录且不读取本地环境文件的配置。"""
    return Settings(project_root=tmp_path, output_dir=Path("output"), _env_file=None)


def test_parser_only_exposes_serve_and_cleanup_commands() -> None:
    """旧 YAML、继续编辑和单独发布命令必须从 CLI 移除。"""
    parser = build_parser()

    assert parser.parse_args(["serve"]).command == "serve"
    assert parser.parse_args(["cleanup"]).command == "cleanup"
    with pytest.raises(SystemExit):
        parser.parse_args(["run", "--input", "job.yaml"])


def test_cleanup_defaults_to_dry_run(tmp_path: Path) -> None:
    """不带执行开关时只输出清理候选。"""
    report = json.loads(
        run_cleanup(
            _settings(tmp_path),
            execute=False,
            confirmation="",
            limit=100,
        )
    )

    assert report["dry_run"] is True
    assert report["deleted_task_ids"] == []


def test_cleanup_execute_requires_confirmation(tmp_path: Path) -> None:
    """CLI 实际删除必须使用与 API 相同的固定确认短语。"""
    with pytest.raises(ExternalConfigurationError, match=DELETE_CONFIRMATION):
        run_cleanup(
            _settings(tmp_path),
            execute=True,
            confirmation="wrong",
            limit=100,
        )


def test_main_cleanup_prints_json_report(tmp_path: Path, capsys: object) -> None:
    """清理命令成功时输出可机器读取的 JSON。"""
    result = main(["cleanup"], settings=_settings(tmp_path))

    assert result == 0
    assert json.loads(capsys.readouterr().out)["dry_run"] is True  # type: ignore[attr-defined]
