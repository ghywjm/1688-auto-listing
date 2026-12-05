"""上架父图的图片终审入口，生图模块不另行启动执行。"""

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field
from auto_listing.services.agent_run_scheduler import AgentRunAlreadyActiveError


class ImageReviewRequest(BaseModel):
    """图片审核请求必须绑定当前暂停轮次。"""
    interrupt_id: str = Field(min_length=1)
    decision: dict


def create_image_agent_router():
    """创建图片预览和父图审核恢复接口。"""
    router = APIRouter(prefix="/api/v2/tasks/{task_id}/image-agent", tags=["image-agent"])

    def context(task_id, request):
        """查找当前上架任务及已装配的生图模块。"""
        integration = request.app.state.image_agent_integration
        if integration is None:
            raise HTTPException(503, "生图子图尚未配置")
        repo = request.app.state.agent_session_repository
        session = repo.find_session_by_task_id(task_id)
        if session is None:
            raise HTTPException(404, "任务不存在")
        return integration, repo, session

    @router.get("")
    def snapshot(task_id: str, request: Request):
        """返回当前任务图位与待处理审核。"""
        integration, repo, session = context(task_id, request)
        run = repo.latest_agent_run(session.session_id)
        pending = (run.result or {}).get("image_review") if run else None
        if not integration.artifacts.exists(task_id, "image_agent/task.json"):
            return {"pending": None, "targets": [], "attempts": {}}
        return {**integration.review_snapshot(task_id), "pending": pending}

    @router.get("/images/{image_id}")
    def image(task_id: str, image_id: str, request: Request):
        """仅提供当前任务所属图片的原始内容。"""
        integration, _, _ = context(task_id, request)
        current = integration.review_snapshot(task_id)
        allowed = {row["final_image_id"] for row in current["targets"]}
        allowed.update(row["exported_image_id"] for rows in current["attempts"].values() for row in rows)
        if image_id not in allowed:
            raise HTTPException(404, "图片不属于当前任务")
        store = integration.runtime.store
        return Response(store.read_image(image_id), media_type=store.image_info([image_id])[image_id]["mime"])

    @router.post("/review", status_code=202)
    async def review(task_id: str, body: ImageReviewRequest, request: Request):
        """校验审核轮次并交给父图恢复执行。"""
        integration, repo, session = context(task_id, request)
        run = repo.latest_agent_run(session.session_id)
        pending = (run.result or {}).get("image_review") if run else None
        if not pending or pending["interrupt_id"] != body.interrupt_id:
            raise HTTPException(409, "当前图片审核轮次已变化，请刷新")
        try:
            decision = integration.prepare_review(task_id, body.decision)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        scheduler = request.app.state.agent_run_scheduler
        try:
            run_id = await scheduler.schedule_resume_run(session.session_id, input_data={
                "session_id": session.session_id,
                "image_review_response": {"interrupt_id": body.interrupt_id, "decision": decision},
            })
        except AgentRunAlreadyActiveError as exc:
            raise HTTPException(409, "任务正在执行，请等待本轮完成") from exc
        return {"run_id": run_id, "status": "PENDING"}

    return router
