"""通过单份 YAML 和终端交互编排首次商品链路联调。"""

from __future__ import annotations

from collections.abc import Callable
import json
from pathlib import Path
from time import monotonic, sleep
from typing import Protocol

import yaml
import httpx

from auto_listing.domain.ai_workflows import (
    ImageWorkflowInput,
    RemoteRunResult,
    RemoteRunStatus,
    TitleWorkflowInput,
)
from auto_listing.domain.errors import JobNotFoundError, YamlRunnerError
from auto_listing.domain.job_input import JobYamlInput
from auto_listing.domain.marketplace import CategoryCandidate, NormalizedSchema
from auto_listing.domain.states import BranchState
from auto_listing.services.attribute_service import (
    build_attribute_draft,
    dump_attribute_draft,
)
from auto_listing.services.draft_service import build_initial_draft
from auto_listing.services.input_image_service import discover_coze_input_images
from auto_listing.services.workflow_cache_reset_service import WorkflowCacheResetService
from auto_listing.services.image_persistence_service import persist_image_groups
from auto_listing.services.run_progress_service import RunProgressLogger
from auto_listing.services.file_draft_service import build_editable_draft_document
from auto_listing.domain.draft import DraftImages
from auto_listing.domain.draft import ProductDraft
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.job_store import JobStore


class CategoryWorkflowProtocol(Protocol):
    """声明交互运行器使用的类目动作。"""

    def search_for_job(self, job_id: str, keyword: str) -> list[CategoryCandidate]:
        """搜索任务类目候选。"""
        ...

    def select_for_job(self, job_id: str, category_id: int) -> object:
        """选择类目并生成实时 Schema 与属性草稿。"""
        ...


class DraftWorkflowProtocol(Protocol):
    """声明运行器需要的草稿初始化动作。"""

    def initialize(self, job_id: str) -> object:
        """根据当前任务产物初始化或读取草稿。"""
        ...


class AiWorkflowProtocol(Protocol):
    """声明运行器使用的两个异步工作流动作集合。"""

    def submit_title(self, job_id: str, value: object) -> RemoteRunResult:
        """提交或读取已有百炼标题任务。"""
        ...

    def refresh_title(self, job_id: str) -> RemoteRunResult:
        """查询一次百炼标题任务。"""
        ...

    def submit_images(self, job_id: str, value: object) -> RemoteRunResult:
        """提交或读取已有 Coze 图片任务。"""
        ...

    def refresh_images(self, job_id: str) -> RemoteRunResult:
        """查询一次 Coze 图片任务。"""
        ...


class TitleImageAssetProtocol(Protocol):
    """声明百炼标题目录图片准备所需的最小能力。"""

    def prepare(self, job_id: str, image_root: Path) -> list[str]:
        """上传或复用本地标题主图，并返回百炼可访问 URL。"""
        ...


class WorkflowCacheResetProtocol(Protocol):
    """声明远程明确失败后可安全重置的分支缓存能力。"""

    def reset_confirmed_failure(self, job_id: str, branch_name: str) -> object:
        """移除单个明确失败分支的远程 ID 和运行产物。"""
        ...


