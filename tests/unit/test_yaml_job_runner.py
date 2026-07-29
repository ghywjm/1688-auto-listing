"""验证 YAML 任务运行器的交互选择、恢复和异步轮询。"""

from pathlib import Path

import pytest
import yaml

from auto_listing.domain.ai_workflows import (
    ImageWorkflowInput,
    RemoteRunResult,
    RemoteRunStatus,
    TitleWorkflowInput,
)
from auto_listing.domain.errors import WorkflowOutputError, YamlRunnerError
from auto_listing.domain.job_input import JobYamlInput
from auto_listing.domain.marketplace import CategoryCandidate
from auto_listing.orchestration.yaml_job_runner import YamlJobRunner
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.job_store import JobStore


class FakeCategoryWorkflow:
    """记录类目搜索和选择，并生成运行器后续所需的最小属性文件。"""

    def __init__(self, artifacts: ArtifactStore) -> None:
        """保存产物依赖和调用记录。"""
        self.artifacts = artifacts
        self.search_keywords: list[str] = []
        self.selected_ids: list[int] = []

    def search_for_job(self, job_id: str, keyword: str) -> list[CategoryCandidate]:
        """返回两个固定叶子类目候选。"""
        self.search_keywords.append(keyword)
        return [
            CategoryCandidate(categoryID=123456, name="保温杯", isLeaf=True),
            CategoryCandidate(categoryID=234567, name="真空杯", isLeaf=True),
        ]

    def select_for_job(self, job_id: str, category_id: int) -> object:
        """记录选择并模拟真实流程生成的关键产物。"""
        self.selected_ids.append(category_id)
        self.artifacts.write_json(
            job_id,
            "selected_category.json",
            {"category_id": category_id, "name": "保温杯", "scene": "popular"},
        )
        self.artifacts.write_yaml(
            job_id,
            "attributes.yaml",
            """schema_hash: test-hash
category_id: 123456
scene: popular
cat_prop: {}
sale_prop: {}
sku_table: []
""",
        )
        self.artifacts.write_json(
            job_id,
            "schema.normalized.json",
            {
                "category_id": category_id,
                "scene": "popular",
                "context_path": "/popular",
                "active_component_ids": [],
                "components": [],
                "item_properties": [],
                "sale_properties": [],
                "schema_hash": "test-hash",
            },
        )
        return object()


class FakeDraftWorkflow:
    """记录草稿初始化任务。"""

    def __init__(self) -> None:
        """初始化调用记录。"""
        self.initialized: list[str] = []

    def initialize(self, job_id: str) -> object:
        """记录初始化并返回占位对象。"""
        self.initialized.append(job_id)
        return object()


