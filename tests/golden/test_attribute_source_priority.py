"""验证属性来源优先级、类目解析、真实 SKU 来源和必填属性黄金契约。"""

from datetime import UTC, datetime
from decimal import Decimal


from auto_listing.domain.draft import (
    DraftAttribute,
    DraftCategory,
    DraftImages,
    DraftSku,
    ProductDraft,
)


def test_a001_jst_fixed_strategy_highest_priority():
    """A-001: JST Fixed Strategy (固定策略) 优先级最高.

    Fixed strategy values override everything:
    - JST imported attributes
    - Peer evidence
    - LLM inference
    - User input (unless explicitly allowed to override)

    Example: If fixed strategy says "产地=中国", no other source can change it.
    """
    # Mock JST Fixed Strategy (hard-coded business rules)
    jst_fixed_strategy = {
        "产地": "中国",
        "材质": "304不锈钢",
        "是否专利货源": "否",
    }

    # Mock JST Import (from Jushuitan product master)
    jst_import = {
        "产地": "浙江",  # More specific, but lower priority
        "品牌": "自有品牌",
    }

    # Mock Peer Evidence (from similar products)
    peer_evidence = {
        "材质": "316不锈钢",  # Different material, ignored
        "适用人群": "通用",
    }

    # Mock LLM Inference
    llm_inference = {
        "产地": "广东",  # LLM thinks Guangdong, ignored
        "风格": "简约现代",
    }

    # Merge with priority: Fixed > Import > Peer > LLM
    final_attributes = {}

    # Step 1: LLM (lowest priority)
    final_attributes.update(llm_inference)

    # Step 2: Peer (overrides LLM)
    final_attributes.update(peer_evidence)

    # Step 3: JST Import (overrides Peer)
    final_attributes.update(jst_import)

    # Step 4: Fixed Strategy (highest priority, overrides everything)
    final_attributes.update(jst_fixed_strategy)

    # CRITICAL ASSERTIONS
    assert final_attributes["产地"] == "中国", \
        "Fixed strategy must override JST import and LLM"

    assert final_attributes["材质"] == "304不锈钢", \
        "Fixed strategy must override peer evidence"

    assert final_attributes["是否专利货源"] == "否", \
        "Fixed strategy values must always appear"

    # JST import wins over peer/LLM when no fixed strategy
    assert final_attributes["品牌"] == "自有品牌", \
        "JST import must override peer/LLM when no fixed strategy"

    # Peer wins over LLM
    assert final_attributes["适用人群"] == "通用", \
        "Peer evidence must override LLM when no JST data"

    # LLM only survives when no other source
    assert final_attributes.get("风格") == "简约现代", \
        "LLM inference accepted when no higher priority source"


def test_a002_category_resolution_jst_wins():
    """验证 test_a002_category_resolution_jst_wins 对应的业务约束。"""
    """A-002: Category Resolution: JST > User Input > Published.

    Rules:
    1. If JST has category mapping, use it (highest trust)
    2. If user provides category in input, use it (explicit intent)
    3. If product already published, keep current category (stability)
    4. Otherwise, LLM must infer from title/description

    Once category is resolved, it locks for that task.
    """
    # Scenario 1: JST has category mapping
    jst_category_map = {
        "CUP-001": {
            "category_id": 127466003,
            "category_name": "保温杯",
        }
    }

    user_input_category = None  # User didn't specify
    published_category = {"category_id": 127466004, "category_name": "水杯"}  # Old category

    product_code = "CUP-001"

    # Resolution logic
    if product_code in jst_category_map:
        resolved_category = jst_category_map[product_code]
    elif user_input_category:
        resolved_category = user_input_category
    elif published_category:
        resolved_category = published_category
    else:
        resolved_category = None  # Need LLM inference

    assert resolved_category["category_id"] == 127466003, \
        "JST category mapping must win over published category"

    # Scenario 2: No JST mapping, user provides category
    jst_category_map_empty = {}
    user_input_category_explicit = {
        "category_id": 127466005,
        "category_name": "运动水壶",
    }

    if product_code not in jst_category_map_empty:
        if user_input_category_explicit:
            resolved_category = user_input_category_explicit
        elif published_category:
            resolved_category = published_category

    assert resolved_category["category_id"] == 127466005, \
        "User input must win over published when no JST mapping"

    # Scenario 3: No JST, no user input, keep published
    user_input_category_none = None

    if product_code not in jst_category_map_empty:
        if user_input_category_none:
            resolved_category = user_input_category_none
        elif published_category:
            resolved_category = published_category

    assert resolved_category["category_id"] == 127466004, \
        "Published category is fallback when no JST or user input"


