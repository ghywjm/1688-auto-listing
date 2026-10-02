"""Agent Session、消息、素材、事件和任务提交 API。"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import (
    APIRouter,
    File,
    Form,
    HTTPException,
    Request,
    Response,
    UploadFile,
    status,
)
from pydantic import BaseModel, Field

from auto_listing.application.ports import AgentSessionRepository, SessionAssetRepository
from auto_listing.domain.agent_session import (
    AgentEvent,
    AgentMessage,
    AgentSession,
    AgentSessionStatus,
    ListingAction,
    ListingGoal,
    PendingInteraction,
    PendingInteractionStatus,
    PendingInteractionType,
    ProductContext,
    PublishPolicy,
)
from auto_listing.domain.errors import InvalidStateTransitionError, WorkflowInputError
from auto_listing.domain.agent_run import AgentRun, AgentRunStatus
from auto_listing.domain.session_asset import SessionAsset
from auto_listing.domain.task_input import InputSlot
from auto_listing.services.task_commit_service import TaskCommitService
from auto_listing.services.agent_run_scheduler import AgentRunAlreadyActiveError
from auto_listing.services.agent_session_command_service import (
    AgentSessionCommandError,
    AgentSessionCommandService,
    CommandResult,
)
from auto_listing.services.session_assistant_service import SessionAssistantService
from auto_listing.domain.assistant import AssistantAction, AssistantTurnResult
from auto_listing.services.workflow_execution_budget import WorkflowExecutionBudget
from auto_listing.storage.artifact_store import ArtifactStore

router = APIRouter(prefix="/api/v2/agent", tags=["agent"])


class CreateSessionRequest(BaseModel):
    """创建 Agent Session 的初始目标和已知商品事实。"""

    session_id: str | None = None
    action: ListingAction = ListingAction.CREATE_LISTING
    instruction: str = ""
    publish_policy: PublishPolicy = PublishPolicy.CONFIRM_BEFORE_PUBLISH
    product_name: str | None = None
    product_code: str | None = None
    sku_colors: list[str] = Field(default_factory=list)
    category_id: int | None = None
    category_intent: str = ""
    pricing_intent: str = "specification"


class CreateSessionResponse(BaseModel):
    """说明 CreateSessionResponse 的职责。"""
    session_id: str
    status: AgentSessionStatus
    created_at: datetime


class SendMessageRequest(BaseModel):
    """说明 SendMessageRequest 的职责。"""
    content: str = Field(min_length=1)
    role: str = Field(default="user", pattern=r"^(user|assistant|system)$")


class SendMessageResponse(BaseModel):
    """说明 SendMessageResponse 的职责。"""
    session_id: str
    message_id: str
    status: AgentSessionStatus


class AssistantTurnRequest(BaseModel):
    """创建页助手的一轮用户消息。"""

    content: str = Field(min_length=1, max_length=4000)


class GetSessionResponse(BaseModel):
    """说明 GetSessionResponse 的职责。"""
    session_id: str
    status: AgentSessionStatus
    revision: int
    goal: dict[str, Any] | None
    product_context: dict[str, Any]
    active_task_id: str | None
    album_name: str | None = None
    created_at: datetime
    updated_at: datetime


class UpdateSessionDraftRequest(BaseModel):
    """使用 Session revision 更新创建页可编辑草稿。"""

    revision: int = Field(ge=0)
    product_name: str | None = None
    product_code: str | None = None
    category_intent: str | None = None
    category_id: int | None = None
    sku_colors: list[str] | None = None
    pricing_intent: str | None = None
    publish_policy: PublishPolicy | None = None
    album_name: str | None = None
    instruction: str | None = None


class CommitSessionRequest(BaseModel):
    """说明 CommitSessionRequest 的职责。"""
    task_id: str | None = None
    album_name: str | None = None


class CommitSessionResponse(BaseModel):
    """说明 CommitSessionResponse 的职责。"""
    session_id: str
    task_id: str
    intent_id: str
    committed_at: datetime


class StartAgentRunRequest(BaseModel):
    """启动一次已提交 Session 的主 Agent 运行。"""

    user_instruction: str = ""


class StartAgentRunResponse(BaseModel):
    """返回后台运行标识和初始排队状态。"""

    run_id: str
    status: AgentRunStatus


CapabilityName = Literal["title", "attributes", "images"]


class CapabilityStateResponse(BaseModel):
    """返回单个能力的技术状态、业务状态和可执行动作。"""

    name: CapabilityName
    label: str
    technical_status: str
    business_status: str
    remote_id: str | None = None
    attempts_used: int = 0
    max_attempts: int = 3
    remaining_attempts: int = 3
    last_error: str | None = None
    detail: str | None = None
    available_actions: list[Literal["refresh", "retry", "resume", "view"]] = Field(
        default_factory=list
    )


class CapabilityStatesResponse(BaseModel):
    """工作台和对话流共用的能力状态聚合。"""

    session_id: str
    task_id: str | None
    capabilities: list[CapabilityStateResponse]
    source_run_id: str | None = None


class CapabilityActionResponse(BaseModel):
    """能力级操作返回的下一步 Agent Run。"""

    capability: CapabilityName
    action: Literal["refresh", "retry", "resume"]
    status: str
    run_id: str | None = None
    detail: str | None = None


class ResolveInteractionRequest(BaseModel):
    """解析 Browser 人工操作或发布确认。"""

    peer_task_id: str | None = Field(default=None, min_length=1)
    confirmed: bool | None = None


class CapabilityActionRequest(BaseModel):
    """能力级恢复请求；不携带外部任务输入，避免重复提交。"""

    peer_task_id: str | None = Field(default=None, min_length=1)


def _dependency(request: Request, name: str):
    """执行 _dependency 对应的处理逻辑。"""
    value = getattr(request.app.state, name, None)
    if value is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Agent dependency is unavailable: {name}",
        )
    return value


def get_session_repository(request: Request) -> AgentSessionRepository:
    """执行 get_session_repository 对应的处理逻辑。"""
    return _dependency(request, "agent_session_repository")


def get_asset_store(request: Request) -> SessionAssetRepository:
    """执行 get_asset_store 对应的处理逻辑。"""
    return _dependency(request, "session_asset_store")


def get_task_commit_service(request: Request) -> TaskCommitService:
    """执行 get_task_commit_service 对应的处理逻辑。"""
    return _dependency(request, "task_commit_service")


def get_agent_run_scheduler(request: Request):
    """获取应用装配的 AgentRunScheduler。"""
    return _dependency(request, "agent_run_scheduler")


def get_agent_session_command_service(request: Request) -> AgentSessionCommandService:
    """获取页面按钮与助手共用的 Session 命令服务。"""
    return _dependency(request, "agent_session_command_service")


def get_session_assistant_service(request: Request) -> SessionAssistantService:
    """获取正式装配的 Session AI 助手。"""
    return _dependency(request, "session_assistant_service")


def _load_session_action(
    repository: AgentSessionRepository,
    session_id: str,
    action_id: str,
) -> AssistantAction:
    """读取动作并隐藏其他 Session 的动作存在性。"""
    try:
        action = repository.load_assistant_action(action_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="助手动作不存在") from exc
    if action.session_id != session_id:
        raise HTTPException(status_code=404, detail="助手动作不存在")
    return action


def _load_session(repository: AgentSessionRepository, session_id: str) -> AgentSession:
    """执行 _load_session 对应的处理逻辑。"""
    try:
        return repository.load(session_id)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Session {session_id} not found",
        ) from exc


def _session_response(session: AgentSession) -> GetSessionResponse:
    """把 Session 转换为创建页与助手共用的公开响应。"""
    album_name = session.metadata.get("album_name")
    return GetSessionResponse(
        session_id=session.session_id,
        status=session.status,
        revision=session.revision,
        goal=session.goal.model_dump(mode="json") if session.goal else None,
        product_context=session.product_context.model_dump(mode="json"),
        active_task_id=session.active_task_id,
        album_name=str(album_name) if album_name else None,
        created_at=session.created_at,
        updated_at=session.updated_at,
    )


def _clean_text(value: str | None) -> str | None:
    """去除表单文本首尾空白，并把空字符串规范为 None。"""
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def _capability_artifacts(request: Request, task_id: str) -> ArtifactStore | None:
    """返回能力状态读取所需的产物仓储；未装配输出目录时保持降级。"""
    settings = getattr(request.app.state, "settings", None)
    output_dir = getattr(settings, "resolved_output_dir", None)
    if output_dir is None:
        return None
    return ArtifactStore(Path(output_dir))


def _read_artifact(store: ArtifactStore | None, task_id: str, path: str) -> object | None:
    """只读读取可选产物，损坏产物由能力状态明确暴露。"""
    if store is None or not store.exists(task_id, path):
        return None
    try:
        return store.read_json(task_id, path)
    except (OSError, ValueError, TypeError):
        return None


def _capability_states(
    request: Request,
    session: AgentSession,
    run_id: str | None = None,
) -> CapabilityStatesResponse:
    """从任务账本、能力产物和 Agent Run 聚合单一能力事实。"""
    task_id = session.active_task_id
    store = _capability_artifacts(request, task_id) if task_id else None
    budget = WorkflowExecutionBudget(store) if store is not None else None
    run = None
    if run_id:
        run = get_agent_run_scheduler(request).session_repo.load_agent_run(run_id)

    labels: dict[CapabilityName, str] = {
        "title": "标题生成",
        "attributes": "同行属性",
        "images": "图片处理",
    }
    states: list[CapabilityStateResponse] = []
    result_map = (run.result if run and isinstance(run.result, dict) else {}) or {}
    for name, label in labels.items():
        ledger = budget.load(task_id, name) if budget is not None and task_id else None
        latest = ledger.attempts[-1] if ledger and ledger.attempts else None
        technical = latest.status if latest else "NOT_STARTED"
        business = "PENDING" if technical in {"NOT_STARTED", "SUBMISSION_STARTED", "QUEUED", "RUNNING", "WAITING_USER"} else "UNKNOWN"
        remote_id = latest.remote_id if latest else None
        last_error = latest.error_message if latest else None
        detail = None

        result_key = {"title": "title_result", "attributes": "attribute_result", "images": "image_result"}[name]
        result = result_map.get(result_key)
        # 标题和属性是主 Agent 内部的代码化能力，没有旧远端执行账本。
        # 主 Run 尚未写入分支结果时，至少把运行态反映到工作台，避免显示为未开始。
        if (
            name in {"title", "attributes"}
            and latest is None
            and not isinstance(result, dict)
            and run is not None
            and run.status in {
                AgentRunStatus.PENDING,
                AgentRunStatus.RUNNING,
                AgentRunStatus.WAITING_EXTERNAL,
                AgentRunStatus.WAITING_USER,
            }
        ):
            technical = (
                "WAITING_EXTERNAL"
                if run.status is AgentRunStatus.WAITING_EXTERNAL
                else "WAITING_USER"
                if run.status is AgentRunStatus.WAITING_USER
                else "RUNNING"
            )
        if isinstance(result, dict):
            execution = str(result.get("execution_status") or "")
            if execution:
                technical = execution
            last_error = result.get("failure_reason") or result.get("error_message") or last_error
            if result.get("publishable") is True:
                business = "SUCCESS"
            elif execution in {"FAILED", "WAITING_EXTERNAL", "WAITING_USER"}:
                business = "FAILED" if execution == "FAILED" else "PENDING"

        status_path = f"{name}/status.json"
        status_artifact = _read_artifact(store, task_id, status_path) if task_id else None
        normalized_path = {
            "title": "title/normalized.json",
            "attributes": "attributes/normalized.v2.json",
            "images": "images/groups.json",
        }[name]
        normalized = _read_artifact(store, task_id, normalized_path) if task_id else None
        if isinstance(status_artifact, dict):
            technical = str(status_artifact.get("status") or technical)
            remote_id = status_artifact.get("remote_id") or remote_id
            last_error = status_artifact.get("error_message") or last_error
        if (
            technical == "COMPLETED"
            and normalized is None
            and not (isinstance(result, dict) and result.get("publishable") is True)
        ):
            business = "INVALID"
            detail = "远端执行完成，但没有可用的规范化结果"
            last_error = last_error or detail
        elif normalized is not None:
            business = "SUCCESS"

        remaining = ledger.remaining_attempts if ledger else 3
        actions: list[str] = []
        if name == "images" and technical in {
            "SUBMISSION_STARTED", "QUEUED", "RUNNING", "WAITING_EXTERNAL"
        }:
            actions.append("refresh")
        if name == "images" and technical in {"FAILED", "INVALID"} and remaining > 0:
            actions.append("retry")
        if technical in {"WAITING_USER", "WAITING_EXTERNAL"}:
            actions.append("resume")
        if normalized is not None or status_artifact is not None:
            actions.append("view")
        states.append(CapabilityStateResponse(
            name=name,
            label=label,
            technical_status=technical,
            business_status=business,
            remote_id=remote_id,
            attempts_used=ledger.attempts_used if ledger else 0,
            max_attempts=ledger.max_attempts if ledger else 3,
            remaining_attempts=remaining,
            last_error=last_error,
            detail=detail,
            available_actions=actions,
        ))
    return CapabilityStatesResponse(
        session_id=session.session_id,
        task_id=task_id,
        capabilities=states,
        source_run_id=run_id,
    )


@router.post(
    "/sessions",
    response_model=CreateSessionResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_session(value: CreateSessionRequest, request: Request) -> CreateSessionResponse:
    """执行 create_session 对应的处理逻辑。"""
    repository = get_session_repository(request)
    session_id = value.session_id or f"sess_{uuid.uuid4().hex[:12]}"
    if repository.exists(session_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Session {session_id} already exists",
        )
    session = AgentSession(
        session_id=session_id,
        goal=ListingGoal(
            action=value.action,
            publish_policy=value.publish_policy,
            instruction=value.instruction,
        ),
        product_context=ProductContext(
            product_name=value.product_name,
            product_code=value.product_code,
            sku_colors=value.sku_colors,
            category_id=value.category_id,
            category_intent=value.category_intent,
            pricing_intent=value.pricing_intent,
        ),
    )
    repository.save(session)
    repository.append_event(
        session_id,
        "SESSION_CREATED",
        {"action": value.action.value},
    )
    return CreateSessionResponse(
        session_id=session.session_id,
        status=session.status,
        created_at=session.created_at,
    )


@router.get("/sessions/{session_id}", response_model=GetSessionResponse)
def get_session(session_id: str, request: Request) -> GetSessionResponse:
    """执行 get_session 对应的处理逻辑。"""
    session = _load_session(get_session_repository(request), session_id)
    return _session_response(session)


@router.patch(
    "/sessions/{session_id}/draft",
    response_model=GetSessionResponse,
)
def update_session_draft(
    session_id: str,
    value: UpdateSessionDraftRequest,
    request: Request,
) -> GetSessionResponse:
    """按 revision 更新尚未 Commit 的 Session 草稿。"""
    repository = get_session_repository(request)
    session = _load_session(repository, session_id)
    if session.active_task_id:
        raise HTTPException(status_code=409, detail="已提交 Session 不能修改草稿")
    if session.status is AgentSessionStatus.CANCELLED:
        raise HTTPException(status_code=409, detail="已取消 Session 不能修改草稿")
    if session.revision != value.revision:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Session {session_id} revision mismatch: "
                f"expected {value.revision}, got {session.revision}"
            ),
        )

    supplied = value.model_fields_set
    context_updates: dict[str, object] = {}
    for field_name in (
        "product_name",
        "product_code",
        "category_intent",
        "category_id",
        "sku_colors",
        "pricing_intent",
    ):
        if field_name not in supplied:
            continue
        field_value = getattr(value, field_name)
        if isinstance(field_value, str):
            field_value = _clean_text(field_value)
        context_updates[field_name] = field_value
    context_updates["updated_at"] = datetime.now(UTC)
    product_context = session.product_context.model_copy(update=context_updates)
    product_context = ProductContext.model_validate(product_context.model_dump())

    goal = session.goal or ListingGoal(action=ListingAction.CREATE_LISTING)
    goal_updates: dict[str, object] = {}
    if "publish_policy" in supplied and value.publish_policy is not None:
        goal_updates["publish_policy"] = value.publish_policy
    if "instruction" in supplied:
        goal_updates["instruction"] = _clean_text(value.instruction) or ""
    if goal_updates:
        goal = goal.model_copy(update=goal_updates)

    metadata = dict(session.metadata)
    if "album_name" in supplied:
        album_name = _clean_text(value.album_name)
        if album_name is None:
            metadata.pop("album_name", None)
        else:
            metadata["album_name"] = album_name

    updated = session.model_copy(
        update={
            "goal": goal,
            "product_context": product_context,
            "metadata": metadata,
            "updated_at": datetime.now(UTC),
        }
    )
    try:
        repository.save(updated)
    except InvalidStateTransitionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    saved = repository.load(session_id)
    repository.append_event(
        session_id,
        "SESSION_DRAFT_UPDATED",
        {"fields": sorted(supplied - {"revision"}), "revision": saved.revision},
    )
    return _session_response(saved)


@router.post(
    "/sessions/{session_id}/messages",
    response_model=SendMessageResponse,
)
def send_message(
    session_id: str,
    value: SendMessageRequest,
    request: Request,
) -> SendMessageResponse:
    """执行 send_message 对应的处理逻辑。"""
    repository = get_session_repository(request)
    session = _load_session(repository, session_id)
    message = AgentMessage(
        message_id=f"msg_{uuid.uuid4().hex}",
        session_id=session_id,
        role=value.role,
        content=value.content,
    )
    repository.save_message(message)
    repository.append_event(
        session_id,
        "MESSAGE_ADDED",
        {"message_id": message.message_id, "role": message.role},
    )
    return SendMessageResponse(
        session_id=session_id,
        message_id=message.message_id,
        status=session.status,
    )


@router.get(
    "/sessions/{session_id}/messages",
    response_model=list[AgentMessage],
)
def list_messages(session_id: str, request: Request) -> list[AgentMessage]:
    """稳定读取 Session 的持久化消息。"""
    repository = get_session_repository(request)
    _load_session(repository, session_id)
    return repository.list_messages(session_id)


@router.post(
    "/sessions/{session_id}/assistant/turns",
    response_model=AssistantTurnResult,
)
def assistant_turn(
    session_id: str,
    value: AssistantTurnRequest,
    request: Request,
) -> AssistantTurnResult:
    """保存一轮真实助手消息并返回事实摘要或待确认动作。"""
    repository = get_session_repository(request)
    _load_session(repository, session_id)
    try:
        return get_session_assistant_service(request).handle_turn(
            session_id, value.content
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get(
    "/sessions/{session_id}/assistant/actions",
    response_model=list[AssistantAction],
)
def list_assistant_actions(
    session_id: str,
    request: Request,
) -> list[AssistantAction]:
    """读取 Session 的持久化助手动作，用于刷新后恢复确认状态。"""
    repository = get_session_repository(request)
    _load_session(repository, session_id)
    return repository.list_assistant_actions(session_id)


@router.post(
    "/sessions/{session_id}/assistant/actions/{action_id}/confirm",
    response_model=CommandResult,
)
async def confirm_assistant_action(
    session_id: str,
    action_id: str,
    request: Request,
) -> CommandResult:
    """确认并幂等执行属于当前 Session 的助手动作。"""
    repository = get_session_repository(request)
    _load_session(repository, session_id)
    _load_session_action(repository, session_id, action_id)
    return await get_agent_session_command_service(request).confirm_assistant_action(
        action_id
    )


@router.post(
    "/sessions/{session_id}/assistant/actions/{action_id}/cancel",
    response_model=CommandResult,
)
def cancel_assistant_action(
    session_id: str,
    action_id: str,
    request: Request,
) -> CommandResult:
    """取消属于当前 Session 且尚未执行的助手动作。"""
    repository = get_session_repository(request)
    _load_session(repository, session_id)
    _load_session_action(repository, session_id, action_id)
    return get_agent_session_command_service(request).cancel_assistant_action(action_id)


@router.post(
    "/sessions/{session_id}/assets",
    response_model=SessionAsset,
    status_code=status.HTTP_201_CREATED,
)
async def add_asset(
    session_id: str,
    request: Request,
    slot: InputSlot = Form(...),
    file: UploadFile = File(...),
) -> SessionAsset:
    """执行 add_asset 对应的处理逻辑。"""
    repository = get_session_repository(request)
    _load_session(repository, session_id)
    try:
        asset = get_asset_store(request).add(
            session_id,
            slot=slot,
            filename=file.filename or "upload.bin",
            content=await file.read(),
        )
    except WorkflowInputError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    repository.append_event(
        session_id,
        "ASSET_ADDED",
        {"asset_id": asset.asset_id, "slot": asset.slot},
    )
    return asset


@router.get(
    "/sessions/{session_id}/assets",
    response_model=list[SessionAsset],
)
def list_assets(session_id: str, request: Request) -> list[SessionAsset]:
    """执行 list_assets 对应的处理逻辑。"""
    _load_session(get_session_repository(request), session_id)
    return get_asset_store(request).list(session_id)


@router.get("/sessions/{session_id}/assets/{asset_id}/content")
def read_asset_content(
    session_id: str,
    asset_id: str,
    request: Request,
) -> Response:
    """向受信任的外部自动化服务返回已校验的原始素材。"""
    _load_session(get_session_repository(request), session_id)
    store = get_asset_store(request)
    try:
        asset = store.get(session_id, asset_id)
        content = store.read(asset)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Asset {asset_id} not found",
        ) from exc
    return Response(
        content=content,
        media_type=asset.media_type,
        headers={"Content-Disposition": f'inline; filename="{asset.stored_name}"'},
    )


@router.delete(
    "/sessions/{session_id}/assets/{asset_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_asset(session_id: str, asset_id: str, request: Request) -> Response:
    """执行 delete_asset 对应的处理逻辑。"""
    repository = get_session_repository(request)
    _load_session(repository, session_id)
    if not get_asset_store(request).delete(session_id, asset_id):
        raise HTTPException(status_code=404, detail=f"Asset {asset_id} not found")
    repository.append_event(
        session_id,
        "ASSET_DELETED",
        {"asset_id": asset_id},
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/sessions/{session_id}/events",
    response_model=list[AgentEvent],
)
def list_events(
    session_id: str,
    request: Request,
    limit: int = 200,
) -> list[AgentEvent]:
    """执行 list_events 对应的处理逻辑。"""
    repository = get_session_repository(request)
    _load_session(repository, session_id)
    try:
        return repository.list_events(session_id, limit=limit)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/sessions/{session_id}/interactions", response_model=list[PendingInteraction])
def list_pending_interactions(session_id: str, request: Request) -> list[PendingInteraction]:
    """读取当前 Session 尚未处理的人工操作。"""
    repository = get_session_repository(request)
    _load_session(repository, session_id)
    return repository.get_pending_interactions(session_id)


@router.get("/sessions/{session_id}/capabilities", response_model=CapabilityStatesResponse)
def list_capabilities(
    session_id: str,
    request: Request,
    run_id: str | None = None,
) -> CapabilityStatesResponse:
    """返回工作台和对话流共用的能力状态聚合。"""
    session = _load_session(get_session_repository(request), session_id)
    return _capability_states(request, session, run_id=run_id)


@router.post(
    "/sessions/{session_id}/capabilities/{capability}/refresh",
    response_model=CapabilityActionResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def refresh_capability(
    session_id: str,
    capability: CapabilityName,
    request: Request,
) -> CapabilityActionResponse:
    """只查询已有的外部执行，不创建新的提交。"""
    try:
        result = get_agent_session_command_service(request).refresh_capability(
            session_id, capability
        )
    except AgentSessionCommandError as exc:
        code = 503 if "尚未配置" in str(exc) else 409
        raise HTTPException(status_code=code, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return CapabilityActionResponse(
        capability=capability,
        action="refresh",
        status=result.status,
        run_id=result.run_id,
        detail=result.detail,
    )


@router.post(
    "/sessions/{session_id}/capabilities/{capability}/resume",
    response_model=CapabilityActionResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def resume_capability(
    session_id: str,
    capability: CapabilityName,
    body: CapabilityActionRequest,
    request: Request,
) -> CapabilityActionResponse:
    """从同一主 Agent checkpoint 恢复能力汇合，不重建 Session 或素材。"""
    try:
        result = await get_agent_session_command_service(request).resume_capability(
            session_id,
            capability,
            peer_task_id=body.peer_task_id,
        )
    except (AgentRunAlreadyActiveError, AgentSessionCommandError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return CapabilityActionResponse(
        capability=capability,
        action="resume",
        status=result.status,
        run_id=result.run_id,
        detail=result.detail,
    )


@router.post(
    "/sessions/{session_id}/capabilities/{capability}/retry",
    response_model=CapabilityActionResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def retry_capability(
    session_id: str,
    capability: CapabilityName,
    request: Request,
) -> CapabilityActionResponse:
    """执行已接入的单能力重试；未接入的能力明确返回不可用。"""
    try:
        result = get_agent_session_command_service(request).retry_capability(
            session_id, capability
        )
    except AgentSessionCommandError as exc:
        code = 503 if "尚未配置" in str(exc) else 409
        raise HTTPException(status_code=code, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return CapabilityActionResponse(
        capability=capability,
        action="retry",
        status=result.status,
        run_id=result.run_id,
        detail=result.detail,
    )


@router.post("/sessions/{session_id}/interactions/{interaction_id}/resolve",
             response_model=StartAgentRunResponse,
             status_code=status.HTTP_202_ACCEPTED)
async def resolve_human_action(session_id: str, interaction_id: str,
                               body: ResolveInteractionRequest, request: Request) -> StartAgentRunResponse:
    """解析待处理交互，并从同一主图 checkpoint 继续。"""
    repository = get_session_repository(request)
    session = _load_session(repository, session_id)
    interaction = next((item for item in repository.get_pending_interactions(session_id)
                        if item.interaction_id == interaction_id), None)
    if interaction is None:
        raise HTTPException(status_code=404, detail="待处理交互不存在")
    if not session.active_task_id:
        raise HTTPException(status_code=409, detail="Session 尚未 commit 为 ListingTask")
    scheduler = get_agent_run_scheduler(request)
    if interaction.type is PendingInteractionType.HUMAN_ACTION:
        expected_peer_id = next(
            (
                item.get("peer_task_id")
                for item in interaction.options
                if isinstance(item, dict) and item.get("peer_task_id")
            ),
            None,
        )
        if body.peer_task_id != expected_peer_id:
            raise HTTPException(status_code=409, detail="同行任务 ID 不匹配")
        input_data = {
            "session_id": session_id,
            "user_instruction": "",
            "resume_human": True,
            "peer_task_id": body.peer_task_id,
        }
        answer = {"peer_task_id": body.peer_task_id}
        event_type = "HUMAN_ACTION_RESOLVED"
    elif interaction.type is PendingInteractionType.CONFIRMATION:
        if body.confirmed is not True:
            raise HTTPException(status_code=409, detail="发布前必须明确确认")
        input_data = {
            "session_id": session_id,
            "user_instruction": "确认发布",
            "confirm_publish": True,
        }
        answer = {"confirmed": True}
        event_type = "PUBLISH_CONFIRMATION_RESOLVED"
    else:
        raise HTTPException(status_code=409, detail="当前交互类型不支持此解析接口")
    try:
        run_id = await scheduler.schedule_run(session_id, input_data=input_data)
    except AgentRunAlreadyActiveError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    repository.save_interaction(interaction.model_copy(update={
        "status": PendingInteractionStatus.RESOLVED,
        "answer": answer,
        "resolved_at": datetime.now(UTC),
    }))
    repository.append_event(
        session_id,
        event_type,
        {"interaction_id": interaction_id, **answer},
    )
    return StartAgentRunResponse(run_id=run_id, status=AgentRunStatus.PENDING)


@router.post(
    "/sessions/{session_id}/runs",
    response_model=StartAgentRunResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def start_agent_run(
    session_id: str,
    value: StartAgentRunRequest,
    request: Request,
) -> StartAgentRunResponse:
    """为已 commit 的 Session 调度可恢复主 Agent 图。"""
    try:
        result = await get_agent_session_command_service(request).start_run(
            session_id,
            user_instruction=value.user_instruction,
        )
    except (AgentRunAlreadyActiveError, AgentSessionCommandError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return StartAgentRunResponse(
        run_id=result.run_id or "",
        status=AgentRunStatus(result.status),
    )


@router.get("/runs/{run_id}", response_model=AgentRun)
async def get_agent_run(run_id: str, request: Request) -> AgentRun:
    """读取内存或持久化数据库中的 Agent 运行状态。"""
    run = await get_agent_run_scheduler(request).get_run_status(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Agent run {run_id} not found")
    return run


@router.post(
    "/sessions/{session_id}/commit",
    response_model=CommitSessionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def commit_session(
    session_id: str,
    value: CommitSessionRequest,
    request: Request,
) -> CommitSessionResponse:
    """执行 commit_session 对应的处理逻辑。"""
    try:
        result = await get_agent_session_command_service(request).commit_task(
            session_id,
            task_id=value.task_id,
            album_name=value.album_name,
        )
    except (AgentSessionCommandError, WorkflowInputError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return CommitSessionResponse(
        session_id=session_id,
        task_id=result.task_id or "",
        intent_id=str(result.data.get("intent_id") or ""),
        committed_at=datetime.fromisoformat(str(result.data["committed_at"])),
    )


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def cancel_session(session_id: str, request: Request) -> Response:
    """执行 cancel_session 对应的处理逻辑。"""
    repository = get_session_repository(request)
    session = _load_session(repository, session_id)
    if session.active_task_id:
        raise HTTPException(status_code=409, detail="已提交 Session 不能取消")
    repository.save(
        session.model_copy(update={"status": AgentSessionStatus.CANCELLED})
    )
    repository.append_event(session_id, "SESSION_CANCELLED")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
