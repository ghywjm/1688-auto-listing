"""验证两条 AI 异步分支的幂等提交、查询、持久化和恢复。"""

from pathlib import Path

from auto_listing.domain.ai_workflows import (
    ImageWorkflowInput,
    RemoteRunResult,
    RemoteRunStatus,
    TitleWorkflowInput,
)
from auto_listing.domain.states import BranchState, JobState
from auto_listing.orchestration.ai_workflow import AiWorkflow
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.job_store import JobStore


class FakeBailianClient:
    """记录百炼提交和查询次数并返回可切换结果。"""

    def __init__(self) -> None:
        """初始化调用记录和排队结果。"""
        self.submit_calls: list[tuple[str, dict[str, object]]] = []
        self.retrieve_calls: list[str] = []
        self.result = RemoteRunResult(
            remote_id="resp-1",
            status=RemoteRunStatus.QUEUED,
            raw_response={"id": "resp-1", "status": "queued"},
        )

    def submit(self, prompt: str, biz_params: dict[str, object]) -> RemoteRunResult:
        """记录提交并返回当前结果。"""
        self.submit_calls.append((prompt, biz_params))
        return self.result

    def retrieve(self, task_id: str) -> RemoteRunResult:
        """记录查询并返回当前结果。"""
        self.retrieve_calls.append(task_id)
        return self.result


class FakeCozeClient:
    """记录 Coze 上传、提交和查询，并返回可切换结果。"""

    def __init__(self) -> None:
        """初始化调用记录和排队结果。"""
        self.upload_calls: list[dict[str, object]] = []
        self.submit_calls: list[tuple[str, dict[str, object]]] = []
        self.retrieve_calls: list[tuple[str, str]] = []
        self.result = RemoteRunResult(
            remote_id="exec-1",
            status=RemoteRunStatus.QUEUED,
            raw_response={"execute_id": "exec-1"},
        )

    def upload_parameters(self, parameters: dict[str, object]) -> dict[str, object]:
        """记录原参数并返回代表已经上传的参数。"""
        self.upload_calls.append(parameters)
        return {**parameters, "main_image": '[{"file_id":"file-1"}]'}

    def submit(
        self,
        workflow_id: str,
        parameters: dict[str, object],
    ) -> RemoteRunResult:
        """记录工作流提交并返回当前结果。"""
        self.submit_calls.append((workflow_id, parameters))
        return self.result

    def retrieve(self, workflow_id: str, execute_id: str) -> RemoteRunResult:
        """记录运行历史查询并返回当前结果。"""
        self.retrieve_calls.append((workflow_id, execute_id))
        return self.result


def _title_input() -> TitleWorkflowInput:
    """创建最小合法标题工作流输入。"""
    return TitleWorkflowInput(
        image_url=["https://example.com/main.jpg"],
        product_info="保温杯",
        task_type="generate",
    )


def _image_input() -> ImageWorkflowInput:
    """创建最小合法图片工作流输入。"""
    return ImageWorkflowInput(
        category="杯子",
        main_image=["input/main.jpg"],
        Product_Name="保温杯",
        filename="cup-1",
        moban="input/template.jpg",
    )


def _workflow(tmp_path: Path) -> tuple[AiWorkflow, FakeBailianClient, FakeCozeClient]:
    """创建包含任务和两个假平台客户端的编排器。"""
    store = JobStore(tmp_path)
    store.create("JOB-1")
    bailian = FakeBailianClient()
    coze = FakeCozeClient()
    workflow = AiWorkflow(
        store,
        ArtifactStore(tmp_path),
        bailian_client=bailian,
        coze_client=coze,
        bailian_prompt="根据输入参数生成标题",
        coze_workflow_id="workflow-1",
    )
    return workflow, bailian, coze


def test_submit_title_persists_remote_id_and_is_idempotent(tmp_path: Path) -> None:
    """验证标题远程 ID 持久化后重复提交不会创建第二个百炼任务。"""
    workflow, bailian, _ = _workflow(tmp_path)

    first = workflow.submit_title("JOB-1", _title_input())
    second = workflow.submit_title("JOB-1", _title_input())

    assert first.remote_id == second.remote_id == "resp-1"
    assert len(bailian.submit_calls) == 1
    record = workflow.job_store.load("JOB-1")
    assert record.remote_ids["bailian_task_id"] == "resp-1"
    assert record.branches["title"] is BranchState.RUNNING


