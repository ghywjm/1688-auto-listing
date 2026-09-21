"""Agent Session、消息、素材、事件和任务提交 API。"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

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
    ListingExecutionInput,
    ListingGoal,
    PendingInteraction,
    PendingInteractionStatus,
    PendingInteractionType,
    ProductContext,
    PublishPolicy,
)
from auto_listing.domain.errors import WorkflowInputError
from auto_listing.domain.agent_run import AgentRun, AgentRunStatus
from auto_listing.domain.session_asset import SessionAsset
from auto_listing.domain.task_input import InputSlot
from auto_listing.services.task_commit_service import TaskCommitError, TaskCommitService
from auto_listing.services.agent_run_scheduler import AgentRunAlreadyActiveError

router = APIRouter(prefix="/api/v2/agent", tags=["agent"])


class CreateSessionRequest(BaseModel):
    """创建 Agent Session 的初始目标和已知商品事实。"""

    session_id: str | None = None
    action: ListingAction = ListingAction.CREATE_LISTING
    instruction: str = ""
    publish_policy: PublishPolicy = PublishPolicy.CONFIRM_BEFORE_PUBLISH
    product_name: str | None = None
    product_code: str | None = None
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


class GetSessionResponse(BaseModel):
    """说明 GetSessionResponse 的职责。"""
    session_id: str
    status: AgentSessionStatus
    revision: int
    goal: dict[str, Any] | None
    product_context: dict[str, Any]
    active_task_id: str | None
    created_at: datetime
    updated_at: datetime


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


class ResolveInteractionRequest(BaseModel):
    """解析 Browser 人工操作或发布确认。"""

    peer_task_id: str | None = Field(default=None, min_length=1)
    confirmed: bool | None = None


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


def _load_session(repository: AgentSessionRepository, session_id: str) -> AgentSession:
    """执行 _load_session 对应的处理逻辑。"""
    try:
        return repository.load(session_id)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Session {session_id} not found",
        ) from exc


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
    return GetSessionResponse(
        session_id=session.session_id,
        status=session.status,
        revision=session.revision,
        goal=session.goal.model_dump(mode="json") if session.goal else None,
        product_context=session.product_context.model_dump(mode="json"),
        active_task_id=session.active_task_id,
        created_at=session.created_at,
        updated_at=session.updated_at,
    )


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
    session = _load_session(get_session_repository(request), session_id)
    if not session.active_task_id:
        raise HTTPException(status_code=409, detail="Session 尚未 commit 为 ListingTask")
    try:
        run_id = await get_agent_run_scheduler(request).schedule_run(
            session_id,
            input_data={
                "session_id": session_id,
                "user_instruction": value.user_instruction,
            },
        )
    except AgentRunAlreadyActiveError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return StartAgentRunResponse(run_id=run_id, status=AgentRunStatus.PENDING)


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
    repository = get_session_repository(request)
    session = _load_session(repository, session_id)
    if session.status not in {
        AgentSessionStatus.ACTIVE,
        AgentSessionStatus.REVIEW_REQUIRED,
        AgentSessionStatus.COMPLETED,
    }:
        raise HTTPException(
            status_code=409,
            detail=f"Session {session_id} cannot be committed in {session.status.value}",
        )
    service = get_task_commit_service(request)
    execution_input = _build_execution_input(session)
    try:
        intent_id = await service.prepare_commit_intent(
            session,
            execution_input,
            task_id=value.task_id,
            album_name=value.album_name,
        )
        task = await service.commit_to_task(session, intent_id)
    except (TaskCommitError, WorkflowInputError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return CommitSessionResponse(
        session_id=session_id,
        task_id=task.task_id,
        intent_id=intent_id,
        committed_at=task.updated_at,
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


def _build_execution_input(session: AgentSession) -> ListingExecutionInput:
    """执行 _build_execution_input 对应的处理逻辑。"""
    context = session.product_context
    goal = session.goal
    return ListingExecutionInput(
        product_name=context.product_name or "",
        product_code=context.product_code or session.session_id,
        category_id=context.category_id,
        category_intent=context.category_intent or "",
        brand_name=context.brand_name,
        current_title=context.current_title,
        pricing_intent=context.pricing_intent or "specification",
        publish_policy=(
            goal.publish_policy if goal else PublishPolicy.CONFIRM_BEFORE_PUBLISH
        ),
        preferences=context.listing_preferences,
    )
