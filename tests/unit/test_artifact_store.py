"""验证任务产物路径安全、UTF-8 内容和原子写入。"""

from pathlib import Path

import pytest

from auto_listing.domain.errors import ArtifactPathError
from auto_listing.storage.artifact_store import ArtifactStore


def test_artifact_store_writes_and_reads_utf8_json(tmp_path: Path) -> None:
    """验证任务产物可以在嵌套目录中原子保存并重新读取。"""
    store = ArtifactStore(tmp_path)

    path = store.write_json(
        "JOB-001",
        "schema/normalized.json",
        {"label": "烘焙用纸", "required": True},
    )

    assert path == tmp_path / "JOB-001" / "schema" / "normalized.json"
    assert store.read_json("JOB-001", "schema/normalized.json")["label"] == "烘焙用纸"
    assert list((tmp_path / "JOB-001").rglob("*.tmp")) == []


def test_artifact_store_writes_yaml_text_without_changing_header(tmp_path: Path) -> None:
    """验证已经序列化的中文 YAML 会按原文保存。"""
    store = ArtifactStore(tmp_path)
    text = "# 中文说明\ncategory_id: 125748004\n"

    path = store.write_yaml("JOB-001", "attributes.yaml", text)

    assert path.read_text(encoding="utf-8") == text


@pytest.mark.parametrize("relative_path", ["../escape.json", "C:/escape.json", "/escape.json"])
def test_artifact_store_rejects_unsafe_relative_path(
    tmp_path: Path,
    relative_path: str,
) -> None:
    """验证任务产物不能通过相对或绝对路径逃逸任务目录。"""
    store = ArtifactStore(tmp_path)

    with pytest.raises(ArtifactPathError):
        store.write_json("JOB-001", relative_path, {})