class YamlJobRunner:
    """执行一次终端交互式任务准备并返回可审核任务 ID。"""

    def __init__(
        self,
        job_store: JobStore,
        artifact_store: ArtifactStore,
        *,
        category_workflow: CategoryWorkflowProtocol | None,
        ai_workflow: AiWorkflowProtocol | None,
        draft_workflow: DraftWorkflowProtocol,
        title_image_assets: TitleImageAssetProtocol | None = None,
        workflow_cache_reset: WorkflowCacheResetProtocol | None = None,
        read_input: Callable[[], str] = input,
        write_output: Callable[[str], object] = print,
        sleep: Callable[[float], object] = sleep,
        monotonic: Callable[[], float] = monotonic,
        poll_interval_seconds: float = 3.0,
        timeout_seconds: float = 600.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        """保存现有工作流以及可替换的终端和时钟依赖。"""
        self.job_store = job_store
        self.artifact_store = artifact_store
        self.category_workflow = category_workflow
        self.ai_workflow = ai_workflow
        self.draft_workflow = draft_workflow
        self.title_image_assets = title_image_assets
        self.workflow_cache_reset = workflow_cache_reset or WorkflowCacheResetService(
            job_store, artifact_store
        )
        self.read_input = read_input
        self.write_output = write_output
        self.sleep = sleep
        self.monotonic = monotonic
        self.poll_interval_seconds = poll_interval_seconds
        self.timeout_seconds = timeout_seconds
        self.http_client = http_client
        self._resolved_coze_inputs: dict[str, ImageWorkflowInput] = {}
        self.progress: RunProgressLogger | None = None

    def prepare(self, value: JobYamlInput) -> str:
        """准备类目、属性和草稿，后续版本在同一入口完成 AI 轮询。"""
        self._resolved_coze_inputs.clear()
        self.progress = RunProgressLogger(
            self.artifact_store.root, value.job_id, self.write_output
        )
        self._validate_local_inputs(value)
        self._create_or_load_job(value.job_id)
        self.progress.info("01/06", "任务准备", "开始运行 YAML 商品任务")
        if not self._category_bundle_complete(value.job_id):
            self._prepare_category(value)
        self._wait_for_attributes(value.job_id)
        self._log_info("02/06", "属性确认", "属性文件校验通过，开始准备草稿")
        build_initial_draft(value.job_id, self.artifact_store)
        self._run_ai_workflows(value)
        self._persist_completed_images(value.job_id)
        self._log_info("04/06", "草稿组装", "开始汇总标题、属性与图片")
        draft = self.draft_workflow.initialize(value.job_id)
        if isinstance(draft, ProductDraft):
            self.artifact_store.write_yaml(
                value.job_id,
                "product_draft.yaml",
                "# 本文件用于人工填写商品标题、属性、SKU、交易与物流信息。\n"
                "# 请勿手动修改内部 ID；修改后使用 continue 命令进行校验。\n"
                + yaml.safe_dump(
                    build_editable_draft_document(draft),
                    allow_unicode=True,
                    sort_keys=False,
                ),
            )
            self._log_info(
                "04/06", "草稿组装", "已生成 product_draft.yaml，等待人工填写"
            )
        self._log_info("06/06", "审核结果", "草稿已生成，等待人工审核")
        return value.job_id

    def _validate_local_inputs(self, value: JobYamlInput) -> None:
        """在创建任务前验证 Coze 将要上传的全部本地图片。"""
        if not value.coze.enabled:
            return
        if (
            self.artifact_store.exists(value.job_id, "images/groups.json")
            or self.artifact_store.exists(value.job_id, "images/submission.json")
            or self.artifact_store.exists(value.job_id, "images/submission_intent.json")
        ):
            return
        try:
            record = self.job_store.load(value.job_id)
        except JobNotFoundError:
            record = None
        if record is not None and "coze_execute_id" in record.remote_ids:
            return
        workflow_input = self._resolve_coze_workflow_input(value)
        paths = [
            *workflow_input.main_image,
            *workflow_input.detail_image,
            *workflow_input.comimage,
            *workflow_input.sku_info,
            workflow_input.moban,
        ]
        for raw_path in paths:
            path = Path(raw_path)
            if not path.is_file():
                raise YamlRunnerError(f"Coze 图片文件不存在：{path}")
            if path.stat().st_size == 0:
                raise YamlRunnerError(f"Coze 图片文件为空：{path}")

    def _resolve_coze_workflow_input(
        self,
        value: JobYamlInput,
    ) -> ImageWorkflowInput:
        """发现一次目录图片，或转换现有手工图片字段。"""
        cached = self._resolved_coze_inputs.get(value.job_id)
        if cached is not None:
            return cached
        discovered = None
        if value.coze.input_directory is not None:
            discovered = discover_coze_input_images(value.coze.input_directory)
        workflow_input = value.coze.to_workflow_input(discovered)
        assert workflow_input is not None
        self._resolved_coze_inputs[value.job_id] = workflow_input
        return workflow_input

    def _category_bundle_complete(self, job_id: str) -> bool:
        """选择、标准 Schema 和属性模板均存在时才视为类目准备完成。"""
        return all(
            self.artifact_store.exists(job_id, path)
            for path in (
                "selected_category.json",
                "schema.normalized.json",
                "attributes.yaml",
            )
        )

    def _create_or_load_job(self, job_id: str) -> None:
        """首次创建任务，中断恢复时复用已有任务。"""
        try:
            self.job_store.load(job_id)
        except JobNotFoundError:
            if self._has_reusable_workflow_cache(job_id):
                self.job_store.restore_missing_record(job_id)
                return
            self.job_store.create(job_id)

    def _has_reusable_workflow_cache(self, job_id: str) -> bool:
        """仅在保留了已完成的标题或图片结果时允许补建 job.json。"""
        return any(
            self.artifact_store.exists(job_id, path)
            for path in ("title/normalized.json", "images/groups.json")
        )

    def _prepare_category(self, value: JobYamlInput) -> None:
        """搜索、展示并验证一次人工类目选择。"""
        if self.category_workflow is None:
            raise YamlRunnerError("类目工作流尚未配置，请先填写完整 1688 凭证")
        if self.artifact_store.exists(value.job_id, "selected_category.json"):
            self._recover_selected_category(value.job_id)
            return
        candidates = self._load_or_search_candidates(value)
        if not candidates:
            raise YamlRunnerError("类目搜索没有返回可选择的叶子类目")
        self.artifact_store.write_yaml(
            value.job_id,
            "category_candidates.yaml",
            yaml.safe_dump(
                {
                    "candidates": [
                        candidate.model_dump(mode="json") for candidate in candidates
                    ]
                },
                allow_unicode=True,
                sort_keys=False,
            ),
        )
        for index, candidate in enumerate(candidates, start=1):
            self.write_output(f"[{index}] {candidate.category_id} - {candidate.name}")
        self.write_output("请选择序号或类目 ID：")
        selected_id = self._resolve_category_choice(self.read_input(), candidates)
        self.category_workflow.select_for_job(value.job_id, selected_id)

    def _recover_selected_category(self, job_id: str) -> None:
        """修复选择已写入但 Schema 或属性模板未完整落盘的中断。"""
        if self.artifact_store.exists(job_id, "schema.normalized.json"):
            schema = NormalizedSchema.model_validate(
                self.artifact_store.read_json(job_id, "schema.normalized.json")
            )
            self.artifact_store.write_yaml(
                job_id,
                "attributes.yaml",
                dump_attribute_draft(build_attribute_draft(schema)),
            )
            return
        selection = self.artifact_store.read_json(job_id, "selected_category.json")
        if not isinstance(selection, dict) or not isinstance(
            selection.get("category_id"), int
        ):
            raise YamlRunnerError("已保存的类目选择结构不合法")
        if not self.artifact_store.exists(job_id, "category_candidates.json"):
            raise YamlRunnerError("类目选择不完整且缺少候选列表，无法安全恢复")
        assert self.category_workflow is not None
        self.category_workflow.select_for_job(job_id, selection["category_id"])

    def _load_or_search_candidates(
        self, value: JobYamlInput
    ) -> list[CategoryCandidate]:
        """中断恢复时复用候选产物，首次运行才调用类目搜索。"""
        if not self.artifact_store.exists(value.job_id, "category_candidates.json"):
            assert self.category_workflow is not None
            return self.category_workflow.search_for_job(
                value.job_id, value.category.keyword
            )
        raw_candidates = self.artifact_store.read_json(
            value.job_id, "category_candidates.json"
        )
        if not isinstance(raw_candidates, list):
            raise YamlRunnerError("已保存的类目候选文件必须是数组")
        try:
            return [
                CategoryCandidate.model_validate(candidate)
                for candidate in raw_candidates
            ]
        except (TypeError, ValueError) as exc:
            raise YamlRunnerError("已保存的类目候选文件结构不合法") from exc

    @staticmethod
    def _resolve_category_choice(
        choice: str, candidates: list[CategoryCandidate]
    ) -> int:
        """把终端输入解析为当前候选中的类目 ID。"""
        normalized = choice.strip()
        candidate_ids = {candidate.category_id for candidate in candidates}
        if normalized.isdigit():
            numeric = int(normalized)
            if numeric in candidate_ids:
                return numeric
            if 1 <= numeric <= len(candidates):
                return candidates[numeric - 1].category_id
        raise YamlRunnerError("选择必须是候选序号或候选类目 ID")

    def _wait_for_attributes(self, job_id: str) -> None:
        """提示用户填写生成的属性文件，并在继续前校验关键元数据。"""
        if not self.artifact_store.exists(job_id, "attributes.yaml"):
            raise YamlRunnerError("类目选择后没有生成 attributes.yaml")
        path = self.artifact_store.root / job_id / "attributes.yaml"
        self.write_output(f"已生成 {path}")
        self.write_output("请填写属性文件，完成后按 Enter 继续...")
        self.read_input()
        raw_attributes = self.artifact_store.read_yaml(job_id, "attributes.yaml")
        selection = self.artifact_store.read_json(job_id, "selected_category.json")
        if not isinstance(raw_attributes, dict) or not isinstance(selection, dict):
            raise YamlRunnerError("属性文件或类目选择产物结构不合法")
        if raw_attributes.get("category_id") != selection.get("category_id"):
            raise YamlRunnerError("attributes.yaml 与当前选择的类目不一致")
        if not isinstance(raw_attributes.get("schema_hash"), str):
            raise YamlRunnerError("attributes.yaml 缺少 schema_hash")

    def _run_ai_workflows(self, value: JobYamlInput) -> None:
        """先提交全部启用分支，再在同一循环中交替查询各远程任务。"""
        if not value.coze.enabled and not value.bailian.enabled:
            return
        if self.ai_workflow is None:
            raise YamlRunnerError("AI 工作流尚未配置，请检查 .env")
        pending: dict[str, tuple[str, Callable[[str], RemoteRunResult], str]] = {}
        self._log_info("03/06", "AI 工作流", "开始提交或恢复可用分支")
        if value.bailian.enabled:
            refresh = self._start_title(value)
            if refresh is not None:
                pending["title"] = ("百炼标题", refresh, "title/normalized.json")
        if value.coze.enabled:
            refresh = self._start_images(value)
            if refresh is not None:
                pending["images"] = ("Coze 图片", refresh, "images/groups.json")
        if pending:
            # 两个平台都已是后台异步任务；先连续提交可避免在任一分支上阻塞数分钟。
            self._poll_many(value.job_id, pending)

    def _run_title(self, value: JobYamlInput) -> None:
        """兼容单独执行标题分支的调用，并等待其标准标题产物。"""
        refresh = self._start_title(value)
        if refresh is not None:
            self._poll_many(
                value.job_id,
                {"title": ("百炼标题", refresh, "title/normalized.json")},
            )

    def _start_title(
        self, value: JobYamlInput
    ) -> Callable[[str], RemoteRunResult] | None:
        """幂等提交或恢复百炼任务，返回后续非阻塞轮询动作。"""
        if self.artifact_store.exists(value.job_id, "title/normalized.json"):
            self._log_info("03/06", "百炼标题", "结果已经存在，跳过远程调用")
            return None
        assert self.ai_workflow is not None
        self._reconcile_remote_id(
            value.job_id,
            remote_key="bailian_task_id",
            branch_name="title",
            submission_path="title/submission.json",
        )
        record = self.job_store.load(value.job_id)
        if "bailian_task_id" not in record.remote_ids:
            workflow_input = self._resolve_bailian_workflow_input(value)
            self._begin_submission(
                value.job_id,
                label="百炼标题",
                intent_path="title/submission_intent.json",
            )
            self._log_info("03/06", "百炼标题", "正在提交异步任务")
            self.ai_workflow.submit_title(value.job_id, workflow_input)
            record = self.job_store.load(value.job_id)
            self._log_info(
                "03/06",
                "百炼标题",
                "异步任务已提交",
                remote_id=record.remote_ids.get("bailian_task_id"),
            )
        return self.ai_workflow.refresh_title

    def _resolve_bailian_workflow_input(
        self,
        value: JobYamlInput,
    ) -> TitleWorkflowInput:
        """将手工 URL 或 main 目录图片转换为百炼标题正式输入。"""
        if value.bailian.input_directory is None:
            workflow_input = value.bailian.to_workflow_input()
            assert workflow_input is not None
            return workflow_input
        if self.title_image_assets is None:
            raise YamlRunnerError(
                "百炼目录图片需要完整的 1688 相册上传凭证，请检查 .env"
            )
        self._log_info("03/06", "百炼标题图片", "开始发现 main 目录并准备相册图片")
        image_urls = self.title_image_assets.prepare(
            value.job_id,
            value.bailian.input_directory,
        )
        self._log_info(
            "03/06",
            "百炼标题图片",
            f"标题图片已准备完成，共 {len(image_urls)} 张",
        )
        workflow_input = value.bailian.to_workflow_input(image_urls)
        assert workflow_input is not None
        return workflow_input

    def _run_images(self, value: JobYamlInput) -> None:
        """兼容单独执行图片分支的调用，并等待其标准图片分组。"""
        refresh = self._start_images(value)
        if refresh is not None:
            self._poll_many(
                value.job_id,
                {"images": ("Coze 图片", refresh, "images/groups.json")},
            )

    def _start_images(
        self, value: JobYamlInput
    ) -> Callable[[str], RemoteRunResult] | None:
        """幂等提交或恢复 Coze 任务，返回后续非阻塞轮询动作。"""
        if self.artifact_store.exists(value.job_id, "images/groups.json"):
            self._log_info("03/06", "Coze 图片", "结果已经存在，跳过远程调用")
            return None
        assert self.ai_workflow is not None
        self._reconcile_remote_id(
            value.job_id,
            remote_key="coze_execute_id",
            branch_name="images",
            submission_path="images/submission.json",
        )
        record = self.job_store.load(value.job_id)
        if "coze_execute_id" not in record.remote_ids:
            # 无远程 ID 但已有意图时，平台是否收到提交无法判断，绝不能再次上传图片。
            if self.artifact_store.exists(
                value.job_id, "images/submission_intent.json"
            ):
                raise YamlRunnerError(
                    "Coze 图片上次提交状态不确定，已拒绝自动重提以避免重复消耗"
                )
            workflow_input = self._resolve_coze_workflow_input(value)
            self._begin_submission(
                value.job_id,
                label="Coze 图片",
                intent_path="images/submission_intent.json",
            )
            self._log_info("03/06", "Coze 图片", "正在上传输入图片并提交异步任务")
            self.ai_workflow.submit_images(value.job_id, workflow_input)
            record = self.job_store.load(value.job_id)
            self._log_info(
                "03/06",
                "Coze 图片",
                "异步任务已提交",
                remote_id=record.remote_ids.get("coze_execute_id"),
            )
        return self.ai_workflow.refresh_images

    def _reconcile_remote_id(
        self,
        job_id: str,
        *,
        remote_key: str,
        branch_name: str,
        submission_path: str,
    ) -> None:
        """从已落盘提交响应恢复尚未写入 job.json 的远程 ID。"""
        record = self.job_store.load(job_id)
        if remote_key in record.remote_ids or not self.artifact_store.exists(
            job_id, submission_path
        ):
            return
        result = RemoteRunResult.model_validate(
            self.artifact_store.read_json(job_id, submission_path)
        )
        remote_ids = {**record.remote_ids, remote_key: result.remote_id}
        branches = {**record.branches, branch_name: BranchState.RUNNING}
        self.job_store.save(
            record.model_copy(update={"remote_ids": remote_ids, "branches": branches}),
            expected_revision=record.revision,
        )

    def _begin_submission(
        self,
        job_id: str,
        *,
        label: str,
        intent_path: str,
    ) -> None:
        """原子记录提交意图，并阻止无法确认结果的任务被自动重提。"""
        if self.artifact_store.exists(job_id, intent_path):
            raise YamlRunnerError(
                f"{label}上次提交状态不确定，已拒绝自动重提以避免重复消耗"
            )
        self.artifact_store.write_json(
            job_id,
            intent_path,
            {"job_id": job_id, "status": "SUBMISSION_STARTED"},
        )

    def _poll(
        self,
        job_id: str,
        *,
        label: str,
        refresh: Callable[[str], RemoteRunResult],
        artifact_path: str,
    ) -> None:
        """兼容单一远程任务轮询，并复用统一的多分支轮询实现。"""
        self._poll_many(job_id, {label: (label, refresh, artifact_path)})

    def _poll_many(
        self,
        job_id: str,
        pending: dict[str, tuple[str, Callable[[str], RemoteRunResult], str]],
    ) -> None:
        """每轮查询所有尚未完成的后台任务，使百炼和 Coze 并行等待。"""
        started_at = self.monotonic()
        active = dict(pending)
        poll_counts = {branch_name: 0 for branch_name in active}
        while active:
            for branch_name, (label, refresh, artifact_path) in list(active.items()):
                result = refresh(job_id)
                poll_counts[branch_name] += 1
                elapsed = int(self.monotonic() - started_at)
                self._log_info(
                    "03/06",
                    label,
                    f"第 {poll_counts[branch_name]} 次查询，状态={result.status.value}，累计等待 {elapsed} 秒",
                    remote_id=result.remote_id,
                )
                if result.status is RemoteRunStatus.COMPLETED:
                    if not self.artifact_store.exists(job_id, artifact_path):
                        raise YamlRunnerError(f"{label}已完成但缺少本地标准结果")
                    if branch_name == "images":
                        # 图片 URL 可能短时失效，不能等待并行标题分支结束后再下载。
                        self._persist_completed_images(job_id)
                    del active[branch_name]
                    self._log_info(
                        "03/06",
                        label,
                        "远程任务完成，本地标准结果已生成",
                        remote_id=result.remote_id,
                    )
                    continue
                if result.status in {RemoteRunStatus.FAILED, RemoteRunStatus.CANCELLED}:
                    message = (
                        result.error_message or f"远程状态为 {result.status.value}"
                    )
                    self._log_failure(
                        "03/06",
                        label,
                        "查询异步结果",
                        message,
                        remote_id=result.remote_id,
                    )
                    self.workflow_cache_reset.reset_confirmed_failure(
                        job_id, branch_name
                    )
                    self._log_info(
                        "03/06",
                        label,
                        "远程任务已明确失败，已自动清理该分支缓存；下次运行将重新提交",
                    )
                    raise YamlRunnerError(f"{label}失败：{message}")
            if self.monotonic() - started_at >= self.timeout_seconds:
                labels = "、".join(label for label, _, _ in active.values())
                raise YamlRunnerError(
                    f"{labels}等待超时；远程 ID 已保存，可再次运行继续查询"
                )
            self.sleep(self.poll_interval_seconds)

    def _persist_completed_images(self, job_id: str) -> None:
        """在 Coze 完成后立即下载图片，避免临时链接过期导致审核页破图。"""
        if not self.artifact_store.exists(job_id, "images/groups.json"):
            return
        if self.artifact_store.exists(job_id, "images/local_groups.json"):
            self._log_info("05/06", "图片资产", "本地图片资产已经存在，跳过下载")
            return
        if self.http_client is None:
            self._log_info("05/06", "图片资产", "当前运行器未配置下载连接，跳过本地化")
            return
        images = DraftImages.model_validate(
            self.artifact_store.read_json(job_id, "images/groups.json")
        )
        self._log_info("05/06", "图片资产", "开始下载 Coze 临时图片到本地")
        try:
            persist_image_groups(job_id, images, self.artifact_store, self.http_client)
        except Exception as exc:
            self._log_failure("05/06", "图片资产", "下载并校验 Coze 图片", str(exc))
            raise
        for path in sorted(
            (self.artifact_store.root / job_id / "images" / "compression").glob(
                "*.json"
            )
        ):
            value = json.loads(path.read_text(encoding="utf-8"))
            self._log_info(
                "05/06",
                "图片资产",
                f"{path.stem} 已压缩：{value['original_size_bytes'] / 1024 / 1024:.2f}MB → {value['compressed_size_bytes'] / 1024 / 1024:.2f}MB，质量={value['quality']}，尺寸={value['width']}×{value['height']}",
            )
        self._log_info("05/06", "图片资产", "图片已本地化，可安全预览和后续上传")

    def _log_info(
        self, stage: str, branch: str, message: str, *, remote_id: str | None = None
    ) -> None:
        """在运行器内部安全写入普通阶段日志。"""
        if self.progress is not None:
            self.progress.info(stage, branch, message, remote_id=remote_id)

    def _log_failure(
        self,
        stage: str,
        branch: str,
        operation: str,
        reason: str,
        *,
        remote_id: str | None = None,
    ) -> None:
        """在运行器内部安全写入可定位的失败阶段日志。"""
        if self.progress is not None:
            self.progress.failure(stage, branch, operation, reason, remote_id=remote_id)
