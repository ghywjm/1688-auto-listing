"""验证命令行入口能够解析命令并操作本地任务。"""

import json
from pathlib import Path

import httpx

from auto_listing.app import (
    build_ai_workflow,
    build_parser,
    build_category_workflow,
    create_empty_job,
    main,
    run_server,
    show_status,
)
from auto_listing.config import Settings
from auto_listing.orchestration.category_workflow import CategoryWorkflow
from auto_listing.orchestration.ai_workflow import AiWorkflow
from auto_listing.domain.errors import ExternalConfigurationError
from auto_listing.storage.job_store import JobStore
import pytest


def test_build_parser_accepts_serve_command() -> None:
    """验证命令行可以解析本地服务启动参数。"""
    args = build_parser().parse_args(
        ["serve", "--host", "127.0.0.1", "--port", "8765"]
    )

    assert args.command == "serve"
    assert args.port == 8765


def test_build_parser_accepts_status_command() -> None:
    """验证命令行可以解析任务状态查询参数。"""
    args = build_parser().parse_args(["status", "--job", "JOB-001"])

    assert args.command == "status"
    assert args.job == "JOB-001"


def test_build_parser_accepts_yaml_run_command() -> None:
    """验证单次 YAML 运行命令解析输入路径和轮询覆盖值。"""
    args = build_parser().parse_args(
        [
            "run",
            "--input",
            "inputs/job.yaml",
            "--poll-interval",
            "2",
            "--timeout",
            "30",
        ]
    )

    assert args.command == "run"
    assert args.input == Path("inputs/job.yaml")
    assert args.poll_interval == 2
    assert args.timeout == 30


def test_build_parser_uses_one_hour_timeout_by_default() -> None:
    """验证 YAML 运行命令默认最多等待一小时。"""
    args = build_parser().parse_args(["run", "--input", "inputs/job.yaml"])

    assert args.timeout == 3600.0


@pytest.mark.parametrize("value", ["0", "-1", "3600.1"])
def test_build_parser_rejects_timeout_outside_one_hour(value: str) -> None:
    """验证 YAML 运行命令拒绝非正数和超过一小时的等待时间。"""
    with pytest.raises(SystemExit):
        build_parser().parse_args(
            ["run", "--input", "inputs/job.yaml", "--timeout", value]
        )


def test_create_empty_job_and_show_status(tmp_path: Path) -> None:
    """验证命令处理函数能够创建并重新读取本地任务。"""
    settings = Settings(
        project_root=tmp_path,
        output_dir=Path("output"),
        _env_file=None,
    )

    created = create_empty_job(settings, "JOB-001")
    loaded = show_status(settings, "JOB-001")

    assert created.job_id == "JOB-001"
    assert loaded == created


def test_main_create_and_status_print_json(tmp_path: Path, capsys: object) -> None:
    """验证 CLI 创建和查询命令都输出可读取的任务 JSON。"""
    settings = Settings(
        project_root=tmp_path,
        output_dir=Path("output"),
        _env_file=None,
    )

    assert main(["create", "--job", "JOB-001"], settings=settings) == 0
    created_output = json.loads(capsys.readouterr().out)  # type: ignore[attr-defined]
    assert created_output["job_id"] == "JOB-001"

    assert main(["status", "--job", "JOB-001"], settings=settings) == 0
    status_output = json.loads(capsys.readouterr().out)  # type: ignore[attr-defined]
    assert status_output["state"] == "CREATED"


def test_main_run_prepares_yaml_job_and_prints_file_continue_instruction(
    tmp_path: Path, monkeypatch: object, capsys: object
) -> None:
    """验证 run 命令生成可编辑文件并结束，不再自动启动网页服务。"""
    settings = Settings(project_root=tmp_path, _env_file=None)
    calls: list[tuple[object, ...]] = []

    def fake_run_yaml_job(
        active_settings: Settings,
        input_path: Path,
        poll_interval_seconds: float,
        timeout_seconds: float,
    ) -> str:
        """记录 YAML 运行参数并返回可审核任务 ID。"""
        calls.append(
            (
                "prepare",
                active_settings,
                input_path,
                poll_interval_seconds,
                timeout_seconds,
            )
        )
        return "TEST-001"

    def fake_run_server(
        active_settings: Settings, host: str | None, port: int | None
    ) -> None:
        """记录服务启动顺序而不监听端口。"""
        calls.append(("serve", active_settings, host, port))

    def fake_continue(active_settings: Settings, job_id: str) -> object:
        """记录文件草稿校验动作并避免依赖真实任务文件。"""
        calls.append(("continue", active_settings, job_id))
        return object()

    def fake_prepare(active_settings: Settings, job_id: str) -> object:
        """记录相册参数准备动作并避免调用外部接口。"""
        calls.append(("prepare_payload", active_settings, job_id))
        return object()

    monkeypatch.setattr(  # type: ignore[attr-defined]
        "auto_listing.app.run_yaml_job", fake_run_yaml_job, raising=False
    )
    monkeypatch.setattr("auto_listing.app.run_server", fake_run_server)  # type: ignore[attr-defined]
    monkeypatch.setattr("auto_listing.app.continue_file_job", fake_continue)  # type: ignore[attr-defined]
    monkeypatch.setattr("auto_listing.app.prepare_file_payload", fake_prepare)  # type: ignore[attr-defined]
    monkeypatch.setattr("builtins.input", lambda _: "")  # type: ignore[attr-defined]

    result = main(
        [
            "run",
            "--input",
            "inputs/job.yaml",
            "--poll-interval",
            "2",
            "--timeout",
            "30",
        ],
        settings=settings,
    )

    assert result == 0
    assert calls[0][0] == "prepare"
    assert calls[0][2] == Path("inputs/job.yaml")
    assert [call[0] for call in calls] == ["prepare", "continue", "prepare_payload"]
    output = capsys.readouterr().out  # type: ignore[attr-defined]
    assert "product_draft.yaml" in output
    assert "下一步发布命令" in output