class FakeAiWorkflow:
    """模拟两个平台的幂等提交、状态刷新和完成产物。"""

    def __init__(
        self,
        job_store: JobStore,
        artifacts: ArtifactStore,
        *,
        image_results: list[RemoteRunStatus] | None = None,
        title_results: list[RemoteRunStatus] | None = None,
    ) -> None:
        """保存状态序列、持久化依赖和调用次数。"""
        self.job_store = job_store
        self.artifacts = artifacts
        self.image_results = iter(image_results or [])
        self.title_results = iter(title_results or [])
        self.submit_images_calls = 0
        self.submitted_image_values: list[object] = []
        self.refresh_images_calls = 0
        self.submit_title_calls = 0
        self.submitted_title_values: list[TitleWorkflowInput] = []
        self.refresh_title_calls = 0

    def _save_remote_id(self, job_id: str, key: str, remote_id: str) -> None:
        """模拟真实 AiWorkflow 提交后的远程 ID 持久化。"""
        record = self.job_store.load(job_id)
        remote_ids = {**record.remote_ids, key: remote_id}
        self.job_store.save(
            record.model_copy(update={"remote_ids": remote_ids}),
            expected_revision=record.revision,
        )

    def submit_images(self, job_id: str, value: object) -> RemoteRunResult:
        """记录一次图片提交并保存 execute_id。"""
        self.submit_images_calls += 1
        self.submitted_image_values.append(value)
        self._save_remote_id(job_id, "coze_execute_id", "exec-1")
        return RemoteRunResult(
            remote_id="exec-1",
            status=RemoteRunStatus.QUEUED,
            raw_response={"execute_id": "exec-1"},
        )

    def refresh_images(self, job_id: str) -> RemoteRunResult:
        """返回下一图片状态，并在完成时写入标准图片分组。"""
        self.refresh_images_calls += 1
        status = next(self.image_results)
        if status is RemoteRunStatus.COMPLETED:
            self.artifacts.write_json(
                job_id,
                "images/groups.json",
                {
                    "image_urls": ["https://example.test/main.jpg"],
                    "image_urls_id": ["1", "0", "0"],
                    "main_images": ["https://example.test/main.jpg"],
                    "detail_images": [],
                    "sku_images": [],
                },
            )
        return RemoteRunResult(
            remote_id="exec-1",
            status=status,
            raw_response={"execute_id": "exec-1"},
            error_message="mock failed" if status is RemoteRunStatus.FAILED else None,
        )

    def submit_title(self, job_id: str, value: object) -> RemoteRunResult:
        """记录一次标题提交并保存 task_id。"""
        self.submit_title_calls += 1
        assert isinstance(value, TitleWorkflowInput)
        self.submitted_title_values.append(value)
        self._save_remote_id(job_id, "bailian_task_id", "task-1")
        return RemoteRunResult(
            remote_id="task-1",
            status=RemoteRunStatus.QUEUED,
            raw_response={"id": "task-1"},
        )

    def refresh_title(self, job_id: str) -> RemoteRunResult:
        """返回下一标题状态，并在完成时写入标准标题候选。"""
        self.refresh_title_calls += 1
        status = next(self.title_results)
        if status is RemoteRunStatus.COMPLETED:
            self.artifacts.write_json(
                job_id,
                "title/normalized.json",
                {"raw_text": "测试标题", "candidates": ["测试标题"]},
            )
        return RemoteRunResult(
            remote_id="task-1",
            status=status,
            raw_response={"id": "task-1"},
        )


class FakeTitleImageAssets:
    """模拟标题主图相册准备，避免运行器测试发出真实上传请求。"""

    def __init__(self, urls: list[str]) -> None:
        """保存将返回给百炼标题工作流的 URL。"""
        self.urls = urls
        self.prepared: list[tuple[str, Path]] = []

    def prepare(self, job_id: str, image_root: Path) -> list[str]:
        """记录准备请求并返回可访问的测试 URL。"""
        self.prepared.append((job_id, image_root))
        return self.urls


class FakeWorkflowCacheReset:
    """记录确认失败后的分支缓存重置请求。"""

    def __init__(self) -> None:
        """初始化空的重置调用记录。"""
        self.calls: list[tuple[str, str]] = []

    def reset_confirmed_failure(self, job_id: str, branch_name: str) -> object:
        """记录确认失败分支，不在此测试替身内修改文件。"""
        self.calls.append((job_id, branch_name))
        return object()


def _job_input() -> JobYamlInput:
    """返回禁用 AI 的最小运行器输入。"""
    return JobYamlInput.model_validate(
        {
            "job_id": "TEST-001",
            "category": {"keyword": "保温杯"},
            "coze": {"enabled": False},
            "bailian": {"enabled": False},
        }
    )


def _coze_job_input(tmp_path: Path) -> JobYamlInput:
    """返回启用 Mock Coze、禁用百炼的任务输入。"""
    template = tmp_path / "template.jpg"
    template.write_bytes(b"mock-image")
    return JobYamlInput.model_validate(
        {
            "job_id": "TEST-001",
            "category": {"keyword": "保温杯"},
            "coze": {
                "enabled": True,
                "category": "保温杯",
                "Product_Name": "测试商品",
                "filename": "mock-001",
                "moban": str(template),
            },
            "bailian": {"enabled": False},
        }
    )


