"""通过单份 YAML 和终端交互编排首次商品链路联调。"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from time import monotonic, sleep
from typing import Protocol

import yaml

from auto_listing.domain.ai_workflows import RemoteRunResult, RemoteRunStatus
from auto_listing.domain.errors import JobNotFoundError, YamlRunnerError
from auto_listing.domain.job_input import JobYamlInput
from auto_listing.domain.marketplace import CategoryCandidate, NormalizedSchema
from auto_listing.domain.states import BranchState
from auto_listing.services.attribute_service import (
    build_attribute_draft,
    dump_attribute_draft,
)
from auto_listing.services.draft_service import build_initial_draft
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.job_store import JobStore


class CategoryWorkflowProtocol(Protocol):
    """声明交互运行器使用的类目动作。"""

    def search_for_job(
        self, job_id: str, keyword: str
    ) -> list[CategoryCandidate]:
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
        read_input: Callable[[], str] = input,
        write_output: Callable[[str], object] = print,
        sleep: Callable[[float], object] = sleep,
        monotonic: Callable[[], float] = monotonic,
        poll_interval_seconds: float = 3.0,
        timeout_seconds: float = 600.0,
    ) -> None:
        """保存现有工作流以及可替换的终端和时钟依赖。"""
        self.job_store = job_store
        self.artifact_store = artifact_store
        self.category_workflow = category_workflow
        self.ai_workflow = ai_workflow
        self.draft_workflow = draft_workflow
        self.read_input = read_input
        self.write_output = write_output
        self.sleep = sleep
        self.monotonic = monotonic
        self.poll_interval_seconds = poll_interval_seconds
        self.timeout_seconds = timeout_seconds

    def prepare(self, value: JobYamlInput) -> str:
        """准备类目、属性和草稿，后续版本在同一入口完成 AI 轮询。"""
        self._validate_local_inputs(value)
        self._create_or_load_job(value.job_id)
        if not self._category_bundle_complete(value.job_id):
            self._prepare_category(value)
        self._wait_for_attributes(value.job_id)
        build_initial_draft(value.job_id, self.artifact_store)
        self._run_ai_workflows(value)
        self.draft_workflow.initialize(value.job_id)
        return value.job_id

    def _validate_local_inputs(self, value: JobYamlInput) -> None:
        """在创建任务前验证 Coze 将要上传的全部本地图片。"""
        if not value.coze.enabled:
            return
        if self.artifact_store.exists(
            value.job_id, "images/groups.json"
        ) or self.artifact_store.exists(value.job_id, "images/submission.json"):
            return
        try:
            record = self.job_store.load(value.job_id)
        except JobNotFoundError:
            record = None
        if record is not None and "coze_execute_id" in record.remote_ids:
            return
        paths = [
            *value.coze.main_image,
            *value.coze.detail_image,
            *value.coze.comimage,
            *value.coze.sku_info,
            value.coze.moban,
        ]
        for raw_path in paths:
            path = Path(raw_path)
            if not path.is_file():
                raise YamlRunnerError(f"Coze 图片文件不存在：{path}")
            if path.stat().st_size == 0:
                raise YamlRunnerError(f"Coze 图片文件为空：{path}")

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
            self.job_store.create(job_id)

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
            self.write_output(
                f"[{index}] {candidate.category_id} - {candidate.name}"
            )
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
        if not self.artifact_store.exists(
            value.job_id, "category_candidates.json"
        ):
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
        """按分支配置提交一次并轮询已保存的远程任务。"""
        if not value.coze.enabled and not value.bailian.enabled:
            return
        if self.ai_workflow is None:
            raise YamlRunnerError("AI 工作流尚未配置，请检查 .env")
        if value.bailian.enabled:
            self._run_title(value)
        if value.coze.enabled:
            self._run_images(value)

    def _run_title(self, value: JobYamlInput) -> None:
        """幂等提交或恢复百炼任务，并等待标准标题产物。"""
        if self.artifact_store.exists(value.job_id, "title/normalized.json"):
            self.write_output("百炼标题结果已经存在，跳过远程调用")
            return
        assert self.ai_workflow is not None
        self._reconcile_remote_id(
            value.job_id,
            remote_key="bailian_task_id",
            branch_name="title",
            submission_path="title/submission.json",
        )
        record = self.job_store.load(value.job_id)
        if "bailian_task_id" not in record.remote_ids:
            workflow_input = value.bailian.to_workflow_input()
            assert workflow_input is not None
            self.ai_workflow.submit_title(value.job_id, workflow_input)
        self._poll(
            value.job_id,
            label="百炼标题",
            refresh=self.ai_workflow.refresh_title,
            artifact_path="title/normalized.json",
        )

    def _run_images(self, value: JobYamlInput) -> None:
        """幂等提交或恢复 Coze 任务，并等待标准图片分组。"""
        if self.artifact_store.exists(value.job_id, "images/groups.json"):
            self.write_output("Coze 图片结果已经存在，跳过远程调用")
            return
        assert self.ai_workflow is not None
        self._reconcile_remote_id(
            value.job_id,
            remote_key="coze_execute_id",
            branch_name="images",
            submission_path="images/submission.json",
        )
        record = self.job_store.load(value.job_id)
        if "coze_execute_id" not in record.remote_ids:
            workflow_input = value.coze.to_workflow_input()
            assert workflow_input is not None
            self.ai_workflow.submit_images(value.job_id, workflow_input)
        self._poll(
            value.job_id,
            label="Coze 图片",
            refresh=self.ai_workflow.refresh_images,
            artifact_path="images/groups.json",
        )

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

    def _poll(
        self,
        job_id: str,
        *,
        label: str,
        refresh: Callable[[str], RemoteRunResult],
        artifact_path: str,
    ) -> None:
        """定时刷新同一个远程任务，完成、失败或超时时退出。"""
        started_at = self.monotonic()
        while True:
            result = refresh(job_id)
            self.write_output(f"{label}状态：{result.status.value}")
            if result.status is RemoteRunStatus.COMPLETED:
                if not self.artifact_store.exists(job_id, artifact_path):
                    raise YamlRunnerError(f"{label}已完成但缺少本地标准结果")
                return
            if result.status in {RemoteRunStatus.FAILED, RemoteRunStatus.CANCELLED}:
                message = result.error_message or f"远程状态为 {result.status.value}"
                raise YamlRunnerError(f"{label}失败：{message}")
            if self.monotonic() - started_at >= self.timeout_seconds:
                raise YamlRunnerError(
                    f"{label}等待超时；远程 ID 已保存，可再次运行继续查询"
                )
            self.sleep(self.poll_interval_seconds)
