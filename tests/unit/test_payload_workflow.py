"""验证相册上传、Payload 生成和任务状态推进的编排。"""

from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from auto_listing.adapters.alibaba_listing_mapper import AlibabaListingMapper
from auto_listing.domain.draft import DraftCategory, DraftImages, DraftSku, ProductDraft
from auto_listing.domain.errors import PayloadValidationError
from auto_listing.domain.payload import (
    PreparedPayloadManifest,
    compute_payload_sha256,
)
from auto_listing.domain.task import TaskState
from auto_listing.orchestration.payload_workflow import PayloadWorkflow
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository
from auto_listing.storage.upload_store import UploadStore
from auto_listing.storage.upload_event_store import UploadEventStore
from auto_listing.services.schema_service import parse_schema
from auto_listing.services.temporary_image_workspace import TemporaryImageWorkspace


class FakeDraftReader:
    """提供一份已经人工确认且拥有主图的最小草稿。"""

    def load(self, job_id: str) -> ProductDraft:
        """返回可用于发布参数准备的内部草稿。"""
        now = datetime.now(UTC)
        return ProductDraft(
            job_id=job_id,
            category=DraftCategory(
                category_id=1001, name="杯子", scene="popular", schema_hash="a" * 64
            ),
            selected_title="保温杯",
            images=DraftImages(
                image_urls_id=["1", "0", "0"],
                main_images=["https://93.184.216.34/main.jpg"],
            ),
            skus=[
                DraftSku(
                    combination_key="default",
                    sale_values={},
                    price="10.0000",
                    stock=1,
                    sku_code="CUP-1",
                )
            ],
            confirmed=True,
            created_at=now,
            updated_at=now,
        )


def _draft_ready_repository(tmp_path: Path) -> SQLiteTaskRepository:
    """创建并推进到草稿就绪的新任务仓储。"""
    repository = SQLiteTaskRepository(tmp_path / ".state/tasks.sqlite3")
    task = repository.create("JOB-1")
    for state in (
        TaskState.CONTEXT_READY,
        TaskState.WORKFLOWS_RUNNING,
        TaskState.RESULTS_READY,
        TaskState.DRAFT_READY,
    ):
        task = repository.save(
            task.model_copy(update={"state": state}),
            expected_revision=task.revision,
        )
    return repository


class FakeAlbumClient:
    """模拟 1688 相册上传，避免单元测试写入真实店铺。"""

    def upload_photo(self, album_name: str, file_name: str, image_bytes: bytes) -> tuple[str, str]:
        """返回固定相册图片 ID 和发布可用 URL。"""
        return "1", "img/ibank/main.jpg"


class DynamicSchemaClient(FakeAlbumClient):
    """记录 getSubSchema 请求并返回动态必填规则。"""

    def __init__(self) -> None:
        """初始化增量 Schema 请求记录。"""
        self.sub_requests: list[dict[str, object]] = []
        self.events: list[str] = []

    def upload_photo(
        self,
        album_name: str,
        file_name: str,
        image_bytes: bytes,
    ) -> tuple[str, str]:
        """记录相册上传发生在最终 Schema 请求之前。"""
        self.events.append("upload_photo")
        return super().upload_photo(album_name, file_name, image_bytes)

    def get_sub_schema(
        self, category_id: int, scene: str, data_body: dict[str, object]
    ) -> dict[str, object]:
        """返回供货方式动态变为必填的增量规则。"""
        self.events.append("get_sub_schema")
        self.sub_requests.append(data_body)
        return {
            "data": {
                "supplyType": {
                    "type": "cbu_supply_type",
                    "fields": {"uiType": "cbu_supply_type", "label": "供货方式", "required": True},
                }
            }
        }

    def get_schema(self, category_id: int, scene: str) -> dict[str, object]:
        """防止测试意外调用完整 Schema 重载。"""
        raise AssertionError("本测试不应触发完整 reload")


