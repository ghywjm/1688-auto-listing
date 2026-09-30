"""提供 v2 自动流水线服务和过期任务维护命令。"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from collections.abc import Sequence
from datetime import timedelta

import httpx
import uvicorn
from pydantic import SecretStr

from auto_listing.adapters.alibaba1688_client import Alibaba1688Client
from auto_listing.adapters.alibaba_listing_mapper import AlibabaListingMapper
from auto_listing.adapters.bailian_client import BailianAsyncClient
from auto_listing.adapters.coze_client import CozeAsyncClient
from auto_listing.adapters.jushuitan_client import JushuitanClient
from auto_listing.application.ports import CozeGateway
from auto_listing.agent.checkpoint_config import CheckpointConfig
from auto_listing.agent.listing_agent_graph import run_listing_agent
from auto_listing.config import Settings
from auto_listing.domain.attribute_capability import AttributeCapabilityResult
from auto_listing.domain.ai_workflows import RemoteRunResult, RemoteRunStatus
from auto_listing.domain.errors import (
    AutoListingError,
    ExternalConfigurationError,
    PublishPreconditionError,
)
from auto_listing.domain.agent_session import PublishPolicy
from auto_listing.domain.retention import TaskRetentionPolicy
from auto_listing.domain.task import TaskState
from auto_listing.domain.title_capability import (
    BusinessStatus,
    ExecutionStatus,
    TitleCapabilityResult,
    evaluate_title_result,
)
from auto_listing.orchestration.attribute_ai_workflow import AttributeAiWorkflow
from auto_listing.orchestration.ai_workflow import AiWorkflow
from auto_listing.orchestration.directory_ai_workflow import (
    DirectoryAiWorkflow,
    ImageDirectoryCapability,
)
from auto_listing.orchestration.draft_assembly_workflow import DraftAssemblyWorkflow
from auto_listing.orchestration.draft_video_workflow import DraftVideoWorkflow
from auto_listing.orchestration.intelligent_detail_workflow import IntelligentDetailWorkflow
from auto_listing.orchestration.image_optimization_workflow import ImageOptimizationWorkflow
from auto_listing.orchestration.payload_workflow import PayloadWorkflow
from auto_listing.orchestration.publish_workflow import PublishWorkflow
from auto_listing.services.category_service import CategoryService
from auto_listing.services.intelligent_detail_service import IntelligentDetailPageService
from auto_listing.services.shop_credential_manager import ShopCredentialManager
from auto_listing.services.agent_run_scheduler import AgentRunScheduler
from auto_listing.services.input_upload_service import InputUploadService
from auto_listing.services.task_cleanup_service import TaskCleanupService
from auto_listing.services.task_commit_service import TaskCommitService
from auto_listing.services.temporary_image_workspace import TemporaryImageWorkspace
from auto_listing.services.token_refresh_service import build_token_refresh_service
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.draft_store import DraftStore
from auto_listing.storage.session_asset_store import SessionAssetStore
from auto_listing.storage.shop_credential_repository import ShopCredentialRepository
from auto_listing.storage.sqlite_agent_session_repository import (
    SQLiteAgentSessionRepository,
)
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository
from auto_listing.storage.upload_event_store import UploadEventStore
from auto_listing.storage.upload_store import UploadStore
from auto_listing.web.server import create_app

DELETE_CONFIRMATION = "DELETE_EXPIRED_TASKS"


def configure_model_runtime_environment(settings: Settings) -> None:
    """把 Settings 已解析的节点模型配置注入代码化模型运行时。"""
    values = {
        "KEYWORD_PARSER_MODEL": settings.keyword_parser_model,
        "KEYWORD_PARSER_TEMPERATURE": settings.keyword_parser_temperature,
        "KEYWORD_PLANNER_MODEL": settings.keyword_planner_model,
        "KEYWORD_PLANNER_TEMPERATURE": settings.keyword_planner_temperature,
        "TITLE_GENERATOR_MODEL": settings.title_generator_model,
        "TITLE_GENERATOR_TEMPERATURE": settings.title_generator_temperature,
        "TITLE_SEMANTIC_REVIEWER_MODEL": settings.title_semantic_reviewer_model,
        "TITLE_SEMANTIC_REVIEWER_TEMPERATURE": settings.title_semantic_reviewer_temperature,
        "TITLE_SLOT_REPAIR_MODEL": settings.title_slot_repair_model,
        "TITLE_SLOT_REPAIR_TEMPERATURE": settings.title_slot_repair_temperature,
        "IMAGE_KEYWORD_FILTER_MODEL": settings.image_keyword_filter_model,
        "IMAGE_KEYWORD_FILTER_TEMPERATURE": settings.image_keyword_filter_temperature,
        "MODEL_REQUEST_TIMEOUT_SECONDS": settings.model_request_timeout_seconds,
        "MODEL_RETRY_MAX_ATTEMPTS": settings.model_retry_max_attempts,
        "MODEL_RETRY_INITIAL_DELAY_SECONDS": settings.model_retry_initial_delay_seconds,
        "MODEL_RETRY_MAX_DELAY_SECONDS": settings.model_retry_max_delay_seconds,
        "MODEL_RETRY_BACKOFF_MULTIPLIER": settings.model_retry_backoff_multiplier,
        "MODEL_FALLBACK_BASE_URL": settings.model_fallback_base_url,
        "MODEL_FALLBACK_API_KEY": _secret_value(settings.model_fallback_api_key),
        "MODEL_FALLBACK_MODEL": settings.model_fallback_model,
    }
    for name, value in values.items():
        os.environ[name] = str(value)

    # 测试和长生命周期进程可能已经读取过默认配置。
    from auto_listing.config.model_config import get_model_config

    get_model_config.cache_clear()


def build_parser() -> argparse.ArgumentParser:
    """创建 v2 服务与生命周期清理 CLI。"""
    parser = argparse.ArgumentParser(description="1688 商品自动上架 v2 流水线")
    subparsers = parser.add_subparsers(dest="command", required=True)

    serve_parser = subparsers.add_parser("serve", help="启动 v2 API 服务")
    serve_parser.add_argument("--host", default=None, help="服务监听地址")
    serve_parser.add_argument("--port", type=int, default=None, help="服务监听端口")

    cleanup_parser = subparsers.add_parser("cleanup", help="预演或清理过期任务")
    cleanup_parser.add_argument("--execute", action="store_true", help="实际执行删除")
    cleanup_parser.add_argument("--confirmation", default="", help="实际删除确认短语")
    cleanup_parser.add_argument("--limit", type=int, default=100, help="单批任务上限")
    return parser


def _secret_value(secret: SecretStr | None) -> str:
    """安全读取可选 SecretStr 的文本值，未配置时返回空字符串。"""
    return secret.get_secret_value().strip() if secret is not None else ""


def build_task_repository(settings: Settings) -> SQLiteTaskRepository:
    """按集中保留策略装配 SQLite 新任务仓储。"""
    return SQLiteTaskRepository(
        settings.resolved_task_database,
        retention_policy=TaskRetentionPolicy(
            active_ttl=timedelta(days=settings.task_active_retention_days),
            published_ttl=timedelta(days=settings.task_published_retention_days),
            rejected_ttl=timedelta(days=settings.task_rejected_retention_days),
        ),
    )


def build_alibaba_client(
    settings: Settings,
    http_client: httpx.Client,
) -> Alibaba1688Client | None:
    """在 1688 凭证完整时创建共享客户端，部分配置则拒绝启动。"""
    credentials = (
        _secret_value(settings.alibaba_app_key),
        _secret_value(settings.alibaba_app_secret),
        _secret_value(settings.alibaba_access_token),
    )
    if not any(credentials):
        return None
    if not all(credentials):
        raise ExternalConfigurationError(
            "启用 1688 能力需要同时配置 App Key、App Secret 和 Access Token"
        )
    return Alibaba1688Client(*credentials, http_client)


def build_jushuitan_client(
    settings: Settings,
    http_client: httpx.Client,
) -> JushuitanClient | None:
    """在聚水潭凭证完整时装配 SKU 查询客户端。"""
    credentials = (
        _secret_value(settings.jushuitan_app_key),
        _secret_value(settings.jushuitan_app_secret),
        _secret_value(settings.jushuitan_access_token),
    )
    if not any(credentials):
        return None
    if not all(credentials):
        raise ExternalConfigurationError(
            "启用聚水潭 SKU 查询需要同时配置 App Key、App Secret 和 Access Token"
        )
    return JushuitanClient(
        app_key=credentials[0],
        app_secret=credentials[1],
        access_token=credentials[2],
        http_client=http_client,
        base_url=settings.jushuitan_base_url,
    )


def build_ai_workflow(
    settings: Settings,
    task_repository: SQLiteTaskRepository,
    http_client: httpx.Client,
) -> AiWorkflow | None:
    """按完整凭证独立启用百炼标题和 Coze 图片分支。"""
    bailian_api_key = _secret_value(settings.bailian_api_key)
    bailian_app_id = _secret_value(settings.bailian_app_id)
    if bool(bailian_api_key) != bool(bailian_app_id):
        raise ExternalConfigurationError("启用百炼标题工作流需要同时配置 API Key 和应用 ID")

    coze_token = _secret_value(settings.coze_access_token)
    coze_workflow_id = _secret_value(settings.coze_workflow_id)
    coze_context_configured = any(
        (coze_token, coze_workflow_id, settings.coze_bot_id, settings.coze_app_id)
    )
    if coze_context_configured and not coze_token:
        raise ExternalConfigurationError("启用 Coze 图片工作流需要配置 Access Token")
    if coze_context_configured and not coze_workflow_id:
        raise ExternalConfigurationError("启用 Coze 图片工作流需要配置 Workflow ID")

    if not bailian_api_key and not coze_token:
        return None
    bailian_client = (
        BailianAsyncClient(bailian_api_key, bailian_app_id, http_client)
        if bailian_api_key
        else None
    )
    coze_client = (
        CozeAsyncClient(
            coze_token,
            base_url=settings.coze_base_url,
            bot_id=settings.coze_bot_id,
            app_id=settings.coze_app_id,
        )
        if coze_token
        else None
    )
    return AiWorkflow(
        task_repository,
        ArtifactStore(settings.resolved_output_dir),
        bailian_client=bailian_client,
        coze_client=coze_client,
        bailian_prompt=settings.bailian_prompt,
        coze_workflow_id=coze_workflow_id,
        http_client=http_client,
    )


def build_directory_ai_workflow(
    settings: Settings,
    ai_workflow: AiWorkflow | None,
    attribute_ai_workflow: AttributeAiWorkflow | None = None,
) -> DirectoryAiWorkflow | None:
    """在任一 AI 分支启用时装配受限本地目录输入适配层。"""
    if ai_workflow is None and attribute_ai_workflow is None:
        return None
    return DirectoryAiWorkflow(
        ai_workflow,
        settings.resolved_input_dir,
        attribute_ai_workflow=attribute_ai_workflow,
    )


def build_attribute_dependencies(settings, http_client, alibaba_client=None):
    """共用平台客户端，同行服务独立配置；缺配置不回退到百炼。"""
    from auto_listing.agent.attribute_capability_graph import AttributeCapabilityDependencies
    from auto_listing.adapters.jushuitan_facts_gateway import JushuitanFactsGatewayAdapter
    from auto_listing.adapters.peer_attribute_http import PeerAttributeHttpAdapter
    from auto_listing.services.peer_attribute_relevance import PeerAttributeRelevanceEvaluator
    alibaba = alibaba_client or build_alibaba_client(settings, http_client)
    jst = build_jushuitan_client(settings, http_client)
    base, key = settings.peer_attribute_base_url.strip(), _secret_value(settings.peer_attribute_api_key)
    if bool(base) != bool(key):
        raise ExternalConfigurationError("同行属性服务需要同时配置 PEER_ATTRIBUTE_BASE_URL 和 PEER_ATTRIBUTE_API_KEY")
    return AttributeCapabilityDependencies(
        category_service=CategoryService(alibaba) if alibaba else None,
        jushuitan_gateway=JushuitanFactsGatewayAdapter(jst) if jst else None,
        peer_collector=PeerAttributeHttpAdapter(base, key, client=http_client) if base else None,
        customization_gateway=alibaba,
        peer_relevance_evaluator=PeerAttributeRelevanceEvaluator(model_name=settings.attribute_relevance_model,
            api_key=_secret_value(settings.attribute_model_api_key) or None, base_url=settings.attribute_model_base_url),
        poll_interval_seconds=settings.peer_attribute_poll_interval_seconds,
        poll_timeout_seconds=settings.peer_attribute_poll_timeout_seconds,
        submission_journal_dir=settings.resolved_output_dir / ".state" / "peer_submissions",
    )


def build_attribute_ai_workflow(
    settings: Settings,
    task_repository: SQLiteTaskRepository,
    http_client: httpx.Client,
    *,
    dependencies=None,
) -> AttributeAiWorkflow | None:
    """保留任务生命周期和 V2 读取契约，执行端切换为本地属性图。"""
    from auto_listing.adapters.local_attribute_gateway import LocalAttributeGateway
    deps = dependencies if dependencies is not None else build_attribute_dependencies(settings, http_client)
    return AttributeAiWorkflow(
        task_repository,
        ArtifactStore(settings.resolved_output_dir),
        LocalAttributeGateway(deps, ArtifactStore(settings.resolved_output_dir / ".state" / "attribute_runs"),
                              CheckpointConfig(settings.resolved_checkpoint_database)),
        prompt="",
    )


def build_draft_assembly_workflow(
    settings: Settings,
    task_repository: SQLiteTaskRepository,
    alibaba_client: Alibaba1688Client | None,
    ai_workflow: AiWorkflow | None,
    attribute_ai_workflow: AttributeAiWorkflow | None,
) -> DraftAssemblyWorkflow | None:
    """1688 可用时装配草稿汇合；主 Agent 直接传入 typed 三路结果。"""
    if alibaba_client is None:
        return None
    return DraftAssemblyWorkflow(
        task_repository,
        DraftStore(settings.resolved_output_dir),
        ArtifactStore(settings.resolved_output_dir),
        attribute_ai_workflow,
        ai_workflow,
        alibaba_client,
        settings.resolved_operations_workbook,
    )


def build_payload_workflow(
    settings: Settings,
    task_repository: SQLiteTaskRepository,
    http_client: httpx.Client,
    alibaba_client: Alibaba1688Client | None,
) -> PayloadWorkflow | None:
    """在 1688 客户端可用时装配临时图片和发布参数流水线。"""
    if alibaba_client is None:
        return None
    return PayloadWorkflow(
        task_repository,
        DraftStore(settings.resolved_output_dir),
        ArtifactStore(settings.resolved_output_dir),
        UploadStore(settings.resolved_output_dir),
        UploadEventStore(settings.resolved_output_dir),
        AlibabaListingMapper(),
        lambda: TemporaryImageWorkspace(http_client),
        alibaba_client,
        http_client,
        settings.alibaba_album_name,
        {"FHBZ": settings.alibaba_buyer_protection_fhbz_service_code},
        settings.resolved_input_dir,
    )


def build_draft_video_workflow(
    settings: Settings,
    task_repository: SQLiteTaskRepository,
) -> DraftVideoWorkflow:
    """始终装配草稿视频来源写入服务，允许在准备发布参数前配置视频。"""
    return DraftVideoWorkflow(
        task_repository,
        DraftStore(settings.resolved_output_dir),
    )


def build_intelligent_detail_workflow(
    settings: Settings,
    task_repository: SQLiteTaskRepository,
    alibaba_client: Alibaba1688Client | None,
) -> IntelligentDetailWorkflow | None:
    """在 1688 客户端可用时装配智能详情页工作流。"""
    if alibaba_client is None:
        return None
    return IntelligentDetailWorkflow(
        task_repository,
        DraftStore(settings.resolved_output_dir),
        IntelligentDetailPageService(alibaba_client),
    )


def build_image_optimization_workflow(
    settings: Settings,
    task_repository: SQLiteTaskRepository,
    coze_client: CozeGateway | None = None,
) -> ImageOptimizationWorkflow:
    """装配图片审核优化工作流。"""
    from auto_listing.services.image_optimization_service import ImageOptimizationService
    from pathlib import Path

    return ImageOptimizationWorkflow(
        task_repository,
        DraftStore(settings.resolved_output_dir),
        ImageOptimizationService(),
        coze_client=coze_client,
        coze_workflow_id=_secret_value(settings.coze_workflow_id) if coze_client else "",
        output_dir=Path(settings.resolved_output_dir),
        poll_interval=15,  # 每15秒轮询一次
        max_poll_time=600,  # 最多等待10分钟（4-5分钟的优化时间 + 缓冲）
    )


def build_publish_workflow(
    settings: Settings,
    task_repository: SQLiteTaskRepository,
    alibaba_client: Alibaba1688Client | None,
) -> PublishWorkflow | None:
    """在 1688 客户端可用时装配正式发布安全边界。"""
    if alibaba_client is None:
        return None
    return PublishWorkflow(
        task_repository,
        DraftStore(settings.resolved_output_dir),
        ArtifactStore(settings.resolved_output_dir),
        alibaba_client,
        settings.alibaba_buyer_protection_fhbz_service_code,
    )


def publish_agent_task(
    workflow: PublishWorkflow,
    publish_policy: PublishPolicy,
    task_id: str,
) -> dict[str, object]:
    """把主图已授权的发布决策映射到对应的安全发布入口。"""
    if publish_policy is PublishPolicy.AUTO:
        return workflow.publish_automatically(task_id)
    if publish_policy is PublishPolicy.CONFIRM_BEFORE_PUBLISH:
        return workflow.publish(task_id, f"PUBLISH-{task_id}")
    raise PublishPreconditionError("仅草稿策略不允许进入发布节点")


def load_title_capability_result(ai_workflow, task_id: str) -> TitleCapabilityResult:
    """把当前任务已规范化的标题产物转换为主 Agent 能力结果。"""
    if ai_workflow is None or not ai_workflow.has_title_result(task_id):
        return TitleCapabilityResult(
            execution_status=ExecutionStatus.WAITING_EXTERNAL,
            business_status=BusinessStatus.NOT_APPLICABLE,
            publishable=False,
            failure_reason="标题结果等待外部完成",
            evidence_artifact=f"{task_id}/title/normalized.json",
        )
    normalized = ai_workflow.load_title_result(task_id)
    return evaluate_title_result(
        normalized.candidates,
        evidence_artifact=f"{task_id}/title/normalized.json",
    )


def load_attribute_capability_result(
    attribute_ai_workflow,
    task_id: str,
) -> AttributeCapabilityResult:
    """把当前任务已规范化的完整属性 V2 产物转换为主 Agent 能力结果。"""
    if attribute_ai_workflow is None or not attribute_ai_workflow.has_result(task_id):
        pending_reader = getattr(attribute_ai_workflow, "pending_human_interaction", None)
        pending = pending_reader(task_id) if pending_reader is not None else None
        if pending:
            return AttributeCapabilityResult(
                execution_status=ExecutionStatus.WAITING_USER,
                business_status=BusinessStatus.NOT_APPLICABLE,
                publishable=False,
                peer_task_id=pending["peer_task_id"],
                failure_reason=pending["message"],
                stop_reason="WAITING_FOR_HUMAN",
                evidence_artifact=f"{task_id}/attributes/status.json",
            )
        return AttributeCapabilityResult(
            execution_status=ExecutionStatus.WAITING_EXTERNAL,
            business_status=BusinessStatus.NOT_APPLICABLE,
            publishable=False,
            failure_reason="属性结果等待外部完成",
            stop_reason="WAITING_EXTERNAL",
            evidence_artifact=f"{task_id}/attributes/normalized.v2.json",
        )
    output = attribute_ai_workflow.load_result(task_id)
    selected = {
        key: field.value
        for key, field in output.cat_prop.items()
        if field.value is not None
    }
    return AttributeCapabilityResult(
        execution_status=ExecutionStatus.COMPLETED,
        business_status=BusinessStatus.SUCCESS,
        publishable=True,
        selected_attributes=selected,
        best_available_attributes=selected,
        all_candidates=[selected],
        valid_count=1,
        final_schema_stable=True,
        schema_hash=output.workflow_schema_fingerprint,
        evidence_artifact=f"{task_id}/attributes/normalized.v2.json",
        output=output,
        stop_reason="PERSISTED_RESULT",
    )


def load_or_assemble_draft(
    task_repository,
    draft_store,
    workflow,
    task_id: str,
    **assembly_inputs,
):
    """复用已进入发布准备阶段的草稿，否则执行一次正式汇合。"""
    if task_repository.load(task_id).state in {
        TaskState.DRAFT_READY,
        TaskState.ASSET_PREPARING,
        TaskState.READY_FOR_PUBLISH,
    }:
        return draft_store.load(task_id)
    return workflow.assemble(task_id, **assembly_inputs)


async def wait_for_resumed_attribute(
    workflow: AttributeAiWorkflow,
    task_id: str,
    poll_interval_seconds: float,
) -> RemoteRunResult:
    """人工恢复后的 Agent run 等待属性产物落盘，再继续主图 checkpoint。"""
    while True:
        result = await asyncio.to_thread(workflow.refresh, task_id)
        if result.status in {RemoteRunStatus.COMPLETED, RemoteRunStatus.WAITING_USER}:
            return result
        if result.status in {RemoteRunStatus.FAILED, RemoteRunStatus.CANCELLED}:
            raise RuntimeError(result.error_message or f"属性恢复失败：{result.status.value}")
        await asyncio.sleep(poll_interval_seconds)


def run_cleanup(
    settings: Settings,
    *,
    execute: bool,
    confirmation: str,
    limit: int,
) -> str:
    """预演清理；实际删除必须提供固定确认短语。"""
    if execute and confirmation != DELETE_CONFIRMATION:
        raise ExternalConfigurationError(f"实际清理必须提供 --confirmation {DELETE_CONFIRMATION}")
    repository = build_task_repository(settings)
    report = TaskCleanupService(
        repository,
        ArtifactStore(settings.resolved_output_dir),
        ArtifactStore(settings.resolved_input_dir),
    ).run(dry_run=not execute, limit=limit)
    return report.model_dump_json(indent=2)


def run_server(settings: Settings, host: str | None, port: int | None) -> None:
    """装配单一 v2 运行时并启动 API 服务。"""
    configure_model_runtime_environment(settings)
    # 代码化标题/属性 Graph 内部使用 LangChain OpenAI 兼容客户端。
    # Settings 会读取 .env，但 LangChain 只读取进程环境，因此在装配主图前
    # 显式同步凭证，避免把代码化能力误判为旧百炼工作流缺少凭证。
    model_api_key = _secret_value(settings.attribute_model_api_key)
    if model_api_key and not os.environ.get("OPENAI_API_KEY"):
        os.environ["OPENAI_API_KEY"] = model_api_key
    if settings.attribute_model_base_url and not os.environ.get("OPENAI_BASE_URL"):
        os.environ["OPENAI_BASE_URL"] = settings.attribute_model_base_url
    api_key = _secret_value(settings.api_key)
    if not api_key:
        raise ExternalConfigurationError("启动服务需要设置 AUTO_LISTING_API_KEY")
    task_repository = build_task_repository(settings)
    session_repository = SQLiteAgentSessionRepository(
        settings.resolved_agent_session_database
    )
    session_asset_store = SessionAssetStore(settings.resolved_session_asset_dir)
    input_upload_service = InputUploadService(settings.resolved_input_dir)
    draft_store = DraftStore(settings.resolved_output_dir)
    task_commit_service = TaskCommitService(
        session_repo=session_repository,
        task_repo=task_repository,
        artifact_store=ArtifactStore(settings.resolved_output_dir),
        asset_store=session_asset_store,
        input_upload_service=input_upload_service,
    )
    checkpoint_config = CheckpointConfig(settings.resolved_checkpoint_database)
    attribute_dependencies = None
    ai_workflow = None
    image_capability = None
    draft_assembly_workflow = None
    payload_workflow = None
    publish_workflow = None

    async def execute_agent_run(input_data: dict[str, object]) -> dict[str, object]:
        """从持久化 run 输入重新加载 Session 并调用 checkpoint 主图。"""
        session_id = str(input_data.get("session_id", "")).strip()
        if not session_id:
            raise ValueError("Agent run 缺少 session_id")
        instruction = str(input_data.get("user_instruction", ""))
        session = session_repository.load(session_id)
        resume_human = bool(input_data.get("resume_human", False))
        resume_external = bool(input_data.get("resume_external", False))
        resume_capability = str(input_data.get("resume_capability") or "").strip() or None
        recovered_title_result = input_data.get("recovered_title_result")
        recovered_attribute_result = input_data.get("recovered_attribute_result")
        recovered_image_result = input_data.get("recovered_image_result")
        confirm_publish = bool(input_data.get("confirm_publish", False))
        publish_policy = (
            session.goal.publish_policy
            if session.goal is not None
            else PublishPolicy.CONFIRM_BEFORE_PUBLISH
        )
        def publish_from_agent(task_id: str) -> dict[str, object]:
            if publish_workflow is None:
                raise PublishPreconditionError("PublishWorkflow 尚未装配")
            return publish_agent_task(
                publish_workflow,
                publish_policy,
                task_id,
            )

        agent_publisher = publish_from_agent if publish_workflow is not None else None

        def assemble_draft(state):
            """把主图的 typed 能力结果交给确定性 DraftAssemblyWorkflow。"""
            task_id = str(state.get("task_id") or "").strip()
            if not task_id:
                raise RuntimeError("Session 尚未 commit 为 ListingTask")
            if draft_assembly_workflow is None:
                raise RuntimeError("DraftAssemblyWorkflow 尚未装配")
            return load_or_assemble_draft(
                task_repository,
                draft_store,
                draft_assembly_workflow,
                task_id,
                title_capability=state.get("title_result"),
                attribute_capability=state.get("attribute_result"),
                image_groups=state.get("image_result"),
            )

        result = await run_listing_agent(
            session,
            instruction,
            checkpoint_config=checkpoint_config,
            attribute_dependencies=attribute_dependencies,
            asset_store=session_asset_store,
            image_executor=image_capability,
            draft_assembler=assemble_draft,
            payload_preparer=payload_workflow,
            publisher=agent_publisher,
            resume_human=resume_human,
            resume_external=resume_external,
            resume_capability=resume_capability,
            recovered_title_result=recovered_title_result,
            recovered_attribute_result=recovered_attribute_result,
            recovered_image_result=recovered_image_result,
            confirm_publish=confirm_publish,
        )
        return dict(result)

    agent_run_scheduler = AgentRunScheduler(
        session_repo=session_repository,
        default_graph_executor=execute_agent_run,
        external_poll_interval_seconds=settings.workflow_poll_interval_seconds,
    )
    http_client = httpx.Client(timeout=30.0)
    token_refresh_service = None
    try:
        alibaba_client = build_alibaba_client(settings, http_client)
        attribute_dependencies = build_attribute_dependencies(settings, http_client, alibaba_client)
        ai_workflow = build_ai_workflow(settings, task_repository, http_client)
        image_capability = (
            ImageDirectoryCapability(
                ai_workflow,
                settings.resolved_input_dir,
                retry_after_seconds=settings.workflow_poll_interval_seconds,
            )
            if ai_workflow is not None and ai_workflow.images_enabled
            else None
        )

        # 提取 Coze 客户端用于图片优化工作流
        coze_client = ai_workflow.coze_client if ai_workflow else None

        # 构建店铺凭证管理器
        data_dir = settings.resolved_output_dir / ".state"
        data_dir.mkdir(parents=True, exist_ok=True)
        shop_credential_manager = ShopCredentialManager(
            ShopCredentialRepository(data_dir / "shop_credentials.db"),
            http_client,
        )

        if settings.token_auto_refresh_enabled:
            token_refresh_service = build_token_refresh_service(
                shop_credential_manager,
                interval_seconds=7200,
            )
            token_refresh_service.start()

        category_service = CategoryService(alibaba_client) if alibaba_client else None
        draft_assembly_workflow = build_draft_assembly_workflow(
            settings,
            task_repository,
            alibaba_client,
            ai_workflow,
            None,
        )
        payload_workflow = build_payload_workflow(
            settings, task_repository, http_client, alibaba_client
        )
        publish_workflow = build_publish_workflow(settings, task_repository, alibaba_client)
        app = create_app(
            task_repository=task_repository,
            ai_workflow=ai_workflow,
            directory_ai_workflow=None,
            attribute_ai_workflow=None,
            draft_assembly_workflow=draft_assembly_workflow,
            draft_video_workflow=build_draft_video_workflow(settings, task_repository),
            intelligent_detail_workflow=build_intelligent_detail_workflow(
                settings,
                task_repository,
                alibaba_client,
            ),
            image_optimization_workflow=build_image_optimization_workflow(
                settings,
                task_repository,
                coze_client,
            ),
            payload_workflow=payload_workflow,
            publish_workflow=publish_workflow,
            workflow_category_service=category_service,
            workflow_jushuitan_sku_service=build_jushuitan_client(settings, http_client),
            workflow_logistics_service=alibaba_client,
            workflow_customization_service=alibaba_client,
            task_cleanup_service=TaskCleanupService(
                task_repository,
                ArtifactStore(settings.resolved_output_dir),
                ArtifactStore(settings.resolved_input_dir),
            ),
            shop_credential_manager=shop_credential_manager,
            settings=settings,
            api_key=api_key,
            max_request_body_bytes=settings.max_request_body_bytes,
            agent_session_repository=session_repository,
            session_asset_store=session_asset_store,
            task_commit_service=task_commit_service,
            agent_run_scheduler=agent_run_scheduler,
        )
        uvicorn.run(app, host=host or settings.host, port=port or settings.port)
    finally:
        if token_refresh_service is not None:
            token_refresh_service.stop()
        http_client.close()


def main(
    argv: Sequence[str] | None = None,
    settings: Settings | None = None,
) -> int:
    """解析 v2 服务或清理命令并转换领域错误为稳定退出码。"""
    args = build_parser().parse_args(argv)
    active_settings = settings or Settings()
    try:
        if args.command == "serve":
            run_server(active_settings, host=args.host, port=args.port)
        else:
            print(
                run_cleanup(
                    active_settings,
                    execute=args.execute,
                    confirmation=args.confirmation,
                    limit=args.limit,
                )
            )
        return 0
    except (AutoListingError, ValueError) as exc:
        print(f"操作失败：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