def _directory_coze_job_input(tmp_path: Path) -> tuple[JobYamlInput, Path]:
    """返回具有完整固定目录结构的 Coze 任务输入。"""
    root = tmp_path / "coze-input"
    paths = {
        "main": root / "main" / "01.jpg",
        "detail": root / "detail_image" / "01.jpg",
        "common": root / "comimage" / "01.jpg",
        "sku": root / "sku" / "01.jpg",
        "template": root / "moban" / "template.jpg",
    }
    for path in paths.values():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"mock-image")
    value = JobYamlInput.model_validate(
        {
            "job_id": "TEST-001",
            "category": {"keyword": "遮阳帽"},
            "coze": {
                "enabled": True,
                "input_directory": str(root),
                "category": "遮阳帽",
                "parameters": "彩虹渐变",
                "Product_Name": "测试遮阳帽",
                "filename": "hat-001",
            },
            "bailian": {"enabled": False},
        }
    )
    return value, root


def _bailian_job_input() -> JobYamlInput:
    """返回启用百炼、禁用 Coze 的任务输入。"""
    return JobYamlInput.model_validate(
        {
            "job_id": "TEST-001",
            "category": {"keyword": "保温杯"},
            "coze": {"enabled": False},
            "bailian": {
                "enabled": True,
                "image_url": ["https://example.test/main.jpg"],
                "product_info": "测试商品",
                "task_type": "generate",
            },
        }
    )


def _directory_bailian_job_input(tmp_path: Path) -> tuple[JobYamlInput, Path]:
    """返回使用本地 main 图片的百炼标题任务输入。"""
    root = tmp_path / "bailian-input"
    main = root / "main"
    main.mkdir(parents=True)
    (main / "01.jpg").write_bytes(b"mock-image")
    value = JobYamlInput.model_validate(
        {
            "job_id": "TEST-001",
            "category": {"keyword": "遮阳帽"},
            "coze": {"enabled": False},
            "bailian": {
                "enabled": True,
                "input_directory": str(root),
                "product_info": "测试商品",
                "task_type": "generate",
            },
        }
    )
    return value, root


def _prepare_selected_job(
    tmp_path: Path,
) -> tuple[JobStore, ArtifactStore, FakeDraftWorkflow]:
    """创建已经选定类目并生成属性文件的恢复场景。"""
    job_store = JobStore(tmp_path)
    job_store.create("TEST-001")
    artifacts = ArtifactStore(tmp_path)
    artifacts.write_json(
        "TEST-001",
        "selected_category.json",
        {"category_id": 123456, "name": "保温杯", "scene": "popular"},
    )
    artifacts.write_yaml(
        "TEST-001",
        "attributes.yaml",
        """schema_hash: test-hash
category_id: 123456
scene: popular
cat_prop: {}
sale_prop: {}
sku_table: []
""",
    )
    artifacts.write_json(
        "TEST-001",
        "schema.normalized.json",
        {
            "category_id": 123456,
            "scene": "popular",
            "context_path": "/popular",
            "active_component_ids": [],
            "components": [],
            "item_properties": [],
            "sale_properties": [],
            "schema_hash": "test-hash",
        },
    )
    return job_store, artifacts, FakeDraftWorkflow()


def _runner(
    job_store: JobStore,
    artifacts: ArtifactStore,
    draft: FakeDraftWorkflow,
    ai: FakeAiWorkflow,
    *,
    title_image_assets: object | None = None,
    workflow_cache_reset: object | None = None,
    monotonic=lambda: 0.0,
    timeout_seconds: float = 600.0,
) -> YamlJobRunner:
    """创建无需真实等待和终端交互的恢复运行器。"""
    return YamlJobRunner(
        job_store,
        artifacts,
        category_workflow=None,
        ai_workflow=ai,
        draft_workflow=draft,
        title_image_assets=title_image_assets,
        workflow_cache_reset=workflow_cache_reset,
        read_input=lambda: "",
        write_output=lambda _: None,
        sleep=lambda _: None,
        monotonic=monotonic,
        timeout_seconds=timeout_seconds,
    )


def test_runner_recreates_missing_record_when_completed_ai_cache_is_preserved(
    tmp_path: Path,
) -> None:
    """清理历史表单后保留 AI 结果时，自动补建 job.json 而不删除缓存。"""
    job_store = JobStore(tmp_path)
    artifacts = ArtifactStore(tmp_path)
    artifacts.write_json("TEST-001", "title/normalized.json", {"titles": ["测试标题"]})
    artifacts.write_json(
        "TEST-001",
        "images/groups.json",
        {
            "image_urls_id": ["1", "1", "1"],
            "main_images": [],
            "detail_images": [],
            "sku_images": [],
        },
    )

    _runner(
        job_store, artifacts, FakeDraftWorkflow(), FakeAiWorkflow(job_store, artifacts)
    )._create_or_load_job("TEST-001")

    assert job_store.load("TEST-001").job_id == "TEST-001"
    assert artifacts.exists("TEST-001", "title/normalized.json")
    assert artifacts.exists("TEST-001", "images/groups.json")


