"""为单个商品任务输出阶段化终端日志，并持久化为可追溯的运行日志。"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path


class RunProgressLogger:
    """将不含敏感信息的任务进度同时写入终端与任务目录。"""

    def __init__(
        self,
        output_root: Path,
        job_id: str,
        write_output: Callable[[str], object] = print,
    ) -> None:
        """保存日志目录、任务标识和可替换的终端输出函数。"""
        self.log_path = output_root / job_id / "run.log"
        self.write_output = write_output

    def info(
        self,
        stage: str,
        branch: str,
        message: str,
        *,
        remote_id: str | None = None,
    ) -> None:
        """记录一条普通阶段日志，并按需展示缩写远程任务 ID。"""
        suffix = f"，任务={self.short_id(remote_id)}" if remote_id else ""
        self._write(f"[{stage}][{branch}] {message}{suffix}")

    def failure(
        self,
        stage: str,
        branch: str,
        operation: str,
        reason: str,
        *,
        remote_id: str | None = None,
    ) -> None:
        """记录可定位到分支和操作的失败日志，不写入完整远程 ID。"""
        suffix = f"，任务={self.short_id(remote_id)}" if remote_id else ""
        self._write(
            f"[{stage}][{branch}][失败] {operation}{suffix}；原因={reason}"
        )

    @staticmethod
    def short_id(remote_id: str) -> str:
        """将远程任务 ID 缩写为前八位，避免日志暴露完整标识。"""
        return f"{remote_id.strip()[:8]}…"

    def _write(self, message: str) -> None:
        """生成时间戳并追加写入终端和 UTF-8 日志文件。"""
        line = f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}]{message}"
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as stream:
            stream.write(f"{line}\n")
        self.write_output(line)
