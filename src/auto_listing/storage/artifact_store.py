"""安全并原子地保存任务 JSON 和二进制审计产物。"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import fcntl
from contextlib import contextmanager
from pathlib import Path, PureWindowsPath

from auto_listing.domain.errors import ArtifactPathError
from auto_listing.domain.identifiers import validate_task_id


class ArtifactStore:
    """在每个任务目录内安全读写 JSON 和二进制运行产物。"""

    def __init__(self, root: Path) -> None:
        """初始化任务输出根目录。"""
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def write_json(
        self,
        job_id: str,
        relative_path: str,
        value: object,
    ) -> Path:
        """将可序列化对象以 UTF-8 JSON 原子写入任务目录。"""
        text = json.dumps(value, ensure_ascii=False, indent=2)
        return self._write_text(job_id, relative_path, text)

    @contextmanager
    def task_lock(self, job_id: str):
        """编辑、准备与发布共享同一文件锁，覆盖多线程及多进程。"""
        path = self._resolve_path(job_id, ".listing.lock")
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    def read_json(self, job_id: str, relative_path: str) -> object:
        """读取任务目录中的 UTF-8 JSON 产物。"""
        path = self._resolve_path(job_id, relative_path)
        return json.loads(path.read_text(encoding="utf-8"))

    def exists(self, job_id: str, relative_path: str) -> bool:
        """返回经过安全路径校验的任务产物是否为普通文件。"""
        return self._resolve_path(job_id, relative_path).is_file()

    def write_bytes(self, job_id: str, relative_path: str, value: bytes) -> Path:
        """将图片等二进制任务产物原子写入当前任务目录。"""
        target = self._resolve_path(job_id, relative_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = target.with_name(f"{target.name}.tmp")
        try:
            temporary_path.write_bytes(value)
            os.replace(temporary_path, target)
        finally:
            temporary_path.unlink(missing_ok=True)
        return target

    def delete_task_artifacts(self, job_id: str) -> None:
        """安全删除一个任务目录；目录不存在时保持幂等。"""
        validate_task_id(job_id)
        task_directory = self.root / job_id
        if task_directory.is_symlink():
            raise ArtifactPathError("任务目录不能是符号链接")
        resolved = task_directory.resolve()
        if not resolved.is_relative_to(self.root):
            raise ArtifactPathError("任务目录不能逃逸输出根目录")
        if resolved.is_dir():
            shutil.rmtree(resolved)

    def delete(self, job_id: str, relative_path: str) -> None:
        """安全删除任务目录内的单个文件；文件不存在时保持幂等。"""
        path = self._resolve_path(job_id, relative_path)
        if path.is_file():
            path.unlink()
        elif path.is_symlink():
            raise ArtifactPathError("不能删除符号链接")

    def _resolve_path(self, job_id: str, relative_path: str) -> Path:
        """校验任务和相对路径后返回不会逃逸任务目录的绝对路径。"""
        validate_task_id(job_id)
        relative = Path(relative_path)
        job_directory = (self.root / job_id).resolve()
        if relative.is_absolute() or PureWindowsPath(relative_path).drive:
            raise ArtifactPathError("任务产物路径必须是相对路径")
        target = (job_directory / relative).resolve()
        if not target.is_relative_to(job_directory):
            raise ArtifactPathError("任务产物路径不能逃逸当前任务目录")
        return target

    def _write_text(self, job_id: str, relative_path: str, text: str) -> Path:
        """先写入同目录临时文件，再原子替换正式文本产物。"""
        target = self._resolve_path(job_id, relative_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=target.parent,
                prefix=f"{target.name}-",
                suffix=".tmp",
                delete=False,
            ) as temporary_file:
                temporary_path = Path(temporary_file.name)
                temporary_file.write(text)
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
            os.replace(temporary_path, target)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
        return target