def test_runner_uses_directory_images_before_submitting_bailian_title(
    tmp_path: Path,
) -> None:
    """目录模式先取得相册 URL，再以该 URL 提交百炼标题任务。"""
    job_store, artifacts, draft = _prepare_selected_job(tmp_path)
    value, root = _directory_bailian_job_input(tmp_path)
    ai = FakeAiWorkflow(job_store, artifacts, title_results=[RemoteRunStatus.COMPLETED])
    title_images = FakeTitleImageAssets(["https://cbu01.alicdn.com/title.jpg"])
    runner = _runner(
        job_store,
        artifacts,
        draft,
        ai,
        title_image_assets=title_images,
    )

    runner.prepare(value)

    assert title_images.prepared == [("TEST-001", root)]
    assert ai.submitted_title_values[0].image_url == [
        "https://cbu01.alicdn.com/title.jpg"
    ]


def test_runner_does_not_create_bailian_submission_intent_when_title_image_upload_fails(
    tmp_path: Path,
) -> None:
    """标题图片准备失败时不能伪造远程提交意图或调用百炼。"""
    job_store, artifacts, draft = _prepare_selected_job(tmp_path)
    value, _ = _directory_bailian_job_input(tmp_path)
    ai = FakeAiWorkflow(job_store, artifacts)

    class FailingTitleImageAssets:
        """模拟上传相册时发生的确定性失败。"""

        def prepare(self, job_id: str, image_root: Path) -> list[str]:
            """在百炼提交前抛出图片准备失败。"""
            raise YamlRunnerError("标题图片上传失败：01.jpg")

    runner = _runner(
        job_store,
        artifacts,
        draft,
        ai,
        title_image_assets=FailingTitleImageAssets(),
    )

    with pytest.raises(YamlRunnerError, match="标题图片上传失败"):
        runner.prepare(value)

    assert ai.submit_title_calls == 0
    assert not artifacts.exists("TEST-001", "title/submission_intent.json")


def test_runner_selects_numbered_category_and_initializes_draft(tmp_path: Path) -> None:
    """一次运行完成任务创建、编号选类、属性确认和草稿初始化。"""
    job_store = JobStore(tmp_path)
    artifacts = ArtifactStore(tmp_path)
    category = FakeCategoryWorkflow(artifacts)
    draft = FakeDraftWorkflow()
    answers = iter(["1", ""])
    messages: list[str] = []
    runner = YamlJobRunner(
        job_store,
        artifacts,
        category_workflow=category,
        ai_workflow=None,
        draft_workflow=draft,
        read_input=lambda: next(answers),
        write_output=messages.append,
        sleep=lambda _: None,
        monotonic=lambda: 0.0,
    )

    job_id = runner.prepare(_job_input())

    assert job_id == "TEST-001"
    assert job_store.load(job_id).job_id == job_id
    assert category.search_keywords == ["保温杯"]
    assert category.selected_ids == [123456]
    assert draft.initialized == [job_id]
    candidate_yaml = artifacts.read_yaml(job_id, "category_candidates.yaml")
    assert candidate_yaml["candidates"][0]["category_id"] == 123456
    assert any("[1] 123456 - 保温杯" in message for message in messages)
    assert any("attributes.yaml" in message for message in messages)


def test_runner_resumes_saved_category_candidates_without_searching_again(
    tmp_path: Path,
) -> None:
    """搜索后中断的任务直接复用候选，避免重复状态迁移。"""
    job_store = JobStore(tmp_path)
    job_store.create("TEST-001")
    artifacts = ArtifactStore(tmp_path)
    artifacts.write_json(
        "TEST-001",
        "category_candidates.json",
        [
            {"category_id": 123456, "name": "保温杯", "is_leaf": True},
            {"category_id": 234567, "name": "真空杯", "is_leaf": True},
        ],
    )
    category = FakeCategoryWorkflow(artifacts)
    draft = FakeDraftWorkflow()
    answers = iter(["123456", ""])
    runner = YamlJobRunner(
        job_store,
        artifacts,
        category_workflow=category,
        ai_workflow=None,
        draft_workflow=draft,
        read_input=lambda: next(answers),
        write_output=lambda _: None,
        sleep=lambda _: None,
        monotonic=lambda: 0.0,
    )

    runner.prepare(_job_input())

    assert category.search_keywords == []
    assert category.selected_ids == [123456]


