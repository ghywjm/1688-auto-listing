"""安全重置已经被远程平台确认失败的 AI 工作流分支缓存。"""

from __future__ import annotations

import shutil

from auto_listing.domain.errors import YamlRunnerError
from auto_listing.domain.states import BranchState, JobState
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.job_store import JobStore


class WorkflowCacheResetService:
    """只清理明确失败分支的远程任务记录和可再生运行产物。"""

    _BRANCH_CONFIGURATION = {
        "title": ("bailian_task_id", "title"),
        "images": ("coze_execute_id", "images"),
    }

    def __init__(self, job_store: JobStore, artifact_store: ArtifactStore) -> None:
        """保存任务状态和任务产物存储依赖。"""
        self.job_store = job_store
        self.artifact_store = artifact_store

    def reset_confirmed_failure(self, job_id: str, branch_name: str) -> object:
        """删除单个确认失败分支缓存，并恢复为可在下次运行重新提交。"""
        configuration = self._BRANCH_CONFIGURATION.get(branch_name)
        if configuration is None:
            raise YamlRunnerError(f"不支持重置的工作流分支：{branch_name}")
        remote_key, directory_name = configuration
        self._remove_branch_directory(job_id, directory_name)
        record = self.job_store.load(job_id)
        remote_ids = dict(record.remote_ids)
        remote_ids.pop(remote_key, None)
        branches = dict(record.branches)
        branches[branch_name] = BranchState.NOT_STARTED
        return self.job_store.save(
            record.model_copy(
                update={
                    "state": JobState.WORKFLOWS_RUNNING,
                    "branches": branches,
                    "remote_ids": remote_ids,
                    "last_error": None,
                }
            ),
            expected_revision=record.revision,
        )

    def _remove_branch_directory(self, job_id: str, directory_name: str) -> None:
        """仅删除当前安全任务目录下的分支运行产物，不影响其他任务数据。"""
        target = self.artifact_store.root / job_id / directory_name
        try:
            shutil.rmtree(target, ignore_errors=True)
        except OSError as exc:
            raise YamlRunnerError(f"清理 {directory_name} 工作流缓存失败") from exc