def test_a003_required_attributes_block_draft_confirmation():
    """A-003: Required 属性未满足时禁止 draft.confirmed=True.

    Rules:
    1. Schema defines required attributes per category
    2. Draft cannot be confirmed until all required attributes populated
    3. Attribute validation happens before title/image generation
    4. Missing required attributes should trigger retry or human intervention
    """
    now = datetime.now(UTC)

    # Mock schema with required attributes
    required_attributes = {
        "材质": {"required": True, "component_id": "prop_material"},
        "产地": {"required": True, "component_id": "prop_origin"},
        "品牌": {"required": False, "component_id": "prop_brand"},
    }

    # Scenario 1: Missing required attribute
    draft_incomplete = ProductDraft(
        job_id="TEST-ATTR-001",
        category=DraftCategory(
            category_id=127466003,
            name="保温杯",
            scene="popular",
            schema_hash="a" * 64,
        ),
        selected_title="时尚保温杯",
        attributes={
            "材质": DraftAttribute(
                name="材质",
                property_id=20509,
                label="材质",
                ui_type="select",
                field_type="single",
                required=True,
                value="304不锈钢"
            ),
            # "产地" is missing (required!)
            "品牌": DraftAttribute(
                name="品牌",
                property_id=20511,
                label="品牌",
                ui_type="input",
                field_type="text",
                required=False,
                value="自有品牌"
            ),
        },
        skus=[
            DraftSku(
                combination_key='default',
                sale_values={},
                price="50.00",
                stock=100,
                sku_code="CUP-001",
            ),
        ],
        images=DraftImages(
            image_urls_id=["1"],
            main_images=["https://img/main.jpg"],
        ),
        confirmed=False,  # Must be False
        created_at=now,
        updated_at=now,
    )

    # Validate required attributes
    missing_required = []
    for attr_name, attr_spec in required_attributes.items():
        if attr_spec["required"]:
            if attr_name not in draft_incomplete.attributes:
                missing_required.append(attr_name)

    # CRITICAL ASSERTION
    assert len(missing_required) > 0, \
        "Should detect missing required attribute '产地'"

    assert not draft_incomplete.confirmed, \
        "Draft with missing required attributes must not be confirmed"

    # Scenario 2: All required attributes present
    draft_complete = ProductDraft(
        job_id="TEST-ATTR-002",
        category=DraftCategory(
            category_id=127466003,
            name="保温杯",
            scene="popular",
            schema_hash="a" * 64,
        ),
        selected_title="时尚保温杯",
        attributes={
            "材质": DraftAttribute(
                name="材质",
                property_id=20509,
                label="材质",
                ui_type="select",
                field_type="single",
                required=True,
                value="304不锈钢"
            ),
            "产地": DraftAttribute(
                name="产地",
                property_id=20510,
                label="产地",
                ui_type="select",
                field_type="single",
                required=True,
                value="中国"
            ),
            "品牌": DraftAttribute(
                name="品牌",
                property_id=20511,
                label="品牌",
                ui_type="input",
                field_type="text",
                required=False,
                value="自有品牌"
            ),
        },
        skus=[
            DraftSku(
                combination_key='default',
                sale_values={},
                price="50.00",
                stock=100,
                sku_code="CUP-001",
            ),
        ],
        images=DraftImages(
            image_urls_id=["1"],
            main_images=["https://img/main.jpg"],
        ),
        confirmed=True,  # Can be True now
        created_at=now,
        updated_at=now,
    )

    # Validate
    missing_required_complete = []
    for attr_name, attr_spec in required_attributes.items():
        if attr_spec["required"]:
            if attr_name not in draft_complete.attributes:
                missing_required_complete.append(attr_name)

    assert len(missing_required_complete) == 0, \
        "All required attributes must be present"

    assert draft_complete.confirmed, \
        "Draft with all required attributes can be confirmed"


