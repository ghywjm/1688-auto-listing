"""安全并原子地保存任务原始响应、标准化 JSON 和 YAML 产物。"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from pathlib import Path, PureWindowsPath

import yaml

from auto_listing.domain.errors import ArtifactPathError, InvalidJobIdError
from auto_listing.storage.job_store import SAFE_JOB_ID_PATTERN


class ArtifactStore:
    """在每个任务目录内安全读写 JSON 和 YAML 运行产物。"""

    def __init__(self, root: Path) -> None:
        """初始化与 JobStore 相同的任务输出根目录。"""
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

    def read_json(self, job_id: str, relative_path: str) -> object:
        """读取任务目录中的 UTF-8 JSON 产物。"""
        path = self._resolve_path(job_id, relative_path)
        return json.loads(path.read_text(encoding="utf-8"))

    def read_yaml(self, job_id: str, relative_path: str) -> object:
        """安全读取任务目录中的 UTF-8 YAML 产物。"""
        path = self._resolve_path(job_id, relative_path)
        return yaml.safe_load(path.read_text(encoding="utf-8"))

    def exists(self, job_id: str, relative_path: str) -> bool:
        """返回经过安全路径校验的任务产物是否为普通文件。"""
        return self._resolve_path(job_id, relative_path).is_file()

    def write_yaml(self, job_id: str, relative_path: str, text: str) -> Path:
        """将已经序列化且带中文说明的 YAML 原文原子写入。"""
        return self._write_text(job_id, relative_path, text)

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
        if not SAFE_JOB_ID_PATTERN.fullmatch(job_id):
            raise InvalidJobIdError("任务标识只能包含英文字母、数字、短横线和下划线")
        task_directory = self.root / job_id
        if task_directory.is_symlink():
            raise ArtifactPathError("任务目录不能是符号链接")
        resolved = task_directory.resolve()
        if not resolved.is_relative_to(self.root):
            raise ArtifactPathError("任务目录不能逃逸输出根目录")
        if resolved.is_dir():
            shutil.rmtree(resolved)

    def _resolve_path(self, job_id: str, relative_path: str) -> Path:
        """校验任务和相对路径后返回不会逃逸任务目录的绝对路径。"""
        if not SAFE_JOB_ID_PATTERN.fullmatch(job_id):
            raise InvalidJobIdError("任务标识只能包含英文字母、数字、短横线和下划线")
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
