"""保存部分成果与人工资料，并通过现有安全发布链路继续同一任务。"""

from datetime import UTC, datetime
from hashlib import sha256
from copy import deepcopy
import json
import re
from pathlib import Path

from auto_listing.domain.attribute_facts import JushuitanProductFacts
from auto_listing.domain.draft import (
    DraftAttribute,
    DraftCategory,
    DraftSaleProperty,
    DraftSaleValue,
    DraftSku,
    DraftValidationIssue,
    ProductDraft,
    DraftImages,
    DraftPricing,
    DraftPricingMode,
    DraftVideos,
    MeasurementFiles,
    MeasurementPhotos,
)
from auto_listing.domain.errors import (
    AssetPendingError,
    DraftNotFoundError,
    DraftValidationError,
    PublishPreconditionError,
    RevisionConflictError,
    WorkflowInputError,
)
from auto_listing.domain.listing_review import ListingReview, WorkingProduct
from auto_listing.domain.operations import SpecificationPricingRule
from auto_listing.domain.task import TaskState
from auto_listing.domain.task_input import MEASUREMENT_SLOTS
from auto_listing.services.attribute_result_v2_assembler import build_preflight_data_body
from auto_listing.services.attribute_form_resolver import AttributeFormResolver
from auto_listing.services.draft_validation_service import validate_attribute_values
from auto_listing.services.pricing_sku_compatibility import PricingSkuCompatibilityProtocol
from auto_listing.services.operations_workbook_service import OperationsProfileResolver
from auto_listing.services.schema_service import (
    category_property_visibility,
    merge_sub_schema,
    parse_schema,
)
from auto_listing.services.core_selling_point_service import with_core_selling_point
from auto_listing.services.title_validator import calculate_char_units

REVIEW_PATH = "listing_review.json"
EDITABLE = frozenset(
    {
        "selected_title",
        "attributes",
        "custom_attributes",
        "sale_properties",
        "skus",
        "images",
        "videos",
        "measurement",
        "intelligent_detail",
        "logistics",
        "trade",
        "pricing",
        "customization",
    }
)
PROTECTED_STATES = {
    TaskState.PUBLISHING,
    TaskState.PUBLISHED,
    TaskState.PUBLISH_UNKNOWN,
    TaskState.WORKFLOW_STOPPED,
}


