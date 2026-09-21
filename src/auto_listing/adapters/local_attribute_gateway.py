"""把本地属性图接入现有 submit/retrieve 和 V2 产物协议。"""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from uuid import uuid4

from auto_listing.agent.attribute_capability_graph import run_attribute_capability
from auto_listing.domain.agent_session import AgentSession, ProductContext
from auto_listing.domain.ai_workflows import RemoteRunResult, RemoteRunStatus
from auto_listing.domain.title_capability import ExecutionStatus
from auto_listing.domain.attribute_capability import AttributeCapabilityResult


HUMAN_RESUME_PATH = "human_resume.json"
CAPABILITY_PATH = "capability.json"


class LocalAttributeGateway:
    """提交落盘后立即返回；后台执行，重启后由 retrieve 续跑 checkpoint。"""

    def __init__(self, dependencies, artifact_store, checkpoint_config):
        self.dependencies = dependencies
        self.store = artifact_store
        self.checkpoint_config = checkpoint_config
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="attribute-workflow")
        self.lock = Lock()
        self.futures = {}

    def submit(self, prompt, biz_params):
        images = biz_params.get("image") or []
        urls = [i["url"] for i in images if isinstance(i, dict) and i.get("url")]
        name = str(biz_params.get("product_name") or "").strip()
        category = str(biz_params.get("lieu") or biz_params.get("category_name") or "").strip()
        if not name or not category or not urls:
            raise ValueError("本地属性输入必须包含商品名称、类目名称和主图")
        run_id = "attribute_" + uuid4().hex
        self.store.write_json(run_id, "input.json", {"product_name": name, "category_name": category, "image_urls": urls})
        # 不依赖易失的线程记忆：持久化输入后才排队，服务重启可由轮询续跑。
        with self.lock:
            self.futures[run_id] = self.pool.submit(self._execute, run_id)
        return RemoteRunResult(remote_id=run_id, status=RemoteRunStatus.QUEUED, raw_response={"engine": "local_attribute_graph"})

    def retrieve(self, task_id):
        with self.lock:
            if self.store.exists(task_id, "result.json"):
                return RemoteRunResult.model_validate(self.store.read_json(task_id, "result.json"))
            future = self.futures.get(task_id)
            if future is not None and not future.done():
                return RemoteRunResult(remote_id=task_id, status=RemoteRunStatus.RUNNING,
                    raw_response={"engine": "local_attribute_graph"})
            approval = self.store.read_json(task_id, HUMAN_RESUME_PATH) if self.store.exists(
                task_id, HUMAN_RESUME_PATH) else {}
            if self.store.exists(task_id, CAPABILITY_PATH):
                capability = AttributeCapabilityResult.model_validate(
                    self.store.read_json(task_id, CAPABILITY_PATH))
                if capability.execution_status is ExecutionStatus.WAITING_USER and approval.get("status") != "APPROVED":
                    return self._human_wait_result(task_id, capability)
            if future is None or future.done():
                # _execute 捕获错误并落盘；等待外部时下一次查询继续同一图。
                self.store.read_json(task_id, "input.json")
                self.futures[task_id] = self.pool.submit(self._execute, task_id)
        return RemoteRunResult(remote_id=task_id, status=RemoteRunStatus.RUNNING, raw_response={"engine": "local_attribute_graph"})

    def resume_human(self, task_id):
        """人工处理后恢复原 checkpoint；不会再次提交同行任务。"""
        with self.lock:
            if self.store.exists(task_id, "result.json"):
                raise ValueError("属性任务已有终态结果，不能再次恢复")
            if not self.store.exists(task_id, CAPABILITY_PATH):
                raise ValueError("属性任务尚未进入人工等待")
            capability = AttributeCapabilityResult.model_validate(
                self.store.read_json(task_id, CAPABILITY_PATH))
            if capability.execution_status is not ExecutionStatus.WAITING_USER:
                raise ValueError("属性任务当前不需要人工恢复")
            future = self.futures.get(task_id)
            if future is not None and not future.done():
                return RemoteRunResult(remote_id=task_id, status=RemoteRunStatus.RUNNING,
                    raw_response={"engine": "local_attribute_graph"})
            self.store.write_json(task_id, HUMAN_RESUME_PATH, {"status": "APPROVED"})
            self.futures[task_id] = self.pool.submit(self._execute, task_id)
        return RemoteRunResult(remote_id=task_id, status=RemoteRunStatus.RUNNING,
            raw_response={"engine": "local_attribute_graph", "peer_task_id": capability.peer_task_id})

    @staticmethod
    def _human_wait_result(task_id, capability):
        return RemoteRunResult(remote_id=task_id, status=RemoteRunStatus.WAITING_USER,
            raw_response={"engine": "local_attribute_graph", "interaction_type": "HUMAN_ACTION",
                "peer_task_id": capability.peer_task_id, "message": capability.failure_reason})

    def _execute(self, run_id):
        try:
            approval = self.store.read_json(run_id, HUMAN_RESUME_PATH) if self.store.exists(
                run_id, HUMAN_RESUME_PATH) else {}
            resume_human = approval.get("status") == "APPROVED"
            value = self.store.read_json(run_id, "input.json")
            session = AgentSession(session_id=run_id, product_context=ProductContext(
                product_name=value["product_name"], category_intent=value["category_name"]))

            def record(node, update):
                from pydantic import TypeAdapter
                self.store.write_json(run_id, f"nodes/{node}.json", TypeAdapter(dict).dump_python(update, mode="json"))

            result = asyncio.run(run_attribute_capability(session, value["product_name"], image_urls=value["image_urls"],
                category_name=value["category_name"], dependencies=self.dependencies,
                checkpoint_config=self.checkpoint_config, artifact_callback=record,
                resume_human=resume_human))
            self.store.write_json(run_id, CAPABILITY_PATH, result.model_dump(mode="json"))
            if resume_human:
                self.store.write_json(run_id, HUMAN_RESUME_PATH, {"status": "CONSUMED"})
            if result.execution_status in {ExecutionStatus.WAITING_USER, ExecutionStatus.WAITING_EXTERNAL}:
                return
            if result.publishable and result.output is not None:
                # 仅做旧结果解析协议适配，内容完全来自本地图，不再请求百炼应用。
                raw = {"output": [{"type": "message", "content": [{"type": "output_text", "text": result.output.model_dump_json(by_alias=True)}]}]}
                remote = RemoteRunResult(remote_id=run_id, status=RemoteRunStatus.COMPLETED, raw_response=raw)
            else:
                remote = RemoteRunResult(remote_id=run_id, status=RemoteRunStatus.FAILED,
                    raw_response={"capability": result.model_dump(mode="json")}, error_message=result.failure_reason, retryable=False)
        except Exception as exc:
            remote = RemoteRunResult(remote_id=run_id, status=RemoteRunStatus.FAILED,
                raw_response={"engine": "local_attribute_graph"}, error_message=str(exc), retryable=False)
        self.store.write_json(run_id, "result.json", remote.model_dump(mode="json"))

    def close(self):
        self.pool.shutdown(wait=True)