def test_runner_submits_coze_once_and_polls_until_completed(tmp_path: Path) -> None:
    """没有远程 ID 时只提交一次，并刷新到完成产物出现。"""
    job_store, artifacts, draft = _prepare_selected_job(tmp_path)
    ai = FakeAiWorkflow(
        job_store,
        artifacts,
        image_results=[RemoteRunStatus.RUNNING, RemoteRunStatus.COMPLETED],
    )

    _runner(job_store, artifacts, draft, ai).prepare(_coze_job_input(tmp_path))

    assert ai.submit_images_calls == 1
    assert ai.refresh_images_calls == 2
    assert artifacts.exists("TEST-001", "images/groups.json")
    assert draft.initialized == ["TEST-001"]


def test_runner_discovers_directory_images_before_first_coze_submission(
    tmp_path: Path,
) -> None:
    """首次提交把固定目录中的路径转换为既有图片工作流输入。"""
    job_store, artifacts, draft = _prepare_selected_job(tmp_path / "output")
    value, root = _directory_coze_job_input(tmp_path)
    ai = FakeAiWorkflow(
        job_store,
        artifacts,
        image_results=[RemoteRunStatus.COMPLETED],
    )

    _runner(job_store, artifacts, draft, ai).prepare(value)

    assert ai.submit_images_calls == 1
    submitted = ai.submitted_image_values[0]
    assert isinstance(submitted, ImageWorkflowInput)
    assert submitted.main_image == [str(root / "main" / "01.jpg")]
    assert submitted.detail_image == [str(root / "detail_image" / "01.jpg")]
    assert submitted.comimage == [str(root / "comimage" / "01.jpg")]
    assert submitted.sku_info == [str(root / "sku" / "01.jpg")]
    assert submitted.moban == str(root / "moban" / "template.jpg")


def test_runner_resume_with_coze_id_does_not_scan_missing_input_directory(
    tmp_path: Path,
) -> None:
    """已有 execute_id 时目录即使被移走也只恢复远程轮询。"""
    job_store, artifacts, draft = _prepare_selected_job(tmp_path / "output")
    record = job_store.load("TEST-001")
    job_store.save(
        record.model_copy(update={"remote_ids": {"coze_execute_id": "exec-old"}}),
        expected_revision=record.revision,
    )
    value, root = _directory_coze_job_input(tmp_path)
    for path in sorted(root.rglob("*"), reverse=True):
        if path.is_file():
            path.unlink()
        elif path.is_dir():
            path.rmdir()
    root.rmdir()
    ai = FakeAiWorkflow(
        job_store,
        artifacts,
        image_results=[RemoteRunStatus.COMPLETED],
    )

    _runner(job_store, artifacts, draft, ai).prepare(value)

    assert ai.submit_images_calls == 0
    assert ai.refresh_images_calls == 1


def test_runner_submission_intent_does_not_scan_missing_input_directory(
    tmp_path: Path,
) -> None:
    """存在不确定提交意图时优先阻断，不依赖原始图片目录。"""
    job_store, artifacts, draft = _prepare_selected_job(tmp_path / "output")
    artifacts.write_json(
        "TEST-001",
        "images/submission_intent.json",
        {"job_id": "TEST-001", "status": "SUBMISSION_STARTED"},
    )
    value, root = _directory_coze_job_input(tmp_path)
    for path in sorted(root.rglob("*"), reverse=True):
        if path.is_file():
            path.unlink()
        elif path.is_dir():
            path.rmdir()
    root.rmdir()
    ai = FakeAiWorkflow(job_store, artifacts)

    with pytest.raises(YamlRunnerError, match="状态不确定"):
        _runner(job_store, artifacts, draft, ai).prepare(value)

    assert ai.submit_images_calls == 0


