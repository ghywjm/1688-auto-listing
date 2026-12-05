"""贯通三路异步结果、运营 Excel、V2 草稿和最终 Payload。"""

from __future__ import annotations

from pathlib import Path

import httpx

from auto_listing.adapters.alibaba_listing_mapper import AlibabaListingMapper
from auto_listing.domain.ai_workflows import (
    ImageWorkflowInput,
    RemoteRunResult,
    RemoteRunStatus,
    TitleWorkflowInput,
)
from auto_listing.domain.attribute_workflows import AttributeWorkflowTaskInputV2
from auto_listing.domain.task import TaskState
from auto_listing.orchestration.ai_workflow import AiWorkflow
from auto_listing.orchestration.attribute_ai_workflow import AttributeAiWorkflow
from auto_listing.orchestration.draft_assembly_workflow import DraftAssemblyWorkflow
from auto_listing.orchestration.payload_workflow import PayloadWorkflow
from auto_listing.services.temporary_image_workspace import TemporaryImageWorkspace
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.draft_store import DraftStore
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository
from auto_listing.storage.upload_event_store import UploadEventStore
from auto_listing.storage.upload_store import UploadStore
from tests.unit.test_ai_workflow import FakeBailianClient, FakeCozeClient
from tests.unit.test_attribute_ai_workflow import FIXTURE, FakeAttributeGateway
from tests.unit.test_draft_assembly_workflow import _raw_schema
from tests.unit.test_operations_workbook_service import _build_workbook


class EndToEnd1688Gateway:
    """模拟完整 Schema、相册上传和稳定增量 Schema。"""

    def __init__(self) -> None:
        """初始化相册计数与最终 Schema 请求记录。"""
        self.upload_count = 0
        self.sub_requests: list[dict[str, object]] = []

    def get_schema(self, category_id: int, scene: str) -> dict[str, object]:
        """返回与真实属性夹具一致的完整 Schema。"""
        schema = _raw_schema()
        schema["data"]["freight"]["type"] = "cbu_freight"
        schema["data"]["freight"]["fields"]["uiType"] = "cbu_freight"
        schema["data"]["freight"]["fields"]["dataSource"] = [
            {"value": 11864709, "text": "义乌小件模板"}
        ]
        return schema

    def get_sub_schema(
        self,
        category_id: int,
        scene: str,
        data_body: dict[str, object],
    ) -> dict[str, object]:
        """记录候选表单并返回稳定空增量。"""
        self.sub_requests.append(data_body)
        return {"data": {}}

    def get_freight_templates(
        self,
        category_id: int,
        address_id: int | None = None,
    ) -> list[dict[str, object]]:
        """返回与运营工作簿匹配的固定运费模板列表。"""
        return [{"id": 11864709, "name": "义乌小件模板"}]

    def upload_photo(
        self,
        album_name: str,
        file_name: str,
        image_bytes: bytes,
    ) -> tuple[str, str]:
        """返回唯一 1688 相册 ID 与正式相对 URL。"""
        self.upload_count += 1
        return str(self.upload_count), f"img/ibank/{self.upload_count}.jpg"


def _complete_title(workflow: AiWorkflow, client: FakeBailianClient) -> None:
    """提交并完成标题分支。"""
    workflow.submit_title(
        "JOB-1",
        TitleWorkflowInput(
            image_url=["https://93.184.216.34/input.jpg"],
            product_info="按动橡皮擦",
            task_type="generate",
        ),
    )
    client.result = RemoteRunResult(
        remote_id="resp-1",
        status=RemoteRunStatus.COMPLETED,
        raw_response={
            "id": "resp-1",
            "status": "completed",
            "output": [
                {
                    "content": [
                        {
                            "type": "output_text",
                            "text": '{"titles":["按动橡皮擦学生专用可爱创意自动伸缩橡皮擦学习文具用品厂家批发"]}',
                        }
                    ]
                }
            ],
        },
    )
    workflow.refresh_title("JOB-1")


