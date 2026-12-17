"""提供 v2 自动流水线服务和过期任务维护命令。"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import os
import asyncio
from collections.abc import Callable, Sequence
from contextlib import aclosing
from dataclasses import dataclass
from datetime import timedelta

import httpx
import uvicorn
from pydantic import SecretStr

from auto_listing.adapters.alibaba1688_client import Alibaba1688Client
from auto_listing.adapters.alibaba1688_client_factory import Alibaba1688ClientFactory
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
from auto_listing.domain.listing_shop import ListingShop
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
from auto_listing.services.feishu_intake_service import FeishuIntakeService, MultiShopIntakeService
from auto_listing.services.listing_review_service import ListingReviewService
from auto_listing.services.listing_shop_service import ListingShopService
from auto_listing.services.shop_detail_images import shop_detail_urls
from auto_listing.services.operations_workbook_service import operations_workbook_for_shop
from auto_listing.services.session_assistant_service import SessionAssistantService
from auto_listing.services.input_upload_service import InputUploadService
from auto_listing.services.task_cleanup_service import TaskCleanupService
from auto_listing.services.task_commit_service import TaskCommitService
from auto_listing.services.temporary_image_workspace import TemporaryImageWorkspace
from auto_listing.services.token_refresh_service import build_token_refresh_service
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.draft_store import DraftStore
from auto_listing.storage.listing_shops import ListingShopRepository
from auto_listing.storage.postgres_schema import initialize_postgres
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


@dataclass(frozen=True)
class ShopRuntime:
    """一次请求或一次后台执行所使用的同店工作流。"""

    listing_review_service: ListingReviewService
    workflow_category_service: CategoryService | None = None
    workflow_logistics_service: Alibaba1688Client | None = None
    workflow_customization_service: Alibaba1688Client | None = None
    draft_assembly_workflow: DraftAssemblyWorkflow | None = None
    intelligent_detail_workflow: IntelligentDetailWorkflow | None = None
    payload_workflow: PayloadWorkflow | None = None
    publish_workflow: PublishWorkflow | None = None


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
        "LISTING_MODEL_FALLBACK_MODEL": settings.listing_model_fallback_model,
        "LISTING_MODEL_FALLBACK_PROTOCOL": settings.listing_model_fallback_protocol,
        "LISTING_MODEL_FALLBACK_HEADERS": json.dumps(settings.listing_model_fallback_headers),
        "LISTING_MODEL_FALLBACK_2_BASE_URL": settings.listing_model_fallback_2_base_url,
        "LISTING_MODEL_FALLBACK_2_API_KEY": _secret_value(settings.listing_model_fallback_2_api_key),
        "LISTING_MODEL_FALLBACK_2_MODEL": settings.listing_model_fallback_2_model,
        "LISTING_MODEL_FALLBACK_2_PROTOCOL": settings.listing_model_fallback_2_protocol,
        "LISTING_MODEL_FALLBACK_2_HEADERS": json.dumps(settings.listing_model_fallback_2_headers),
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
    """服务和清理命令复用相同的建表入口与任务保留策略。"""
    database = settings.resolved_postgres_database
    if database:
        initialize_postgres(
            database,
            default_shop=ListingShop(
                shop_id="jumiao",
                shop_name="巨妙",
                feishu_base_token=SecretStr(settings.feishu_base_token.strip()),
                feishu_table_id=settings.feishu_table_id,
                feishu_ready_field=settings.feishu_ready_field,
            ),
        )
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
        raise ExternalConfigurationError("启用 1688 能力需要同时配置 App Key 和 App Secret")
    access_token_provider = None
    if use_oauth_service:
        provider = OAuthServiceTokenProvider(
            service_url=oauth_credentials[0],
            api_token=oauth_credentials[1],
            member_id=oauth_credentials[2],
            http_client=http_client,
        )
        access_token = "" if settings.resolved_postgres_database else provider.get_access_token()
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


def build_managed_shop_clients(
    settings: Settings, http_client: httpx.Client
) -> dict[str, tuple[str, Alibaba1688Client]]:
    """按店铺固定 OAuth 会员归属，实际访问平台时再向授权服务取令牌。"""
    default = build_alibaba_client(settings, http_client)
    primary = settings.alibaba_member_id.strip()
    clients = {"jumiao": (primary, default)} if default else {}
    if not settings.alibaba_shop_member_ids:
        return clients
    if not settings.token_auto_refresh_enabled or not settings.resolved_postgres_database:
        raise ExternalConfigurationError("多店铺云端授权需要启用 PostgreSQL 和 OAuth 自动刷新")
    members = {primary}
    for shop_id, member in settings.alibaba_shop_member_ids.items():
        member = member.strip()
        if not shop_id.strip() or not member or shop_id == "jumiao" or member in members:
            raise ExternalConfigurationError("额外的 1688 店铺和会员编号须非空且不能重复绑定")
        members.add(member)
        client = build_alibaba_client(
            settings.model_copy(update={"alibaba_member_id": member}), http_client
        )
        assert client is not None
        clients[shop_id] = (member, client)
    return clients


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


def build_peer_collector(settings, http_client):
    from auto_listing.adapters.peer_attribute_http import PeerAttributeHttpAdapter

    base, key = (
        settings.peer_attribute_base_url.strip(),
        _secret_value(settings.peer_attribute_api_key),
    )
    if bool(base) != bool(key):
        raise ExternalConfigurationError(
            "同行属性服务需要同时配置 PEER_ATTRIBUTE_BASE_URL 和 PEER_ATTRIBUTE_API_KEY"
        )
    return PeerAttributeHttpAdapter(base, key, client=http_client) if base else None


def build_attribute_dependencies(settings, http_client, alibaba_client, *, operations_workbook=None):
    """装配属性链路的共享平台客户端、独立同行服务和模型筛选器。"""
    from auto_listing.agent.attribute_capability_graph import AttributeCapabilityDependencies
    from auto_listing.adapters.jushuitan_facts_gateway import JushuitanFactsGatewayAdapter
    from auto_listing.services.peer_attribute_relevance import PeerAttributeRelevanceEvaluator

    jst = build_jushuitan_client(settings, http_client)
    return AttributeCapabilityDependencies(
        category_service=CategoryService(alibaba_client) if alibaba_client else None,
        jushuitan_gateway=JushuitanFactsGatewayAdapter(jst) if jst else None,
        peer_collector=build_peer_collector(settings, http_client),
        customization_gateway=alibaba_client,
        peer_relevance_evaluator=PeerAttributeRelevanceEvaluator(),
        poll_interval_seconds=settings.peer_attribute_poll_interval_seconds,
        poll_timeout_seconds=settings.peer_attribute_poll_timeout_seconds,
        submission_journal_dir=settings.resolved_output_dir / ".state" / "peer_submissions",
        operations_workbook=operations_workbook,
    )


def build_draft_assembly_workflow(
    settings: Settings,
    task_repository: SQLiteTaskRepository,
    alibaba_client: Alibaba1688Client | None,
    *,
    shop_id: str = "jumiao",
) -> DraftAssemblyWorkflow | None:
    """1688 可用时装配草稿汇合；主 Agent 直接传入 typed 三路结果。"""
    if alibaba_client is None:
        return None
    return DraftAssemblyWorkflow(
        task_repository,
        DraftStore(settings.resolved_output_dir),
        ArtifactStore(settings.resolved_output_dir),
        alibaba_client,
        operations_workbook_for_shop(settings.resolved_operations_workbook, shop_id),
    )


def build_payload_workflow(
    settings: Settings,
    task_repository: SQLiteTaskRepository,
    http_client: httpx.Client,
    alibaba_client: Alibaba1688Client | None,
    *,
    shop_id: str = "jumiao",
    detail_urls: Callable[[str, str], tuple[str, ...]] | None = None,
) -> PayloadWorkflow | None:
    """在 1688 客户端可用时装配临时图片和发布参数流水线。"""
    if alibaba_client is None:
        return None
    return PayloadWorkflow(
        task_repository,
        DraftStore(settings.resolved_output_dir),
        ArtifactStore(settings.resolved_output_dir),
        UploadStore(settings.resolved_output_dir, database=settings.resolved_postgres_database),
        UploadEventStore(settings.resolved_output_dir),
        AlibabaListingMapper(),
        lambda: TemporaryImageWorkspace(http_client),
        alibaba_client,
        http_client,
        settings.alibaba_album_name,
        {"FHBZ": settings.alibaba_buyer_protection_fhbz_service_code},
        settings.resolved_input_dir,
        f"{shop_id}:{alibaba_client.video_cache_scope}"
        if settings.resolved_postgres_database
        else alibaba_client.video_cache_scope,
        shop_detail_urls=detail_urls,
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
    """装配 v2 API，按请求和持久化会话选择所属店铺。"""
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
    database = settings.resolved_postgres_database
    feishu_secret = _secret_value(settings.feishu_app_secret)
    feishu_configuration = (
        settings.feishu_app_id.strip(),
        feishu_secret,
        settings.feishu_base_token.strip(),
        settings.feishu_table_id.strip(),
    )
    if settings.feishu_enabled and not database and not all(feishu_configuration):
        raise ExternalConfigurationError("启用飞书自动入队需要配置应用 ID、密钥和来源表格")
    task_repository = build_task_repository(settings)
    shops = (
        ListingShopService(
            ListingShopRepository(database),
            default_app_id=settings.feishu_app_id.strip(),
            default_app_secret=feishu_secret,
        )
        if database
        else None
    )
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
            if current_task.shop_id != session.shop_id:
                raise ValueError("会话与任务的所属店铺不一致")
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
        if shops and not shops.get_shop(session.shop_id).is_active:
            raise ValueError("店铺已停用，无法继续执行上架任务")
        runtime = shop_runtime(session.shop_id) if shops else default_runtime
        listing_review_service = runtime.listing_review_service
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
                attribute_dependencies=build_attribute_dependencies(
                    settings, http_client, runtime.workflow_customization_service,
                    operations_workbook=listing_review_service.operations_workbook,
                ),
                asset_store=session_asset_store,
                resume_external=bool(input_data.get("resume_external", False)),
                resume_capability=retry_capability,
                replacement_category=input_data.get("replacement_category"),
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
        if database:
            database.pool.open()
        managed_clients = build_managed_shop_clients(settings, http_client)
        shop_credential_manager = ShopCredentialManager(
            ShopCredentialRepository(
                database or settings.resolved_output_dir / ".state" / "shop_credentials.db"
            ),
            http_client,
        )
        clients = Alibaba1688ClientFactory(
            shop_credential_manager,
            http_client,
            managed_clients=managed_clients,
        )

        if settings.token_auto_refresh_enabled and not settings.oauth_service_url.strip():
            token_refresh_service = build_token_refresh_service(
                shop_credential_manager,
                interval_seconds=7200,
            )
            token_refresh_service.start()

        def source_for_shop(shop: ListingShop) -> FeishuBitableClient:
            """为本轮单个店铺的来源创建独立飞书连接。"""
            return FeishuBitableClient(
                httpx.AsyncClient(
                    base_url=FEISHU_API_ORIGIN, timeout=30.0, follow_redirects=True
                ),
                app_id=shop.feishu_app_id,
                app_secret=shop.feishu_app_secret.get_secret_value(),
                base_token=shop.base_token,
                table_id=shop.table_id,
            )

        def shop_runtime(shop_id: str) -> ShopRuntime:
            """请求与后台任务使用同一店铺的账号、运营工作簿和上传缓存。"""
            if shops:
                client = clients.create_client(shop_id)
            else:
                default = managed_clients.get("jumiao")
                client = default[1] if default else None
            category = CategoryService(client) if client else None

            def detail_urls(task_shop: str, album_name: str) -> tuple[str, ...]:
                """按任务店铺定位通用详情图。"""
                if task_shop != shop_id:
                    raise ValueError("任务与详情图所属店铺不一致")
                shop = shops.get_shop(shop_id)
                if not shop.has_source:
                    return ()

                async def load() -> tuple[str, ...]:
                    """用当前授权账号读取图片并复用对应相册缓存。"""
                    async with aclosing(source_for_shop(shop)) as source:
                        return await shop_detail_urls(
                            source, shop_id, clients.accounts()[shop_id],
                            ArtifactStore(settings.resolved_output_dir / ".state" / "shop-detail"),
                            client, album_name,
                        )

                return asyncio.run(load())

            payload = build_payload_workflow(
                settings, task_repository, http_client, client, shop_id=shop_id,
                detail_urls=detail_urls if shops and settings.feishu_enabled else None,
            )
            publish = build_publish_workflow(settings, task_repository, client)
            reviews = ListingReviewService(
                task_repository,
                draft_store,
                ArtifactStore(settings.resolved_output_dir),
                category,
                payload,
                publish,
                settings.resolved_input_dir,
                operations_workbook_for_shop(settings.resolved_operations_workbook, shop_id),
                peer_collector=build_peer_collector(settings, http_client),
            )
            reviews.image_generation_repository = image_repository
            return ShopRuntime(
                workflow_category_service=category,
                workflow_logistics_service=client,
                workflow_customization_service=client,
                draft_assembly_workflow=build_draft_assembly_workflow(
                    settings, task_repository, client, shop_id=shop_id
                ),
                intelligent_detail_workflow=build_intelligent_detail_workflow(
                    settings, task_repository, client
                ),
                payload_workflow=payload,
                publish_workflow=publish,
                listing_review_service=reviews,
            )

        # 多店共享的命令和图片服务不持有任何店铺的平台权限或运营表。
        default_runtime = (
            ShopRuntime(
                ListingReviewService(
                    task_repository, draft_store, ArtifactStore(settings.resolved_output_dir)
                )
            )
            if shops
            else shop_runtime("jumiao")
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
                default_runtime.listing_review_service,
                poll_seconds=settings.image_service_poll_seconds,
                shops=shops,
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
            draft_assembly_workflow=default_runtime.draft_assembly_workflow,
            draft_video_workflow=build_draft_video_workflow(settings, task_repository),
            intelligent_detail_workflow=default_runtime.intelligent_detail_workflow,
            payload_workflow=default_runtime.payload_workflow,
            publish_workflow=default_runtime.publish_workflow,
            workflow_category_service=default_runtime.workflow_category_service,
            workflow_jushuitan_sku_service=build_jushuitan_client(settings, http_client),
            workflow_logistics_service=default_runtime.workflow_logistics_service,
            workflow_customization_service=default_runtime.workflow_customization_service,
            task_cleanup_service=TaskCleanupService(
                task_repository,
                ArtifactStore(settings.resolved_output_dir),
                ArtifactStore(settings.resolved_input_dir),
                image_repository,
            ),
            shop_credential_manager=shop_credential_manager,
            listing_shop_service=shops,
            shop_accounts=clients.accounts if shops else None,
            shop_runtime_factory=shop_runtime if shops else None,
            settings=settings,
            api_key=api_key,
            max_request_body_bytes=settings.max_request_body_bytes,
            agent_session_repository=session_repository,
            session_asset_store=session_asset_store,
            task_commit_service=task_commit_service,
            agent_run_scheduler=agent_run_scheduler,
            session_assistant_service=session_assistant_service,
            capability_state_service=capability_state_service,
            listing_review_service=default_runtime.listing_review_service,
            image_generation_repository=image_repository,
            image_generation_service=image_generation_service,
        )
        if settings.feishu_enabled:
            logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s %(message)s")
            logging.getLogger(FeishuIntakeService.__module__).setLevel(logging.INFO)

            intake_options = dict(
                sessions=session_repository,
                assets=session_asset_store,
                tasks=task_repository,
                list_images=lambda: image_repository.list(active_shops_only=True),
                commands=app.state.agent_session_command_service,
                poll_seconds=settings.feishu_poll_seconds,
                max_active_tasks=settings.feishu_max_active_tasks,
            )
            if shops:

                def intake_shops() -> list[ListingShop]:
                    """按每轮最新的配置和授权清单决定哪些店可接收。"""
                    accounts = clients.accounts()
                    return [shop for shop in shops.list_intake_shops() if shop.shop_id in accounts]

                app.state.feishu_intake_service = MultiShopIntakeService(
                    intake_shops, source_for_shop, **intake_options
                )
            else:
                app.state.feishu_intake_service = FeishuIntakeService(
                    source_for_shop(
                        ListingShop(
                            shop_id="jumiao",
                            shop_name="巨妙",
                            feishu_app_id=settings.feishu_app_id,
                            feishu_app_secret=SecretStr(feishu_secret),
                            feishu_base_token=SecretStr(settings.feishu_base_token.strip()),
                            feishu_table_id=settings.feishu_table_id,
                        )
                    ),
                    received_field=settings.feishu_ready_field,
                    **intake_options,
                )
        uvicorn.run(app, host=host or settings.host, port=port or settings.port)
    finally:
        if token_refresh_service is not None:
            token_refresh_service.stop()
        if image_client is not None:
            image_client.client.close()
        http_client.close()
        if database:
            database.pool.close()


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