def test_run_server_uses_settings_defaults(tmp_path: Path, monkeypatch: object) -> None:
    """验证服务命令在未覆盖参数时使用安全的回环地址和配置端口。"""
    settings = Settings(
        project_root=tmp_path,
        AUTO_LISTING_API_KEY="test-api-key",
        _env_file=None,
    )
    captured: dict[str, object] = {}

    def fake_run(app: object, host: str, port: int) -> None:
        """记录测试中的服务启动参数而不真正阻塞监听。"""
        captured.update({"app": app, "host": host, "port": port})

    monkeypatch.setattr("auto_listing.app.uvicorn.run", fake_run)  # type: ignore[attr-defined]

    run_server(settings, host=None, port=None)

    assert captured["host"] == "127.0.0.1"
    assert captured["port"] == 4060
    assert captured["app"].state.draft_workflow is not None


def test_run_server_reuses_alibaba_client_for_logistics_routes(
    tmp_path: Path,
    monkeypatch: object,
) -> None:
    """4060物流路由必须复用类目服务已经装配的1688客户端。"""
    settings = Settings(
        project_root=tmp_path,
        AUTO_LISTING_API_KEY="test-api-key",
        ALIBABA_APP_KEY="app-key",
        ALIBABA_APP_SECRET="app-secret",
        ALIBABA_ACCESS_TOKEN="token",
        _env_file=None,
    )
    captured: dict[str, object] = {}

    def fake_run(app: object, host: str, port: int) -> None:
        """捕获应用而不启动真实监听。"""
        captured["app"] = app

    monkeypatch.setattr("auto_listing.app.uvicorn.run", fake_run)  # type: ignore[attr-defined]

    run_server(settings, host=None, port=None)

    app = captured["app"]
    assert app.state.workflow_logistics_service is (  # type: ignore[attr-defined]
        app.state.workflow_category_service.gateway  # type: ignore[attr-defined]
    )


def test_run_server_rejects_missing_api_key(tmp_path: Path) -> None:
    """避免因误启动而暴露未鉴权的 4060 服务。"""
    settings = Settings(project_root=tmp_path, _env_file=None)

    with pytest.raises(ExternalConfigurationError, match="AUTO_LISTING_API_KEY"):
        run_server(settings, host=None, port=None)


def test_build_category_workflow_is_disabled_without_credentials(tmp_path: Path) -> None:
    """验证未配置 1688 凭证时本地只读服务仍可启动。"""
    settings = Settings(project_root=tmp_path, _env_file=None)
    store = JobStore(tmp_path / "output")

    workflow = build_category_workflow(settings, store, httpx.Client())

    assert workflow is None


def test_build_category_workflow_uses_complete_credentials(tmp_path: Path) -> None:
    """验证三项 1688 凭证齐全时会装配真实类目任务编排。"""
    settings = Settings(
        project_root=tmp_path,
        ALIBABA_APP_KEY="app-key",
        ALIBABA_APP_SECRET="app-secret",
        ALIBABA_ACCESS_TOKEN="token",
        _env_file=None,
    )
    store = JobStore(tmp_path / "output")

    workflow = build_category_workflow(settings, store, httpx.Client())

    assert isinstance(workflow, CategoryWorkflow)


def test_build_ai_workflow_is_disabled_without_credentials(tmp_path: Path) -> None:
    """验证没有配置任一 AI 平台时不装配写工作流。"""
    settings = Settings(project_root=tmp_path, _env_file=None)
    store = JobStore(tmp_path / "output")

    workflow = build_ai_workflow(settings, store, httpx.Client())

    assert workflow is None


def test_build_ai_workflow_enables_bailian_independently(tmp_path: Path) -> None:
    """验证百炼凭证齐全时可独立启用标题分支。"""
    settings = Settings(
        project_root=tmp_path,
        BAILIAN_API_KEY="api-key",
        BAILIAN_APP_ID="app-id",
        _env_file=None,
    )
    store = JobStore(tmp_path / "output")

    workflow = build_ai_workflow(settings, store, httpx.Client())

    assert isinstance(workflow, AiWorkflow)
    assert workflow.bailian_client is not None
    assert workflow.coze_client is None


def test_build_ai_workflow_rejects_partial_platform_config(tmp_path: Path) -> None:
    """验证单个平台只配置部分必需字段时明确阻止启动。"""
    settings = Settings(
        project_root=tmp_path,
        COZE_ACCESS_TOKEN="token",
        _env_file=None,
    )
    store = JobStore(tmp_path / "output")

    with pytest.raises(ExternalConfigurationError, match="Coze"):
        build_ai_workflow(settings, store, httpx.Client())
