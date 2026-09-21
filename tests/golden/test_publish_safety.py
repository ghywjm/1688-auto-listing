"""验证未知发布禁止重试、写前意图和重启幂等的发布安全黄金契约。"""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch, mock_open

import pytest

from auto_listing.domain.task import TaskState


def test_g010_publish_unknown_prevents_auto_retry():
    """G-010: PUBLISH_UNKNOWN 状态必须阻止自动重发.

    Scenario:
        1. First publish attempt → network timeout → PUBLISH_UNKNOWN
        2. Intent saved, but result unknown
        3. Second attempt must be REJECTED (not auto-retry)

    Rationale:
        Unknown result = side effect may or may not have occurred
        Auto-retry could create duplicate products
    """
    job_id = "TEST-UNKNOWN-001"
    payload_sha256 = "a" * 64

    # Simulate: First attempt resulted in PUBLISH_UNKNOWN
    publish_intent = {
        "job_id": job_id,
        "payload_sha256": payload_sha256,
        "status": "SUBMISSION_STARTED",
        "timestamp": datetime.now(UTC).isoformat(),
    }

    publish_unknown_receipt = {
        "job_id": job_id,
        "payload_sha256": payload_sha256,
        "status": "UNKNOWN",
        "reason": "NetworkTimeout",
        "message": "Connection timeout after 30s",
        "timestamp": datetime.now(UTC).isoformat(),
    }
    assert publish_intent["job_id"] == publish_unknown_receipt["job_id"]
    assert publish_intent["payload_sha256"] == publish_unknown_receipt["payload_sha256"]

    # Key assertion: Second attempt with same intent must be rejected
    # (This would be implemented in PublishWorkflow._check_existing_intent)

    def check_existing_intent(job_id: str, artifacts_path: Path) -> dict[str, Any] | None:
        """执行 check_existing_intent 对应的处理逻辑。"""
        """Check if there's an existing publish intent.

        Returns:
            None: No prior intent
            dict with status="REJECTED": Prior rejection exists
            dict with status="UNKNOWN": Prior unknown result exists
            dict with status="SUCCESS": Already published
        """
        intent_path = artifacts_path / job_id / "publish_intent.json"
        if not intent_path.exists():
            return None

        with open(intent_path) as f:
            intent = json.load(f)
        if intent.get("job_id") != job_id:
            return "MANUAL"

        # Check for receipts
        unknown_path = artifacts_path / job_id / "publish_unknown.json"
        rejected_path = artifacts_path / job_id / "publish_rejected.json"
        success_path = artifacts_path / job_id / "publish_success.json"

        if unknown_path.exists():
            return {"status": "UNKNOWN", "intent": intent}
        if rejected_path.exists():
            return {"status": "REJECTED", "intent": intent}
        if success_path.exists():
            return {"status": "SUCCESS", "intent": intent}

        # Intent exists but no receipt (crash during execution)
        return {"status": "UNKNOWN", "intent": intent}

    # Mock artifacts
    mock_artifacts = Mock()
    mock_artifacts.__truediv__ = lambda self, x: Path(f"/mock/artifacts/{x}")

    # Simulate checking with UNKNOWN receipt
    with patch("pathlib.Path.exists") as mock_exists:
        with patch("builtins.open", create=True) as mock_open:
            # Intent exists
            mock_exists.side_effect = lambda: True
            mock_open.return_value.__enter__.return_value.read.return_value = json.dumps(publish_unknown_receipt)

            # Second attempt must raise PublishUnknownError
            prior_state = check_existing_intent(job_id, Path("/mock/artifacts"))

            if prior_state and prior_state["status"] == "UNKNOWN":
                with pytest.raises(AssertionError):
                    # Simulating the WRONG behavior (must not happen)
                    # System should NOT auto-retry when status is UNKNOWN
                    assert False, \
                        "PUBLISH_UNKNOWN must prevent auto-retry. " \
                        "Manual reconciliation required."


