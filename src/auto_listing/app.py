"""提供 v2 自动流水线服务和过期任务维护命令。"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from datetime import timedelta

import httpx
import uvicorn
from pydantic import SecretStr

from auto_listing.adapters.alibaba1688_client import Alibaba1688Client
from auto_listing.adapters.alibaba1688_client_factory import Alibaba1688ClientFactory
from auto_listing.adapters.alibaba_listing_mapper import AlibabaListingMapper
from auto_listing.adapters.bailian_client import BailianAsyncClient
from auto_listing.adapters.coze_client import CozeAsyncClient
from auto_listing.adapters.jushuitan_client import JushuitanClient
from auto_listing.config import Settings
from auto_listing.domain.errors import AutoListingError, ExternalConfigurationError
from auto_listing.domain.retention import TaskRetentionPolicy
from auto_listing.orchestration.attribute_ai_workflow import AttributeAiWorkflow
from auto_listing.orchestration.ai_workflow import AiWorkflow
from auto_listing.orchestration.directory_ai_workflow import DirectoryAiWorkflow
from auto_listing.orchestration.draft_assembly_workflow import DraftAssemblyWorkflow
from auto_listing.orchestration.draft_video_workflow import DraftVideoWorkflow
from auto_listing.orchestration.intelligent_detail_workflow import IntelligentDetailWorkflow
from auto_listing.orchestration.payload_workflow import PayloadWorkflow
from auto_listing.orchestration.publish_workflow import PublishWorkflow
from auto_listing.services.intelligent_detail_service import IntelligentDetailPageService
from auto_listing.services.shop_credential_manager import ShopCredentialManager
from auto_listing.services.task_cleanup_service import TaskCleanupService
from auto_listing.services.task_alibaba_client_resolver import TaskAlibabaClientResolver
from auto_listing.services.temporary_image_workspace import TemporaryImageWorkspace
from auto_listing.services.token_refresh_service import build_token_refresh_service
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.draft_store import DraftStore
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository
from auto_listing.storage.shop_credential_repository import ShopCredentialRepository
from auto_listing.storage.upload_event_store import UploadEventStore
from auto_listing.storage.upload_store import UploadStore
from auto_listing.web.server import create_app

DELETE_CONFIRMATION = "DELETE_EXPIRED_TASKS"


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


def build_attribute_ai_workflow(
    settings: Settings,
    task_repository: SQLiteTaskRepository,
    http_client: httpx.Client,
) -> AttributeAiWorkflow | None:
    """按独立百炼应用凭证装配属性异步工作流。"""
    api_key = _secret_value(settings.bailian_attribute_api_key)
    app_id = _secret_value(settings.bailian_attribute_app_id)
    if bool(api_key) != bool(app_id):
        raise ExternalConfigurationError("启用百炼属性工作流需要同时配置 API Key 和应用 ID")
    if not api_key:
        return None
    return AttributeAiWorkflow(
        task_repository,
        ArtifactStore(settings.resolved_output_dir),
        BailianAsyncClient(api_key, app_id, http_client),
        prompt=settings.bailian_attribute_prompt,
    )


def build_draft_assembly_workflow(
    settings: Settings,
    task_repository: SQLiteTaskRepository,
    alibaba_client: Alibaba1688Client | None,
    ai_workflow: AiWorkflow | None,
    attribute_ai_workflow: AttributeAiWorkflow | None,
    *,
    client_resolver: TaskAlibabaClientResolver | None = None,
) -> DraftAssemblyWorkflow | None:
    """三路 AI 和 1688 均可用时装配 V2 草稿汇合工作流。"""
    if (
        (alibaba_client is None and client_resolver is None)
        or ai_workflow is None
        or not ai_workflow.title_enabled
        or not ai_workflow.images_enabled
        or attribute_ai_workflow is None
    ):
        return None
    return DraftAssemblyWorkflow(
        task_repository,
        DraftStore(settings.resolved_output_dir),
        ArtifactStore(settings.resolved_output_dir),
        attribute_ai_workflow,
        ai_workflow,
        alibaba_client,
        settings.resolved_operations_workbook,
        client_resolver=client_resolver,
    )


def build_payload_workflow(
    settings: Settings,
    task_repository: SQLiteTaskRepository,
    http_client: httpx.Client,
    alibaba_client: Alibaba1688Client | None,
    *,
    client_resolver: TaskAlibabaClientResolver | None = None,
) -> PayloadWorkflow | None:
    """在 1688 客户端可用时装配临时图片和发布参数流水线。"""
    if alibaba_client is None and client_resolver is None:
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
        client_resolver=client_resolver,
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
    *,
    client_resolver: TaskAlibabaClientResolver | None = None,
) -> IntelligentDetailWorkflow | None:
    """在 1688 客户端可用时装配智能详情页工作流。"""
    if alibaba_client is None and client_resolver is None:
        return None
    return IntelligentDetailWorkflow(
        task_repository,
        DraftStore(settings.resolved_output_dir),
        IntelligentDetailPageService(alibaba_client) if alibaba_client else None,
        client_resolver=client_resolver,
    )


def build_image_optimization_workflow(
    settings: Settings,
    task_repository: SQLiteTaskRepository,
    coze_client: CozeAsyncClient | None = None,
) -> object:
    """装配图片审核优化工作流。"""
    from auto_listing.orchestration.image_optimization_workflow import ImageOptimizationWorkflow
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
    *,
    client_resolver: TaskAlibabaClientResolver | None = None,
) -> PublishWorkflow | None:
    """在 1688 客户端可用时装配正式发布安全边界。"""
    if alibaba_client is None and client_resolver is None:
        return None
    return PublishWorkflow(
        task_repository,
        DraftStore(settings.resolved_output_dir),
        ArtifactStore(settings.resolved_output_dir),
        alibaba_client,
        client_resolver=client_resolver,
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
    ).run(dry_run=not execute, limit=limit)
    return report.model_dump_json(indent=2)


def run_server(settings: Settings, host: str | None, port: int | None) -> None:
    """装配单一 v2 运行时并启动 API 服务。"""
    api_key = _secret_value(settings.api_key)
    if not api_key:
        raise ExternalConfigurationError("启动服务需要设置 AUTO_LISTING_API_KEY")
    task_repository = build_task_repository(settings)
    http_client = httpx.Client(timeout=30.0)
    token_refresh_service = None
    try:
        ai_workflow = build_ai_workflow(settings, task_repository, http_client)
        attribute_ai_workflow = build_attribute_ai_workflow(
            settings,
            task_repository,
            http_client,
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
        alibaba_client_factory = Alibaba1688ClientFactory(
            shop_credential_manager,
            http_client,
        )
        task_alibaba_client_resolver = TaskAlibabaClientResolver(
            task_repository,
            alibaba_client_factory,
        )

        # 启动Token自动刷新服务（2小时检查一次）
        token_refresh_service = build_token_refresh_service(
            shop_credential_manager,
            interval_seconds=7200,
        )
        token_refresh_service.start()

        app = create_app(
            task_repository=task_repository,
            ai_workflow=ai_workflow,
            directory_ai_workflow=build_directory_ai_workflow(
                settings,
                ai_workflow,
                attribute_ai_workflow,
            ),
            attribute_ai_workflow=attribute_ai_workflow,
            draft_assembly_workflow=build_draft_assembly_workflow(
                settings,
                task_repository,
                None,
                ai_workflow,
                attribute_ai_workflow,
                client_resolver=task_alibaba_client_resolver,
            ),
            draft_video_workflow=build_draft_video_workflow(settings, task_repository),
            intelligent_detail_workflow=build_intelligent_detail_workflow(
                settings,
                task_repository,
                None,
                client_resolver=task_alibaba_client_resolver,
            ),
            image_optimization_workflow=build_image_optimization_workflow(
                settings,
                task_repository,
                coze_client,
            ),
            payload_workflow=build_payload_workflow(
                settings,
                task_repository,
                http_client,
                None,
                client_resolver=task_alibaba_client_resolver,
            ),
            publish_workflow=build_publish_workflow(
                settings,
                task_repository,
                None,
                client_resolver=task_alibaba_client_resolver,
            ),
            workflow_category_service=None,
            workflow_jushuitan_sku_service=build_jushuitan_client(settings, http_client),
            workflow_logistics_service=None,
            task_alibaba_client_resolver=task_alibaba_client_resolver,
            task_cleanup_service=TaskCleanupService(
                task_repository,
                ArtifactStore(settings.resolved_output_dir),
                ArtifactStore(settings.resolved_input_dir),
            ),
            shop_credential_manager=shop_credential_manager,
            settings=settings,
            api_key=api_key,
            max_request_body_bytes=settings.max_request_body_bytes,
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
