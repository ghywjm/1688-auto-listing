"""持久化百炼标题本地图片与 1688 相册 URL 的可恢复映射。"""

from __future__ import annotations

from collections.abc import Mapping

from auto_listing.storage.artifact_store import ArtifactStore


class TitleImageStore:
    """读写单任务的标题图片上传成功记录。"""

    _PATH = "title_image_uploads.json"

    def __init__(self, artifact_store: ArtifactStore) -> None:
        """保存底层任务产物存储。"""
        self.artifact_store = artifact_store

    def load(self, job_id: str) -> list[dict[str, str]]:
        """读取已保存的成功映射，损坏结构视为不能安全恢复。"""
        if not self.artifact_store.exists(job_id, self._PATH):
            return []
        value = self.artifact_store.read_json(job_id, self._PATH)
        if not isinstance(value, Mapping) or not isinstance(value.get("uploads"), list):
            raise ValueError("title_image_uploads.json 结构不合法")
        result: list[dict[str, str]] = []
        for item in value["uploads"]:
            if not isinstance(item, Mapping):
                raise ValueError("title_image_uploads.json 包含非对象记录")
            normalized = {
                key: str(item[key])
                for key in ("source_relative_path", "sha256", "file_name", "image_id", "image_url")
                if isinstance(item.get(key), str) and item[key]
            }
            if len(normalized) != 5:
                raise ValueError("title_image_uploads.json 缺少必要字段")
            result.append(normalized)
        return result

    def save(self, job_id: str, uploads: list[dict[str, str]]) -> None:
        """原子保存当前所有成功映射，供任务中断后继续复用。"""
        self.artifact_store.write_json(job_id, self._PATH, {"uploads": uploads})