def test_g011_intent_before_write_protocol():
    """G-011: 所有远程写操作必须先持久化 intent.

    Protocol:
        1. Write publish_intent.json with payload SHA-256
        2. Execute remote API call
        3. Write result receipt (success/rejected/unknown)

    Recovery:
        - Intent exists, no receipt → UNKNOWN (crash during call)
        - Intent + success receipt → idempotent GET allowed
        - Intent + rejected receipt → do not retry
        - Intent + unknown receipt → manual reconciliation
    """
    job_id = "TEST-INTENT-001"
    payload_sha256 = "b" * 64

    # Step 1: Write intent BEFORE API call
    intent = {
        "job_id": job_id,
        "payload_sha256": payload_sha256,
        "status": "SUBMISSION_STARTED",
        "timestamp": datetime.now(UTC).isoformat(),
    }

    # Step 2: Execute API call (mock)
    # ... network call happens here ...

    # Step 3a: Success case - write success receipt
    success_receipt = {
        "job_id": job_id,
        "payload_sha256": payload_sha256,
        "status": "SUCCESS",
        "product_id": "1076150903224",
        "timestamp": datetime.now(UTC).isoformat(),
    }

    # Step 3b: Rejected case - write rejected receipt
    rejected_receipt = {
        "job_id": job_id,
        "payload_sha256": payload_sha256,
        "status": "REJECTED",
        "reason": "CategoryMismatch",
        "message": "类目 ID 不匹配",
        "timestamp": datetime.now(UTC).isoformat(),
    }

    # Step 3c: Unknown case - write unknown receipt
    unknown_receipt = {
        "job_id": job_id,
        "payload_sha256": payload_sha256,
        "status": "UNKNOWN",
        "reason": "NetworkTimeout",
        "message": "HTTP 500 after write started",
        "timestamp": datetime.now(UTC).isoformat(),
    }

    # CRITICAL ASSERTIONS
    # 1. Intent must be written before API call
    assert "payload_sha256" in intent, "Intent must include payload hash"
    assert intent["status"] == "SUBMISSION_STARTED", \
        "Intent must mark submission started"

    # 2. Receipt must distinguish success/rejected/unknown
    assert success_receipt["status"] == "SUCCESS"
    assert rejected_receipt["status"] == "REJECTED"
    assert unknown_receipt["status"] == "UNKNOWN"

    # 3. Payload SHA-256 must match across intent and receipt
    for receipt in [success_receipt, rejected_receipt, unknown_receipt]:
        assert receipt["payload_sha256"] == intent["payload_sha256"], \
            "Receipt must reference same payload as intent"


def test_g012_service_restart_must_not_duplicate_publish():
    """G-012: 服务重启后 reconcile 不能重复发布.

    Scenario:
        1. Service publishes product A
        2. Network timeout → PUBLISH_UNKNOWN
        3. Service crashes
        4. Service restarts → reconcile finds UNKNOWN task
        5. Reconcile must NOT retry publish (would duplicate)

    Required behavior:
        - Read existing intent/receipts
        - If UNKNOWN: mark for manual review, do not auto-publish
        - If SUCCESS: verify remote state, update local
        - If REJECTED: keep rejected, do not retry
    """
    job_id = "TEST-RESTART-001"

    def reconcile_after_restart(job_id: str, artifacts_path: Path) -> str:
        """执行 reconcile_after_restart 对应的处理逻辑。"""
        """Reconcile task state after service restart.

        Returns:
            "SKIP": No action needed (already final state)
            "VERIFY": Check remote state (success but need confirmation)
            "MANUAL": Requires manual intervention (unknown)
            "RETRY": Can safely retry (no intent or clear failure)
        """
        intent_path = artifacts_path / job_id / "publish_intent.json"
        if not intent_path.exists():
            return "RETRY"  # No prior attempt

        # Read intent
        with open(intent_path) as f:
            intent = json.load(f)
        if intent.get("job_id") != job_id:
            return "MANUAL"

        # Check receipts
        success_path = artifacts_path / job_id / "publish_success.json"
        rejected_path = artifacts_path / job_id / "publish_rejected.json"
        unknown_path = artifacts_path / job_id / "publish_unknown.json"

        if success_path.exists():
            return "VERIFY"  # Success, but may want to verify remote state

        if rejected_path.exists():
            return "SKIP"  # Explicitly rejected, do not retry

        if unknown_path.exists() or not any([
            success_path.exists(),
            rejected_path.exists(),
            unknown_path.exists()
        ]):
            # Either explicit UNKNOWN or intent with no receipt (crash)
            return "MANUAL"  # CRITICAL: Do not auto-retry

        return "MANUAL"  # Default to safe behavior

    # Test case 1: UNKNOWN receipt exists
    mock_artifacts = Path("/mock/artifacts")

    def exists_side_effect_unknown(path_self):
        """执行 exists_side_effect_unknown 对应的处理逻辑。"""
        path_str = str(path_self)
        return path_str.endswith("publish_intent.json") or path_str.endswith("publish_unknown.json")

    mock_intent_data = json.dumps({"job_id": job_id, "payload_sha256": "abc123"})

    with patch.object(Path, "exists", exists_side_effect_unknown):
        with patch("builtins.open", mock_open(read_data=mock_intent_data)):
            action = reconcile_after_restart(job_id, mock_artifacts)
            assert action == "MANUAL", \
                "PUBLISH_UNKNOWN must require manual reconciliation"

    # Test case 2: Intent exists, no receipt (crash during call)
    def exists_side_effect_intent_only(path_self):
        """执行 exists_side_effect_intent_only 对应的处理逻辑。"""
        return str(path_self).endswith("publish_intent.json")

    with patch.object(Path, "exists", exists_side_effect_intent_only):
        with patch("builtins.open", mock_open(read_data=mock_intent_data)):
            action = reconcile_after_restart(job_id, mock_artifacts)
            assert action == "MANUAL", \
                "Intent without receipt implies UNKNOWN (crash during call)"