class ListingReviewService:
    """汇总各分支资料并管理人工修订和发布前校验。"""
    def __init__(
        self,
        tasks,
        drafts,
        artifacts,
        category_service=None,
        payload_workflow=None,
        publish_workflow=None,
        input_dir=None,
        operations_workbook=None,
        peer_collector=None,
    ):
        """接入任务、草稿、产物和资料预检依赖。"""
        self.tasks, self.drafts, self.artifacts = tasks, drafts, artifacts
        self.category_service = category_service
        self.payload_workflow, self.publish_workflow = payload_workflow, publish_workflow
        self.input_dir = input_dir
        self.operations_workbook = operations_workbook
        self.peer_collector = peer_collector
        self.image_generation_repository = None

    def _load(self, task_id):
        """读取或初始化任务的审核资料。"""
        if self.artifacts.exists(task_id, REVIEW_PATH):
            review = ListingReview.model_validate(self.artifacts.read_json(task_id, REVIEW_PATH))
            if (
                review.sources.get("pricing") == "manual_candidate"
                and review.product.pricing.mode is DraftPricingMode.QUANTITY
                and review.product.pricing.matched_rule_id.startswith(("AUTO-", "SKU-"))
            ):
                review.manual_fields = [name for name in review.manual_fields if name != "pricing"]
                review.sources["pricing"] = "operations"
            return review
        now = datetime.now(UTC)
        return ListingReview(
            task_id=task_id, product=WorkingProduct(job_id=task_id, created_at=now, updated_at=now)
        )

    def _write(self, review):
        """递增资料版本并持久化。"""
        review.revision += 1
        review.updated_at = datetime.now(UTC)
        self.artifacts.write_json(review.task_id, REVIEW_PATH, review.model_dump(mode="json"))
        return review

    def _check(self, review, revision):
        """检查修改所依据的版本和任务状态。"""
        if review.revision != revision:
            raise RevisionConflictError("商品资料已变化，请刷新后合并修改")
        task = self.tasks.load(review.task_id)
        if task.state in PROTECTED_STATES:
            raise PublishPreconditionError(f"任务处于 {task.state.value}，不能修改或重新发布")
        return task

    def _invalidate(self, review):
        """使旧版确认和发布准备结果失效。"""
        review.confirmed_revision = None
        review.assembled_revision = None
        review.prepared_revision = None
        review.payload_sha256 = None
        review.product.confirmed = False
        task = self.tasks.load(review.task_id)
        if task.state not in PROTECTED_STATES and task.state is not TaskState.REVIEW_REQUIRED:
            self.tasks.save(
                task.model_copy(
                    update={
                        "state": TaskState.REVIEW_REQUIRED,
                        "auto_publish": False,
                        "active_payload_sha256": None,
                    }
                ),
                task.revision,
            )
        elif task.auto_publish:
            self.tasks.save(task.model_copy(update={"auto_publish": False}), task.revision)

    def _apply_input_media(self, review, *, measurements_only=False):
        """将本次任务快照中的视频与验真图交给审核页，保留人工修改。"""
        if not self.input_dir:
            return
        path = Path(self.input_dir) / review.task_id / "input_snapshot.v2.json"
        if not path.is_file():
            return
        files = json.loads(path.read_text(encoding="utf-8"))["files"]
        entries = {e["slot"]: e for e in files if e["slot"] in {"main_video", "intro_video"}}
        if not measurements_only and "videos" not in review.manual_fields:
            videos = {k: entries[k]["relative_path"] for k in ("main_video", "intro_video") if k in entries}
            if videos:
                review.product.videos = DraftVideos(
                    main_video_local_path=videos.get("main_video"),
                    intro_video_local_path=videos.get("intro_video"),
                )
                review.sources["videos"] = "automatic"
        groups = [[e for e in files if e["slot"] == slot] for slot in MEASUREMENT_SLOTS]
        if "measurement" not in review.manual_fields and "trade" not in review.manual_fields:
            logistics = review.product.trade.get("officialLogistics")
            if isinstance(logistics, dict):
                logistics["measuredImageVerify"] = all(groups)
        if "measurement" in review.manual_fields:
            return
        if not all(groups):
            return
        skus = review.product.skus
        choices = {}
        matches = {}
        single_pair = all(len(group) == 1 for group in groups)
        for kind, group in zip(("weight", "dimensions"), groups, strict=True):
            choices[kind] = []
            for entry in group:
                name = entry["original_name"]
                photo = entry["sha256"] + Path(entry["relative_path"]).suffix
                choices[kind].append({"file": photo, "name": name})
                stem = Path(name).stem.casefold()
                code = re.sub(r"[_ -](重量实测图|长宽高实测图|重量|尺寸|长宽高)$", "", stem)
                matched = skus if len(skus) == 1 else [
                    sku for sku in skus if sku.sku_code and sku.sku_code.casefold() in (stem, code)
                ]
                if len(matched) == 1:
                    key = matched[0].combination_key
                    matches.setdefault(key, {"weight": [], "dimensions": []})[kind].append(photo)
        pairs = [
            MeasurementPhotos(sku_key=key, weight=items["weight"][0], dimensions=items["dimensions"][0])
            for key, items in matches.items()
            if len(items["weight"]) == len(items["dimensions"]) == 1
        ]
        # 有多余或无法归属的照片时，保留匹配建议，但须人工确认最终组合。
        complete = all(len(pairs) == len(group) for group in groups)
        review.sources["measurement"] = "input"
        review.pending_measurement = None
        review.measurement_choices = {} if single_pair else choices
        review.measurement_suggestions = [] if complete else pairs
        if complete:
            review.product.measurement = pairs[0] if single_pair else pairs
        else:
            review.product.measurement = None
            if single_pair:
                review.pending_measurement = MeasurementFiles(
                    weight=choices["weight"][0]["file"], dimensions=choices["dimensions"][0]["file"]
                )

    def capture(self, state, *, force=False):
        """自动结果只填未被人工编辑的区块，原始候选始终保留。"""
        task_id = str(state.get("task_id") or "")
        if not task_id:
            return False
        with self.artifacts.task_lock(task_id):
            task = self.tasks.load(task_id)
            if task.state in PROTECTED_STATES:
                return False
            review = self._load(task_id)
            for key in ("category_intent", "category_id", "product_name", "sku_colors", "sku_codes"):
                if state.get(key):
                    review.input_context[key] = state[key]
            if force:
                review.collection_complete = True
            goal = state.get("goal")
            if goal is not None:
                review.publish_policy = str(
                    goal.get("publish_policy", review.publish_policy)
                    if isinstance(goal, dict)
                    else goal.publish_policy
                )
            incoming = {}
            retry_target = state.get("retry_target")
            draft = None if retry_target else state.get("draft")
            if not retry_target and draft is None:
                try:
                    draft = self.drafts.load(task_id)
                except DraftNotFoundError:
                    pass
            if draft is not None:
                incoming.update(
                    draft.model_dump(mode="json") if hasattr(draft, "model_dump") else draft
                )
            for branch, key in (
                ("title", "title_result"),
                ("attributes", "attribute_result"),
            ):
                result = state.get(key)
                if result is None:
                    continue
                raw = result.model_dump(mode="json") if hasattr(result, "model_dump") else result
                if not isinstance(raw, dict):
                    continue
                choice = state.get("review_category")
                replacing = branch == "attributes" and choice and choice.get("scene")
                if replacing:
                    raw = {**raw, "replacement_category": choice}
                review.candidates[branch] = raw
                retried = state.get(
                    "title_retry_count" if branch == "title" else "attribute_retry_count", 0
                )
                if retried:
                    review.capability_retries[branch] = retried
                    if branch in review.retrying_capabilities:
                        review.retrying_capabilities.remove(branch)
                    partial = raw.get("partial_artifacts") or {}
                    if branch == "attributes" and not partial.get("current_schema") and (
                        replacing or not (
                            raw.get("output") or raw.get("selected_attributes")
                            or (partial.get("schema_bundle") or {}).get("raw_schema")
                        )
                    ):
                        review.failures[branch] = raw.get("failure_reason") or "未取得可用的属性表单"
                        continue
                    if branch not in review.pending_candidates:
                        review.pending_candidates.append(branch)
                    if raw.get("publishable"):
                        review.failures.pop(branch, None)
                    else:
                        review.failures[branch] = raw.get("failure_reason") or "人工重试仍未完成"
                    # 人工重试结果只进入候选，不自动覆盖任何当前资料。
                    continue
                if not raw.get("publishable") and raw.get("execution_status") not in {
                    "WAITING_EXTERNAL",
                    "WAITING_USER",
                }:
                    review.manual_required = True
                    review.failures[branch] = raw.get("failure_reason") or "自动结果不完整"
                if branch == "title":
                    incoming["title_candidates"] = (
                        [item["title"] for item in raw["review_candidates"]]
                        if raw.get("review_candidates")
                        else list(
                            dict.fromkeys(
                                title
                                for title in raw.get("all_candidates", [])
                                if calculate_char_units(title) == 60
                            )
                        )
                    )
                    if "custom_attributes" not in review.manual_fields and raw.get("selling_points"):
                        incoming["custom_attributes"] = with_core_selling_point(
                            review.product.custom_attributes, raw["selling_points"]
                        )
                    if raw.get("selected_title"):
                        incoming["selected_title"] = raw["selected_title"]
                else:
                    try:
                        self._collect_attributes(task_id, review, raw, incoming)
                    except (DraftValidationError, ValueError) as exc:
                        review.manual_required = True
                        review.failures["attributes"] = str(exc)
            if state.get("error"):
                review.manual_required = True
                review.failures["workflow"] = str(state["error"])
            if force:
                review.manual_required = True
                for issue in state.get("draft_issues", []):
                    review.failures.setdefault("assembly", str(issue))
            before = review.product.model_dump(mode="json")
            for field, value in incoming.items():
                if (
                    field in WorkingProduct.model_fields
                    and field not in {"job_id", "revision", "created_at", "updated_at", "confirmed"}
                    and field not in review.manual_fields
                ):
                    before[field] = value
                    review.sources[field] = "automatic"
            review.product = WorkingProduct.model_validate(before)
            if not retry_target:
                self._apply_input_media(review)
            if (
                "pricing" in incoming
                and "pricing" not in review.manual_fields
                and review.product.pricing.mode is DraftPricingMode.QUANTITY
            ):
                review.sources["pricing"] = "operations"
            needs_review = review.manual_required or bool(review.manual_fields)
            # 仅在汇合/最终失败时切换任务状态，分支仍运行时只落盘锁定要求。
            if needs_review and force:
                self._invalidate(review)
            elif needs_review and task.auto_publish:
                self.tasks.save(task.model_copy(update={"auto_publish": False}), task.revision)
            if (
                state.get("payload_ready")
                and not needs_review
                and self.artifacts.exists(task_id, "publish_manifest.json")
            ):
                manifest = self.artifacts.read_json(task_id, "publish_manifest.json")
                review.payload_sha256 = manifest["payload_sha256"]
                review.prepared_revision = review.revision + 1
            self._write(review)
            return needs_review

    def remember_context(self, task_id, context, *, collection_complete=False):
        """入参独立于生成结果保存；历史任务也能恢复已知类目。"""
        with self.artifacts.task_lock(task_id):
            review = self._load(task_id)
            before = review.model_dump(mode="json")
            for key in ("category_intent", "category_id", "product_name", "sku_colors", "sku_codes"):
                if context.get(key):
                    review.input_context[key] = context[key]
            if collection_complete:
                review.collection_complete = True
            if review.model_dump(mode="json") != before:
                # 只增加输入上下文不改变商品或撤销已确认的准备版本。
                review.updated_at = datetime.now(UTC)
                self.artifacts.write_json(task_id, REVIEW_PATH, review.model_dump(mode="json"))
            return review

    def resolve_input_category(self, task_id, revision):
        """直接从入参读取官方类目和 Schema，不调用标题、同行或模型。"""
        with self.artifacts.task_lock(task_id):
            review = self._load(task_id)
            self._check(review, revision)
            if self.category_service is None:
                raise PublishPreconditionError("1688 类目服务未配置")
            try:
                category_id = (
                    review.product.category.category_id
                    if review.product.category
                    else review.input_context.get("category_id")
                )
                if not category_id:
                    name = str(review.input_context.get("category_intent") or "").strip()
                    if not name:
                        raise ValueError("缺少入参类目，请先选择发布类目")
                    candidates = self.category_service.search(name.split(">")[-1].strip())
                    review.category_resolution["candidates"] = [
                        c.model_dump(mode="json") for c in candidates
                    ]
                    from auto_listing.agent.attribute_capability_graph import resolve_category_node

                    category_id = resolve_category_node(
                        {
                            "category_name": name,
                            "category_candidates": review.category_resolution["candidates"],
                        },
                        None,
                    )["category_id"]
                category, raw = self.category_service.get_schema_for_category(int(category_id))
                schema = parse_schema(raw, category_id=category.category_id, scene=category.scene)
                self._check(review, revision)
                self._invalidate(review)
                review.product.category = DraftCategory(
                    **category.model_dump(), schema_hash=schema.schema_hash
                )
                self._sync_fields(review.product, schema)
                self.artifacts.write_json(task_id, "review/schema.raw.json", raw)
                review.category_resolution = {
                    "status": "ready", "message": "官方类目表单已读取",
                    "unit_fields": raw["data"].get("cbuUnit", {}).get("fields"),
                }
            except Exception as exc:
                message = str(exc)
                reason = (
                    "1688 授权失效或未授权，暂时无法读取官方类目表单"
                    if "401" in message or "Request need user authorized" in message
                    else "1688 类目接口读取失败，已保留入参类目"
                )
                review.category_resolution.update(status="error", message=reason, detail=message)
            review.issues = self._validate(review.product)
            return self._write(review)

    def _collect_attributes(self, task_id, review, raw, incoming, *, adopting=False):
        """合并属性结果和可用的中间资料。"""
        output = raw.get("output")
        result = None
        if output:
            from auto_listing.domain.attribute_workflows import AttributeWorkflowOutputV2

            result = AttributeWorkflowOutputV2.model_validate(output)
            if result.selected_sku_codes:
                review.input_context["sku_codes"] = result.selected_sku_codes
        partial = raw.get("partial_artifacts") or {}
        if not result and partial.get("matched_sku_codes"):
            review.input_context["sku_codes"] = partial["matched_sku_codes"]
        if partial.get("category_id"):
            review.input_context["category_id"] = partial["category_id"]
        if partial.get("category_candidates"):
            review.category_resolution["candidates"] = partial["category_candidates"]
        bundle = partial.get("schema_bundle") or {}
        schema_raw = partial.get("current_schema") or bundle.get("raw_schema")
        category = partial.get("selected_category") or bundle.get("category")
        if schema_raw and category and (adopting or "category" not in review.manual_fields):
            schema = parse_schema(
                schema_raw, category_id=category["category_id"], scene=category["scene"]
            )
            incoming["category"] = {**category, "schema_hash": schema.schema_hash}
            review.category_resolution["unit_fields"] = schema_raw["data"].get("cbuUnit", {}).get("fields")
            self.artifacts.write_json(task_id, "review/schema.raw.json", schema_raw)
            working = WorkingProduct.model_validate(
                {**review.product.model_dump(mode="json"), **incoming}
            )
            self._sync_fields(working, schema, result.cat_prop if result is not None else None)
            incoming["attributes"], incoming["sale_properties"] = (
                working.attributes,
                working.sale_properties,
            )
        if result is not None:
            from auto_listing.services.attribute_result_v2_assembler import (
                _build_pricing,
                _build_sale_properties,
                _build_sku,
            )

            rule = None
            if "pricing" in review.manual_fields:
                pricing = review.product.pricing
                if pricing.mode is DraftPricingMode.SPECIFICATION or pricing.quantity_ranges:
                    review.failures.pop("operations", None)
            else:
                needs_rule = result.pricing_values.by_quantity
                style_codes = {sku.style_code.strip() for sku in result.sku_table}
                review.failures.pop("operations", None)
                if len(style_codes) != 1 or not all(style_codes):
                    if needs_rule:
                        review.failures["operations"] = (
                            "SKU 存在多个或缺少款式编码，无法匹配运营数量阶梯"
                        )
                elif self.operations_workbook is None:
                    if needs_rule:
                        review.failures["operations"] = "数量报价缺少运营工作簿配置"
                else:
                    style_code = next(iter(style_codes))
                    try:
                        rule = OperationsProfileResolver().resolve_pricing(
                            self.operations_workbook,
                            category_id=result.category_id,
                            style_code=style_code,
                            sku_codes=set(review.input_context.get("sku_codes", [])),
                            quantity_cost=result.quantity_cost,
                        )
                    except WorkflowInputError as exc:
                        review.failures["operations"] = str(exc)
                    else:
                        if rule is None and needs_rule:
                            review.failures["operations"] = (
                                f"款式“{style_code}”没有可用的统一成本或手动报价，请核对聚水潭成本"
                            )
                pricing = _build_pricing(result, pricing_rule=rule)
            incoming["pricing"] = pricing

            if not schema_raw:
                for path in ("schema/preflight.raw.json", "schema.raw.json"):
                    if self.artifacts.exists(task_id, path):
                        schema_raw = self.artifacts.read_json(task_id, path)
                        break
            if not incoming.get("category") and review.product.category is None:
                incoming["category"] = DraftCategory(
                    category_id=result.category_id,
                    name=result.category_name,
                    scene=result.scene,
                    schema_hash=result.workflow_schema_fingerprint,
                )
            if not schema_raw:
                # 旧任务没有 Schema 快照时只回收已有事实；正式准备仍需获取官方规则。
                incoming["attributes"] = {
                    name: DraftAttribute(
                        name=name,
                        property_id=int(name.removeprefix("p-")),
                        label=p.label,
                        ui_type=p.ui_type,
                        field_type="string",
                        required=p.required,
                        customizable=p.customizable,
                        value=p.value,
                        text=p.text,
                    )
                    for name, p in result.cat_prop.items()
                }
                incoming["sale_properties"] = {
                    name: DraftSaleProperty(
                        name=name,
                        property_id=int(name.removeprefix("p-")),
                        label=p.label,
                        required=p.required,
                        support_img=p.support_img,
                        customizable=p.customizable,
                        values=[DraftSaleValue(value=v.value, text=v.text) for v in p.values],
                    )
                    for name, p in result.sale_prop.items()
                }
                incoming["skus"] = [
                    DraftSku(
                        combination_key=s.sku_code,
                        sale_values={a.name: a.value for a in s.sale_attributes},
                        sku_code=s.sku_code,
                        sku_id=s.sku_id,
                        style_code=s.style_code,
                        image_binding_key=s.image_binding_key,
                        stock=s.stock,
                        price=str(s.reference_price)
                        if pricing.mode is DraftPricingMode.SPECIFICATION
                        and s.reference_price
                        else None,
                        **{
                            k: getattr(s, k)
                            for k in ("weight_g", "length_cm", "width_cm", "height_cm")
                            if getattr(s, k)
                        },
                    )
                    for s in result.sku_table
                ]
            if schema_raw:
                schema = parse_schema(
                    schema_raw, category_id=result.category_id, scene=result.scene
                )
                sales = _build_sale_properties(schema, result)
                incoming["sale_properties"] = sales
                skus = []
                for sku in result.sku_table:
                    try:
                        skus.append(_build_sku(sku, sales, pricing, result, rule))
                    except DraftValidationError:
                        sale_values = {}
                        for attr in sku.sale_attributes:
                            prop = sales.get(attr.name)
                            if prop:
                                value = next((v for v in prop.values if v.text == attr.text), None)
                                if value:
                                    sale_values[attr.name] = value.value
                        skus.append(
                            DraftSku(
                                combination_key=sku.sku_code,
                                sale_values=sale_values,
                                sku_code=sku.sku_code,
                                barcode=sku.barcode,
                                sku_id=sku.sku_id,
                                style_code=sku.style_code,
                                image_binding_key=sku.image_binding_key,
                                stock=sku.stock,
                                price=str(sku.reference_price)
                                if pricing.mode is DraftPricingMode.SPECIFICATION
                                and sku.reference_price
                                else None,
                                **{
                                    key: getattr(sku, key)
                                    for key in ("weight_g", "length_cm", "width_cm", "height_cm")
                                    if getattr(sku, key)
                                },
                            )
                        )
                incoming["skus"] = skus
            if isinstance(rule, SpecificationPricingRule):
                for sku in incoming["skus"]:
                    if sku.sku_code in rule.sku_prices:
                        sku.price = format(rule.sku_prices[sku.sku_code], ".4f")
            incoming.setdefault("trade", result.component_values)
            incoming["customization"] = result.customization
        elif partial.get("jushuitan_facts"):
            facts = JushuitanProductFacts.model_validate(partial["jushuitan_facts"])
            form = partial.get("attributes_form")
            sales = incoming.get("sale_properties", {})
            recovered = {}
            if form and form.get("sale_prop") and sales:
                resolver = AttributeFormResolver()
                available = [prop for name, prop in sales.items() if name in form["sale_prop"]]
                for prop in available:
                    prop.values = [
                        DraftSaleValue.model_validate(v)
                        for v in form["sale_prop"][prop.name]["values"]
                    ]
                for sku in facts.skus:
                    attrs = resolver.sale_attributes(sku, available, form, partial=True)
                    recovered[sku.sku_id] = {a["name"]: a["value"] for a in attrs}
            incoming["skus"] = [
                DraftSku(
                    combination_key=s.sku_code,
                    sale_values=recovered.get(s.sku_id, {}),
                    image_binding_key=s.properties_value or s.sku_code,
                    style_code=facts.product_code or facts.product_name,
                    sku_code=s.sku_code,
                    barcode=s.barcode,
                    sku_id=s.sku_id,
                    stock=s.stock,
                    price=str(s.sale_price) if s.sale_price else None,
                    weight_g=s.weight_g or None,
                    length_cm=s.length_cm or None,
                    width_cm=s.width_cm or None,
                    height_cm=s.height_cm or None,
                )
                for s in facts.skus
            ]
            selected = incoming.get("category") or review.product.category
            if selected and self.operations_workbook and "pricing" not in review.manual_fields:
                category_id = (
                    selected["category_id"] if isinstance(selected, dict) else selected.category_id
                )
                skus = review.product.skus if "skus" in review.manual_fields else incoming["skus"]
                try:
                    pricing = self._recover_pricing(facts, skus, category_id, review)
                except WorkflowInputError as exc:
                    review.failures["operations"] = str(exc)
                else:
                    if pricing:
                        incoming["pricing"] = pricing
                        review.failures.pop("operations", None)
        attrs = deepcopy(incoming.get("attributes", review.product.attributes))
        for name, value in (raw.get("selected_attributes") or {}).items():
            if name in attrs:
                field = attrs[name]
                field.value = value
                source = result.cat_prop.get(name) if result is not None else None
                field.text = (
                    source.text
                    if source is not None
                    else next(
                        (o.text for o in field.options if str(o.value) == str(value)), str(value)
                    )
                )
        incoming["attributes"] = attrs

    def image_context(self, task_id):
        """只读原子写入的资料快照，不触发商品重新校验或重建。"""
        if not self.artifacts.exists(task_id, REVIEW_PATH):
            raise DraftNotFoundError("自动流程尚未交付工作资料")
        review = self.artifacts.read_json(task_id, REVIEW_PATH)
        return {
            "revision": review["revision"],
            "image_replacements": {
                key: {"preview_url": item["preview_url"]}
                for key, item in review.get("image_replacements", {}).items()
            },
        }

    def get(self, task_id):
        """读取指定任务的商品资料。"""
        self.tasks.load(task_id)
        with self.artifacts.task_lock(task_id):
            if not self.artifacts.exists(task_id, REVIEW_PATH):
                raise DraftNotFoundError("自动流程尚未交付工作资料")
            review = self._load(task_id)
            if not review.issues and review.prepared_revision is None:
                review.issues = self._validate(review.product)
            return review

    def save(self, task_id, revision, changes):
        """按预期版本保存人工修改。"""
        changes = dict(changes)
        specifications = changes.pop("sku_specifications", {})
        if set(changes) - EDITABLE:
            raise ValueError("包含不可编辑的资料字段")
        with self.artifacts.task_lock(task_id):
            review = self._load(task_id)
            self._check(review, revision)
            data = review.product.model_dump(mode="json")
            if specifications:
                self._edit_sku_specifications(review.product, specifications)
                changes.update(skus=review.product.skus, sale_properties=review.product.sale_properties)
            changed = {key: value for key, value in changes.items() if value != data.get(key)}
            review.product = WorkingProduct.model_validate({**data, **changed})
            if "measurement" in changed and review.product.measurement:
                review.pending_measurement = None
                review.measurement_suggestions = []
                for pair in review.product.measurement_pairs:
                    for path in pair.paths:
                        if not self.artifacts._resolve_path(task_id, path).is_file():
                            raise ValueError("实测图片不在本任务中，请重新上传")
            if not changed:
                return review
            for key in changed:
                if key not in review.manual_fields:
                    review.manual_fields.append(key)
                review.sources[key] = "manual"
            self._invalidate(review)
            review.issues = self._validate(review.product)
            if (
                "pricing" in changes
                and review.product.category is not None
                and not any(
                    issue.field == "pricing" and issue.severity == "error"
                    for issue in review.issues
                )
            ):
                review.failures.pop("operations", None)
            return self._write(review)

    @staticmethod
    def _edit_sku_specifications(product, specifications):
        """按审核版本中的 SKU 顺序更新指定规格列，选项文字来自当前类目。"""
        if not isinstance(specifications, dict):
            raise ValueError("请按销售规格提交 SKU 值")
        for name, values in specifications.items():
            prop = product.sale_properties.get(name)
            if not prop or not isinstance(values, list) or len(values) != len(product.skus):
                raise ValueError("销售规格或 SKU 数量与当前资料不一致")
            selected = {}
            for sku, value in zip(product.skus, values, strict=True):
                if isinstance(value, str):
                    value = value.strip()
                if value is None or value == "":
                    sku.sale_values.pop(name, None)
                    continue
                option = next((item for item in prop.options if item.value == value), None)
                if not option and (not isinstance(value, str) or (prop.options and not prop.customizable)):
                    raise ValueError(f"{prop.label}不在官方选项中")
                sku.sale_values[name] = value
                if value not in selected:
                    selected[value] = DraftSaleValue(value=value, text=option.text if option else value)
            prop.values = list(selected.values())

    def begin_retry(self, task_id, capability, *, expected_revision=None, category_id=None):
        """记录一次主动重试，编辑仍可用，确认与组装暂时禁止。"""
        with self.artifacts.task_lock(task_id):
            review = self._load(task_id)
            self._check(review, review.revision if expected_revision is None else expected_revision)
            if category_id is not None:
                current = review.product.category
                if category_id == (current.category_id if current else review.input_context.get("category_id")):
                    raise PublishPreconditionError("请选择不同的叶子类目，或使用原类目恢复")
            if capability not in {"title", "attributes"}:
                raise ValueError("仅支持标题、属性重试")
            if review.retrying_capabilities:
                raise PublishPreconditionError("已有能力正在人工重试")
            if review.capability_retries.get(capability, 0) >= 1:
                raise PublishPreconditionError("该能力的一次人工重试机会已使用")
            review.capability_retries[capability] = 1
            review.retrying_capabilities.append(capability)
            self._invalidate(review)
            return self._write(review)

    def finish_retry(self, task_id, capability, error, *, started=True):
        """执行异常退出时保留人工资料并结束重试中的标记。"""
        with self.artifacts.task_lock(task_id):
            review = self._load(task_id)
            if capability in review.retrying_capabilities:
                review.retrying_capabilities.remove(capability)
                if not started:
                    review.capability_retries.pop(capability, None)
                review.failures[capability] = str(error)
                self._write(review)

    def keep_current_attributes(self, task_id, revision):
        """关闭待采用提示，保留本次采集记录和当前商品资料。"""
        with self.artifacts.task_lock(task_id):
            review = self._load(task_id)
            self._check(review, revision)
            if "attributes" not in review.pending_candidates:
                raise PublishPreconditionError("没有待处理的属性候选")
            review.pending_candidates.remove("attributes")
            self._invalidate(review)
            return self._write(review)

    def adopt_capability(self, task_id, revision, capability):
        """明确采用当前重试候选，只改变对应能力负责的商品字段。"""
        with self.artifacts.task_lock(task_id):
            review = self._load(task_id)
            self._check(review, revision)
            if capability not in review.pending_candidates:
                raise PublishPreconditionError("没有待采用的能力候选")
            raw = review.candidates[capability]
            incoming = {}
            if capability == "title":
                if not raw.get("selected_title"):
                    raise PublishPreconditionError("候选没有可采用的最终标题")
                incoming["selected_title"] = raw["selected_title"]
                if "custom_attributes" not in review.manual_fields and raw.get("selling_points"):
                    incoming["custom_attributes"] = with_core_selling_point(
                        review.product.custom_attributes, raw["selling_points"]
                    )
                incoming["title_candidates"] = (
                    [item["title"] for item in raw["review_candidates"]]
                    if raw.get("review_candidates")
                    else list(
                        dict.fromkeys(
                            title
                            for title in raw.get("all_candidates", [])
                            if calculate_char_units(title) == 60
                        )
                    )
                )
            else:
                partial = raw.get("partial_artifacts") or {}
                candidate_category = partial.get("selected_category") or (
                    partial.get("schema_bundle") or {}
                ).get("category")
                candidate_id = (candidate_category or {}).get("category_id") or (
                    raw.get("output") or {}
                ).get("category_id")
                replacement = raw.get("replacement_category")
                if replacement:
                    current_id = review.product.category.category_id if review.product.category else None
                    if current_id != replacement["previous_id"]:
                        raise PublishPreconditionError("当前类目已变更，请核对商品资料")
                    if candidate_id != replacement["category_id"] or not partial.get("current_schema"):
                        raise PublishPreconditionError("新类目与表单不一致，无法采用")
                    self._clear_category_fields(review, partial["current_schema"])
                elif (
                    candidate_id
                    and review.product.category
                    and int(candidate_id) != review.product.category.category_id
                ):
                    raise PublishPreconditionError("候选类目与当前商品不同，请人工核对后填写")
                self._collect_attributes(task_id, review, raw, incoming, adopting=True)
                if replacement and "trade" in incoming and "cbuSendAddress" in review.product.trade:
                    incoming["trade"]["cbuSendAddress"] = review.product.trade["cbuSendAddress"]
                if (replacement or "skus" in review.manual_fields) and "skus" in incoming:
                    by_id = {sku.sku_id: sku for sku in review.product.skus if sku.sku_id}
                    by_code = {sku.sku_code: sku for sku in review.product.skus if sku.sku_code}
                    matched_keys = set()
                    for sku in incoming["skus"]:
                        existing = by_id.get(sku.sku_id) or by_code.get(sku.sku_code)
                        if existing is None:
                            continue
                        matched_keys.add(existing.combination_key)
                        preserved = existing.model_dump(exclude={"sale_values"})
                        if review.sources.get("skus") == "manual_image_binding":
                            preserved = existing.model_dump(include={
                                "combination_key", "image_url", "image_binding_key",
                            })
                        elif replacement and "skus" not in review.manual_fields:
                            preserved = existing.model_dump(include={
                                "combination_key", "image_url", "image_binding_key", "barcode",
                            })
                        elif not replacement:
                            preserved["sale_values"] = existing.sale_values
                        for field, value in preserved.items():
                            if value not in (None, "", {}):
                                setattr(sku, field, value)
                    if not review.input_context.get("sku_codes") and (
                        not review.input_context.get("sku_colors") or review.sources.get("skus") == "manual"
                    ):
                        incoming["skus"].extend(
                            sku for sku in review.product.skus
                            if sku.combination_key not in matched_keys
                        )
            product = review.product.model_dump(mode="json")
            for name, value in incoming.items():
                if name in WorkingProduct.model_fields:
                    if (
                        capability == "attributes"
                        and name in review.manual_fields
                        and name not in {"attributes", "sale_properties", "skus", "category"}
                    ):
                        continue
                    product[name] = (
                        value.model_dump(mode="json") if hasattr(value, "model_dump") else value
                    )
                    if capability == "attributes" and name == "pricing":
                        review.sources[name] = (
                            "operations" if value.mode is DraftPricingMode.QUANTITY else "automatic"
                        )
                        continue
                    if name not in review.manual_fields:
                        review.manual_fields.append(name)
                    review.sources[name] = "manual_candidate"
            review.product = WorkingProduct.model_validate(product)
            if "skus" in incoming:
                self._apply_input_media(review, measurements_only=True)
            review.pending_candidates.remove(capability)
            self._invalidate(review)
            review.issues = self._validate(review.product)
            return self._write(review)

    def confirm(self, task_id, revision, *, authorize_publish=False):
        """确认当前资料版本并授权父图继续，单纯保存不授予发布权限。"""
        with self.artifacts.task_lock(task_id):
            review = self._load(task_id)
            self._check(review, revision)
            if review.retrying_capabilities:
                raise PublishPreconditionError("能力重试尚未结束，暂不能确认继续")
            if "attributes" in review.pending_candidates and review.candidates["attributes"].get("replacement_category"):
                raise PublishPreconditionError("请先采用新类目属性候选或保留原资料")
            if not review.collection_complete:
                raise PublishPreconditionError("自动处理尚未结束")
            if (review.measurement_choices or review.pending_measurement) and not review.product.measurement:
                raise PublishPreconditionError("请先选择实测规格并保存实测图")
            if authorize_publish and review.publish_policy == "DRAFT_ONLY":
                review.publish_policy = "CONFIRM_BEFORE_PUBLISH"
            review.confirmed_revision = revision
            self.artifacts.write_json(task_id, REVIEW_PATH, review.model_dump(mode="json"))
            return review

    def assemble_confirmed(self, task_id, revision):
        """父图按确认版本调用现有组装器，版本改变则返回资料处理点。"""
        return self._prepare(task_id, revision, assemble_only=True, require_confirmation=True)

    def prepare_confirmed(self, task_id, revision):
        """父图沿已确认版本准备参数，继续沿用平台校验与资产处理。"""
        return self._prepare(task_id, revision, assemble_only=False, require_confirmation=True)

    def set_image_generation(self, task_id, generation_revision, status, *, failure=None):
        """图片独立推进，组装前必须有成品或明确转人工。"""
        with self.artifacts.task_lock(task_id):
            if self.tasks.load(task_id).state in PROTECTED_STATES:
                return
            review = self._load(task_id)
            if review.image_generation.get("generation_revision", 0) > generation_revision:
                return
            value = {"generation_revision": generation_revision, "status": status}
            if review.image_generation == value and review.failures.get("images") == failure:
                return
            review.image_generation = value
            if failure:
                review.manual_required = True
                review.failures["images"] = failure
            else:
                review.failures.pop("images", None)
            self._invalidate(review)
            self._write(review)

    def adopt_image_delivery(self, task_id, generation, *, explicit, expected_revision=None):
        """按整组保护采用成品；规格只按用户保存的稳定关联映射。"""
        with self.artifacts.task_lock(task_id):
            review = self._load(task_id)
            self._check(review, expected_revision if explicit else review.revision)
            delivery = generation.delivery
            candidate = {
                "generation_revision": generation.generation_revision,
                "delivery_revision": delivery.delivery_revision,
                "images": [i.model_dump(mode="json") for i in delivery.images],
                "dropped": [i.model_dump(mode="json") for i in delivery.dropped],
            }
            review.candidates["images"] = candidate
            if not explicit and (
                {"images", "skus"} & set(review.manual_fields)
                or not generation.selected
                or generation.manual_takeover
            ):
                review.image_generation = {
                    "generation_revision": generation.generation_revision,
                    "status": "awaiting_adoption",
                }
                self._write(review)
                return False
            images = DraftImages()
            sku_images = {}
            for image in sorted(
                [*delivery.images, *delivery.dropped], key=lambda i: (i.role, i.position)
            ):
                replacement = review.image_replacements.get(
                    f"{generation.generation_revision}:{image.image_key}"
                )
                if replacement:
                    url = replacement["url"]
                elif image in delivery.images:
                    url = generation.imported_files[image.image_id]["url"]
                else:
                    continue
                getattr(
                    images,
                    {"main": "main_images", "detail": "detail_images", "sku": "sku_images"}[
                        image.role
                    ],
                ).append(url)
                if image.role == "sku":
                    if image.client_variant_id in sku_images:
                        raise ValueError("同一视觉规格交付了多张 SKU 图，请明确选择")
                    sku_images[image.client_variant_id] = url
            bound = {
                key: variant for variant, keys in generation.sku_bindings.items() for key in keys
            }
            known = {sku.combination_key for sku in review.product.skus}
            if set(bound) - known:
                raise ValueError("SKU 关联已失效，请按当前商品规格重新绑定")
            missing = [
                sku.combination_key
                for sku in review.product.skus
                if sku.combination_key not in bound or bound[sku.combination_key] not in sku_images
            ]
            for sku in review.product.skus:
                # 清除上一组来源的图片，禁止依颜色文本猜配。
                sku.image_url = sku_images.get(bound.get(sku.combination_key))
                if sku.image_url:
                    images.sku_image_bindings[sku.combination_key] = sku.image_url
            review.product.images = images
            review.sources["images"] = (
                "manual_image_delivery" if explicit or review.image_replacements else "image_api"
            )
            review.sources["skus"] = "manual_image_binding"
            if explicit:
                for key in ("images", "skus"):
                    if key not in review.manual_fields:
                        review.manual_fields.append(key)
            incomplete = bool(missing or sku_images and not review.product.skus)
            if incomplete:
                review.manual_required = True
                review.failures["images"] = "存在尚未关联的 SKU，请补全图片与规格对应"
            else:
                review.failures.pop("images", None)
            review.image_generation = {
                "generation_revision": generation.generation_revision,
                "status": "manual" if incomplete else "adopted",
                "delivery_revision": delivery.delivery_revision,
            }
            self._invalidate(review)
            review.issues = self._validate(review.product)
            self._write(review)
            return True

    @staticmethod
    def _clear_category_fields(review, raw):
        review.product.attributes = {}
        review.product.sale_properties = {}
        for sku in review.product.skus:
            sku.sale_values = {}
        fixed = AttributeFormResolver().component_values(raw)
        for key in ("supplyType", "lightCustom", "cbuUnit"):
            review.product.trade.pop(key, None)
            if key in fixed:
                review.product.trade[key] = fixed[key]
        review.product.customization = None
        review.manual_fields = [k for k in review.manual_fields if k != "customization"]
        review.sources.pop("customization", None)
        review.category_resolution = {
            "status": "ready", "unit_fields": raw["data"].get("cbuUnit", {}).get("fields"),
        }

    def select_category(self, task_id, revision, category_id):
        """更新类目并清除不再适用的选择。"""
        if self.category_service is None:
            raise PublishPreconditionError("类目服务未配置")
        category, raw = self.category_service.get_schema_for_category(category_id)
        schema = parse_schema(raw, category_id=category.category_id, scene=category.scene)
        with self.artifacts.task_lock(task_id):
            review = self._load(task_id)
            self._check(review, revision)
            changed = (
                review.product.category is None
                or review.product.category.category_id != category_id
            )
            review.product.category = DraftCategory(
                **category.model_dump(), schema_hash=schema.schema_hash
            )
            if changed:
                self._clear_category_fields(review, raw)
            self._sync_fields(review.product, schema)
            review.manual_fields = list(
                dict.fromkeys(
                    [*review.manual_fields, "category", "attributes", "sale_properties", "skus"]
                )
            )
            review.sources["category"] = "manual"
            self.artifacts.write_json(task_id, "review/schema.raw.json", raw)
            self._invalidate(review)
            review.issues = self._validate(review.product)
            return self._write(review)

    @staticmethod
    def _sync_fields(draft, schema, source_attributes=None):
        """根据当前类目同步字段和已有属性值。"""
        attrs = {}
        sources = source_attributes or {}
        texts = {name: value.text for name, value in draft.attributes.items()}
        texts.update({name: value.text for name, value in sources.items()})
        visible = category_property_visibility(schema, texts)
        for prop in schema.item_properties:
            if not visible[prop.name]:
                continue
            attribute = sources.get(prop.name) or draft.attributes.get(prop.name)
            attrs[prop.name] = DraftAttribute(
                **{k: v for k, v in prop.model_dump().items() if k in DraftAttribute.model_fields},
                value=attribute.value if attribute else None,
                text=attribute.text if attribute else None,
            )
        sales = {}
        for prop in schema.sale_properties:
            old = draft.sale_properties.get(prop.name)
            sales[prop.name] = DraftSaleProperty(
                **{
                    k: v
                    for k, v in prop.model_dump().items()
                    if k in DraftSaleProperty.model_fields
                },
                values=old.values if old else [],
            )
        draft.attributes, draft.sale_properties = attrs, sales
        draft.category.schema_hash = schema.schema_hash

    def _validate(self, draft):
        """收集商品资料中的错误与提示。"""
        issues = []

        def issue(field, message, severity="error"):
            """记录字段问题及严重程度。"""
            issues.append(
                DraftValidationIssue(
                    code="MATERIALS_INVALID", field=field, message=message, severity=severity
                )
            )

        if draft.category is None:
            issue("category", "请选择官方叶子类目")
        if not draft.selected_title.strip():
            issue("selected_title", "请填写商品标题")
        elif sum(2 if ord(c) > 127 else 1 for c in draft.selected_title) != 60:
            issue("selected_title", "标题未达到内部自动生成的 60 字单位建议", "warning")
        logistics = draft.trade.get("officialLogistics") or {}
        if draft.measurement:
            sku_keys = {sku.combination_key for sku in draft.skus}
            if any(pair.sku_key not in sku_keys for pair in draft.measurement_pairs):
                issue("measurement", "实测图对应规格已变更，请重新选择规格并上传两张实测图")
        elif logistics.get("measuredImageVerify"):
            issue("measurement", "实测图验真需要同一规格的重量实测图和长宽高实测图")
        if not draft.images.main_images:
            issue("images.main_images", "请添加商品主图")
        if not draft.skus:
            issue("skus", "请填写至少一条 SKU 及价格库存")
        for kind in ("main", "intro"):
            url = getattr(draft.videos, f"{kind}_video_url")
            local = getattr(draft.videos, f"{kind}_video_local_path")
            if url and local:
                issue(f"videos.{kind}", "同一视频不能同时选择网络地址和本地文件")
            if url:
                from urllib.parse import urlparse

                parsed = urlparse(url)
                if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                    issue(f"videos.{kind}", "请输入有效的 HTTP 或 HTTPS 视频地址")
        for name, attribute in draft.attributes.items():
            value = attribute.value
            if value is None or value == "" or value == []:
                if attribute.required:
                    issue(f"attributes.{name}", f"请填写{attribute.label}")
                continue
            if attribute.options and not attribute.customizable:
                values = value if isinstance(value, list) else [value]
                if any(not any(v == option.value for option in attribute.options) for v in values):
                    issue(f"attributes.{name}", f"{attribute.label}包含平台未提供的选项")
            max_items = attribute.rules.get("maxItems")
            max_length = attribute.rules.get("maxLength")
            if (
                isinstance(max_items, int)
                and max_items > 0
                and isinstance(value, list)
                and len(value) > max_items
            ):
                issue(f"attributes.{name}", f"{attribute.label}超过平台允许的选项数量")
            if isinstance(max_length, int) and isinstance(value, str) and len(value) > max_length:
                issue(f"attributes.{name}", f"{attribute.label}超过平台允许的长度")
        names = [item.propName for item in draft.custom_attributes]
        if len(set(names)) != len(names):
            issue("custom_attributes", "自定义属性名称不能重复")
        if set(names) & {item.label for item in draft.attributes.values()}:
            issue("custom_attributes", "自定义属性名称不能与已有属性重复")
        required = {name for name, prop in draft.sale_properties.items() if prop.required}
        seen, codes = set(), set()
        for index, sku in enumerate(draft.skus):
            if sku.stock is None:
                issue(f"skus.{index}.stock", "请填写 SKU 库存")
            key = json.dumps(sku.sale_values, sort_keys=True, ensure_ascii=False)
            if not sku.sale_values and len(draft.skus) > 1 and not required:
                issue(f"skus.{index}.sale_values", "请为该 SKU 选择销售规格")
            elif sku.sale_values and key in seen:
                issue(f"skus.{index}", "SKU 规格组合重复")
            seen.add(key)
            if sku.sku_code and sku.sku_code in codes:
                issue(f"skus.{index}.sku_code", "商家 SKU 编码重复")
            codes.add(sku.sku_code)
            if required - sku.sale_values.keys():
                issue(f"skus.{index}.sale_values", "SKU 缺少必填销售规格")
            for name, value in sku.sale_values.items():
                prop = draft.sale_properties.get(name)
                if prop is None or not any(v.value == value for v in prop.values):
                    issue(f"skus.{index}.sale_values", "SKU 引用了未选中的规格值")
            if sku.image_url and sku.image_url not in draft.images.sku_images:
                issue(f"skus.{index}.image_url", "SKU 图片未包含在 SKU 图中")
        for name, prop in draft.sale_properties.items():
            if prop.required and not prop.values:
                issue(f"sale_properties.{name}", f"请选择{prop.label}")
            limit = prop.rules.get("maxItems")
            if isinstance(limit, int) and limit > 0 and len(prop.values) > limit:
                issue(f"sale_properties.{name}", f"{prop.label}超过平台允许的规格数量")
            serialized = [json.dumps(v.value, sort_keys=True) for v in prop.values]
            if len(set(serialized)) != len(serialized):
                issue(f"sale_properties.{name}", f"{prop.label}包含重复规格值")
            for value in prop.values:
                if prop.support_img:
                    urls = {
                        s.image_url
                        for s in draft.skus
                        if s.sale_values.get(name) == value.value and s.image_url
                    }
                    if len(urls) > 1:
                        issue(
                            f"sale_properties.{name}", f"{prop.label}同一规格值关联了多张不同的图片"
                        )
                    elif urls:
                        value.image_url = next(iter(urls))
                if value.image_url and value.image_url not in draft.images.sku_images:
                    issue(f"sale_properties.{name}", "规格图片未包含在 SKU 图中")
                if (
                    prop.options
                    and not prop.customizable
                    and not any(
                        o.value == value.value and o.text == value.text for o in prop.options
                    )
                ):
                    issue(f"sale_properties.{name}", f"{prop.label}不在官方选项中")
        if draft.category:
            try:
                formal = ProductDraft.model_validate(draft.model_dump())
                PricingSkuCompatibilityProtocol().validate(formal, require_skus=True)
            except DraftValidationError as exc:
                for item in exc.issues:
                    if isinstance(item, DraftValidationIssue):
                        issues.append(item)
                    else:
                        issue("pricing", str(item))
        return issues

    def _recover_pricing(self, facts, skus, category_id, review):
        """按当前运营配置重算所选 SKU，保留任务中人工填写的规格价。"""
        if (
            "skus" in review.manual_fields
            and review.sources.get("skus") not in {"manual_image_binding", "manual_candidate"}
            and any(s.price for s in skus)
        ):
            return None
        cost = None
        if facts:
            if {s.sku_code for s in skus} != {s.sku_code for s in facts.skus}:
                return None
            style = facts.product_code or facts.product_name
            if any(s.style_code and s.style_code != style for s in skus):
                return None
            for sku in skus:
                sku.style_code = style
            cost = facts.uniform_cost
        else:
            styles = {s.style_code.strip() for s in skus}
            if len(styles) != 1 or not all(styles):
                return None
            style = styles.pop()
        rule = OperationsProfileResolver().resolve_pricing(
            self.operations_workbook, category_id=category_id, style_code=style, quantity_cost=cost,
            sku_codes=set(review.input_context.get("sku_codes", [])),
        )
        if rule is None and facts and review.input_context.get("sku_codes"):
            # 已删除手动报价且成本不统一时，恢复聚水潭基本售价，缺价交给预检。
            rule = SpecificationPricingRule(sku_prices={})
        if rule is None:
            return None
        return self._apply_pricing_rule(skus, rule, cost, facts)

    @staticmethod
    def _apply_pricing_rule(skus, rule, cost, facts):
        total = sum(s.stock for s in skus if s.stock is not None)
        if isinstance(rule, SpecificationPricingRule):
            prices = {s.sku_code: s.sale_price for s in facts.skus} if facts else {}
            prices.update(rule.sku_prices)
            for sku in skus:
                price = prices.get(sku.sku_code)
                sku.price = format(price, ".4f") if price else None
            return DraftPricing(mode=DraftPricingMode.SPECIFICATION, total_sales=total)
        for sku in skus:
            sku.price = None
        return DraftPricing(
            mode=DraftPricingMode.QUANTITY,
            quantity_ranges=rule.ranges,
            quantity_cost=cost,
            total_sales=total,
            matched_rule_id=rule.rule_id,
            rule_version=rule.rule_version,
        )

    def assemble(self, task_id, revision):
        """组装草稿供运营复核。"""
        return self._prepare(task_id, revision, assemble_only=True)

    def prepare(self, task_id, revision):
        """为当前资料准备可核对的发布参数。"""
        return self._prepare(task_id, revision, assemble_only=False)

    def _prepare(self, task_id, revision, *, assemble_only, require_confirmation=False):
        """按指定版本组装草稿并按需执行发布预检。"""
        if self.category_service is None or (not assemble_only and self.payload_workflow is None):
            raise PublishPreconditionError("发布准备服务未配置")
        with self.artifacts.task_lock(task_id):
            review = self._load(task_id)
            task = self._check(review, revision)
            if review.retrying_capabilities:
                raise PublishPreconditionError("能力重试尚未结束，暂不能组装或发布")
            if require_confirmation and review.confirmed_revision != revision:
                raise PublishPreconditionError("商品资料确认已失效")
            generation = (
                self.image_generation_repository.get(task_id)
                if self.image_generation_repository
                else None
            )
            if (
                generation
                and not generation.manual_takeover
                and generation.phase not in {"stopped", "create_failed"}
                and (
                    generation.remote is None
                    or generation.remote.status not in {"failed", "blocked", "stopped"}
                )
                and generation.import_status != "adopted"
            ):
                raise PublishPreconditionError(
                    "生图尚未完成审核或成品采用，请先处理图片区，或明确转为人工补图"
                )
            if generation is None and review.image_generation.get("status") in {
                "pending",
                "ready",
                "awaiting_adoption",
            }:
                raise PublishPreconditionError(
                    "生图尚未完成审核或成品采用，请先处理图片区，或明确转为人工补图"
                )
            if not review.collection_complete and task.state not in {
                TaskState.DRAFT_READY,
                TaskState.READY_FOR_PUBLISH,
            }:
                raise PublishPreconditionError("三路能力尚未全部结束，暂不能组装草稿")
            self._invalidate(review)
            review.failures.pop("preparation", None)
            review.issues = [
                issue
                for issue in review.issues
                if issue.code != "PREPARATION_FAILED" and issue.field != "preparation"
            ]
            try:
                draft = review.product
                if draft.category:
                    category, raw = self.category_service.get_schema_for_category(
                        draft.category.category_id
                    )
                    if draft.custom_attributes:
                        fields = raw.get("data", {}).get("catProp", {}).get("fields", {})
                        if not fields.get("customizable") or len(draft.custom_attributes) > fields.get("maxCustomItems", 0):
                            raise ValueError("当前类目不支持这些自定义属性，请按实时类目规则调整")
                    # 已生成的工作资料也按当前类目的固定项重新预检。
                    fixed = AttributeFormResolver().component_values(raw)
                    for key in ("supplyType", "lightCustom", "operateChannel", "officialLogistics", "crossBorderInfo"):
                        if key in fixed:
                            draft.trade[key] = fixed[key]
                    automatic_pricing = (
                        "pricing" not in review.manual_fields
                        and draft.pricing.mode is DraftPricingMode.QUANTITY
                        and not review.input_context.get("sku_codes")
                    )
                    automatic_logistics = "logistics" not in review.manual_fields
                    candidate = review.candidates.get("attributes") or {}
                    facts = (candidate.get("partial_artifacts") or {}).get("jushuitan_facts")
                    if (
                        self.operations_workbook
                        and "pricing" not in review.manual_fields
                        and not automatic_pricing
                    ):
                        pricing = self._recover_pricing(
                            JushuitanProductFacts.model_validate(facts) if facts else None,
                            draft.skus, category.category_id, review,
                        )
                        if pricing:
                            draft.pricing = pricing
                            review.sources["pricing"] = "operations"
                            review.failures.pop("operations", None)
                    if self.operations_workbook and (automatic_pricing or automatic_logistics):
                        style_codes = {sku.style_code.strip() for sku in draft.skus}
                        if len(style_codes) != 1 or not all(style_codes):
                            raise WorkflowInputError("SKU 存在多个或缺少款式编码，无法匹配运营配置")
                        style_code = next(iter(style_codes))
                        resolver = OperationsProfileResolver()
                        if automatic_pricing:
                            rule = resolver.resolve_pricing(
                                self.operations_workbook,
                                category_id=category.category_id,
                                style_code=style_code,
                                sku_codes=set(review.input_context.get("sku_codes", [])),
                                quantity_cost=draft.pricing.quantity_cost,
                            )
                            if rule is None:
                                raise WorkflowInputError(
                                    f"款式“{style_code}”没有可用的统一成本或手动报价，请核对聚水潭成本"
                                )
                            draft.pricing = self._apply_pricing_rule(
                                draft.skus, rule, draft.pricing.quantity_cost,
                                JushuitanProductFacts.model_validate(facts) if facts else None,
                            )
                            review.sources["pricing"] = "operations"
                        if automatic_logistics:
                            address = draft.logistics.get("cbuSendAddress") or draft.trade.get(
                                "cbuSendAddress", {}
                            )
                            address_id = address.get("value") if isinstance(address, dict) else None
                            templates = self.category_service.gateway.get_freight_templates(
                                category.category_id,
                                int(address_id) if address_id is not None else None,
                            )
                            logistics = resolver.resolve_logistics(
                                self.operations_workbook,
                                style_code=style_code,
                                freight_templates=templates,
                            )
                            freight = {
                                **(
                                    raw.get("data", {})
                                    .get("freight", {})
                                    .get("fields", {})
                                    .get("value")
                                    or {}
                                ),
                                **(draft.trade.get("freight") or {}),
                                **(draft.logistics.get("freight") or {}),
                                "freightId": logistics.freight_template_id,
                            }
                            draft.logistics.update(cbuSendAddress=address, freight=freight)
                            review.sources["logistics"] = "operations"
                        review.failures.pop("operations", None)
                    saved_attributes = deepcopy(draft.attributes)
                    for _ in range(5):
                        schema = parse_schema(
                            raw, category_id=category.category_id, scene=category.scene
                        )
                        self._sync_fields(draft, schema, saved_attributes)
                        body = build_preflight_data_body(
                            ProductDraft.model_validate(draft.model_dump()), schema=schema
                        )
                        sub = self.category_service.get_sub_schema(
                            category.category_id, category.scene, body
                        )
                        merged = merge_sub_schema(raw, sub)
                        next_raw = (
                            self.category_service.get_schema_for_category(category.category_id)[1]
                            if merged.requires_full_reload
                            else merged.merged_schema
                        )
                        next_schema = parse_schema(
                            next_raw, category_id=category.category_id, scene=category.scene
                        )
                        raw = next_raw
                        if next_schema.schema_hash == schema.schema_hash:
                            break
                    else:
                        raise ValueError("动态属性尚未收敛，请保存并补全新增属性后再次校验")
                    self._sync_fields(draft, next_schema, saved_attributes)
                    for path, value in (
                        ("schema.raw.json", raw),
                        ("schema.normalized.json", next_schema.model_dump(mode="json")),
                        ("schema/preflight.raw.json", raw),
                        ("schema/preflight.normalized.json", next_schema.model_dump(mode="json")),
                        ("review/schema.raw.json", raw),
                    ):
                        self.artifacts.write_json(task_id, path, value)
                    review.issues = self._validate(draft) + validate_attribute_values(
                        draft.attributes, next_schema
                    )
                else:
                    review.issues = self._validate(draft)
                if any(i.severity == "error" for i in review.issues):
                    return self._write(review)
                formal = ProductDraft.model_validate(draft.model_dump())
                formal.confirmed = True
                selected = formal.customization and formal.customization.enabled
                auto_select = (
                    "customization" not in review.manual_fields
                    and isinstance(draft.trade.get("supplyType"), list)
                    and 2 in draft.trade["supplyType"]
                )
                if selected or auto_select:
                    from auto_listing.services.customization_service import (
                        choose_customization,
                        extract_category_path,
                        normalize_custom_query,
                    )

                    gateway = self.category_service.gateway
                    path = extract_category_path(raw, draft.category.category_id)
                    query = normalize_custom_query(
                        gateway.query_custom_services(None, *path),
                        category_id=draft.category.category_id,
                        category_path=path,
                    )
                    if not query.services or (auto_select and not selected):
                        # 无可绑定项仍按现货 + 定制提交，手动清空时不重新推荐。
                        formal.customization = choose_customization(query, gateway)
                    else:
                        allowed = {p.prop_id: {v.value_id for v in p.values} for p in query.services}
                        single = {p.prop_id for p in query.services if p.type == "radio"}
                        if any(
                            (s.prop_id in single and len(s.value_ids) > 1)
                            or not set(s.value_ids) <= allowed.get(s.prop_id, set())
                            for s in formal.customization.selections
                        ):
                            raise ValueError("定制服务选择已失效，请重新查询并选择")
                        formal.customization.snapshot_id = query.snapshot_id
                    draft.customization = formal.customization
                self._check(review, revision)
                try:
                    old = self.drafts.load(task_id)
                    formal = self.drafts.save(formal, old.revision)
                except DraftNotFoundError:
                    formal.revision = 0
                    formal = self.drafts.create(formal)
                # 手动图片变动后不再读取自动图片的旧槽位清单；已上传引用按摘要复用。
                self.artifacts.delete(task_id, "images/local_groups.json")
                task = self._check(review, revision)
                self.tasks.save(
                    task.model_copy(update={"state": TaskState.DRAFT_READY, "auto_publish": False}),
                    task.revision,
                )
                review.product = WorkingProduct.model_validate(formal.model_dump())
                if assemble_only:
                    review.assembled_revision = review.revision + 1
                    if require_confirmation:
                        review.confirmed_revision = review.revision + 1
                    return self._write(review)
                self.payload_workflow.prepare_unlocked(task_id)
                manifest = self.artifacts.read_json(task_id, "publish_manifest.json")
                review.payload_sha256 = manifest["payload_sha256"]
                review.prepared_revision = review.revision + 1
                review.assembled_revision = review.revision + 1
                if require_confirmation:
                    review.confirmed_revision = review.revision + 1
                review.product = WorkingProduct.model_validate(formal.model_dump())
            except AssetPendingError as exc:
                if require_confirmation:
                    # 等待不会改变资料版本，父图恢复后仍使用同一次确认授权。
                    raise
                review.issues.append(
                    DraftValidationIssue(code="ASSET_PENDING", field="assets", message=str(exc))
                )
            except Exception as exc:
                # 错误同样持久保存，不丢弃已编辑的资料。
                review.failures["preparation"] = str(exc)
                details = getattr(exc, "issues", None)
                if details:
                    for item in details:
                        review.issues.append(
                            DraftValidationIssue(
                                code=getattr(item, "code", "PREPARATION_FAILED"),
                                field=getattr(item, "field", "preparation"),
                                message=getattr(item, "message", str(item)),
                            )
                        )
                else:
                    review.issues.append(
                        DraftValidationIssue(
                            code="PREPARATION_FAILED", field="preparation", message=str(exc)
                        )
                    )
                if review.product.category and self.artifacts.exists(
                    task_id, "schema/final.raw.json"
                ):
                    final_raw = self.artifacts.read_json(task_id, "schema/final.raw.json")
                    category = review.product.category
                    self._sync_fields(
                        review.product,
                        parse_schema(
                            final_raw, category_id=category.category_id, scene=category.scene
                        ),
                    )
                    self.artifacts.write_json(task_id, "review/schema.raw.json", final_raw)
                task = self.tasks.load(task_id)
                if (
                    task.state not in PROTECTED_STATES
                    and task.state is not TaskState.REVIEW_REQUIRED
                ):
                    self.tasks.save(
                        task.model_copy(update={"state": TaskState.REVIEW_REQUIRED}), task.revision
                    )
            return self._write(review)

    def save_image_replacement(self, task_id, revision, generation_revision, slot, media):
        """按生成版本和图位持久保存运营上传的替换图。"""
        with self.artifacts.task_lock(task_id):
            review = self._load(task_id)
            self._check(review, revision)
            review.image_replacements[f"{generation_revision}:{slot['image_key']}"] = {
                **media,
                "role": slot["role"],
                "position": slot["position"],
                "client_variant_id": slot.get("client_variant_id"),
            }
            self._invalidate(review)
            return self._write(review)

    def upload_image(self, task_id, content):
        """校验图片并保存为任务内的素材。"""
        from io import BytesIO
        from PIL import Image

        with Image.open(BytesIO(content)) as image:
            image.verify()
            extension = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}.get(image.format)
        if not extension:
            raise ValueError("仅支持 JPG、PNG 和 WebP 图片")
        from auto_listing.services.image_processing_service import fit_image_to_limit

        content, suffix, _ = fit_image_to_limit(content)
        if suffix:
            extension = suffix.lstrip(".")
        digest = sha256(content).hexdigest()
        relative = f"review/media/{digest}.{extension}"
        with self.artifacts.task_lock(task_id):
            self._check(self._load(task_id), self._load(task_id).revision)
            path = self.artifacts.write_bytes(task_id, relative, content)
        return {
            "url": str(path),
            "preview_url": f"/api/v2/tasks/{task_id}/review/media/{digest}.{extension}",
            "sha256": digest,
        }
