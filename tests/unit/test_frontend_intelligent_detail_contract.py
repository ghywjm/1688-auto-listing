"""验证单能力恢复由工作台显式呈现。"""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
PAGE = (ROOT / "frontend/public/workbench-sample.html").read_text(encoding="utf-8")
API = (ROOT / "frontend/public/sample-api.js").read_text(encoding="utf-8")


def test_each_capability_exposes_refresh_resume_and_retry_contracts() -> None:
    """标题、属性和图片都必须使用统一的单能力操作接口。"""
    for action in ("refreshCapability", "resumeCapability", "retryCapability"):
        assert action + ": function" in API
        assert "SampleAPI." + action in PAGE
    assert "/capabilities/" in API


def test_human_action_resolution_keeps_interaction_identity() -> None:
    """人工恢复必须提交服务端 interaction_id 和对应外部任务编号。"""
    assert "latestInteraction.interaction_id" in PAGE
    assert "peer_task_id" in PAGE
    assert "interactionAction.disabled = true" in PAGE
    assert "interactionAction.disabled = false" in PAGE
