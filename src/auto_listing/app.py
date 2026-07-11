"""提供项目命令行解析和本地服务启动入口。"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

import httpx
import uvicorn

from auto_listing.adapters.alibaba1688_client import Alibaba1688Client
from auto_listing.adapters.bailian_client import BailianAsyncClient
from auto_listing.adapters.coze_client import CozeAsyncClient
from auto_listing.config import Settings
from auto_listing.domain.errors import AutoListingError, ExternalConfigurationError
from auto_listing.domain.job_input import load_job_input
from auto_listing.domain.models import JobRecord
from auto_listing.orchestration.category_workflow import CategoryWorkflow
from auto_listing.orchestration.ai_workflow import AiWorkflow
from auto_listing.orchestration.draft_workflow import DraftWorkflow
from auto_listing.orchestration.payload_workflow import PayloadWorkflow
from auto_listing.orchestration.yaml_job_runner import YamlJobRunner
from auto_listing.services.category_service import CategoryService
from auto_listing.storage.artifact_store import ArtifactStore
from auto_listing.storage.job_store import JobStore
from auto_listing.storage.draft_store import DraftStore
from auto_listing.storage.upload_store import UploadStore
from auto_listing.web.server import create_app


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
    run_parser.add_argument(
        "--timeout",
        type=float,
        default=600.0,
        help="单次等待异步工作流的最长秒数",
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
        secret.get_secret_value().strip() if secret is not None else ""
        for secret in secret_fields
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


def _secret_value(secret: object) -> str:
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
        raise ExternalConfigurationError(
            "启用百炼标题工作流需要同时配置 API Key 和应用 ID"
        )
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
        Alibaba1688Client(app_key, app_secret, access_token, http_client),
        http_client,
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
            poll_interval_seconds=poll_interval_seconds,
            timeout_seconds=timeout_seconds,
        )
        return runner.prepare(value)
    finally:
        http_client.close()


def run_server(settings: Settings, host: str | None, port: int | None) -> None:
    """使用配置或命令行覆盖值启动本地审核服务。"""
    job_store = _create_store(settings)
    http_client = httpx.Client()
    try:
        category_workflow = build_category_workflow(
            settings,
            job_store,
            http_client,
        )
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
        app = create_app(
            job_store,
            category_workflow=category_workflow,
            ai_workflow=ai_workflow,
            draft_workflow=draft_workflow,
            payload_workflow=payload_workflow,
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
                "审核页面："
                f"http://{active_settings.host}:{active_settings.port}/jobs/{job_id}"
            )
            run_server(active_settings, host=None, port=None)
            return 0
        if args.command == "create":
            record = create_empty_job(active_settings, args.job)
        else:
            record = show_status(active_settings, args.job)
        print(record.model_dump_json(indent=2))
        return 0
    except AutoListingError as exc:
        print(f"操作失败：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
