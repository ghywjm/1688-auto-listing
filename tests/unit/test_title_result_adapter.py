"""验证标题能力结果到旧草稿输入的安全适配。"""

from auto_listing.domain.title_capability import (
    BusinessStatus,
    ExecutionStatus,
    TitleCapabilityResult,
)
from auto_listing.services.title_result_adapter import TitleResultAdapter
from auto_listing.services.title_result_store import TitleResultStore
from auto_listing.storage.artifact_store import ArtifactStore


def _adapter(tmp_path):
    """构造使用临时产物目录的标题结果存储与适配器。"""
    store = TitleResultStore(ArtifactStore(tmp_path))
    return store, TitleResultAdapter(store)


def test_adapter_only_exposes_selected_publishable_title(tmp_path):
    """旧草稿候选中只能出现已通过门禁的选中标题。"""
    store, adapter = _adapter(tmp_path)
    store.save_result(
        "TASK-1",
        TitleCapabilityResult(
            execution_status=ExecutionStatus.COMPLETED,
            business_status=BusinessStatus.PARTIAL_SUCCESS,
            publishable=True,
            selected_title="通过校验的标题",
            best_available_title="通过校验的标题",
            all_candidates=["通过校验的标题", "未通过校验的标题"],
            valid_count=1,
            iterations=2,
        ),
    )

    adapted = adapter.load_title_result_for_draft("TASK-1")

    assert adapted is not None
    assert adapted["candidates"] == ["通过校验的标题"]
    assert adapted["selected"] == "通过校验的标题"


def test_adapter_does_not_expose_candidates_when_gate_fails(tmp_path):
    """业务失败时保留展示值，但不能向旧草稿暴露候选标题。"""
    store, adapter = _adapter(tmp_path)
    store.save_result(
        "TASK-2",
        TitleCapabilityResult(
            execution_status=ExecutionStatus.COMPLETED,
            business_status=BusinessStatus.FAILED,
            publishable=False,
            selected_title=None,
            best_available_title="未通过校验的标题",
            all_candidates=["未通过校验的标题"],
            valid_count=0,
            iterations=4,
            failure_reason="所有候选标题均未通过质量检查",
        ),
    )

    adapted = adapter.load_title_result_for_draft("TASK-2")

    assert adapted is not None
    assert adapted["candidates"] == []
    assert adapted["selected"] is None
    assert adapted["best_available"] == "未通过校验的标题"
