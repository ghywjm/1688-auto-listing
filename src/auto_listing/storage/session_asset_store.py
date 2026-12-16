"""提交前 Session 素材的安全、可恢复文件存储。"""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from auto_listing.domain.errors import WorkflowInputError
from auto_listing.domain.session_asset import SessionAsset
from auto_listing.domain.task_input import INPUT_IMAGE_SLOTS, MEASUREMENT_SLOTS, InputSlot
from auto_listing.services.input_upload_service import (
    UploadedInputImage,
    UploadedInputVideo,
    _validate_upload,
    _validate_video,
)

_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]+$")
_VIDEO_SLOTS = frozenset({"main_video", "intro_video"})
_IMAGE_SUFFIX = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}


class SessionAssetStore:
    """在独立根目录中管理 commit 前素材及其 sidecar 元数据。"""

    def __init__(self, root: Path) -> None:
        """初始化当前对象所需的依赖和状态。"""
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def add(
        self,
        session_id: str,
        *,
        slot: InputSlot,
        filename: str,
        content: bytes,
    ) -> SessionAsset:
        """校验并原子保存素材；同 Session、槽位和内容保持幂等。"""
        directory = self._session_directory(session_id)
        directory.mkdir(parents=True, exist_ok=True)
        if slot in INPUT_IMAGE_SLOTS:
            validated, media_type = _validate_upload(
                UploadedInputImage(slot=slot, filename=filename, content=content),
                0,
            )
            suffix = _IMAGE_SUFFIX[media_type]
        elif slot in _VIDEO_SLOTS:
            validated, suffix, media_type = _validate_video(
                UploadedInputVideo(slot=slot, filename=filename, content=content)
            )
        else:
            raise WorkflowInputError(f"不支持的素材槽位：{slot}")

        digest = hashlib.sha256(validated).hexdigest()
        asset_id = f"{slot}_{digest[:24]}"
        if slot in MEASUREMENT_SLOTS:
            # 同一照片可能按不同 SKU 编码命名，快照需保留各自的文件名。
            asset_id += "_" + hashlib.sha256(Path(filename).name.encode()).hexdigest()[:12]
        stored_name = f"{asset_id}{suffix}"
        metadata_path = directory / f"{asset_id}.json"
        if metadata_path.is_file():
            existing = self._read_metadata(metadata_path)
            if existing.sha256 != digest:
                raise WorkflowInputError(f"素材 ID 冲突：{asset_id}")
            return existing

        asset = SessionAsset(
            asset_id=asset_id,
            session_id=session_id,
            slot=slot,
            original_name=Path(filename).name or stored_name,
            media_type=media_type,
            size_bytes=len(validated),
            sha256=digest,
            stored_name=stored_name,
            created_at=datetime.now(UTC),
        )
        self._atomic_write(directory / stored_name, validated)
        self._atomic_write(
            metadata_path,
            asset.model_dump_json(indent=2).encode("utf-8"),
        )
        return asset

    def list(self, session_id: str) -> list[SessionAsset]:
        """按创建时间和素材 ID 稳定列出 Session 素材。"""
        directory = self._session_directory(session_id)
        if not directory.is_dir():
            return []
        assets = [
            self._read_metadata(path)
            for path in directory.glob("*.json")
            if path.is_file()
        ]
        return sorted(assets, key=lambda item: (item.created_at, item.asset_id))

    def get(self, session_id: str, asset_id: str) -> SessionAsset:
        """读取指定素材元数据。"""
        directory = self._session_directory(session_id)
        self._validate_id(asset_id, "素材 ID")
        path = directory / f"{asset_id}.json"
        if not path.is_file():
            raise KeyError(f"SessionAsset {asset_id} not found")
        return self._read_metadata(path)

    def read(self, asset: SessionAsset) -> bytes:
        """读取素材内容并再次校验 SHA-256。"""
        directory = self._session_directory(asset.session_id)
        path = directory / asset.stored_name
        if path.parent != directory or path.is_symlink() or not path.is_file():
            raise WorkflowInputError(f"素材文件不存在：{asset.asset_id}")
        content = path.read_bytes()
        if hashlib.sha256(content).hexdigest() != asset.sha256:
            raise WorkflowInputError(f"素材内容摘要不一致：{asset.asset_id}")
        return content

    def delete(self, session_id: str, asset_id: str) -> bool:
        """幂等删除一份尚未 commit 的素材。"""
        try:
            asset = self.get(session_id, asset_id)
        except KeyError:
            return False
        directory = self._session_directory(session_id)
        (directory / asset.stored_name).unlink(missing_ok=True)
        (directory / f"{asset_id}.json").unlink(missing_ok=True)
        return True

    @staticmethod
    def _read_metadata(path: Path) -> SessionAsset:
        """执行 _read_metadata 对应的处理逻辑。"""
        try:
            return SessionAsset.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise WorkflowInputError(f"Session 素材元数据无法读取：{path.name}") from exc

    def _session_directory(self, session_id: str) -> Path:
        """执行 _session_directory 对应的处理逻辑。"""
        self._validate_id(session_id, "Session ID")
        directory = (self.root / session_id).resolve()
        if directory.parent != self.root or directory.is_symlink():
            raise WorkflowInputError("Session 素材路径不安全")
        return directory

    @staticmethod
    def _validate_id(value: str, label: str) -> None:
        """执行 _validate_id 对应的处理逻辑。"""
        if not _SAFE_ID.fullmatch(value):
            raise WorkflowInputError(f"{label} 只能包含字母、数字、下划线和短横线")

    @staticmethod
    def _atomic_write(path: Path, content: bytes) -> None:
        """执行 _atomic_write 对应的处理逻辑。"""
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{path.name}.", dir=path.parent
        )
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
