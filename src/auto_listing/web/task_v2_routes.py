"""提供不依赖旧 Web/YAML 任务模型的 v2 结构化接口。"""

from __future__ import annotations

from typing import Self

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field, model_validator

from auto_listing.application.ports import TaskRepository
from auto_listing.domain.errors import (
    InvalidJobIdError,
    TaskAlreadyExistsError,
    TaskNotFoundError,
)
from auto_listing.domain.task import ListingTask, TaskStateEvent
from auto_listing.services.task_cleanup_service import (
    TaskCleanupReport,
    TaskCleanupService,
)

DELETE_CONFIRMATION = "DELETE_EXPIRED_TASKS"


class CreateTaskRequest(BaseModel):
    """声明创建新流水线任务所需的唯一输入。"""

    task_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")


class CleanupRequest(BaseModel):
    """声明默认预演且实际删除需要固定确认短语。"""

    dry_run: bool = True
    confirmation: str | None = None
    limit: int = Field(default=100, ge=1, le=1000)

    @model_validator(mode="after")
    def require_delete_confirmation(self) -> Self:
        """阻止误把预演请求变为不可逆删除。"""
        if not self.dry_run and self.confirmation != DELETE_CONFIRMATION:
            raise ValueError(f"实际清理必须提供 confirmation={DELETE_CONFIRMATION}")
        return self


def _task_repository(request: Request) -> TaskRepository:
    """取得 v2 任务仓储，未装配时明确返回服务不可用。"""
    repository = request.app.state.task_repository
    if repository is None:
        raise HTTPException(status_code=503, detail="v2 任务仓储尚未配置")
    return repository


def _cleanup_service(request: Request) -> TaskCleanupService:
    """取得任务清理服务，未装配时明确返回服务不可用。"""
    service = request.app.state.task_cleanup_service
    if service is None:
        raise HTTPException(status_code=503, detail="任务清理服务尚未配置")
    return service


def create_task_v2_router() -> APIRouter:
    """创建新流水线任务、事件和生命周期维护接口。"""
    router = APIRouter(prefix="/api/v2")

    @router.post("/tasks", response_model=ListingTask, status_code=status.HTTP_201_CREATED)
    def create_task(value: CreateTaskRequest, request: Request) -> ListingTask:
        """创建带保留期限的新流水线任务。"""
        try:
            return _task_repository(request).create(value.task_id)
        except InvalidJobIdError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except TaskAlreadyExistsError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.get("/tasks/{task_id}", response_model=ListingTask)
    def get_task(task_id: str, request: Request) -> ListingTask:
        """读取结构化任务当前状态。"""
        try:
            return _task_repository(request).load(task_id)
        except InvalidJobIdError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except TaskNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.get("/tasks/{task_id}/events", response_model=list[TaskStateEvent])
    def list_task_events(task_id: str, request: Request) -> list[TaskStateEvent]:
        """按提交顺序读取任务状态审计事件。"""
        try:
            return _task_repository(request).list_state_events(task_id)
        except InvalidJobIdError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except TaskNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.post("/maintenance/cleanup", response_model=TaskCleanupReport)
    def cleanup_tasks(value: CleanupRequest, request: Request) -> TaskCleanupReport:
        """预演或显式确认后清理过期任务。"""
        return _cleanup_service(request).run(dry_run=value.dry_run, limit=value.limit)

    return router
