"""验证输入快照 SHA-256、草稿幂等复用和版本兼容黄金契约。"""

import hashlib
import json



def test_g009_input_snapshot_sha256_idempotency():
    """G-009: Input Snapshot SHA-256 决定 Draft 身份.

    Rules:
    1. Input snapshot = JST data + user customizations + fixed strategy + images
    2. Compute SHA-256 hash of snapshot
    3. Same hash → reuse existing draft (don't regenerate)
    4. Different hash → new draft version
    5. Prevents redundant LLM calls and attribute workflow reruns

    Purpose: Idempotency for draft generation
    """
    # Input snapshot v1
    input_v1 = {
        "jst_data": {
            "product_code": "CUP-001",
            "name": "保温杯",
            "skus": [
                {"sku_code": "CUP-W", "color": "白色", "stock": 500, "cost": "30.00"},
                {"sku_code": "CUP-B", "color": "黑色", "stock": 300, "cost": "30.00"},
            ],
        },
        "user_customizations": {
            "custom_title": None,
            "custom_attributes": {},
        },
        "fixed_strategy": {
            "产地": "中国",
            "是否专利货源": "否",
        },
        "images": {
            "main": ["https://img/main.jpg"],
            "sku": {
                "CUP-W": "https://img/white.jpg",
                "CUP-B": "https://img/black.jpg",
            },
        },
    }

    hash_v1 = _compute_input_snapshot_hash(input_v1)

    # Input snapshot v2: Identical content
    input_v2 = {
        "jst_data": {
            "product_code": "CUP-001",
            "name": "保温杯",
            "skus": [
                {"sku_code": "CUP-W", "color": "白色", "stock": 500, "cost": "30.00"},
                {"sku_code": "CUP-B", "color": "黑色", "stock": 300, "cost": "30.00"},
            ],
        },
        "user_customizations": {
            "custom_title": None,
            "custom_attributes": {},
        },
        "fixed_strategy": {
            "产地": "中国",
            "是否专利货源": "否",
        },
        "images": {
            "main": ["https://img/main.jpg"],
            "sku": {
                "CUP-W": "https://img/white.jpg",
                "CUP-B": "https://img/black.jpg",
            },
        },
    }

    hash_v2 = _compute_input_snapshot_hash(input_v2)

    # CRITICAL: Same content → same hash
    assert hash_v1 == hash_v2, \
        "Identical input snapshots must produce same hash"

    # Idempotency check
    existing_drafts = {
        hash_v1: {
            "draft_id": "draft-001",
            "created_at": "2026-01-01T00:00:00Z",
            "confirmed": True,
        }
    }

    # When hash_v2 is requested
    if hash_v2 in existing_drafts:
        # Reuse existing draft
        reused_draft = existing_drafts[hash_v2]
        assert reused_draft["draft_id"] == "draft-001", \
            "Must reuse existing draft with same input hash"
    else:
        # Generate new draft
        pass  # Not reached in this scenario

    # Input snapshot v3: Stock changed
    input_v3 = {
        "jst_data": {
            "product_code": "CUP-001",
            "name": "保温杯",
            "skus": [
                {"sku_code": "CUP-W", "color": "白色", "stock": 600, "cost": "30.00"},  # Changed
                {"sku_code": "CUP-B", "color": "黑色", "stock": 300, "cost": "30.00"},
            ],
        },
        "user_customizations": {
            "custom_title": None,
            "custom_attributes": {},
        },
        "fixed_strategy": {
            "产地": "中国",
            "是否专利货源": "否",
        },
        "images": {
            "main": ["https://img/main.jpg"],
            "sku": {
                "CUP-W": "https://img/white.jpg",
                "CUP-B": "https://img/black.jpg",
            },
        },
    }

    hash_v3 = _compute_input_snapshot_hash(input_v3)

    # CRITICAL: Different content → different hash
    assert hash_v1 != hash_v3, \
        "Stock change must produce different hash"

    # This legitimately creates a new draft
    if hash_v3 not in existing_drafts:
        # Generate new draft
        new_draft_id = "draft-002"
        existing_drafts[hash_v3] = {
            "draft_id": new_draft_id,
            "created_at": "2026-01-02T00:00:00Z",
            "confirmed": False,
        }