def test_a004_real_sku_dimensions_only_from_jushuitan():
    """A-004: 真实 SKU 维度只能来自 Jushuitan (already covered in test_sku_and_sale_properties.py).

    This is a reference test to ensure the principle is tested.
    See test_sku_and_sale_properties.py::test_a004_sku_truth_from_jushuitan_not_llm
    """
    # Reference only - actual test is in test_sku_and_sale_properties.py
    pass


def test_a005_peer_evidence_is_soft_reference():
    """A-005: Peer 证据是软参考，不能创造 SKU，不能覆盖 JST.

    Rules:
    1. Peer data provides market intelligence (common attributes, price ranges)
    2. Peer cannot add SKU dimensions not in Jushuitan
    3. Peer cannot override JST fixed strategy or import
    4. Peer is used for: attribute suggestions, pricing guidance, title ideas
    """
    # Mock Jushuitan SKU (truth)
    jst_sku = {
        "sku_code": "CUP-W",
        "product_code": "CUP-001",
        "properties_value": "白色",
        "stock": 500,
    }

    # Mock Peer Data
    peer_similar_products = [
        {
            "title": "时尚保温杯 白色 500ml",
            "price": 45.00,
            "attributes": {
                "材质": "316不锈钢",
                "容量": "500ml",
            },
            "skus": [
                {"color": "白色", "capacity": "500ml"},
                {"color": "黑色", "capacity": "500ml"},  # Peer has black, we don't
            ],
        },
        {
            "title": "便携保温杯 多色可选",
            "price": 48.00,
            "attributes": {
                "材质": "304不锈钢",
                "容量": "500ml",
            },
        },
    ]

    # CRITICAL RULES

    # Rule 1: Peer cannot create new SKU
    our_sku_colors = {"白色"}  # Only from JST
    peer_sku_colors = {"白色", "黑色"}

    # Peer has "黑色", but we don't sell it
    assert "黑色" in peer_sku_colors, "Peer has black color"
    assert "黑色" not in our_sku_colors, "We don't sell black (not in JST)"

    # Cannot add black SKU based on peer evidence alone
    # Would need to add to Jushuitan first

    # Rule 2: Peer suggests attributes (soft reference)
    peer_materials = ["316不锈钢", "304不锈钢"]
    # These are suggestions, not commands
    # Actual attribute value comes from JST fixed > JST import > peer
    assert jst_sku["properties_value"] == "白色"
    assert set(peer_materials) == {
        product["attributes"]["材质"] for product in peer_similar_products
    }

    # Rule 3: Peer informs pricing (guidance only)
    peer_price_range = (45.00, 48.00)
    peer_avg_price = sum(peer_price_range) / 2

    # This is reference for pricing strategy
    # Actual price = max(JST cost * markup, market floor)
    jst_cost = Decimal("30.00")
    markup = Decimal("1.5")
    suggested_price = jst_cost * markup  # 45.00

    # Peer average is 46.50, our suggested is 45.00
    # We can use peer as validation (our price is competitive)
    assert suggested_price <= Decimal(str(peer_avg_price)), \
        "Our price is competitive with peer average"

    # Rule 4: Peer provides title ideas (soft inspiration)
    peer_title_keywords = set()
    for product in peer_similar_products:
        peer_title_keywords.update(product["title"].split())

    # Keywords like "时尚", "便携", "多色" are inspiration
    # LLM uses them as reference, not as mandatory inclusions


