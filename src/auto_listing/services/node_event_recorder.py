"""将 Graph 节点进度写入 Session 事件，供工作台跨页面回放。"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langgraph.errors import GraphInterrupt

from auto_listing.application.ports import AgentSessionRepository


_recorder: ContextVar[NodeEventRecorder | None] = ContextVar("node_event_recorder", default=None)


class NodeEventRecorder(BaseCallbackHandler):
    """只记录节点边界及错误，不保存模型输入、商品内容或凭证。"""

    run_inline = True

    def __init__(self, repository: AgentSessionRepository, session_id: str, run_id: str):
        """关联事件仓库、会话和本次运行。"""
        self.repository = repository
        self.session_id = session_id
        self.run_id = run_id
        self.active: dict[UUID, dict] = {}

    def _append(self, node: dict, status: str, message: str = "") -> None:
        """记录节点状态和说明。"""
        self.repository.append_event(
            self.session_id,
            "NODE_" + status,
            {
                **node,
                "run_id": self.run_id,
                "status": status,
                "message": message[:3000],
            },
        )

    def on_chain_start(self, serialized, inputs, *, run_id, metadata=None, **kwargs):
        """跟踪新启动的节点。"""
        metadata = metadata or {}
        node = metadata.get("langgraph_node")
        if not node or kwargs.get("name") != node:
            return
        item = {
            "node": node,
            "capability": metadata.get("listing_scope", "main"),
            "execution_id": str(run_id),
        }
        self.active[run_id] = item
        self._append(item, "RUNNING")

    def on_chain_end(self, outputs, *, run_id, **kwargs):
        """记录节点结束状态。"""
        item = self.active.pop(run_id, None)
        if item is None:
            return
        values = outputs if isinstance(outputs, dict) else {}
        error = values.get("error") or values.get("node_failures", {}).get(item["node"])
        status = "WAITING_USER" if str(error or "").startswith("等待人工补全依赖") else "COMPLETED"
        for key in ("result", "title_result", "attribute_result"):
            result = values.get(key)
            if hasattr(result, "model_dump"):
                result = result.model_dump(mode="json")
            if isinstance(result, dict):
                execution = result.get("execution_status")
                if execution in {"FAILED", "WAITING_USER", "WAITING_EXTERNAL"}:
                    status = execution
                    error = result.get("failure_reason") or result.get("error_message") or error
        self._append(
            item, "FAILED" if error and status == "COMPLETED" else status, str(error or "")
        )

    def on_chain_error(self, error, *, run_id, **kwargs):
        """记录节点异常或中断。"""
        item = self.active.pop(run_id, None)
        if item is None:
            return
        if isinstance(error, GraphInterrupt):
            interrupts = error.args[0] if error.args else ()
            value = interrupts[0].value if interrupts else {}
            status = (
                "WAITING_EXTERNAL" if value.get("type") == "WAITING_EXTERNAL" else "WAITING_USER"
            )
            self._append(item, status, str(value.get("message") or "等待继续执行"))
        else:
            self._append(item, "FAILED", str(error))


@contextmanager
def record_node_events(repository: AgentSessionRepository, session_id: str, run_id: str):
    """在工作流执行期间记录节点事件。"""
    token = _recorder.set(NodeEventRecorder(repository, session_id, run_id))
    try:
        yield
    finally:
        _recorder.reset(token)


def node_event_config() -> dict:
    """父图仅注入回调；子图节点显式标明自身所属能力。"""
    recorder = _recorder.get()
    if recorder is None:
        return {}
    return {"callbacks": [recorder]}
