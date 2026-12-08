"""贯通三路异步结果、运营 Excel、V2 草稿和最终 Payload。"""

from __future__ import annotations

from pathlib import Path

import httpx

from auto_listing.adapters.alibaba_listing_mapper import AlibabaListingMapper
from auto_listing.domain.draft import DraftImages
from auto_listing.domain.title_capability import TitleCapabilityResult
from auto_listing.domain.attribute_capability import AttributeCapabilityResult
from auto_listing.domain.attribute_workflows import AttributeWorkflowOutputV2
from auto_listing.domain.task import TaskState
from auto_listing.orchestration.draft_assembly_workflow import DraftAssemblyWorkflow
from auto_listing.orchestration.payload_workflow import PayloadWorkflow
from auto_listing.services.temporary_image_workspace import TemporaryImageWorkspace
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.draft_store import DraftStore
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository
from auto_listing.storage.upload_event_store import UploadEventStore
from auto_listing.storage.upload_store import UploadStore
from tests.unit.test_draft_assembly_workflow import _raw_schema
from tests.unit.test_operations_workbook_service import _build_workbook

FIXTURE = Path(__file__).parents[1] / "fixtures/attribute_workflow_output_v2.json"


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


def test_attribute_workflow_v2_reaches_publish_ready(tmp_path: Path) -> None:
    """真实契约经全部安全边界后应生成数量报价最终 Payload。"""
    repository = SQLiteTaskRepository(tmp_path / ".state/tasks.sqlite3")
    repository.create("JOB-1")
    artifacts = ArtifactStore(tmp_path)
    operations_path = tmp_path / "config/operations.xlsx"
    operations_path.parent.mkdir(parents=True)
    _build_workbook(operations_path)
    alibaba = EndToEnd1688Gateway()
    assembly = DraftAssemblyWorkflow(
        repository,
        DraftStore(tmp_path),
        artifacts,
        alibaba,
        operations_path,
    )
    urls = [
        "https://93.184.216.34/main.jpg",
        "https://93.184.216.34/detail.jpg",
        *[f"https://93.184.216.34/sku-{i}.jpg" for i in range(1, 5)],
    ]
    title = TitleCapabilityResult(
        execution_status="COMPLETED",
        business_status="SUCCESS",
        publishable=True,
        selected_title="按动橡皮擦学生专用可爱创意自动伸缩橡皮擦学习文具用品厂家批发",
        all_candidates=["按动橡皮擦学生专用可爱创意自动伸缩橡皮擦学习文具用品厂家批发"],
        valid_count=1,
    )
    attribute = AttributeCapabilityResult(
        execution_status="COMPLETED",
        business_status="SUCCESS",
        publishable=True,
        output=AttributeWorkflowOutputV2.model_validate_json(FIXTURE.read_text()),
        final_schema_stable=True,
    )
    images = DraftImages(
        main_images=urls[:1],
        detail_images=urls[1:2],
        sku_images=urls[2:],
        sku_image_bindings={f"ADXPC-{i:03d}": urls[i + 1] for i in range(1, 5)},
    )
    draft = assembly.assemble(
        "JOB-1", title_capability=title, attribute_capability=attribute, image_groups=images
    )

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
