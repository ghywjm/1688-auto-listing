"""编排内部商品草稿初始化、局部编辑、Schema 校验和人工确认。"""

from __future__ import annotations

from auto_listing.domain.draft import (
    DraftImages,
    DraftSaleValue,
    DraftSku,
    DraftValidationIssue,
    ProductDraft,
)
from auto_listing.domain.errors import (
    DraftAlreadyExistsError,
    DraftNotFoundError,
    DraftValidationError,
)
from auto_listing.domain.marketplace import NormalizedSchema
from auto_listing.domain.states import JobState
from auto_listing.orchestration.state_machine import transition_job_state
from auto_listing.services.draft_service import build_initial_draft
from auto_listing.services.draft_validation_service import validate_attribute_values
from auto_listing.services.sku_service import generate_skus
from auto_listing.services.image_service import parse_image_groups
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.draft_store import DraftStore
from auto_listing.storage.job_store import JobStore


class DraftWorkflow:
    """连接任务、实时 Schema、内部草稿存储和人工编辑动作。"""

    def __init__(
        self,
        job_store: JobStore,
        draft_store: DraftStore,
        artifact_store: ArtifactStore,
    ) -> None:
        """保存任务、草稿和任务产物三个持久化依赖。"""
        self.job_store = job_store
        self.draft_store = draft_store
        self.artifact_store = artifact_store

    def initialize(self, job_id: str) -> ProductDraft:
        """只在首次调用时从任务产物创建草稿，之后始终返回人工版本。"""
        self.job_store.load(job_id)
        try:
            return self.draft_store.load(job_id)
        except DraftNotFoundError:
            initial = build_initial_draft(job_id, self.artifact_store)
            try:
                return self.draft_store.create(initial)
            except DraftAlreadyExistsError:
                # 并发初始化时另一个请求可能先完成创建，此时读取胜出版本。
                return self.draft_store.load(job_id)

    def get(self, job_id: str) -> ProductDraft:
        """读取已经初始化的商品草稿。"""
        self.job_store.load(job_id)
        return self.draft_store.load(job_id)

    def update_title(
        self,
        job_id: str,
        revision: int,
        selected_title: str,
    ) -> ProductDraft:
        """保存人工选择或修改的标题，并实施基础长度校验。"""
        draft = self.get(job_id)
        title = selected_title.strip()
        issues: list[DraftValidationIssue] = []
        if len(title) > 60:
            issues.append(
                DraftValidationIssue(
                    code="TITLE_TOO_LONG",
                    field="selected_title",
                    message="商品标题不能超过 60 个字符",
                )
            )
        self._raise_if_issues(issues)
        updated = draft.model_copy(update={"selected_title": title, "confirmed": False})
        return self.draft_store.save(updated, expected_revision=revision)

    def update_attributes(
        self,
        job_id: str,
        revision: int,
        updates: dict[str, dict[str, object]],
    ) -> ProductDraft:
        """保存普通属性局部值，并拒绝 Schema 外字段或非法枚举。"""
        draft = self.get(job_id)
        attributes = dict(draft.attributes)
        issues: list[DraftValidationIssue] = []
        for name, value in updates.items():
            current = attributes.get(name)
            if current is None:
                issues.append(
                    DraftValidationIssue(
                        code="ATTRIBUTE_UNKNOWN",
                        field=f"attributes.{name}",
                        message=f"属性 {name} 不存在于当前实时 Schema",
                    )
                )
                continue
            attributes[name] = current.model_copy(
                update={"value": value.get("value"), "text": value.get("text")}
            )
        schema = self._load_schema(job_id)
        validation = validate_attribute_values(attributes, schema)
        # 编辑阶段允许其他必填项暂时为空，但当前提交值本身必须合法。
        issues.extend(
            issue for issue in validation if issue.code != "ATTRIBUTE_REQUIRED"
        )
        self._raise_if_issues(issues)
        updated = draft.model_copy(
            update={"attributes": attributes, "confirmed": False}
        )
        return self.draft_store.save(updated, expected_revision=revision)

    def update_sale_properties(
        self,
        job_id: str,
        revision: int,
        updates: dict[str, list[DraftSaleValue]],
    ) -> ProductDraft:
        """保存销售属性选择并重新生成 SKU，同时保留相同组合人工值。"""
        draft = self.get(job_id)
        properties = dict(draft.sale_properties)
        issues: list[DraftValidationIssue] = []
        for name, values in updates.items():
            current = properties.get(name)
            if current is None:
                issues.append(
                    DraftValidationIssue(
                        code="SALE_PROPERTY_UNKNOWN",
                        field=f"sale_properties.{name}",
                        message=f"销售属性 {name} 不存在于当前实时 Schema",
                    )
                )
                continue
            legal_options = {
                str(option.value): option.text for option in current.options
            }
            for value in values:
                if legal_options and legal_options.get(str(value.value)) != value.text:
                    issues.append(
                        DraftValidationIssue(
                            code="SALE_OPTION_INVALID",
                            field=f"sale_properties.{name}",
                            message=f"销售属性“{current.label}”包含非法选项",
                        )
                    )
            properties[name] = current.model_copy(update={"values": values})
        self._raise_if_issues(issues)
        skus = generate_skus(properties, draft.skus)
        updated = draft.model_copy(
            update={"sale_properties": properties, "skus": skus, "confirmed": False}
        )
        return self.draft_store.save(updated, expected_revision=revision)

    def update_skus(
        self,
        job_id: str,
        revision: int,
        skus: list[DraftSku],
    ) -> ProductDraft:
        """保存价格库存等 SKU 商业值，但禁止新增或删除销售属性组合。"""
        draft = self.get(job_id)
        expected = generate_skus(draft.sale_properties, draft.skus)
        expected_keys = {sku.combination_key for sku in expected}
        submitted_keys = {sku.combination_key for sku in skus}
        issues: list[DraftValidationIssue] = []
        if expected_keys != submitted_keys or len(submitted_keys) != len(skus):
            issues.append(
                DraftValidationIssue(
                    code="SKU_COMBINATION_INVALID",
                    field="skus",
                    message="SKU 组合必须与当前销售属性生成结果完全一致",
                )
            )
        self._raise_if_issues(issues)
        updated = draft.model_copy(update={"skus": skus, "confirmed": False})
        return self.draft_store.save(updated, expected_revision=revision)

    def update_images(
        self,
        job_id: str,
        revision: int,
        images: DraftImages,
    ) -> ProductDraft:
        """保存人工排序后的三类图片，并重新验证字符串计数和 URL。"""
        draft = self.get(job_id)
        all_urls = images.main_images + images.detail_images + images.sku_images
        parsed = parse_image_groups(
            {"image_urls": all_urls, "image_urls_id": images.image_urls_id}
        )
        normalized = DraftImages(
            image_urls_id=parsed.image_urls_id,
            main_images=parsed.main_images,
            detail_images=parsed.detail_images,
            sku_images=parsed.sku_images,
        )
        updated = draft.model_copy(update={"images": normalized, "confirmed": False})
        return self.draft_store.save(updated, expected_revision=revision)

    def update_terms(
        self,
        job_id: str,
        revision: int,
        logistics: dict[str, object],
        trade: dict[str, object],
    ) -> ProductDraft:
        """保存交易和物流草稿字段，为后续发布 Payload 生成保留人工输入。"""
        draft = self.get(job_id)
        updated = draft.model_copy(
            update={"logistics": logistics, "trade": trade, "confirmed": False}
        )
        return self.draft_store.save(updated, expected_revision=revision)

    def approve(self, job_id: str, revision: int) -> ProductDraft:
        """校验所有关键内容并确认草稿，仍不上传相册或调用发布接口。"""
        draft = self.get(job_id)
        schema = self._load_schema(job_id)
        issues = validate_attribute_values(draft.attributes, schema)
        if not draft.selected_title.strip():
            issues.insert(
                0,
                DraftValidationIssue(
                    code="TITLE_REQUIRED",
                    field="selected_title",
                    message="商品标题尚未填写",
                ),
            )
        for prop in draft.sale_properties.values():
            if prop.required and not prop.values:
                issues.append(
                    DraftValidationIssue(
                        code="SALE_PROPERTY_REQUIRED",
                        field=f"sale_properties.{prop.name}",
                        message=f"必填销售属性“{prop.label}”尚未选择",
                    )
                )
        for index, sku in enumerate(draft.skus):
            if sku.price is None or sku.stock is None:
                issues.append(
                    DraftValidationIssue(
                        code="SKU_BUSINESS_VALUE_REQUIRED",
                        field=f"skus.{index}",
                        message=f"第 {index + 1} 行 SKU 缺少价格或库存",
                    )
                )
        self._raise_if_issues(issues)

        saved = self.draft_store.save(
            draft.model_copy(update={"confirmed": True}),
            expected_revision=revision,
        )
        record = self.job_store.load(job_id)
        target_state = (
            record.state
            if record.state is JobState.DRAFT_REVIEW
            else transition_job_state(record.state, JobState.DRAFT_REVIEW)
        )
        self.job_store.save(
            record.model_copy(update={"state": target_state, "last_error": None}),
            expected_revision=record.revision,
        )
        return saved

    def _load_schema(self, job_id: str) -> NormalizedSchema:
        """读取当前任务已保存的实时标准化 Schema。"""
        return NormalizedSchema.model_validate(
            self.artifact_store.read_json(job_id, "schema.normalized.json")
        )

    @staticmethod
    def _raise_if_issues(issues: list[DraftValidationIssue]) -> None:
        """存在任何结构化草稿问题时统一抛出领域校验异常。"""
        if issues:
            raise DraftValidationError(issues)
