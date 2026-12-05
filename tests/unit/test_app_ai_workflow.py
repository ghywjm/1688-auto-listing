"""验证应用只装配当前 Agent 主链所需的生产依赖。"""

from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr

from auto_listing.app import (
    build_draft_assembly_workflow,
    load_or_assemble_draft,
)
from auto_listing.config import Settings
from auto_listing.domain.errors import ExternalConfigurationError
from auto_listing.domain.task import TaskState
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository


def _settings(tmp_path: Path, **values: object) -> Settings:
    """创建不读取本地环境的隔离配置。"""
    return Settings(
        project_root=tmp_path,
        output_dir=Path("output"),
        _env_file=None,
        **values,
    )










def test_build_draft_assembly_requires_all_three_branches(tmp_path: Path) -> None:
    """缺少标题、图片或属性任一分支时不暴露无效汇合入口。"""
    settings = _settings(tmp_path)
    repository = SQLiteTaskRepository(settings.resolved_task_database)

    assert (
        build_draft_assembly_workflow(
            settings,
            repository,
            None,
        )
        is None
    )


def test_agent_draft_reader_reuses_ready_for_publish_draft() -> None:
    """已准备好 Payload 的任务必须复用草稿，不能重新触发汇合副作用。"""
    from types import SimpleNamespace

    expected = object()
    calls = {"load": 0, "assemble": 0}

    class Tasks:
        def load(self, task_id):
            return SimpleNamespace(state=TaskState.READY_FOR_PUBLISH)

    class Drafts:
        def load(self, task_id):
            calls["load"] += 1
            return expected

    class Assembly:
        def assemble(self, task_id):
            calls["assemble"] += 1
            return object()

    result = load_or_assemble_draft(Tasks(), Drafts(), Assembly(), "TASK-1")

    assert result is expected
    assert calls == {"load": 1, "assemble": 0}


def test_agent_draft_reader_reuses_draft_while_assets_are_preparing() -> None:
    """视频或图片准备失败后恢复时必须复用已锁定草稿。"""
    from types import SimpleNamespace

    expected = object()
    calls = {"load": 0, "assemble": 0}

    class Tasks:
        """说明 Tasks 的职责。"""
        def load(self, task_id):
            """说明 load 的职责。"""
            return SimpleNamespace(state=TaskState.ASSET_PREPARING)

    class Drafts:
        """说明 Drafts 的职责。"""
        def load(self, task_id):
            """说明 load 的职责。"""
            calls["load"] += 1
            return expected

    class Assembly:
        """说明 Assembly 的职责。"""
        def assemble(self, task_id):
            """说明 assemble 的职责。"""
            calls["assemble"] += 1
            return object()

    result = load_or_assemble_draft(Tasks(), Drafts(), Assembly(), "TASK-1")

    assert result is expected
    assert calls == {"load": 1, "assemble": 0}
