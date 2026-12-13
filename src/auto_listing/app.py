"""提供 v2 自动流水线服务和过期任务维护命令。"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import os
import asyncio
from collections.abc import Sequence
from datetime import timedelta

import httpx
import uvicorn
from pydantic import SecretStr

from auto_listing.adapters.alibaba1688_client import Alibaba1688Client
from auto_listing.adapters.alibaba_listing_mapper import AlibabaListingMapper
from auto_listing.adapters.feishu_bitable import FEISHU_API_ORIGIN, FeishuBitableClient
from auto_listing.adapters.jushuitan_client import JushuitanClient
from auto_listing.adapters.oauth_service_token_provider import OAuthServiceTokenProvider
from auto_listing.adapters.image_generation_http import ImageGenerationClient
from auto_listing.storage.image_generation_repository import ImageGenerationRepository
from auto_listing.services.image_generation_service import ImageGenerationService
from auto_listing.agent.checkpoint_config import CheckpointConfig
from auto_listing.agent.listing_agent_graph import run_listing_agent
from auto_listing.config import Settings
from auto_listing.domain.errors import (
    AutoListingError,
    ExternalConfigurationError,
)
from auto_listing.domain.retention import TaskRetentionPolicy
from auto_listing.domain.task import TaskState
from auto_listing.orchestration.draft_assembly_workflow import DraftAssemblyWorkflow
from auto_listing.orchestration.draft_video_workflow import DraftVideoWorkflow
from auto_listing.orchestration.intelligent_detail_workflow import IntelligentDetailWorkflow
from auto_listing.orchestration.payload_workflow import PayloadWorkflow
from auto_listing.orchestration.publish_workflow import PublishWorkflow
from auto_listing.services.category_service import CategoryService
from auto_listing.services.intelligent_detail_service import IntelligentDetailPageService
from auto_listing.services.shop_credential_manager import ShopCredentialManager
from auto_listing.services.agent_run_scheduler import AgentRunScheduler
from auto_listing.services.assistant_intent_parser import AssistantIntentParser
from auto_listing.services.assistant_context_service import AssistantContextService
from auto_listing.services.capability_state_service import CapabilityStateService
from auto_listing.services.feishu_intake_service import FeishuIntakeService
from auto_listing.services.session_assistant_service import SessionAssistantService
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
        "LISTING_MODEL": settings.listing_model,
        "LISTING_MODEL_BASE_URL": settings.listing_model_base_url,
        "LISTING_MODEL_API_KEY": _secret_value(settings.listing_model_api_key),
        "LISTING_MODEL_PROTOCOL": settings.listing_model_protocol,
        "LISTING_MODEL_HEADERS": json.dumps(settings.listing_model_headers),
        "LISTING_MODEL_FALLBACK_BASE_URL": settings.listing_model_fallback_base_url,
        "LISTING_MODEL_FALLBACK_API_KEY": _secret_value(settings.listing_model_fallback_api_key),
        "KEYWORD_PARSER_TEMPERATURE": settings.keyword_parser_temperature,
        "KEYWORD_PLANNER_TEMPERATURE": settings.keyword_planner_temperature,
        "TITLE_GENERATOR_TEMPERATURE": settings.title_generator_temperature,
        "TITLE_SEMANTIC_REVIEWER_TEMPERATURE": settings.title_semantic_reviewer_temperature,
        "TITLE_SLOT_REPAIR_TEMPERATURE": settings.title_slot_repair_temperature,
        "IMAGE_KEYWORD_FILTER_TEMPERATURE": settings.image_keyword_filter_temperature,
        "ASSISTANT_MODEL": settings.assistant_model,
        "ASSISTANT_TEMPERATURE": settings.assistant_temperature,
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
    """创建共享客户端；线上自动刷新模式从独立 OAuth 服务读取 token。"""
    app_key = _secret_value(settings.alibaba_app_key)
    app_secret = _secret_value(settings.alibaba_app_secret)
    static_access_token = _secret_value(settings.alibaba_access_token)
    oauth_credentials = (
        settings.oauth_service_url.strip(),
        _secret_value(settings.oauth_service_api_token),
        settings.alibaba_member_id.strip(),
    )
    use_oauth_service = settings.token_auto_refresh_enabled

    if use_oauth_service and not all(oauth_credentials):
        raise ExternalConfigurationError(
            "启用云端 token 自动刷新需要配置 OAuth 服务地址、服务令牌和 member ID"
        )

    if not any((app_key, app_secret, static_access_token, *oauth_credentials)):
        return None
    if not app_key or not app_secret:
        raise ExternalConfigurationError(
            "启用 1688 能力需要同时配置 App Key 和 App Secret"
        )
    access_token_provider = None
    if use_oauth_service:
        provider = OAuthServiceTokenProvider(
            service_url=oauth_credentials[0],
            api_token=oauth_credentials[1],
            member_id=oauth_credentials[2],
            http_client=http_client,
        )
        access_token = provider.get_access_token()
        access_token_provider = provider.get_access_token
    else:
        access_token = static_access_token
        if not access_token:
            raise ExternalConfigurationError(
                "启用 1688 能力需要 Access Token，或启用并配置云端 OAuth 服务"
            )

    return Alibaba1688Client(
        app_key,
        app_secret,
        access_token,
        http_client,
        access_token_provider=access_token_provider,
    )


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


def build_attribute_dependencies(settings, http_client, alibaba_client=None):
    """装配属性链路的共享平台客户端、独立同行服务和模型筛选器。"""
    from auto_listing.agent.attribute_capability_graph import AttributeCapabilityDependencies
    from auto_listing.adapters.jushuitan_facts_gateway import JushuitanFactsGatewayAdapter
    from auto_listing.adapters.peer_attribute_http import PeerAttributeHttpAdapter
    from auto_listing.services.peer_attribute_relevance import PeerAttributeRelevanceEvaluator

    alibaba = alibaba_client or build_alibaba_client(settings, http_client)
    jst = build_jushuitan_client(settings, http_client)
    base, key = (
        settings.peer_attribute_base_url.strip(),
        _secret_value(settings.peer_attribute_api_key),
    )
    if bool(base) != bool(key):
        raise ExternalConfigurationError(
            "同行属性服务需要同时配置 PEER_ATTRIBUTE_BASE_URL 和 PEER_ATTRIBUTE_API_KEY"
        )
    return AttributeCapabilityDependencies(
        category_service=CategoryService(alibaba) if alibaba else None,
        jushuitan_gateway=JushuitanFactsGatewayAdapter(jst) if jst else None,
        peer_collector=PeerAttributeHttpAdapter(base, key, client=http_client) if base else None,
        customization_gateway=alibaba,
        peer_relevance_evaluator=PeerAttributeRelevanceEvaluator(),
        poll_interval_seconds=settings.peer_attribute_poll_interval_seconds,
        poll_timeout_seconds=settings.peer_attribute_poll_timeout_seconds,
        submission_journal_dir=settings.resolved_output_dir / ".state" / "peer_submissions",
    )


def build_draft_assembly_workflow(
    settings: Settings,
    task_repository: SQLiteTaskRepository,
    alibaba_client: Alibaba1688Client | None,
) -> DraftAssemblyWorkflow | None:
    """1688 可用时装配草稿汇合；主 Agent 直接传入 typed 三路结果。"""
    if alibaba_client is None:
        return None
    return DraftAssemblyWorkflow(
        task_repository,
        DraftStore(settings.resolved_output_dir),
        ArtifactStore(settings.resolved_output_dir),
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
        alibaba_client.video_cache_scope,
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
        ImageGenerationRepository(settings.resolved_agent_session_database),
    ).run(dry_run=not execute, limit=limit)
    return report.model_dump_json(indent=2)


def run_server(settings: Settings, host: str | None, port: int | None) -> None:
    """装配单一 v2 运行时并启动 API 服务。"""
    configure_model_runtime_environment(settings)
    # 会话助手通过 LangChain 读取进程环境中的 OpenAI 配置。
    model_api_key = _secret_value(settings.assistant_model_api_key)
    if model_api_key and not os.environ.get("OPENAI_API_KEY"):
        os.environ["OPENAI_API_KEY"] = model_api_key
    if settings.assistant_model_base_url and not os.environ.get("OPENAI_BASE_URL"):
        os.environ["OPENAI_BASE_URL"] = settings.assistant_model_base_url
    api_key = _secret_value(settings.api_key)
    if not api_key:
        raise ExternalConfigurationError("启动服务需要设置 AUTO_LISTING_API_KEY")
    feishu_secret = _secret_value(settings.feishu_app_secret)
    feishu_configuration = (
        settings.feishu_app_id.strip(),
        feishu_secret,
        settings.feishu_base_token.strip(),
        settings.feishu_table_id.strip(),
    )
    if settings.feishu_enabled and not all(feishu_configuration):
        raise ExternalConfigurationError("启用飞书自动入队需要配置应用 ID、密钥和来源表格")
    task_repository = build_task_repository(settings)
    session_repository = SQLiteAgentSessionRepository(settings.resolved_agent_session_database)
    image_repository = ImageGenerationRepository(settings.resolved_agent_session_database)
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
    draft_assembly_workflow = None
    payload_workflow = None
    publish_workflow = None
    listing_review_service = None
    image_generation_service = None

    async def execute_agent_run(input_data: dict[str, object]) -> dict[str, object]:
        """从持久化 run 输入重新加载 Session 并调用 checkpoint 主图。"""
        session_id = str(input_data.get("session_id", "")).strip()
        if not session_id:
            raise ValueError("Agent run 缺少 session_id")
        instruction = str(input_data.get("user_instruction", ""))
        session = session_repository.load(session_id)
        if session.active_task_id:
            current_task = task_repository.load(session.active_task_id)
            if current_task.state in {
                TaskState.WORKFLOW_STOPPED,
                TaskState.PUBLISHED,
                TaskState.PUBLISH_UNKNOWN,
            }:
                return {
                    "session_status": "COMPLETED"
                    if current_task.state is TaskState.PUBLISHED
                    else "CANCELLED"
                    if current_task.state is TaskState.WORKFLOW_STOPPED
                    else "REVIEW_REQUIRED"
                }
        if session.product_context.image_generation is not None and session.active_task_id:
            if image_generation_service is None:
                listing_review_service.set_image_generation(
                    session.active_task_id, 1, "manual", failure="生图服务未配置，请人工补图"
                )
            else:
                try:
                    await asyncio.to_thread(image_generation_service.ensure_session, session)
                except (ValueError, KeyError, OSError) as exc:
                    listing_review_service.set_image_generation(
                        session.active_task_id, 1, "manual", failure=f"生图入参准备失败：{exc}"
                    )
        retry_capability = str(input_data.get("resume_capability") or "") or None
        try:
            result = await run_listing_agent(
                session,
                instruction,
                checkpoint_config=checkpoint_config,
                attribute_dependencies=attribute_dependencies,
                asset_store=session_asset_store,
                resume_external=bool(input_data.get("resume_external", False)),
                resume_capability=retry_capability,
                confirm_revision=input_data.get("confirm_revision"),
                publish_confirmed=bool(input_data.get("publish_confirmed", False)),
                command_id=input_data.get("command_id"),
                review_handler=listing_review_service.capture,
                review_service=listing_review_service,
            )
        except BaseException as exc:
            if retry_capability and session.active_task_id:
                listing_review_service.finish_retry(
                    session.active_task_id, retry_capability, str(exc) or "重试已中断"
                )
            raise
        if session.active_task_id:
            final_task = task_repository.load(session.active_task_id)
            if final_task.state is TaskState.PUBLISHED:
                result["session_status"] = "COMPLETED"
            elif final_task.state is TaskState.WORKFLOW_STOPPED:
                result["session_status"] = "CANCELLED"
        return dict(result)

    agent_run_scheduler = AgentRunScheduler(
        session_repo=session_repository,
        default_graph_executor=execute_agent_run,
        external_poll_interval_seconds=settings.workflow_poll_interval_seconds,
    )
    http_client = httpx.Client(timeout=30.0)
    image_client = None
    token_refresh_service = None
    try:
        alibaba_client = build_alibaba_client(settings, http_client)
        attribute_dependencies = build_attribute_dependencies(settings, http_client, alibaba_client)
        # 构建店铺凭证管理器
        data_dir = settings.resolved_output_dir / ".state"
        data_dir.mkdir(parents=True, exist_ok=True)
        shop_credential_manager = ShopCredentialManager(
            ShopCredentialRepository(data_dir / "shop_credentials.db"),
            http_client,
        )

        if settings.token_auto_refresh_enabled and not settings.oauth_service_url.strip():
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
        )
        payload_workflow = build_payload_workflow(
            settings, task_repository, http_client, alibaba_client
        )
        publish_workflow = build_publish_workflow(settings, task_repository, alibaba_client)
        from auto_listing.services.listing_review_service import ListingReviewService

        listing_review_service = ListingReviewService(
            task_repository,
            draft_store,
            ArtifactStore(settings.resolved_output_dir),
            category_service,
            payload_workflow,
            publish_workflow,
            settings.resolved_input_dir,
            settings.resolved_operations_workbook,
        )
        image_base = settings.image_service_base_url.strip()
        image_token = _secret_value(settings.image_service_api_token)
        if bool(image_base) != bool(image_token):
            raise ExternalConfigurationError("生图服务需要同时配置地址和服务令牌")
        if image_base:
            image_client = ImageGenerationClient(image_base, image_token)
            image_generation_service = ImageGenerationService(
                image_repository,
                image_client,
                session_repository,
                session_asset_store,
                task_repository,
                listing_review_service,
                poll_seconds=settings.image_service_poll_seconds,
            )
        capability_state_service = CapabilityStateService(
            session_repo=session_repository,
            artifact_store=ArtifactStore(settings.resolved_output_dir),
        )
        session_assistant_service = SessionAssistantService(
            session_repo=session_repository,
            asset_store=session_asset_store,
            intent_parser=AssistantIntentParser(),
            context_service=AssistantContextService(
                session_repo=session_repository,
                asset_store=session_asset_store,
                capability_state_service=capability_state_service,
            ),
        )
        app = create_app(
            task_repository=task_repository,
            draft_assembly_workflow=draft_assembly_workflow,
            draft_video_workflow=build_draft_video_workflow(settings, task_repository),
            intelligent_detail_workflow=build_intelligent_detail_workflow(
                settings,
                task_repository,
                alibaba_client,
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
                image_repository,
            ),
            shop_credential_manager=shop_credential_manager,
            settings=settings,
            api_key=api_key,
            max_request_body_bytes=settings.max_request_body_bytes,
            agent_session_repository=session_repository,
            session_asset_store=session_asset_store,
            task_commit_service=task_commit_service,
            agent_run_scheduler=agent_run_scheduler,
            session_assistant_service=session_assistant_service,
            capability_state_service=capability_state_service,
            listing_review_service=listing_review_service,
            image_generation_repository=image_repository,
            image_generation_service=image_generation_service,
        )
        if settings.feishu_enabled:
            logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s %(message)s")
            logging.getLogger(FeishuIntakeService.__module__).setLevel(logging.INFO)
            source = FeishuBitableClient(
                httpx.AsyncClient(base_url=FEISHU_API_ORIGIN, timeout=30.0, follow_redirects=True),
                app_id=settings.feishu_app_id.strip(),
                app_secret=feishu_secret,
                base_token=settings.feishu_base_token.strip(),
                table_id=settings.feishu_table_id.strip(),
            )
            app.state.feishu_intake_service = FeishuIntakeService(
                source,
                session_repository,
                session_asset_store,
                task_repository,
                image_repository.list,
                app.state.agent_session_command_service,
                received_field=settings.feishu_ready_field,
                poll_seconds=settings.feishu_poll_seconds,
                max_active_tasks=settings.feishu_max_active_tasks,
            )
        uvicorn.run(app, host=host or settings.host, port=port or settings.port)
    finally:
        if token_refresh_service is not None:
            token_refresh_service.stop()
        if image_client is not None:
            image_client.client.close()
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
