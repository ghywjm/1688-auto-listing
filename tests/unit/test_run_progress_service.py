"""验证任务阶段日志同时写入终端与任务日志文件。"""

from pathlib import Path

from auto_listing.services.run_progress_service import RunProgressLogger


def test_info_writes_terminal_and_job_log_with_short_remote_id(tmp_path: Path) -> None:
    """普通进度日志应包含阶段、分支与缩写后的远程任务 ID。"""
    terminal: list[str] = []
    logger = RunProgressLogger(tmp_path, "TEST-001", terminal.append)

    logger.info("03/06", "百炼标题", "第 2 次查询", remote_id="1234567890abcdef")

    assert len(terminal) == 1
    assert "[03/06][百炼标题]" in terminal[0]
    assert "任务=12345678…" in terminal[0]
    content = (tmp_path / "TEST-001" / "run.log").read_text(encoding="utf-8")
    assert terminal[0] in content


def test_failure_marks_operation_without_exposing_full_remote_id(tmp_path: Path) -> None:
    """失败日志应标明操作和原因，但不泄露完整远程任务 ID。"""
    terminal: list[str] = []
    logger = RunProgressLogger(tmp_path, "TEST-001", terminal.append)

    logger.failure(
        "03/06",
        "Coze 图片",
        "下载第 1 张主图",
        "HTTP 404",
        remote_id="1234567890abcdef",
    )

    assert "[失败]" in terminal[0]
    assert "下载第 1 张主图" in terminal[0]
    assert "原因=HTTP 404" in terminal[0]
    assert "1234567890abcdef" not in terminal[0]
