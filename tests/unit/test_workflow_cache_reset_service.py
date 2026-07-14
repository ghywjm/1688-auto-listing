"""验证已确认失败工作流分支的本地缓存重置范围。"""

from pathlib import Path

from auto_listing.domain.states import BranchState, JobState
from auto_listing.services.workflow_cache_reset_service import WorkflowCacheResetService
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.job_store import JobStore


def test_reset_title_failure_only_removes_title_cache_and_remote_id(
    tmp_path: Path,
) -> None:
    """标题失败重置不能影响仍可恢复的 Coze 分支或标题图片映射。"""
    job_store = JobStore(tmp_path)
    artifacts = ArtifactStore(tmp_path)
    created = job_store.create("JOB-1")
    job_store.save(
        created.model_copy(
            update={
                "state": JobState.FAILED,
                "branches": {
                    **created.branches,
                    "title": BranchState.FAILED,
                    "images": BranchState.RUNNING,
                },
                "remote_ids": {
                    "bailian_task_id": "title-old",
                    "coze_execute_id": "coze-keep",
                },
                "last_error": "标题失败",
            }
        ),
        expected_revision=created.revision,
    )
    artifacts.write_json("JOB-1", "title/status.json", {"status": "FAILED"})
    artifacts.write_json("JOB-1", "images/status.json", {"status": "RUNNING"})
    artifacts.write_json("JOB-1", "title_image_uploads.json", {"uploads": []})

    saved = WorkflowCacheResetService(job_store, artifacts).reset_confirmed_failure(
        "JOB-1", "title"
    )

    assert saved.state is JobState.WORKFLOWS_RUNNING
    assert saved.branches["title"] is BranchState.NOT_STARTED
    assert saved.remote_ids == {"coze_execute_id": "coze-keep"}
    assert saved.last_error is None
    assert not artifacts.exists("JOB-1", "title/status.json")
    assert artifacts.exists("JOB-1", "images/status.json")
    assert artifacts.exists("JOB-1", "title_image_uploads.json")
