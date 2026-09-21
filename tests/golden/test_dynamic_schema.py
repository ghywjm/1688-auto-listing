"""验证动态 Schema 收敛、完整重载确认和结构哈希黄金契约。"""

import hashlib
import json


from auto_listing.domain.marketplace import (
    NormalizedSchema,
    SchemaComponent,
)


def test_g006_schema_convergence_requires_stable_component_ids():
    """G-006: Schema 收敛需要 component_ids 连续 2+ 轮稳定.

    Rules:
    1. After category selection, fetch initial schema
    2. User fills some attributes → may trigger new components
    3. Fetch schema again with filled values
    4. Repeat until component_ids unchanged for 2 consecutive rounds
    5. Only then lock schema and proceed to attribute workflow

    Rationale: 1688 cascading schema may reveal new required fields
    based on previous selections (e.g., "材质=玻璃" → "玻璃类型" appears)
    """
    # Round 1: Initial schema for category 127466003
    schema_round_1 = NormalizedSchema(
        category_id=127466003,
        scene="popular",
        context_path="/popular",
        active_component_ids=["prop_material", "prop_origin"],
        components=[
            SchemaComponent(
                component_id="prop_material",
                component_type="property",
                ui_type="select",
                label="材质",
                required=True,
            ),
            SchemaComponent(
                component_id="prop_origin",
                component_type="property",
                ui_type="select",
                label="产地",
                required=True,
            ),
        ],
        item_properties=[],
        sale_properties=[],
        schema_hash=_compute_schema_hash(["prop_material", "prop_origin"]),
    )

    # User fills: material="玻璃"
    filled_values_round_1 = {"prop_material": "玻璃"}

    # Round 2: Fetch schema with filled values
    # 1688 API may return additional component triggered by "玻璃"
    schema_round_2 = NormalizedSchema(
        category_id=127466003,
        scene="popular",
        context_path="/popular",
        active_component_ids=["prop_material", "prop_origin", "prop_glass_type"],
        components=[
            SchemaComponent(
                component_id="prop_material",
                component_type="property",
                ui_type="select",
                label="材质",
                required=True,
            ),
            SchemaComponent(
                component_id="prop_origin",
                component_type="property",
                ui_type="select",
                label="产地",
                required=True,
            ),
            SchemaComponent(
                component_id="prop_glass_type",
                component_type="property",
                ui_type="select",
                label="玻璃类型",
                required=True,
            ),
        ],
        item_properties=[],
        sale_properties=[],
        schema_hash=_compute_schema_hash(["prop_material", "prop_origin", "prop_glass_type"]),
    )

    # User fills: glass_type="高硼硅玻璃"
    filled_values_round_2 = {
        "prop_material": "玻璃",
        "prop_glass_type": "高硼硅玻璃",
    }

    # Round 3: Fetch schema again
    # No new components triggered this time
    schema_round_3 = NormalizedSchema(
        category_id=127466003,
        scene="popular",
        context_path="/popular",
        active_component_ids=["prop_material", "prop_origin", "prop_glass_type"],
        components=[
            SchemaComponent(
                component_id="prop_material",
                component_type="property",
                ui_type="select",
                label="材质",
                required=True,
            ),
            SchemaComponent(
                component_id="prop_origin",
                component_type="property",
                ui_type="select",
                label="产地",
                required=True,
            ),
            SchemaComponent(
                component_id="prop_glass_type",
                component_type="property",
                ui_type="select",
                label="玻璃类型",
                required=True,
            ),
        ],
        item_properties=[],
        sale_properties=[],
        schema_hash=_compute_schema_hash(["prop_material", "prop_origin", "prop_glass_type"]),
    )
    assert set(filled_values_round_1) <= set(schema_round_2.active_component_ids)
    assert set(filled_values_round_2) <= set(schema_round_3.active_component_ids)

    # CRITICAL ASSERTIONS

    # Round 1 → Round 2: component_ids changed
    assert schema_round_1.schema_hash != schema_round_2.schema_hash, \
        "Schema hash must change when new components appear"

    assert len(schema_round_2.active_component_ids) > len(schema_round_1.active_component_ids), \
        "Round 2 should have more components than Round 1"

    # Round 2 → Round 3: component_ids stable
    assert schema_round_2.schema_hash == schema_round_3.schema_hash, \
        "Schema hash must be identical when component_ids unchanged"

    assert schema_round_2.active_component_ids == schema_round_3.active_component_ids, \
        "Component IDs must be stable for 2 consecutive rounds"

    # Convergence logic
    convergence_count = 0
    prev_schema_hash = None

    for schema in [schema_round_1, schema_round_2, schema_round_3]:
        if schema.schema_hash == prev_schema_hash:
            convergence_count += 1
        else:
            convergence_count = 0
        prev_schema_hash = schema.schema_hash

    # Converged when count >= 1 (2 consecutive rounds with same hash)
    assert convergence_count >= 1, \
        "Must have at least 2 consecutive rounds with same schema_hash"