def test_refresh_title_saves_raw_and_normalized_result(tmp_path: Path) -> None:
    """验证百炼完成后保存原始证据、标题候选并更新分支状态。"""
    workflow, bailian, _ = _workflow(tmp_path)
    workflow.submit_title("JOB-1", _title_input())
    bailian.result = RemoteRunResult(
        remote_id="resp-1",
        status=RemoteRunStatus.COMPLETED,
        raw_response={
            "id": "resp-1",
            "status": "completed",
            "output": [
                {
                    "content": [
                        {"type": "output_text", "text": '{"titles":["标题甲"]}'}
                    ]
                }
            ],
        },
    )

    result = workflow.refresh_title("JOB-1")

    assert result.status is RemoteRunStatus.COMPLETED
    normalized = workflow.artifact_store.read_json("JOB-1", "title/normalized.json")
    assert normalized["candidates"] == ["标题甲"]
    assert workflow.job_store.load("JOB-1").branches["title"] is BranchState.SUCCEEDED


def test_new_workflow_instance_resumes_title_by_saved_id(tmp_path: Path) -> None:
    """验证进程重启后的新编排器使用 job.json 中 ID 继续查询。"""
    workflow, bailian, coze = _workflow(tmp_path)
    workflow.submit_title("JOB-1", _title_input())
    resumed = AiWorkflow(
        workflow.job_store,
        workflow.artifact_store,
        bailian_client=bailian,
        coze_client=coze,
        bailian_prompt="根据输入参数生成标题",
        coze_workflow_id="workflow-1",
    )

    resumed.refresh_title("JOB-1")

    assert bailian.retrieve_calls == ["resp-1"]


def test_submit_and_refresh_images_persists_three_groups(tmp_path: Path) -> None:
    """验证 Coze 完成输出按三类图片解析并持久化。"""
    workflow, _, coze = _workflow(tmp_path)
    workflow.submit_images("JOB-1", _image_input())
    coze.result = RemoteRunResult(
        remote_id="exec-1",
        status=RemoteRunStatus.COMPLETED,
        raw_response={
            "execute_status": "Success",
            "output": {
                "image_urls": [
                    "https://example.com/detail.jpg",
                    "https://example.com/main.jpg",
                    "https://example.com/sku.jpg",
                ],
                "image_urls_id": ["1", "1", "1"],
            },
        },
    )

    result = workflow.refresh_images("JOB-1")

    assert result.status is RemoteRunStatus.COMPLETED
    groups = workflow.artifact_store.read_json("JOB-1", "images/groups.json")
    assert groups["main_images"] == ["https://example.com/main.jpg"]
    assert groups["detail_images"] == ["https://example.com/detail.jpg"]
    assert groups["sku_images"] == ["https://example.com/sku.jpg"]
    record = workflow.job_store.load("JOB-1")
    assert record.remote_ids["coze_execute_id"] == "exec-1"
    assert record.branches["images"] is BranchState.SUCCEEDED


def test_failed_remote_run_marks_branch_and_job_failed(tmp_path: Path) -> None:
    """验证远程失败保存错误并将任务明确置为失败。"""
    workflow, bailian, _ = _workflow(tmp_path)
    workflow.submit_title("JOB-1", _title_input())
    bailian.result = RemoteRunResult(
        remote_id="resp-1",
        status=RemoteRunStatus.FAILED,
        raw_response={"id": "resp-1", "status": "failed"},
        error_message="标题节点失败",
    )

    workflow.refresh_title("JOB-1")

    record = workflow.job_store.load("JOB-1")
    assert record.branches["title"] is BranchState.FAILED
    assert record.state is JobState.FAILED
    assert record.last_error == "标题节点失败"


def test_completed_image_refresh_recovers_a_previous_local_parse_failure(tmp_path: Path) -> None:
    """验证修复本地解析器后可复用同一 Coze 结果恢复任务，不重复提交图片。"""
    workflow, _, coze = _workflow(tmp_path)
    workflow.submit_images("JOB-1", _image_input())
    coze.result = RemoteRunResult(
        remote_id="exec-1",
        status=RemoteRunStatus.COMPLETED,
        raw_response={"output": {"wrong": "shape"}},
    )

    try:
        workflow.refresh_images("JOB-1")
    except Exception:
        pass

    coze.result = RemoteRunResult(
        remote_id="exec-1",
        status=RemoteRunStatus.COMPLETED,
        raw_response={
            "output": '{"Output":"{\\"image_urls\\":[\\"https://example.com/main.jpg\\"],\\"image_urls_id\\":[\\"0\\",\\"1\\",\\"0\\"]}"}'
        },
    )

    workflow.refresh_images("JOB-1")

    record = workflow.job_store.load("JOB-1")
    assert record.state is JobState.WAITING_ATTRIBUTES
    assert record.branches["images"] is BranchState.SUCCEEDED
    assert workflow.artifact_store.exists("JOB-1", "images/groups.json")