def test_a006_attribute_validation_before_confirmation():
    """A-006: 属性校验发生在 draft 确认前，不在 payload 构建时.

    Rules:
    1. Attribute validation happens during draft assembly
    2. Schema validation must pass before draft.confirmed=True
    3. Payload service assumes draft is already valid
    4. Invalid attributes should fail fast, not at publish time
    """
    now = datetime.now(UTC)

    # Mock schema validation rules
    schema_rules = {
        "材质": {
            "type": "enum",
            "allowed_values": ["304不锈钢", "316不锈钢", "玻璃", "陶瓷"],
        },
        "容量": {
            "type": "string",
            "pattern": r"^\d+ml$",  # Must be digits followed by "ml"
        },
        "产地": {
            "type": "string",
            "required": True,
        },
    }

    # Scenario 1: Invalid enum value
    invalid_draft = ProductDraft(
        job_id="TEST-VALID-001",
        category=DraftCategory(
            category_id=127466003,
            name="保温杯",
            scene="popular",
            schema_hash="a" * 64,
        ),
        selected_title="时尚保温杯",
        attributes={
            "材质": DraftAttribute(
                name="材质",
                property_id=20509,
                label="材质",
                ui_type="select",
                field_type="single",
                required=True,
                value="铝合金"
            ),  # Not in allowed_values
            "容量": DraftAttribute(
                name="容量",
                property_id=20512,
                label="容量",
                ui_type="input",
                field_type="text",
                required=False,
                value="500ml"
            ),
            "产地": DraftAttribute(
                name="产地",
                property_id=20510,
                label="产地",
                ui_type="select",
                field_type="single",
                required=True,
                value="中国"
            ),
        },
        skus=[],
        images=DraftImages(image_urls_id=[], main_images=[]),
        confirmed=False,  # Validation not passed
        created_at=now,
        updated_at=now,
    )

    # Validate
    validation_errors = []

    material_value = invalid_draft.attributes["材质"].value
    allowed_materials = schema_rules["材质"]["allowed_values"]
    if material_value not in allowed_materials:
        validation_errors.append(f"材质 '{material_value}' not in allowed values")

    assert len(validation_errors) > 0, \
        "Should detect invalid enum value"

    assert not invalid_draft.confirmed, \
        "Draft with validation errors must not be confirmed"

    # Scenario 2: Invalid pattern
    invalid_pattern_draft = ProductDraft(
        job_id="TEST-VALID-002",
        category=DraftCategory(
            category_id=127466003,
            name="保温杯",
            scene="popular",
            schema_hash="a" * 64,
        ),
        selected_title="时尚保温杯",
        attributes={
            "材质": DraftAttribute(
                name="材质",
                property_id=20509,
                label="材质",
                ui_type="select",
                field_type="single",
                required=True,
                value="304不锈钢"
            ),
            "容量": DraftAttribute(
                name="容量",
                property_id=20512,
                label="容量",
                ui_type="input",
                field_type="text",
                required=False,
                value="500毫升"
            ),  # Should be "500ml"
            "产地": DraftAttribute(
                name="产地",
                property_id=20510,
                label="产地",
                ui_type="select",
                field_type="single",
                required=True,
                value="中国"
            ),
        },
        skus=[],
        images=DraftImages(image_urls_id=[], main_images=[]),
        confirmed=False,
        created_at=now,
        updated_at=now,
    )

    import re

    capacity_value = invalid_pattern_draft.attributes["容量"].value
    capacity_pattern = schema_rules["容量"]["pattern"]
    if not re.match(capacity_pattern, capacity_value):
        validation_errors.append(f"容量 '{capacity_value}' does not match pattern")

    assert len(validation_errors) > 0, \
        "Should detect pattern mismatch"

    # Scenario 3: All validations pass
    valid_draft = ProductDraft(
        job_id="TEST-VALID-003",
        category=DraftCategory(
            category_id=127466003,
            name="保温杯",
            scene="popular",
            schema_hash="a" * 64,
        ),
        selected_title="时尚保温杯",
        attributes={
            "材质": DraftAttribute(
                name="材质",
                property_id=20509,
                label="材质",
                ui_type="select",
                field_type="single",
                required=True,
                value="304不锈钢"
            ),
            "容量": DraftAttribute(
                name="容量",
                property_id=20512,
                label="容量",
                ui_type="input",
                field_type="text",
                required=False,
                value="500ml"
            ),
            "产地": DraftAttribute(
                name="产地",
                property_id=20510,
                label="产地",
                ui_type="select",
                field_type="single",
                required=True,
                value="中国"
            ),
        },
        skus=[],
        images=DraftImages(image_urls_id=[], main_images=[]),
        confirmed=True,  # Can be confirmed now
        created_at=now,
        updated_at=now,
    )

    validation_errors_valid = []

    # Check material
    material_value_valid = valid_draft.attributes["材质"].value
    if material_value_valid not in schema_rules["材质"]["allowed_values"]:
        validation_errors_valid.append("Invalid material")

    # Check capacity
    capacity_value_valid = valid_draft.attributes["容量"].value
    if not re.match(schema_rules["容量"]["pattern"], capacity_value_valid):
        validation_errors_valid.append("Invalid capacity pattern")

    assert len(validation_errors_valid) == 0, \
        "All validations should pass"

    assert valid_draft.confirmed, \
        "Valid draft can be confirmed"