def test_runner_resumes_existing_coze_id_without_resubmission(tmp_path: Path) -> None:
    """任务已有 execute_id 时直接刷新原任务，不再次调用提交。"""
    job_store, artifacts, draft = _prepare_selected_job(tmp_path)
    record = job_store.load("TEST-001")
    job_store.save(
        record.model_copy(update={"remote_ids": {"coze_execute_id": "exec-old"}}),
        expected_revision=record.revision,
    )
    ai = FakeAiWorkflow(
        job_store,
        artifacts,
        image_results=[RemoteRunStatus.COMPLETED],
    )
    value = _coze_job_input(tmp_path)
    Path(value.coze.moban).unlink()

    _runner(job_store, artifacts, draft, ai).prepare(value)

    assert ai.submit_images_calls == 0
    assert ai.refresh_images_calls == 1


def test_runner_skips_completed_coze_artifact(tmp_path: Path) -> None:
    """本地图片标准结果已存在时提交和刷新都跳过。"""
    job_store, artifacts, draft = _prepare_selected_job(tmp_path)
    artifacts.write_json(
        "TEST-001",
        "images/groups.json",
        {
            "image_urls": ["https://example.test/main.jpg"],
            "image_urls_id": ["1", "0", "0"],
            "main_images": ["https://example.test/main.jpg"],
            "detail_images": [],
            "sku_images": [],
        },
    )
    ai = FakeAiWorkflow(job_store, artifacts)

    _runner(job_store, artifacts, draft, ai).prepare(_coze_job_input(tmp_path))

    assert ai.submit_images_calls == 0
    assert ai.refresh_images_calls == 0


def test_runner_stops_when_coze_fails_and_resets_confirmed_failure_cache(
    tmp_path: Path,
) -> None:
    """远程明确失败时停止本次执行，并清理下次重试所需的 Coze 缓存。"""
    job_store, artifacts, draft = _prepare_selected_job(tmp_path)
    ai = FakeAiWorkflow(
        job_store,
        artifacts,
        image_results=[RemoteRunStatus.FAILED],
    )

    cache_reset = FakeWorkflowCacheReset()
    with pytest.raises(YamlRunnerError, match="mock failed"):
        _runner(
            job_store,
            artifacts,
            draft,
            ai,
            workflow_cache_reset=cache_reset,
        ).prepare(_coze_job_input(tmp_path))

    assert ai.submit_images_calls == 1
    assert draft.initialized == []
    assert cache_reset.calls == [("TEST-001", "images")]


def test_runner_times_out_without_losing_remote_id(tmp_path: Path) -> None:
    """查询超过本地等待上限时退出，但保存的 execute_id 可供下次恢复。"""
    job_store, artifacts, draft = _prepare_selected_job(tmp_path)
    ai = FakeAiWorkflow(
        job_store,
        artifacts,
        image_results=[RemoteRunStatus.RUNNING, RemoteRunStatus.RUNNING],
    )
    clock_values = iter([0.0, 0.0, 11.0])

    with pytest.raises(YamlRunnerError, match="等待超时"):
        _runner(
            job_store,
            artifacts,
            draft,
            ai,
            monotonic=lambda: next(clock_values),
            timeout_seconds=10.0,
        ).prepare(_coze_job_input(tmp_path))

    assert ai.submit_images_calls == 1
    assert job_store.load("TEST-001").remote_ids["coze_execute_id"] == "exec-1"


def test_runner_submits_bailian_once_and_waits_for_normalized_title(
    tmp_path: Path,
) -> None:
    """百炼分支使用独立 task_id 并等待标准标题候选产物。"""
    job_store, artifacts, draft = _prepare_selected_job(tmp_path)
    ai = FakeAiWorkflow(
        job_store,
        artifacts,
        title_results=[RemoteRunStatus.COMPLETED],
    )

    _runner(job_store, artifacts, draft, ai).prepare(_bailian_job_input())

    assert ai.submit_title_calls == 1
    assert ai.refresh_title_calls == 1
    assert artifacts.exists("TEST-001", "title/normalized.json")