def test_prepare_uploads_images_writes_payload_and_reaches_ready_state(tmp_path: Path) -> None:
    """验证内容确认后上传图片并生成参数，但不会调用商品发布接口。"""
    tasks = _draft_ready_repository(tmp_path)
    artifacts = ArtifactStore(tmp_path)
    artifacts.write_json(
        "JOB-1",
        "schema.normalized.json",
        {
            "category_id": 1001,
            "scene": "popular",
            "context_path": "/popular",
            "active_component_ids": [],
            "components": [],
            "item_properties": [],
            "sale_properties": [],
            "schema_hash": "a" * 64,
        },
    )
    http_client = httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, content=b"image", headers={"content-type": "image/jpeg"})
        )
    )
    workflow = PayloadWorkflow(
        tasks,
        FakeDraftReader(),
        artifacts,
        UploadStore(tmp_path),
        UploadEventStore(tmp_path),
        AlibabaListingMapper(),
        lambda: TemporaryImageWorkspace(http_client, base_directory=tmp_path),
        FakeAlbumClient(),
        http_client,
        "自动上架",
    )

    payload = workflow.prepare("JOB-1")

    assert payload.data_body["formValues"]["primaryPicture"]["imageList"] == [
        {"url": "img/ibank/main.jpg"}
    ]
    assert tasks.load("JOB-1").state is TaskState.READY_FOR_PUBLISH
    manifest = PreparedPayloadManifest.model_validate(
        artifacts.read_json("JOB-1", "publish_manifest.json")
    )
    assert manifest.draft_revision == 0
    assert manifest.schema_hash == "a" * 64
    assert manifest.payload_sha256 == compute_payload_sha256(payload)
    assert list(tmp_path.glob("auto-listing-images-*")) == []


def test_prepare_uses_current_values_to_refresh_sub_schema(tmp_path: Path) -> None:
    """发布前必须用当前表单值调 getSubSchema，并阻断新增必填项。"""
    tasks = _draft_ready_repository(tmp_path)
    artifacts = ArtifactStore(tmp_path)
    raw_schema = {
        "global": {"systemParam": {"catId": 1001, "contextPath": "/popular"}},
        "data": {
            "primaryPicture": {"type": "image", "fields": {"label": "主图", "required": True}},
            "supplyType": {
                "type": "cbu_supply_type",
                "fields": {"uiType": "cbu_supply_type", "label": "供货方式", "required": False},
            },
        },
        "hierarchy": {"root": "root", "structure": {"root": ["primaryPicture", "supplyType"]}},
    }
    normalized = parse_schema(raw_schema, category_id=1001, scene="popular")
    artifacts.write_json("JOB-1", "schema.raw.json", raw_schema)
    artifacts.write_json("JOB-1", "schema.normalized.json", normalized.model_dump(mode="json"))
    client = DynamicSchemaClient()
    http_client = httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, content=b"image", headers={"content-type": "image/jpeg"})
        )
    )
    workflow = PayloadWorkflow(
        tasks,
        FakeDraftReader(),
        artifacts,
        UploadStore(tmp_path),
        UploadEventStore(tmp_path),
        AlibabaListingMapper(),
        lambda: TemporaryImageWorkspace(http_client, base_directory=tmp_path),
        client,
        http_client,
        "自动上架",
    )

    with pytest.raises(PayloadValidationError, match="供货方式"):
        workflow.prepare("JOB-1")

    assert client.sub_requests
    assert set(client.sub_requests[0]) == {"global", "data"}
    assert client.events.index("upload_photo") < client.events.index("get_sub_schema")
    serialized_requests = str(client.sub_requests)
    assert "93.184.216.34" not in serialized_requests
    assert "img/ibank/main.jpg" in serialized_requests
    assert artifacts.exists("JOB-1", "schema/final.raw.json")
    assert artifacts.exists("JOB-1", "schema/final.normalized.json")
    assert artifacts.exists("JOB-1", "schema/resolution_trace.json")
    assert artifacts.exists("JOB-1", "schema.resolved.normalized.json")
    assert list(tmp_path.glob("auto-listing-images-*")) == []