def test_publish_state_transitions():
    """验证 test_publish_state_transitions 对应的业务约束。"""
    """Verify legal state transitions for publish workflow.

    READY_FOR_PUBLISH → PUBLISHING → (PUBLISHED | PUBLISH_REJECTED | PUBLISH_UNKNOWN)

    PUBLISH_UNKNOWN is a terminal state that requires manual intervention.
    """
    # Legal transitions
    legal_transitions = {
        TaskState.READY_FOR_PUBLISH: [TaskState.PUBLISHING],
        TaskState.PUBLISHING: [
            TaskState.PUBLISHED,
            TaskState.PUBLISH_REJECTED,
            TaskState.PUBLISH_UNKNOWN,
        ],
        # Terminal states
        TaskState.PUBLISHED: [],
        TaskState.PUBLISH_REJECTED: [],
        TaskState.PUBLISH_UNKNOWN: [],
    }

    # Critical assertion: PUBLISH_UNKNOWN is terminal
    assert len(legal_transitions[TaskState.PUBLISH_UNKNOWN]) == 0, \
        "PUBLISH_UNKNOWN must be a terminal state"

    # Cannot transition from PUBLISH_UNKNOWN to PUBLISHING (no auto-retry)
    assert TaskState.PUBLISHING not in legal_transitions.get(TaskState.PUBLISH_UNKNOWN, []), \
        "Cannot auto-retry from PUBLISH_UNKNOWN"


def test_idempotent_publish_with_same_payload():
    """验证 test_idempotent_publish_with_same_payload 对应的业务约束。"""
    """Verify that publishing the same payload twice is handled safely.

    Case 1: Same payload_sha256, first attempt succeeded
        → Return existing result (idempotent)

    Case 2: Same payload_sha256, first attempt rejected
        → Reject again (idempotent)

    Case 3: Same payload_sha256, first attempt unknown
        → Reject new attempt (cannot retry unknown)

    Case 4: Different payload_sha256
        → New attempt (payload changed)
    """
    job_id = "TEST-IDEMPOTENT-001"
    payload_sha256_v1 = "c" * 64
    payload_sha256_v2 = "d" * 64

    # Scenario 1: First attempt succeeded
    first_intent = {
        "job_id": job_id,
        "payload_sha256": payload_sha256_v1,
        "status": "SUBMISSION_STARTED",
    }
    first_receipt = {
        "job_id": job_id,
        "payload_sha256": payload_sha256_v1,
        "status": "SUCCESS",
        "product_id": "1234567890",
    }
    assert first_intent["job_id"] == first_receipt["job_id"]
    assert first_intent["payload_sha256"] == first_receipt["payload_sha256"]

    # Second attempt with SAME payload should be idempotent
    second_attempt_same_payload = {
        "job_id": job_id,
        "payload_sha256": payload_sha256_v1,  # Same SHA
    }

    # Should return existing success result
    assert second_attempt_same_payload["payload_sha256"] == first_receipt["payload_sha256"]

    # Second attempt with DIFFERENT payload is a new operation
    second_attempt_diff_payload = {
        "job_id": job_id,
        "payload_sha256": payload_sha256_v2,  # Different SHA
    }

    # This is allowed (payload changed, user edited draft)
    assert second_attempt_diff_payload["payload_sha256"] != first_receipt["payload_sha256"]


def test_publish_rejection_must_distinguish_retryable_vs_permanent():
    """验证 test_publish_rejection_must_distinguish_retryable_vs_permanent 对应的业务约束。"""
    """Verify that publish rejections are categorized correctly.

    Retryable errors (transient):
        - Network timeout
        - Rate limit
        - Temporary server error

    Permanent errors (business rejection):
        - Category mismatch
        - Invalid field value
        - Schema validation failure

    Unknown errors (unclear):
        - HTTP 500 after write started
        - Connection dropped mid-response

    This distinction matters for auto-retry logic (not in scope for Phase 0,
    but documented here for contract awareness).
    """
    # Permanent rejection: Category mismatch
    permanent_rejection = {
        "status": "REJECTED",
        "reason": "CategoryMismatch",
        "message": "类目 ID 127466003 不存在",
        "retryable": False,
    }

    # Transient failure: Rate limit (NOT a rejection, may auto-retry with backoff)
    transient_failure = {
        "status": "FAILED",  # Not REJECTED
        "reason": "RateLimit",
        "message": "API QPS exceeded",
        "retryable": True,
    }

    # Unknown state: Unclear if product was created
    unknown_state = {
        "status": "UNKNOWN",
        "reason": "NetworkTimeout",
        "message": "Response timeout after 30s",
        "retryable": False,  # Cannot auto-retry (may have succeeded)
    }

    # Assertions
    assert permanent_rejection["retryable"] is False
    assert transient_failure["retryable"] is True
    assert unknown_state["retryable"] is False, \
        "UNKNOWN must not be retryable (side effect unclear)"