def test_runner_submits_bailian_and_coze_before_polling_either_branch(
    tmp_path: Path,
) -> None:
    """验证两个远程工作流先同时进入队列，再交替轮询而非串行等待。"""
    job_store, artifacts, draft = _prepare_selected_job(tmp_path)
    template = tmp_path / "template.jpg"
    template.write_bytes(b"mock-image")
    events: list[str] = []

    class OrderedAiWorkflow(FakeAiWorkflow):
        """记录提交与查询顺序，证明运行器没有先阻塞等待单一分支。"""

        def submit_title(self, job_id: str, value: object) -> RemoteRunResult:
            """记录标题提交，再复用测试替身的默认保存行为。"""
            events.append("submit_title")
            return super().submit_title(job_id, value)

        def submit_images(self, job_id: str, value: object) -> RemoteRunResult:
            """记录图片提交，再复用测试替身的默认保存行为。"""
            events.append("submit_images")
            return super().submit_images(job_id, value)

        def refresh_title(self, job_id: str) -> RemoteRunResult:
            """记录标题查询，再复用默认完成结果。"""
            events.append("refresh_title")
            return super().refresh_title(job_id)

        def refresh_images(self, job_id: str) -> RemoteRunResult:
            """记录图片查询，再复用默认完成结果。"""
            events.append("refresh_images")
            return super().refresh_images(job_id)

    ai = OrderedAiWorkflow(
        job_store,
        artifacts,
        title_results=[RemoteRunStatus.COMPLETED],
        image_results=[RemoteRunStatus.COMPLETED],
    )
    value = JobYamlInput.model_validate(
        {
            "job_id": "TEST-001",
            "category": {"keyword": "保温杯"},
            "coze": {
                "enabled": True,
                "category": "保温杯",
                "Product_Name": "测试商品",
                "filename": "parallel-001",
                "moban": str(template),
            },
            "bailian": {
                "enabled": True,
                "image_url": ["https://example.test/main.jpg"],
                "product_info": "测试商品",
                "task_type": "generate",
            },
        }
    )

    _runner(job_store, artifacts, draft, ai).prepare(value)

    assert events[:2] == ["submit_title", "submit_images"]
    assert {"refresh_title", "refresh_images"} <= set(events)


def test_runner_rejects_missing_coze_file_before_creating_job(tmp_path: Path) -> None:
    """本地图片缺失时在创建任务和调用外部平台前停止。"""
    job_store = JobStore(tmp_path / "output")
    artifacts = ArtifactStore(tmp_path / "output")
    value = JobYamlInput.model_validate(
        {
            "job_id": "TEST-MISSING",
            "category": {"keyword": "保温杯"},
            "coze": {
                "enabled": True,
                "category": "保温杯",
                "Product_Name": "测试商品",
                "filename": "missing",
                "moban": str(tmp_path / "missing.jpg"),
            },
            "bailian": {"enabled": False},
        }
    )
    runner = YamlJobRunner(
        job_store,
        artifacts,
        category_workflow=None,
        ai_workflow=None,
        draft_workflow=FakeDraftWorkflow(),
        read_input=lambda: "",
        write_output=lambda _: None,
    )

    with pytest.raises(YamlRunnerError, match="图片文件不存在"):
        runner.prepare(value)

    assert not (tmp_path / "output" / "TEST-MISSING").exists()


def test_runner_recovers_partial_selected_category_bundle(tmp_path: Path) -> None:
    """已写选择但缺少 Schema 时重做选择，不重复搜索或再次询问类目。"""
    job_store = JobStore(tmp_path)
    job_store.create("TEST-001")
    artifacts = ArtifactStore(tmp_path)
    artifacts.write_json(
        "TEST-001",
        "category_candidates.json",
        [{"category_id": 123456, "name": "保温杯", "is_leaf": True}],
    )
    artifacts.write_json(
        "TEST-001",
        "selected_category.json",
        {"category_id": 123456, "name": "保温杯", "scene": "popular"},
    )
    category = FakeCategoryWorkflow(artifacts)
    answers = iter([""])
    runner = YamlJobRunner(
        job_store,
        artifacts,
        category_workflow=category,
        ai_workflow=None,
        draft_workflow=FakeDraftWorkflow(),
        read_input=lambda: next(answers),
        write_output=lambda _: None,
    )

    runner.prepare(_job_input())

    assert category.search_keywords == []
    assert category.selected_ids == [123456]
    assert artifacts.exists("TEST-001", "schema.normalized.json")