class QuantityDraftReader:
    """提供用户真实属性结果组装出的数量报价草稿。"""

    def load(self, job_id: str) -> ProductDraft:
        """返回任务标识已调整的 V2 数量报价草稿。"""
        from tests.unit.test_attribute_result_v2_assembler import _assemble

        draft = _assemble()

        def replace_url(value: str) -> str:
            """把测试域名换成无需 DNS 的公网示例地址。"""
            return value.replace("example.com", "93.184.216.34")

        images = draft.images.model_copy(
            update={
                "main_images": [replace_url(url) for url in draft.images.main_images],
                "detail_images": [replace_url(url) for url in draft.images.detail_images],
                "sku_images": [replace_url(url) for url in draft.images.sku_images],
            }
        )
        sale_properties = {
            name: prop.model_copy(
                update={
                    "values": [
                        item.model_copy(
                            update={
                                "image_url": replace_url(item.image_url) if item.image_url else None
                            }
                        )
                        for item in prop.values
                    ]
                }
            )
            for name, prop in draft.sale_properties.items()
        }
        skus = [
            sku.model_copy(
                update={"image_url": replace_url(sku.image_url) if sku.image_url else None}
            )
            for sku in draft.skus
        ]
        return draft.model_copy(
            update={
                "job_id": job_id,
                "images": images,
                "sale_properties": sale_properties,
                "skus": skus,
            }
        )


class StableAssetSchemaClient(FakeAlbumClient):
    """上传多张图片并记录最终稳定 Schema 请求。"""

    def __init__(self) -> None:
        """初始化上传计数和 getSubSchema 请求。"""
        self.uploads = 0
        self.sub_requests: list[dict[str, object]] = []

    def upload_photo(
        self,
        album_name: str,
        file_name: str,
        image_bytes: bytes,
    ) -> tuple[str, str]:
        """为每张图返回唯一正式相册路径。"""
        self.uploads += 1
        return str(self.uploads), f"img/ibank/{self.uploads}.jpg"

    def get_sub_schema(
        self,
        category_id: int,
        scene: str,
        data_body: dict[str, object],
    ) -> dict[str, object]:
        """记录正式图片候选并返回不改变 Schema 的空增量。"""
        self.sub_requests.append(data_body)
        return {"data": {}}


def test_quantity_prepare_uses_asset_bound_schema_and_manifest(tmp_path: Path) -> None:
    """数量报价最终 Schema 请求不得含 skuTable，并绑定运营摘要。"""
    from tests.unit.test_draft_assembly_workflow import _raw_schema

    tasks = _draft_ready_repository(tmp_path)
    artifacts = ArtifactStore(tmp_path)
    raw_schema = _raw_schema()
    normalized = parse_schema(raw_schema, category_id=1033061, scene="cbu")
    artifacts.write_json("JOB-1", "schema/preflight.raw.json", raw_schema)
    artifacts.write_json(
        "JOB-1",
        "schema/preflight.normalized.json",
        normalized.model_dump(mode="json"),
    )
    client = StableAssetSchemaClient()
    http_client = httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200,
                content=b"image",
                headers={"content-type": "image/jpeg"},
            )
        )
    )
    workflow = PayloadWorkflow(
        tasks,
        QuantityDraftReader(),
        artifacts,
        UploadStore(tmp_path),
        UploadEventStore(tmp_path),
        AlibabaListingMapper(),
        lambda: TemporaryImageWorkspace(http_client, base_directory=tmp_path),
        client,
        http_client,
        "自动上架",
    )

    payload = workflow.prepare("JOB-1")

    assert client.sub_requests
    final_values = client.sub_requests[-1]["data"]
    assert "skuTable" not in final_values
    assert "priceRange" in final_values
    assert "example.com" not in str(client.sub_requests)
    manifest = UploadStore(tmp_path).load_manifest("JOB-1")
    assert manifest.operations_sha256 == "a" * 64
    final_schema = artifacts.read_json("JOB-1", "schema/final.normalized.json")
    assert manifest.schema_hash == final_schema["schema_hash"]
    assert payload.data_body["formValues"]["quotationType"] == {"value": 2}
