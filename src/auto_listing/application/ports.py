"""集中声明应用编排依赖的存储与外部系统端口。"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from types import TracebackType
from typing import Any, Literal, Protocol, Self

from auto_listing.application.contracts import (
    AttributeWorkflowInputV1,
    AttributeWorkflowOutputV1,
)
from auto_listing.domain.agent_run import AgentRun
from auto_listing.domain.assistant import AssistantAction
from auto_listing.domain.attribute_facts import JushuitanProductFacts
from auto_listing.domain.agent_session import (
    AgentEvent,
    AgentMessage,
    AgentSession,
    PendingInteraction,
    TaskCommitIntent,
)
from auto_listing.domain.ai_workflows import ImageGroups, RemoteRunResult, TitleResult
from auto_listing.domain.buyer_protection import PtsTagQueryResult
from auto_listing.domain.draft import DraftImages, ProductDraft
from auto_listing.domain.marketplace import NormalizedSchema
from auto_listing.domain.payload import (
    PayloadValidationIssue,
    PreparedPayloadManifest,
    PublishPayload,
    UploadPlan,
    UploadedImageReference,
)
from auto_listing.domain.session_asset import SessionAsset
from auto_listing.domain.shop_credential import ShopCredential
from auto_listing.domain.task import ListingTask, TaskState, TaskStateEvent
from auto_listing.domain.task_input import InputSlot
from auto_listing.domain.video import VideoCenterGetResult
from auto_listing.domain.video import UploadedVideoReference


class DraftReaderRepository(Protocol):
    """声明读取当前内部商品草稿的能力。"""

    def load(self, job_id: str) -> ProductDraft:
        """读取草稿。"""
        ...


class DraftRepository(DraftReaderRepository, Protocol):
    """声明内部商品草稿的创建和乐观锁保存能力。"""

    def create(self, draft: ProductDraft) -> ProductDraft:
        """创建草稿。"""
        ...

    def save(self, draft: ProductDraft, expected_revision: int) -> ProductDraft:
        """按期望版本保存草稿。"""
        ...


class TaskArtifactCleaner(Protocol):
    """声明按任务删除文件产物的最小能力。"""

    def delete_task_artifacts(self, job_id: str) -> None:
        """删除一个已确认过期任务的全部文件产物。"""
        ...


class ArtifactRepository(TaskArtifactCleaner, Protocol):
    """声明编排层读写非结构化审计产物所需的最小能力。"""

    root: Path

    def write_json(self, job_id: str, relative_path: str, value: object) -> Path:
        """写入 JSON 产物。"""
        ...

    def read_json(self, job_id: str, relative_path: str) -> object:
        """读取 JSON 产物。"""
        ...

    def write_bytes(self, job_id: str, relative_path: str, value: bytes) -> Path:
        """写入二进制产物。"""
        ...

    def exists(self, job_id: str, relative_path: str) -> bool:
        """判断产物是否存在。"""
        ...

    def delete(self, job_id: str, relative_path: str) -> None:
        """删除任务目录内的单个文件；文件不存在时保持幂等。"""
        ...


class AgentSessionRepository(Protocol):
    """声明 Session、消息、事件、提交意图和运行记录的持久化能力。"""

    def save(self, session: AgentSession) -> None:
        """使用 CAS 保存 Session。"""
        ...

    def load(self, session_id: str) -> AgentSession:
        """读取 Session。"""
        ...

    def exists(self, session_id: str) -> bool:
        """判断 Session 是否存在。"""
        ...

    def list_active_sessions(self, limit: int = 100) -> list[AgentSession]:
        """列出活跃 Session。"""
        ...

    def save_message(self, message: AgentMessage) -> None:
        """保存 Session 消息。"""
        ...

    def list_messages(self, session_id: str, limit: int = 100) -> list[AgentMessage]:
        """列出 Session 消息。"""
        ...

    def save_interaction(self, interaction: PendingInteraction) -> None:
        """保存待处理交互。"""
        ...

    def get_pending_interactions(self, session_id: str) -> list[PendingInteraction]:
        """读取 Session 待处理交互。"""
        ...

    def save_commit_intent(self, intent: TaskCommitIntent) -> None:
        """幂等保存提交意图。"""
        ...

    def load_commit_intent(self, intent_id: str) -> TaskCommitIntent | None:
        """读取提交意图。"""
        ...

    def list_pending_commit_intents(self) -> list[TaskCommitIntent]:
        """列出需要恢复的提交意图。"""
        ...

    def update_commit_intent(self, intent: TaskCommitIntent) -> None:
        """更新提交意图。"""
        ...

    def link_session_task(self, session_id: str, task_id: str) -> None:
        """幂等关联 Session 与 Task。"""
        ...

    def list_session_tasks(self, session_id: str) -> list[str]:
        """列出 Session 关联的任务。"""
        ...

    def append_event(
        self,
        session_id: str,
        event_type: str,
        payload: dict[str, object] | None = None,
    ) -> AgentEvent:
        """追加持久事件。"""
        ...

    def list_events(self, session_id: str, limit: int = 200, after_event_id: int = 0) -> list[AgentEvent]:
        """按顺序列出持久事件。"""
        ...

    def save_agent_run(self, run: AgentRun) -> None:
        """创建或更新 Agent run。"""
        ...

    def load_agent_run(self, run_id: str) -> AgentRun | None:
        """读取 Agent run。"""
        ...

    def list_runnable_agent_runs(self) -> list[AgentRun]:
        """列出可恢复运行记录。"""
        ...

    def latest_agent_run(self, session_id: str) -> AgentRun | None:
        """读取 Session 最近一次 Agent run。"""
        ...

    def list_agent_runs(self, session_id: str) -> list[AgentRun]:
        """按时间倒序列出 Session 的全部 Agent run。"""
        ...

    def delete_agent_run(self, run_id: str) -> None:
        """删除已结束运行记录。"""
        ...

    def save_assistant_action(self, action: AssistantAction) -> None:
        """幂等保存助手动作。"""
        ...

    def load_assistant_action(self, action_id: str) -> AssistantAction:
        """按 ID 读取助手动作。"""
        ...

    def find_assistant_action_by_idempotency_key(
        self, idempotency_key: str
    ) -> AssistantAction | None:
        """按幂等键读取助手动作。"""
        ...

    def list_assistant_actions(self, session_id: str) -> list[AssistantAction]:
        """稳定列出 Session 的助手动作。"""
        ...

    def claim_assistant_action(self, action_id: str) -> AssistantAction:
        """原子抢占待执行助手动作。"""
        ...

    def update_assistant_action(self, action: AssistantAction) -> None:
        """保存助手动作执行终态和结果。"""
        ...


class SessionAssetRepository(Protocol):
    """声明提交前 Session 素材的持久化能力。"""

    def add(
        self,
        session_id: str,
        *,
        slot: InputSlot,
        filename: str,
        content: bytes,
    ) -> SessionAsset:
        """校验并保存素材。"""
        ...

    def list(self, session_id: str) -> list[SessionAsset]:
        """稳定列出 Session 素材。"""
        ...

    def get(self, session_id: str, asset_id: str) -> SessionAsset:
        """读取指定素材元数据。"""
        ...

    def read(self, asset: SessionAsset) -> bytes:
        """读取素材内容。"""
        ...

    def delete(self, session_id: str, asset_id: str) -> bool:
        """幂等删除素材。"""
        ...


class ShopCredentialRepositoryPort(Protocol):
    """声明店铺凭证管理所需的仓储操作。"""

    def save(self, credential: ShopCredential) -> None:
        """保存店铺凭证。"""
        ...

    def load(self, shop_id: str) -> ShopCredential:
        """读取店铺凭证。"""
        ...

    def list_all(self, active_only: bool = True) -> list[ShopCredential]:
        """列出店铺凭证。"""
        ...

    def delete(self, shop_id: str) -> None:
        """删除店铺凭证。"""
        ...

    def set_active(self, shop_id: str, is_active: bool) -> None:
        """设置店铺启用状态。"""
        ...


class ImageSearchCollectorPort(Protocol):
    """声明同步以图搜款采集能力。"""

    def collect_sync(
        self,
        image_url: str | None = None,
        local_image_path: str | None = None,
        max_results: int = 10,
    ) -> Any:
        """采集并返回结构化图搜结果。"""
        ...


class SycmCollectorPort(Protocol):
    """声明生意参谋批量关键词查询能力。"""

    def query_batch_async(
        self,
        product_name: str,
        core_keywords: list[str] | None = None,
        date_range: Literal["30d"] = "30d",
        top_k: int = 10,
        max_wait_seconds: int = 120,
    ) -> Any:
        """查询多个种子词对应的生意参谋数据。"""
        ...


class SuggestCollectorPort(Protocol):
    """声明搜索下拉词采集能力。"""

    def collect(self, product_name: str) -> Any:
        """采集一个商品词的搜索下拉词。"""
        ...


class UploadRepository(Protocol):
    """声明图片上传和发布参数结构化产物的持久化能力。"""

    def save_plan(self, plan: UploadPlan) -> None:
        """保存上传计划。"""
        ...

    def load_plan(self, job_id: str) -> UploadPlan:
        """读取上传计划。"""
        ...

    def save_references(
        self,
        job_id: str,
        references: dict[str, UploadedImageReference],
    ) -> None:
        """保存相册引用。"""
        ...

    def load_references(self, job_id: str) -> dict[str, UploadedImageReference]:
        """读取相册引用。"""
        ...

    def save_payload(self, job_id: str, payload: PublishPayload) -> None:
        """保存发布参数。"""
        ...

    def load_payload(self, job_id: str) -> PublishPayload:
        """读取发布参数。"""
        ...

    def save_manifest(self, manifest: PreparedPayloadManifest) -> None:
        """保存发布清单。"""
        ...

    def load_manifest(self, job_id: str) -> PreparedPayloadManifest:
        """读取发布清单。"""
        ...

    def save_validation(self, job_id: str, issues: list[PayloadValidationIssue]) -> None:
        """保存参数校验结果。"""
        ...

    def load_validation(self, job_id: str) -> list[PayloadValidationIssue]:
        """读取参数校验结果。"""
        ...

    def save_video_reference(
        self,
        cache_scope: str,
        reference: UploadedVideoReference,
    ) -> None:
        """保存店铺范围内按内容哈希索引的已就绪视频引用。"""
        ...

    def load_video_reference(
        self,
        cache_scope: str,
        source_sha256: str,
    ) -> UploadedVideoReference | None:
        """读取店铺范围内与视频内容完全一致的已就绪引用。"""
        ...


class UploadEventRepository(Protocol):
    """声明追加图片上传审计事件的能力。"""

    def append(
        self,
        job_id: str,
        *,
        event: str,
        role: str,
        index: int,
        **details: object,
    ) -> None:
        """追加一条上传事件。"""
        ...


class SchemaAlbumGateway(Protocol):
    """声明 Payload 编排所需的相册、Schema 和运费模板能力。"""

    def upload_photo(
        self,
        album_name: str,
        file_name: str,
        image_bytes: bytes,
    ) -> tuple[str, str]:
        """上传图片。"""
        ...

    def get_schema(self, category_id: int, scene: str) -> dict[str, object]:
        """获取完整实时 Schema。"""
        ...

    def get_sub_schema(
        self,
        category_id: int,
        scene: str,
        data_body: dict[str, object],
    ) -> dict[str, object]:
        """获取增量 Schema。"""
        ...

    def get_freight_templates(
        self,
        category_id: int,
        address_id: int | None = None,
    ) -> list[dict[str, object]]:
        """获取运费模板。"""
        ...

    def query_pts_tags(
        self,
        sub_category_id: int,
        offer_id: int | None = None,
    ) -> PtsTagQueryResult:
        """查询账号在该类目下已开通的买家保障服务。"""
        ...

    def upload_video(
        self,
        file_name: str,
        *,
        file_url: str | None = None,
        file_data: bytes | None = None,
    ) -> int:
        """上传主图视频并返回视频 ID。"""
        ...

    def get_video(self, video_id: int) -> VideoCenterGetResult:
        """查询视频转码状态和播放地址。"""
        ...


class PublisherGateway(Protocol):
    """声明正式发布商品所需的唯一远程写能力。"""

    def publish_product(self, payload: PublishPayload) -> dict[str, object]:
        """提交商品发布参数。"""
        ...

    def attach_video(self, product_id: str, video_id: int, location: str) -> bool:
        """将视频中心的视频关联到商品指定展示位。"""
        ...

    def save_custom_services(self, offer_ids: list[int], value_ids: list[int], source: str = "ISV") -> bool:
        """将定制服务 V 值绑定到已发布商品。"""
        ...

    def align_custom_delivery_service(
        self,
        product_id: int,
        *,
        category_id: int,
        scene: str,
        service_code: str,
        fallback_description: Mapping[str, object] | None = None,
    ) -> dict[str, object]:
        """把定制订单发货服务对齐到现货发货服务。"""
        ...


class AttributeWorkflowGateway(Protocol):
    """声明属性工作流适配器必须实现的版本化边界。"""

    def execute(self, value: AttributeWorkflowInputV1) -> AttributeWorkflowOutputV1:
        """执行一次属性推理并返回严格 v1 结果。"""
        ...


class AttributeWorkflowAsyncGateway(Protocol):
    """声明百炼属性工作流提交和单次查询能力。"""

    def submit(
        self,
        prompt: str,
        biz_params: dict[str, object],
    ) -> RemoteRunResult:
        """提交后台属性任务。"""
        ...

    def retrieve(self, task_id: str) -> RemoteRunResult:
        """查询一次属性任务。"""
        ...


class JushuitanFactsGateway(Protocol):
    """声明属性本地化读取聚水潭 typed facts 的端口。"""

    def query_product_facts(
        self,
        product_name: str,
        *,
        exact_match: bool = True,
    ) -> JushuitanProductFacts:
        """按商品名称读取真实商品和 SKU 事实。"""
        ...


class PeerAttributeCollectorPort(Protocol):
    """声明独立同行浏览器服务的异步任务边界。"""

    def submit(self, product_name: str, image_urls: list[str]) -> RemoteRunResult:
        """提交同行属性采集任务。"""
        ...

    def poll(self, task_id: str) -> RemoteRunResult:
        """查询同行属性采集状态。"""
        ...

    def resume(self, task_id: str) -> RemoteRunResult:
        """恢复等待人工的同行采集任务。"""
        ...

    def get_result(self, task_id: str) -> dict[str, object]:
        """读取同行采集完成后的原始结果。"""
        ...


class BailianGateway(Protocol):
    """声明百炼标题异步任务的可替换平台端口。"""

    def submit(
        self,
        prompt: str,
        biz_params: dict[str, object],
    ) -> RemoteRunResult:
        """提交标题任务。"""
        ...

    def retrieve(self, task_id: str) -> RemoteRunResult:
        """查询一次标题任务。"""
        ...


class CozeGateway(Protocol):
    """声明 Coze 图片上传与异步工作流端口。"""

    def upload_parameters(
        self,
        parameters: dict[str, object],
    ) -> dict[str, object]:
        """上传本地图片并返回工作流参数。"""
        ...

    def submit(
        self,
        workflow_id: str,
        parameters: dict[str, object],
    ) -> RemoteRunResult:
        """提交图片工作流。"""
        ...

    def retrieve(self, workflow_id: str, execute_id: str) -> RemoteRunResult:
        """查询一次图片工作流。"""
        ...


class AiWorkflowResultReader(Protocol):
    """声明属性流水线读取已完成标题和图片结果所需的最小端口。"""

    @property
    def title_enabled(self) -> bool:
        """百炼标题分支是否已配置。"""
        ...

    @property
    def images_enabled(self) -> bool:
        """Coze 图片分支是否已配置。"""
        ...

    def has_title_result(self, job_id: str) -> bool:
        """标题候选是否已经规范化完成。"""
        ...

    def has_image_groups(self, job_id: str) -> bool:
        """图片分组是否已经规范化完成。"""
        ...

    def load_title_result(self, job_id: str) -> TitleResult:
        """读取标题候选。"""
        ...

    def load_image_groups(self, job_id: str) -> ImageGroups:
        """读取图片分组。"""
        ...


class ExpiredTaskRepository(Protocol):
    """声明过期任务枚举与条件删除的最小维护能力。"""

    def list_expired(self, now: datetime, *, limit: int = 100) -> list[ListingTask]:
        """读取截止指定时刻可安全清理的任务。"""
        ...

    def delete_expired(self, task_id: str, now: datetime) -> bool:
        """仅在任务仍已过期且非发布保护状态时删除。"""
        ...


class TaskRepository(ExpiredTaskRepository, Protocol):
    """声明新流水线任务的创建、CAS 保存和状态事件读取能力。"""

    def create(self, task_id: str, *, auto_publish: bool = True) -> ListingTask:
        """创建任务。"""
        ...

    def load(self, task_id: str) -> ListingTask:
        """读取任务。"""
        ...

    def save(self, task: ListingTask, expected_revision: int) -> ListingTask:
        """按期望版本保存任务。"""
        ...

    def list_state_events(self, task_id: str) -> list[TaskStateEvent]:
        """按提交顺序读取状态变化事件。"""
        ...

    def list_tasks(
        self,
        *,
        task_id_query: str | None = None,
        state: TaskState | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[ListingTask], int]:
        """按更新时间倒序分页读取任务，并返回筛选后的总数。"""
        ...

    def delete_manual(self, task_id: str, *, expected_revision: int) -> ListingTask:
        """按 revision 和服务端状态规则原子删除单个任务。"""
        ...


class ListingMapper(Protocol):
    """声明平台无关草稿到 1688 发布参数的可替换映射端口。"""

    def map_listing(
        self,
        draft: ProductDraft,
        schema: NormalizedSchema,
        upload_plan: UploadPlan,
        references: Mapping[str, UploadedImageReference],
        raw_schema: Mapping[str, object] | None = None,
        buyer_protection_service_codes: list[str] | None = None,
        custom_delivery_service_code: str | None = None,
        main_video_id: int | None = None,
        intro_video_id: int | None = None,
    ) -> PublishPayload:
        """把已验证草稿、相册引用、买家保障服务码、主图视频和介绍视频 ID 映射为发布参数。"""
        ...


class ImageWorkspace(Protocol):
    """声明单轮图片本地化和生命周期清理能力。"""

    @property
    def root(self) -> Path:
        """返回当前作用域内的本地图片根目录。"""
        ...

    def __enter__(self) -> Self:
        """进入本轮图片工作区。"""
        ...

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """退出并释放本轮图片工作区。"""
        ...

    def localize(self, images: DraftImages) -> DraftImages:
        """把远程图片下载为当前工作区内的相对路径。"""
        ...


ImageWorkspaceFactory = Callable[[], ImageWorkspace]


class IntelligentDetailGateway(Protocol):
    """声明智能详情页相关的1688 API端口。"""

    def generate_recognise_id(self, outer_biz_id: str) -> dict[str, str]:
        """生成智能详情页唯一识别号。

        Returns:
            {"recogniseId": "...", "outerBizId": "..."}
        """
        ...

    def get_intelligent_editor_url(
        self,
        page_id: str | None = None,
        recognise_id: str | None = None,
    ) -> str:
        """获取智能详情页编辑器URL。

        Returns:
            编辑器URL字符串
        """
        ...

    def get_product_detail_extendinfo(self, product_id: int) -> dict[str, str]:
        """查询已发布商品绑定的 pageId 和 recogniseId。"""
        ...