def test_runner_resume_with_remote_id_does_not_require_original_coze_file(
    tmp_path: Path,
) -> None:
    """已提交的 Coze 任务只查询远程 ID，不重新检查已移动的原图。"""
    job_store, artifacts, draft = _prepare_selected_job(tmp_path)
    record = job_store.load("TEST-001")
    job_store.save(
        record.model_copy(update={"remote_ids": {"coze_execute_id": "exec-1"}}),
        expected_revision=record.revision,
    )
    ai = FakeAiWorkflow(
        job_store,
        artifacts,
        image_results=[RemoteRunStatus.COMPLETED],
    )
    value = JobYamlInput.model_validate(
        {
            "job_id": "TEST-001",
            "category": {"keyword": "保温杯"},
            "coze": {
                "enabled": True,
                "category": "保温杯",
                "Product_Name": "测试商品",
                "filename": "resume",
                "moban": str(tmp_path / "moved.jpg"),
            },
            "bailian": {"enabled": False},
        }
    )

    _runner(job_store, artifacts, draft, ai).prepare(value)

    assert ai.submit_images_calls == 0
    assert ai.refresh_images_calls == 1


def test_runner_validates_attribute_schema_before_ai_submission(tmp_path: Path) -> None:
    """属性版本不匹配时先失败，不能消耗远程工作流。"""
    job_store, artifacts, draft = _prepare_selected_job(tmp_path)
    attributes = artifacts.read_yaml("TEST-001", "attributes.yaml")
    attributes["schema_hash"] = "stale-hash"
    artifacts.write_yaml(
        "TEST-001",
        "attributes.yaml",
        yaml.safe_dump(attributes, allow_unicode=True, sort_keys=False),
    )
    ai = FakeAiWorkflow(job_store, artifacts)

    with pytest.raises(WorkflowOutputError, match="版本不一致"):
        _runner(job_store, artifacts, draft, ai).prepare(_coze_job_input(tmp_path))

    assert ai.submit_images_calls == 0


def test_runner_recovers_remote_id_from_saved_submission_artifact(
    tmp_path: Path,
) -> None:
    """提交响应已落盘但 job 未保存 ID 时先对账，不能再次提交。"""
    job_store, artifacts, draft = _prepare_selected_job(tmp_path)
    artifacts.write_json(
        "TEST-001",
        "images/submission.json",
        {
            "remote_id": "exec-recovered",
            "status": "QUEUED",
            "raw_response": {"execute_id": "exec-recovered"},
            "error_message": None,
        },
    )
    ai = FakeAiWorkflow(
        job_store,
        artifacts,
        image_results=[RemoteRunStatus.COMPLETED],
    )
    value = _coze_job_input(tmp_path)
    Path(value.coze.moban).unlink()

    _runner(job_store, artifacts, draft, ai).prepare(value)

    assert ai.submit_images_calls == 0
    assert job_store.load("TEST-001").remote_ids["coze_execute_id"] == "exec-recovered"


def test_runner_refuses_resubmit_when_previous_submission_is_uncertain(
    tmp_path: Path,
) -> None:
    """提交意图存在但没有响应或 ID 时保守停止，避免重复消耗。"""
    job_store, artifacts, draft = _prepare_selected_job(tmp_path)

    class UncertainAiWorkflow(FakeAiWorkflow):
        """模拟平台可能已接受请求但客户端未收到响应。"""

        def submit_images(self, job_id: str, value: object) -> RemoteRunResult:
            """记录远程调用后直接断开，不保存提交响应或 ID。"""
            self.submit_images_calls += 1
            raise RuntimeError("connection lost after submit")

    ai = UncertainAiWorkflow(job_store, artifacts)
    value = _coze_job_input(tmp_path)

    with pytest.raises(RuntimeError, match="connection lost"):
        _runner(job_store, artifacts, draft, ai).prepare(value)

    assert artifacts.exists("TEST-001", "images/submission_intent.json")
    with pytest.raises(YamlRunnerError, match="状态不确定"):
        _runner(job_store, artifacts, draft, ai).prepare(value)
    assert ai.submit_images_calls == 1