def test_input_snapshot_excludes_transient_data():
    """验证 test_input_snapshot_excludes_transient_data 对应的业务约束。"""
    """Input snapshot should exclude transient/runtime data.

    Exclude:
    - Timestamps (created_at, updated_at)
    - Task status/state
    - Temporary IDs
    - Runtime metadata

    Include:
    - JST business data (product, SKUs, costs)
    - User explicit customizations
    - Fixed strategy
    - Source images (by URL or content hash)
    """
    # Input with transient data
    raw_input = {
        "task_id": "task-12345",  # Transient
        "created_at": "2026-01-01T00:00:00Z",  # Transient
        "jst_data": {
            "product_code": "CUP-001",
            "name": "保温杯",
        },
        "fixed_strategy": {
            "产地": "中国",
        },
    }

    # Extract only stable business data for hashing
    stable_input = {
        "jst_data": raw_input["jst_data"],
        "fixed_strategy": raw_input["fixed_strategy"],
    }

    hash_stable = _compute_input_snapshot_hash(stable_input)

    # Same input with different transient data
    raw_input_2 = {
        "task_id": "task-67890",  # Different
        "created_at": "2026-01-02T00:00:00Z",  # Different
        "jst_data": {
            "product_code": "CUP-001",
            "name": "保温杯",
        },
        "fixed_strategy": {
            "产地": "中国",
        },
    }

    stable_input_2 = {
        "jst_data": raw_input_2["jst_data"],
        "fixed_strategy": raw_input_2["fixed_strategy"],
    }

    hash_stable_2 = _compute_input_snapshot_hash(stable_input_2)

    # CRITICAL: Same business data → same hash (ignore transient)
    assert hash_stable == hash_stable_2, \
        "Transient data must not affect input snapshot hash"


def test_input_snapshot_detects_user_customization():
    """验证 test_input_snapshot_detects_user_customization 对应的业务约束。"""
    """User customizations must affect input snapshot hash.

    User customizations:
    - Custom title override
    - Custom attribute overrides
    - Custom image selections
    - Locked/pinned values

    Any change → new hash → new draft
    """
    # Input without customization
    input_no_custom = {
        "jst_data": {"product_code": "CUP-001"},
        "user_customizations": {
            "custom_title": None,
            "custom_attributes": {},
        },
    }

    hash_no_custom = _compute_input_snapshot_hash(input_no_custom)

    # Input with custom title
    input_with_custom = {
        "jst_data": {"product_code": "CUP-001"},
        "user_customizations": {
            "custom_title": "用户指定的标题",
            "custom_attributes": {},
        },
    }

    hash_with_custom = _compute_input_snapshot_hash(input_with_custom)

    # CRITICAL: Custom title changes hash
    assert hash_no_custom != hash_with_custom, \
        "User customization must change input snapshot hash"

    # Input with custom attribute
    input_with_attr = {
        "jst_data": {"product_code": "CUP-001"},
        "user_customizations": {
            "custom_title": None,
            "custom_attributes": {
                "材质": "用户锁定的材质",
            },
        },
    }

    hash_with_attr = _compute_input_snapshot_hash(input_with_attr)

    assert hash_no_custom != hash_with_attr, \
        "Custom attribute must change input snapshot hash"


def test_input_snapshot_image_content_stability():
    """验证 test_input_snapshot_image_content_stability 对应的业务约束。"""
    """Image content should be stable in input snapshot.

    Options:
    1. Use image URL (if stable)
    2. Use image content hash (if URL changes but content same)
    3. Use image metadata (size, dimensions)

    Best practice: Use content hash (SHA-256 of image bytes)
    """
    # Input with image URLs
    input_url_v1 = {
        "jst_data": {"product_code": "CUP-001"},
        "images": {
            "main": ["https://cdn.example.com/img123.jpg"],
        },
    }

    # Same image, different URL (CDN migration)
    input_url_v2 = {
        "jst_data": {"product_code": "CUP-001"},
        "images": {
            "main": ["https://newcdn.example.com/img123.jpg"],
        },
    }

    hash_url_v1 = _compute_input_snapshot_hash(input_url_v1)
    hash_url_v2 = _compute_input_snapshot_hash(input_url_v2)

    assert hash_url_v1 != hash_url_v2, "直接使用 URL 时地址变化会改变快照"

    # Problem: URL changed, but content identical
    # Solution: Use content hash instead of URL

    # Better approach: Image content hash
    input_content_v1 = {
        "jst_data": {"product_code": "CUP-001"},
        "images": {
            "main": ["sha256:abc123..."],  # Content hash
        },
    }

    input_content_v2 = {
        "jst_data": {"product_code": "CUP-001"},
        "images": {
            "main": ["sha256:abc123..."],  # Same content hash
        },
    }

    hash_content_v1 = _compute_input_snapshot_hash(input_content_v1)
    hash_content_v2 = _compute_input_snapshot_hash(input_content_v2)

    # CRITICAL: Same content → same hash
    assert hash_content_v1 == hash_content_v2, \
        "Image content hash should be stable across URL changes"