def _complete_images(workflow: AiWorkflow, client: FakeCozeClient) -> None:
    """提交并完成带精确 SKU 绑定键的图片分支。"""
    workflow.submit_images(
        "JOB-1",
        ImageWorkflowInput(
            main_image=["input/sku.jpg"],
            moban="input/template.jpg",
        ),
    )
    urls = [
        "https://93.184.216.34/main.jpg",
        "https://93.184.216.34/detail.jpg",
        *[f"https://93.184.216.34/sku-{index}.jpg" for index in range(1, 5)],
    ]
    client.result = RemoteRunResult(
        remote_id="exec-1",
        status=RemoteRunStatus.COMPLETED,
        raw_response={
            "execute_id": "exec-1",
            "output": {
                "image_urls": urls,
                "image_urls_id": [
                    "主图1",
                    "详情图1",
                    "SKU图:ADXPC-001",
                    "SKU图:ADXPC-002",
                    "SKU图:ADXPC-003",
                    "SKU图:ADXPC-004",
                ],
            },
        },
    )
    workflow.refresh_images("JOB-1")


def _complete_attributes(
    workflow: AttributeAiWorkflow,
    gateway: FakeAttributeGateway,
) -> None:
    """提交并完成百炼属性 V2 分支。"""
    workflow.submit(
        "JOB-1",
        AttributeWorkflowTaskInputV2(
            job_id="JOB-1",
            product_code="ADXPC",
            product_name="按动橡皮擦",
            input_ref="TEST-001-images",
            facts={"platform": "1688"},
        ),
    )
    gateway.refreshed = RemoteRunResult(
        remote_id="resp-attr-1",
        status=RemoteRunStatus.COMPLETED,
        raw_response={
            "id": "resp-attr-1",
            "status": "completed",
            "output": [
                {
                    "type": "message",
                    "content": [
                        {
                            "type": "output_text",
                            "text": FIXTURE.read_text(encoding="utf-8"),
                        }
                    ],
                }
            ],
        },
    )
    workflow.refresh("JOB-1")


def test_attribute_workflow_v2_reaches_publish_ready(tmp_path: Path) -> None:
    """真实契约经全部安全边界后应生成数量报价最终 Payload。"""
    repository = SQLiteTaskRepository(tmp_path / ".state/tasks.sqlite3")
    repository.create("JOB-1")
    artifacts = ArtifactStore(tmp_path)
    title_client = FakeBailianClient()
    image_client = FakeCozeClient()
    ai_workflow = AiWorkflow(
        repository,
        artifacts,
        bailian_client=title_client,
        coze_client=image_client,
        coze_workflow_id="image-workflow",
    )
    attribute_gateway = FakeAttributeGateway()
    attribute_workflow = AttributeAiWorkflow(
        repository,
        artifacts,
        attribute_gateway,
        prompt="执行商品属性工作流",
    )
    _complete_title(ai_workflow, title_client)
    _complete_images(ai_workflow, image_client)
    _complete_attributes(attribute_workflow, attribute_gateway)

    operations_path = tmp_path / "config/operations.xlsx"
    operations_path.parent.mkdir(parents=True)
    _build_workbook(operations_path)
    alibaba = EndToEnd1688Gateway()
    assembly = DraftAssemblyWorkflow(
        repository,
        DraftStore(tmp_path),
        artifacts,
        attribute_workflow,
        ai_workflow,
        alibaba,
        operations_path,
    )
    draft = assembly.assemble("JOB-1")

    http_client = httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200,
                content=b"image",
                headers={"content-type": "image/jpeg"},
            )
        )
    )
    payload_workflow = PayloadWorkflow(
        repository,
        DraftStore(tmp_path),
        artifacts,
        UploadStore(tmp_path),
        UploadEventStore(tmp_path),
        AlibabaListingMapper(),
        lambda: TemporaryImageWorkspace(http_client, base_directory=tmp_path),
        alibaba,
        http_client,
        "自动上架",
    )
    payload = payload_workflow.prepare("JOB-1")

    form_values = payload.data_body["formValues"]
    assert repository.load("JOB-1").state is TaskState.READY_FOR_PUBLISH
    assert form_values["skuTable"]
    assert "priceRange" in form_values
    assert len(form_values["officialLogistics"]["skuInfo"]) == 4
    assert all("93.184.216.34" not in str(request) for request in alibaba.sub_requests)
    manifest = UploadStore(tmp_path).load_manifest("JOB-1")
    assert manifest.operations_sha256 == draft.operations_sha256
    assert (
        manifest.schema_hash
        == artifacts.read_json(
            "JOB-1",
            "schema/final.normalized.json",
        )["schema_hash"]
    )
