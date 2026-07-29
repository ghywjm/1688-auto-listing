"""提供项目命令行解析和本地服务启动入口。"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path

import httpx
import uvicorn
from pydantic import SecretStr

from auto_listing.adapters.alibaba1688_client import Alibaba1688Client
from auto_listing.adapters.bailian_client import BailianAsyncClient
from auto_listing.adapters.coze_client import CozeAsyncClient
from auto_listing.adapters.jushuitan_client import JushuitanClient
from auto_listing.adapters.alibaba_listing_mapper import AlibabaListingMapper
from auto_listing.adapters.http_attribute_workflow_gateway import (
    HttpAttributeWorkflowGateway,
)
from auto_listing.config import Settings
from auto_listing.domain.errors import AutoListingError, ExternalConfigurationError
from auto_listing.domain.job_input import load_job_input
from auto_listing.domain.models import JobRecord
from auto_listing.domain.draft import ProductDraft
from auto_listing.domain.retention import TaskRetentionPolicy
from auto_listing.orchestration.category_workflow import CategoryWorkflow
from auto_listing.orchestration.attribute_pipeline_service import AttributePipelineService
from auto_listing.orchestration.ai_workflow import AiWorkflow
from auto_listing.orchestration.draft_workflow import DraftWorkflow
from auto_listing.orchestration.payload_workflow import PayloadWorkflow
from auto_listing.orchestration.publish_workflow import PublishWorkflow
from auto_listing.orchestration.yaml_job_runner import YamlJobRunner
from auto_listing.services.category_service import CategoryService
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.job_store import JobStore
from auto_listing.storage.draft_store import DraftStore
from auto_listing.storage.sqlite_task_repository import SQLiteTaskRepository
from auto_listing.storage.upload_store import UploadStore
from auto_listing.storage.upload_event_store import UploadEventStore
from auto_listing.services.file_draft_service import apply_editable_draft_document
from auto_listing.services.task_cleanup_service import TaskCleanupService
from auto_listing.services.temporary_image_workspace import TemporaryImageWorkspace
from auto_listing.services.title_image_asset_service import TitleImageAssetService
from auto_listing.web.server import create_app


MAX_WORKFLOW_TIMEOUT_SECONDS = 3600.0


def _workflow_timeout_seconds(value: str) -> float:
    """将 CLI 等待时间转换为不超过一小时的正秒数。"""
    seconds = float(value)
    if not 0 < seconds <= MAX_WORKFLOW_TIMEOUT_SECONDS:
        raise argparse.ArgumentTypeError("--timeout 必须大于 0 且不超过 3600 秒")
    return seconds


def build_parser() -> argparse.ArgumentParser:
    """创建包含服务、任务创建和状态查询命令的参数解析器。"""
    parser = argparse.ArgumentParser(description="1688 商品自动上架准备工具")
    subparsers = parser.add_subparsers(dest="command", required=True)

    serve_parser = subparsers.add_parser("serve", help="启动本地审核服务")
    serve_parser.add_argument("--host", default=None, help="服务监听地址")
    serve_parser.add_argument("--port", type=int, default=None, help="服务监听端口")

    create_parser = subparsers.add_parser("create", help="创建空任务")
    create_parser.add_argument("--job", required=True, help="任务标识")

    status_parser = subparsers.add_parser("status", help="查询任务状态")
    status_parser.add_argument("--job", required=True, help="任务标识")

    run_parser = subparsers.add_parser("run", help="从 YAML 单次交互准备并审核任务")
    run_parser.add_argument("--input", required=True, type=Path, help="任务 YAML 路径")
    run_parser.add_argument(
        "--poll-interval",
        type=float,
        default=3.0,
        help="异步状态查询间隔秒数",
    )

    continue_parser = subparsers.add_parser("continue", help="读取并校验人工填写的商品 YAML")
    continue_parser.add_argument("--job", required=True, help="任务标识")

    payload_parser = subparsers.add_parser("prepare-payload", help="上传相册图片并生成待发布参数")
    payload_parser.add_argument("--job", required=True, help="任务标识")

    publish_parser = subparsers.add_parser("publish", help="经人工确认后正式发布 1688 商品")
    publish_parser.add_argument("--job", required=True, help="任务标识")
    run_parser.add_argument(
        "--timeout",
        type=_workflow_timeout_seconds,
        default=MAX_WORKFLOW_TIMEOUT_SECONDS,
        help="单次等待异步工作流的最长秒数（最大 3600 秒）",
    )

    return parser


def _create_store(settings: Settings) -> JobStore:
    """根据已校验配置创建任务存储实例。"""
    return JobStore(settings.resolved_output_dir)


def create_empty_job(settings: Settings, job_id: str) -> JobRecord:
    """创建仅包含基础状态的空任务并返回持久化记录。"""
    return _create_store(settings).create(job_id)


def show_status(settings: Settings, job_id: str) -> JobRecord:
    """读取指定任务的当前状态记录。"""
    return _create_store(settings).load(job_id)


def continue_file_job(settings: Settings, job_id: str) -> ProductDraft:
    """读取 product_draft.yaml 并原子回写内部草稿，供后续发布准备使用。"""
    artifact_store = ArtifactStore(settings.resolved_output_dir)
    draft_store = DraftStore(settings.resolved_output_dir)
    draft = draft_store.load(job_id)
    document = artifact_store.read_yaml(job_id, "product_draft.yaml")
    updated = apply_editable_draft_document(draft, document)
    saved = draft_store.save(updated, expected_revision=draft.revision)
    workflow = DraftWorkflow(_create_store(settings), draft_store, artifact_store)
    confirmed = workflow.approve(job_id, saved.revision)
    artifact_store.write_json(job_id, "product_draft.validation.json", [])
    return confirmed


def prepare_file_payload(settings: Settings, job_id: str) -> object:
    """使用已确认内部草稿上传相册图片并生成待发布参数文件。"""
    job_store = _create_store(settings)
    http_client = httpx.Client()
    try:
        draft_workflow = DraftWorkflow(
            job_store,
            DraftStore(settings.resolved_output_dir),
            ArtifactStore(settings.resolved_output_dir),
        )
        payload_workflow = build_payload_workflow(settings, job_store, draft_workflow, http_client)
        if payload_workflow is None:
            raise ExternalConfigurationError(
                "准备发布参数需要完整的 1688 App Key、App Secret 和 Access Token"
            )
        return payload_workflow.prepare(job_id)
    finally:
        http_client.close()


def publish_job(settings: Settings, job_id: str, confirmation: str) -> dict[str, object]:
    """使用当前授权账号提交已准备好的最终商品发布参数。"""
    app_key = _secret_value(settings.alibaba_app_key)
    app_secret = _secret_value(settings.alibaba_app_secret)
    access_token = _secret_value(settings.alibaba_access_token)
    if not all((app_key, app_secret, access_token)):
        raise ExternalConfigurationError(
            "正式发布需要完整的 1688 App Key、App Secret 和 Access Token"
        )
    http_client = httpx.Client()
    try:
        store = _create_store(settings)
        client = Alibaba1688Client(app_key, app_secret, access_token, http_client)
        return PublishWorkflow(
            store,
            DraftStore(settings.resolved_output_dir),
            ArtifactStore(settings.resolved_output_dir),
            client,
        ).publish(job_id, confirmation)
    finally:
        http_client.close()


def build_category_workflow(
    settings: Settings,
    job_store: JobStore,
    http_client: httpx.Client,
) -> CategoryWorkflow | None:
    """在 1688 凭证齐全时装配真实类目工作流，否则保持只读模式。"""
    secret_fields = (
        settings.alibaba_app_key,
        settings.alibaba_app_secret,
        settings.alibaba_access_token,
    )
    secret_values = [
        secret.get_secret_value().strip() if secret is not None else "" for secret in secret_fields
    ]
    if not any(secret_values):
        return None
    if not all(secret_values):
        raise ExternalConfigurationError(
            "启用 1688 类目接口需要同时配置 App Key、App Secret 和 Access Token"
        )

    client = Alibaba1688Client(
        app_key=secret_values[0],
        app_secret=secret_values[1],
        access_token=secret_values[2],
        http_client=http_client,
    )
    return CategoryWorkflow(
        job_store,
        ArtifactStore(settings.resolved_output_dir),
        CategoryService(client),
    )


def build_jushuitan_client(
    settings: Settings,
    http_client: httpx.Client,
) -> JushuitanClient | None:
    """在聚水潭凭证齐全时装配 SKU 查询客户端，未配置则保持可用的本地服务。"""
    secret_fields = (
        settings.jushuitan_app_key,
        settings.jushuitan_app_secret,
        settings.jushuitan_access_token,
    )
    secret_values = [
        secret.get_secret_value().strip() if secret is not None else "" for secret in secret_fields
    ]
    if not any(secret_values):
        return None
    if not all(secret_values):
        raise ExternalConfigurationError(
            "启用聚水潭 SKU 查询需要同时配置 App Key、App Secret 和 Access Token"
        )
    return JushuitanClient(
        app_key=secret_values[0],
        app_secret=secret_values[1],
        access_token=secret_values[2],
        http_client=http_client,
        base_url=settings.jushuitan_base_url,
    )


def _secret_value(secret: SecretStr | None) -> str:
    """安全读取可选 SecretStr 的文本值，未配置时返回空字符串。"""
    if secret is None:
        return ""
    return str(secret.get_secret_value()).strip()


def build_ai_workflow(
    settings: Settings,
    job_store: JobStore,
    http_client: httpx.Client,
) -> AiWorkflow | None:
    """按平台独立校验配置并装配百炼、Coze 异步工作流。"""
    bailian_api_key = _secret_value(settings.bailian_api_key)
    bailian_app_id = _secret_value(settings.bailian_app_id)
    coze_token = _secret_value(settings.coze_access_token)
    coze_workflow_id = _secret_value(settings.coze_workflow_id)

    bailian_values = (bailian_api_key, bailian_app_id)
    coze_values = (coze_token, coze_workflow_id)
    if any(bailian_values) and not all(bailian_values):
        raise ExternalConfigurationError("启用百炼标题工作流需要同时配置 API Key 和应用 ID")
    if any(coze_values) and not all(coze_values):
        raise ExternalConfigurationError(
            "启用 Coze 图片工作流需要同时配置 Access Token 和工作流 ID"
        )
    if not any(bailian_values) and not any(coze_values):
        return None

    bailian_client = None
    if all(bailian_values):
        bailian_client = BailianAsyncClient(
            bailian_api_key,
            bailian_app_id,
            http_client,
        )
    coze_client = None
    if all(coze_values):
        coze_client = CozeAsyncClient(
            coze_token,
            base_url=settings.coze_base_url,
            bot_id=settings.coze_bot_id,
            app_id=settings.coze_app_id,
        )
    return AiWorkflow(
        job_store,
        ArtifactStore(settings.resolved_output_dir),
        bailian_client=bailian_client,
        coze_client=coze_client,
        bailian_prompt=settings.bailian_prompt,
        coze_workflow_id=coze_workflow_id,
    )


def build_payload_workflow(
    settings: Settings,
    job_store: JobStore,
    draft_workflow: DraftWorkflow,
    http_client: httpx.Client,
) -> PayloadWorkflow | None:
    """在 1688 凭证齐全时装配相册上传和本地 Payload 编排器。"""
    app_key = _secret_value(settings.alibaba_app_key)
    app_secret = _secret_value(settings.alibaba_app_secret)
    access_token = _secret_value(settings.alibaba_access_token)
    if not any((app_key, app_secret, access_token)):
        return None
    if not all((app_key, app_secret, access_token)):
        raise ExternalConfigurationError(
            "启用相册上传需要同时配置 App Key、App Secret 和 Access Token"
        )
    return PayloadWorkflow(
        job_store,
        draft_workflow,
        ArtifactStore(settings.resolved_output_dir),
        UploadStore(settings.resolved_output_dir),
        UploadEventStore(settings.resolved_output_dir),
        AlibabaListingMapper(),
        lambda: TemporaryImageWorkspace(http_client),
        Alibaba1688Client(app_key, app_secret, access_token, http_client),
        http_client,
        settings.alibaba_album_name,
    )


def build_attribute_pipeline(
    settings: Settings,
    task_repository: SQLiteTaskRepository,
    http_client: httpx.Client,
) -> AttributePipelineService | None:
    """在配置 HTTP 端点时装配无人工等待的属性流水线。"""
    endpoint = settings.attribute_workflow_url.strip()
    if not endpoint:
        return None
    gateway = HttpAttributeWorkflowGateway(
        endpoint,
        http_client,
        api_key=_secret_value(settings.attribute_workflow_api_key) or None,
    )
    return AttributePipelineService(
        task_repository,
        DraftStore(settings.resolved_output_dir),
        ArtifactStore(settings.resolved_output_dir),
        gateway,
    )


def build_title_image_asset_service(
    settings: Settings,
    http_client: httpx.Client,
) -> TitleImageAssetService | None:
    """在 1688 凭证完整时装配百炼标题目录图片的相册准备服务。"""
    app_key = _secret_value(settings.alibaba_app_key)
    app_secret = _secret_value(settings.alibaba_app_secret)
    access_token = _secret_value(settings.alibaba_access_token)
    if not any((app_key, app_secret, access_token)):
        return None
    if not all((app_key, app_secret, access_token)):
        raise ExternalConfigurationError(
            "百炼目录图片需要同时配置 1688 App Key、App Secret 和 Access Token"
        )
    return TitleImageAssetService(
        ArtifactStore(settings.resolved_output_dir),
        Alibaba1688Client(app_key, app_secret, access_token, http_client),
        settings.alibaba_album_name,
    )


def run_yaml_job(
    settings: Settings,
    input_path: Path,
    poll_interval_seconds: float,
    timeout_seconds: float,
) -> str:
    """装配现有工作流并执行一次 YAML 终端交互准备。"""
    value = load_job_input(input_path)
    job_store = _create_store(settings)
    artifact_store = ArtifactStore(settings.resolved_output_dir)
    http_client = httpx.Client()
    try:
        category_workflow = build_category_workflow(
            settings,
            job_store,
            http_client,
        )
        ai_workflow = build_ai_workflow(settings, job_store, http_client)
        title_image_assets = build_title_image_asset_service(settings, http_client)
        draft_workflow = DraftWorkflow(
            job_store,
            DraftStore(settings.resolved_output_dir),
            artifact_store,
        )
        runner = YamlJobRunner(
            job_store,
            artifact_store,
            category_workflow=category_workflow,
            ai_workflow=ai_workflow,
            draft_workflow=draft_workflow,
            title_image_assets=title_image_assets,
            poll_interval_seconds=poll_interval_seconds,
            timeout_seconds=timeout_seconds,
            http_client=http_client,
        )
        return runner.prepare(value)
    finally:
        http_client.close()


def run_server(settings: Settings, host: str | None, port: int | None) -> None:
    """使用配置或命令行覆盖值启动本地审核服务。"""
    api_key = _secret_value(settings.api_key)
    if not api_key:
        raise ExternalConfigurationError("启动审核服务需要设置 AUTO_LISTING_API_KEY")
    job_store = _create_store(settings)
    http_client = httpx.Client()
    try:
        category_workflow = build_category_workflow(
            settings,
            job_store,
            http_client,
        )
        jushuitan_client = build_jushuitan_client(settings, http_client)
        ai_workflow = build_ai_workflow(settings, job_store, http_client)
        draft_workflow = DraftWorkflow(
            job_store,
            DraftStore(settings.resolved_output_dir),
            ArtifactStore(settings.resolved_output_dir),
        )
        payload_workflow = build_payload_workflow(
            settings,
            job_store,
            draft_workflow,
            http_client,
        )
        task_repository = SQLiteTaskRepository(
            settings.resolved_task_database,
            retention_policy=TaskRetentionPolicy(
                active_ttl=timedelta(days=settings.task_active_retention_days),
                published_ttl=timedelta(days=settings.task_published_retention_days),
                rejected_ttl=timedelta(days=settings.task_rejected_retention_days),
            ),
        )
        task_cleanup_service = TaskCleanupService(
            task_repository,
            ArtifactStore(settings.resolved_output_dir),
        )
        attribute_pipeline_service = build_attribute_pipeline(
            settings,
            task_repository,
            http_client,
        )
        app = create_app(
            job_store,
            category_workflow=category_workflow,
            ai_workflow=ai_workflow,
            draft_workflow=draft_workflow,
            payload_workflow=payload_workflow,
            workflow_category_service=(
                category_workflow.category_service if category_workflow is not None else None
            ),
            workflow_jushuitan_sku_service=jushuitan_client,
            workflow_logistics_service=(
                category_workflow.category_service.gateway
                if category_workflow is not None
                else None
            ),
            task_repository=task_repository,
            task_cleanup_service=task_cleanup_service,
            attribute_pipeline_service=attribute_pipeline_service,
            api_key=api_key,
            max_request_body_bytes=settings.max_request_body_bytes,
        )
        uvicorn.run(
            app,
            host=host or settings.host,
            port=port or settings.port,
        )
    finally:
        # 服务停止后关闭连接池，避免开发时反复启动留下未释放套接字。
        http_client.close()


def main(
    argv: Sequence[str] | None = None,
    settings: Settings | None = None,
) -> int:
    """解析命令并执行服务启动、任务创建或状态查询。"""
    parser = build_parser()
    args = parser.parse_args(argv)
    active_settings = settings or Settings()

    try:
        if args.command == "serve":
            run_server(active_settings, host=args.host, port=args.port)
            return 0
        if args.command == "run":
            job_id = run_yaml_job(
                active_settings,
                args.input,
                args.poll_interval,
                args.timeout,
            )
            print(
                "已生成可编辑草稿："
                f"{active_settings.resolved_output_dir / job_id / 'product_draft.yaml'}"
            )
            input("请填写并保存 product_draft.yaml，完成后按 Enter 继续校验和上传相册图片...")
            continue_file_job(active_settings, job_id)
            print("草稿校验通过，开始逐张上传 1688 相册图片...")
            prepare_file_payload(active_settings, job_id)
            print(
                f"发布参数已生成：{active_settings.resolved_output_dir / job_id / 'publish_payload.json'}"
            )
            print(f"下一步发布命令：python -m auto_listing.app publish --job {job_id}")
            return 0
        if args.command == "continue":
            saved = continue_file_job(active_settings, args.job)
            print(f"已读取并保存 product_draft.yaml，revision={saved.revision}")
            return 0
        if args.command == "prepare-payload":
            prepare_file_payload(active_settings, args.job)
            print(f"发布参数已生成：output/{args.job}/publish_payload.json")
            return 0
        if args.command == "publish":
            confirmation = input(f"即将向授权 1688 店铺发布商品。输入 PUBLISH-{args.job} 确认：")
            result = publish_job(active_settings, args.job, confirmation)
            print(f"发布成功：itemId={result['item_id']}，链接={result['product_url']}")
            return 0
        if args.command == "create":
            record = create_empty_job(active_settings, args.job)
        else:
            record = show_status(active_settings, args.job)
        print(record.model_dump_json(indent=2))
        return 0
    except AutoListingError as exc:
        print(f"操作失败：{exc}", file=sys.stderr)
        cause = exc.__cause__
        if cause is not None and str(cause) != str(exc):
            print(f"根本原因：{cause}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