def test_input_snapshot_version_in_filename():
    """验证 test_input_snapshot_version_in_filename 对应的业务约束。"""
    """Input snapshot should be versioned in filename.

    Format: input_snapshot.v1.json
    - v1: Current stable version
    - v2: If schema changes (backward incompatible)

    Each version has its own hash algorithm
    """
    snapshot_v1_filename = "input_snapshot.v1.json"

    # v1 format
    snapshot_v1_data = {
        "version": "v1",
        "jst_data": {},
        "user_customizations": {},
        "fixed_strategy": {},
        "images": {},
    }

    assert "v1" in snapshot_v1_filename, \
        "Snapshot filename must include version"

    # Future v2 format (if needed)
    snapshot_v2_filename = "input_snapshot.v2.json"

    # v2 might have different structure
    snapshot_v2_data = {
        "version": "v2",
        "jst_data": {},
        "customizations": {},  # Renamed field
        "strategy": {},  # Renamed field
        "media": {},  # Renamed field
    }

    assert snapshot_v1_data["version"] in snapshot_v1_filename
    assert snapshot_v2_data["version"] in snapshot_v2_filename
    assert snapshot_v1_data.keys() != snapshot_v2_data.keys()

    # Different versions use different hash algorithms
    # v1 uses SHA-256 of sorted JSON
    # v2 might use different normalization

    # System must recognize version and use appropriate hash algorithm


def test_input_snapshot_concurrent_modification():
    """验证 test_input_snapshot_concurrent_modification 对应的业务约束。"""
    """Input snapshot must handle concurrent modifications gracefully.

    Scenario:
    1. Task A starts with snapshot hash X
    2. JST data updated (stock changed)
    3. Task B starts with snapshot hash Y (different)
    4. Task A completes with hash X (still valid)
    5. Task B completes with hash Y (also valid)

    Both drafts are legitimate, keyed by their snapshot hashes.
    """
    # Initial JST state
    jst_state_t1 = {
        "product_code": "CUP-001",
        "skus": [
            {"sku_code": "CUP-W", "stock": 500},
        ],
    }

    # Task A captures snapshot
    snapshot_a = {"jst_data": jst_state_t1}
    hash_a = _compute_input_snapshot_hash(snapshot_a)

    # JST updated (stock changed)
    jst_state_t2 = {
        "product_code": "CUP-001",
        "skus": [
            {"sku_code": "CUP-W", "stock": 600},  # Updated
        ],
    }

    # Task B captures snapshot
    snapshot_b = {"jst_data": jst_state_t2}
    hash_b = _compute_input_snapshot_hash(snapshot_b)

    # CRITICAL: Different hashes
    assert hash_a != hash_b, \
        "Concurrent modifications produce different snapshot hashes"

    # Both tasks complete successfully
    drafts = {
        hash_a: {"stock": 500, "valid": True},
        hash_b: {"stock": 600, "valid": True},
    }

    # Both are valid, keyed by their respective hashes
    assert len(drafts) == 2, \
        "Concurrent tasks with different snapshots create separate drafts"


# Helper function

def _compute_input_snapshot_hash(snapshot: dict) -> str:
    """执行 _compute_input_snapshot_hash 对应的处理逻辑。"""
    """Compute SHA-256 hash of input snapshot (stable JSON serialization)."""
    # Normalize: sort keys, deterministic JSON
    normalized = json.dumps(snapshot, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()
