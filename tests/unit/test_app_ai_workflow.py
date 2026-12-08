"""验证应用只装配当前 Agent 主链所需的生产依赖。"""

from pathlib import Path


from auto_listing.app import (
    build_draft_assembly_workflow,
)
from auto_listing.config import Settings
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