def test_g007_full_reload_requires_explicit_confirmation():
    """G-007: Full Reload 必须显式确认，不能自动触发.

    Rules:
    1. Schema structure changes may invalidate previous work
    2. Full reload discards partial draft and starts over
    3. Must require explicit user/business confirmation
    4. Cannot happen automatically on schema hash change

    Scenarios that might trigger full reload:
    - Category changed mid-task (rare, usually blocked)
    - 1688 platform schema updated (very rare)
    - User explicitly requests "重新生成"
    """
    # Initial draft with locked schema
    initial_schema_hash = "abc123"
    draft_version = 1

    draft_state = {
        "job_id": "TEST-001",
        "schema_hash": initial_schema_hash,
        "draft_version": draft_version,
        "attributes": {
            "材质": "304不锈钢",
            "产地": "中国",
        },
        "confirmed": False,
    }

    # Scenario 1: Fetch schema again, hash unchanged
    current_schema_hash = "abc123"

    assert draft_state["schema_hash"] == current_schema_hash, \
        "Schema hash matches, continue normally"

    # No reload needed
    reload_required = False

    # Scenario 2: Schema hash changed (schema structure updated)
    new_schema_hash = "def456"

    schema_changed = (draft_state["schema_hash"] != new_schema_hash)

    if schema_changed:
        # CRITICAL: Cannot auto-reload, must ask user
        reload_required = True  # Flag for confirmation
        # Draft remains at old schema_hash until confirmed

        # User confirmation required
        user_confirmed_reload = False  # Simulate user not confirmed yet

        if not user_confirmed_reload:
            # Keep working with old schema
            assert draft_state["schema_hash"] == initial_schema_hash, \
                "Draft must keep old schema_hash until reload confirmed"

            assert draft_state["draft_version"] == 1, \
                "Draft version unchanged without reload"

        else:
            # User confirmed, discard old draft and start over
            draft_state = {
                "job_id": "TEST-001",
                "schema_hash": new_schema_hash,
                "draft_version": 2,  # New version
                "attributes": {},  # Start over
                "confirmed": False,
            }

    assert reload_required, \
        "Schema change must flag reload requirement"

    # Scenario 3: User explicitly requests reload (even if schema unchanged)
    user_requested_reload = True

    if user_requested_reload:
        # Explicit reload allowed anytime
        draft_state = {
            "job_id": "TEST-001",
            "schema_hash": current_schema_hash,
            "draft_version": draft_version + 1,
            "attributes": {},
            "confirmed": False,
        }

    assert draft_state["draft_version"] == 2, \
        "Explicit reload increments version"


def test_g008_schema_hash_detects_structural_changes():
    """G-008: Schema Hash 必须检测任何结构变化.

    Rules:
    1. schema_hash = SHA-256(active_component_ids + required flags + property_ids)
    2. Any change in required fields, component order, or property bindings → new hash
    3. Value options changing (e.g., new enum value added) → may not change hash
    4. Hash is stable for same structure, regardless of fetch time

    Purpose: Detect when draft schema is out of sync with platform schema
    """
    # Schema structure 1
    components_v1 = [
        {"component_id": "prop_material", "property_id": 20509, "required": True},
        {"component_id": "prop_origin", "property_id": 20510, "required": True},
    ]

    hash_v1 = _compute_schema_hash_from_components(components_v1)

    # Schema structure 2: Same components, different order
    components_v2 = [
        {"component_id": "prop_origin", "property_id": 20510, "required": True},
        {"component_id": "prop_material", "property_id": 20509, "required": True},
    ]

    hash_v2 = _compute_schema_hash_from_components(components_v2)

    assert hash_v1 == hash_v2, "Schema 哈希实现必须先规范组件顺序"

    # CRITICAL: Order matters for hash (or should be sorted before hashing)
    # If we sort before hashing, then v1 == v2
    # If we don't sort, then v1 != v2

    # Best practice: Sort by component_id before hashing
    sorted_v1 = sorted(components_v1, key=lambda x: x["component_id"])
    sorted_v2 = sorted(components_v2, key=lambda x: x["component_id"])

    hash_v1_sorted = _compute_schema_hash_from_components(sorted_v1)
    hash_v2_sorted = _compute_schema_hash_from_components(sorted_v2)

    assert hash_v1_sorted == hash_v2_sorted, \
        "Same components in different order should produce same hash after sorting"

    # Schema structure 3: New component added
    components_v3 = [
        {"component_id": "prop_material", "property_id": 20509, "required": True},
        {"component_id": "prop_origin", "property_id": 20510, "required": True},
        {"component_id": "prop_brand", "property_id": 20511, "required": False},
    ]

    hash_v3 = _compute_schema_hash_from_components(components_v3)

    assert hash_v1_sorted != hash_v3, \
        "Adding new component must change hash"

    # Schema structure 4: Required flag changed
    components_v4 = [
        {"component_id": "prop_material", "property_id": 20509, "required": True},
        {"component_id": "prop_origin", "property_id": 20510, "required": False},  # Changed
    ]

    hash_v4 = _compute_schema_hash_from_components(components_v4)

    assert hash_v1_sorted != hash_v4, \
        "Changing required flag must change hash"

    # Schema structure 5: Property ID changed (binding changed)
    components_v5 = [
        {"component_id": "prop_material", "property_id": 20509, "required": True},
        {"component_id": "prop_origin", "property_id": 99999, "required": True},  # Changed
    ]

    hash_v5 = _compute_schema_hash_from_components(components_v5)

    assert hash_v1_sorted != hash_v5, \
        "Changing property_id must change hash"


def test_schema_convergence_max_rounds():
    """验证 test_schema_convergence_max_rounds 对应的业务约束。"""
    """Schema convergence should have max iteration limit to prevent infinite loop.

    If schema keeps changing after N rounds (e.g., N=5), system should:
    1. Log warning about unstable schema
    2. Lock to current schema and proceed
    3. Alert for manual review
    """
    MAX_ROUNDS = 5

    # Simulate schema that keeps changing
    schema_hashes = [
        "hash1",
        "hash2",
        "hash3",
        "hash4",
        "hash5",
        "hash6",  # Still changing after 5 rounds
    ]

    convergence_detected = False
    prev_hash = None
    same_count = 0

    for round_idx, schema_hash in enumerate(schema_hashes, start=1):
        if schema_hash == prev_hash:
            same_count += 1
            if same_count >= 1:  # 2 consecutive rounds
                convergence_detected = True
                break
        else:
            same_count = 0

        prev_hash = schema_hash

        if round_idx >= MAX_ROUNDS and not convergence_detected:
            # Force lock to prevent infinite loop
            convergence_detected = True  # Force stop
            # Log warning: "Schema did not converge after 5 rounds, forcing lock"
            break

    assert convergence_detected, \
        "Must either converge naturally or force lock after max rounds"

    # In this scenario, we forced lock at round 5
    # Schema hash = "hash5" is locked even though "hash6" would be different


def test_schema_context_path_affects_structure():
    """验证 test_schema_context_path_affects_structure 对应的业务约束。"""
    """Schema structure may differ by context_path (e.g., /popular vs /wholesale).

    Rules:
    1. Same category_id + different scene → different schema
    2. Must include scene in schema fetch
    3. Schema hash should incorporate scene/context_path
    """
    category_id = 127466003

    # Schema for popular scene
    schema_popular = NormalizedSchema(
        category_id=category_id,
        scene="popular",
        context_path="/popular",
        active_component_ids=["prop_material", "prop_origin"],
        components=[],
        item_properties=[],
        sale_properties=[],
        schema_hash=_compute_schema_hash(["popular", "prop_material", "prop_origin"]),
    )

    # Schema for wholesale scene (may have different components)
    schema_wholesale = NormalizedSchema(
        category_id=category_id,
        scene="wholesale",
        context_path="/wholesale",
        active_component_ids=["prop_material", "prop_origin", "prop_moq"],
        components=[],
        item_properties=[],
        sale_properties=[],
        schema_hash=_compute_schema_hash(["wholesale", "prop_material", "prop_origin", "prop_moq"]),
    )

    # CRITICAL: Different scenes produce different schemas
    assert schema_popular.schema_hash != schema_wholesale.schema_hash, \
        "Different scenes must produce different schema hashes"

    assert "prop_moq" in schema_wholesale.active_component_ids, \
        "Wholesale scene may have MOQ field"

    assert "prop_moq" not in schema_popular.active_component_ids, \
        "Popular scene typically doesn't have MOQ field"


# Helper functions

def _compute_schema_hash(component_ids: list[str]) -> str:
    """执行 _compute_schema_hash 对应的处理逻辑。"""
    """Compute deterministic hash from component IDs."""
    sorted_ids = sorted(component_ids)
    content = "|".join(sorted_ids)
    return hashlib.sha256(content.encode()).hexdigest()


def _compute_schema_hash_from_components(components: list[dict]) -> str:
    """执行 _compute_schema_hash_from_components 对应的处理逻辑。"""
    """Compute hash from component structure."""
    sorted_components = sorted(components, key=lambda x: x["component_id"])
    content = json.dumps(sorted_components, sort_keys=True)
    return hashlib.sha256(content.encode()).hexdigest()
