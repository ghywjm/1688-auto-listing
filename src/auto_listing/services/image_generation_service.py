"""持久生图任务协调：HTTP 意图、后台查询、审核与原始成品导入。"""

import asyncio
from hashlib import sha256
from io import BytesIO
import json
import logging
from threading import RLock
from time import monotonic
from uuid import uuid4

import httpx
from PIL import Image

from auto_listing.domain.image_generation import ImageAPIError, ImageGenerationRecord, RemoteImage
from auto_listing.domain.task import TaskState

logger = logging.getLogger(__name__)
PROTECTED = {
    TaskState.PUBLISHING,
    TaskState.PUBLISHED,
    TaskState.PUBLISH_UNKNOWN,
    TaskState.WORKFLOW_STOPPED,
}


class ImageGenerationService:
    """协调独立生图服务与上架商品资料，不执行生图模型。"""

    def __init__(
        self, repository, client, sessions, assets, tasks, reviews, *, poll_seconds=10, shops=None
    ):
        """连接持久存储、专用客户端及商品资料服务。"""
        self.repository, self.client = repository, client
        self.sessions, self.assets, self.tasks, self.reviews = sessions, assets, tasks, reviews
        self.artifacts = reviews.artifacts
        self.reviews.image_generation_repository = repository
        self.poll_seconds = poll_seconds
        self.shops = shops
        self._locks = {}
        self._candidates = {}
        self._stopping = asyncio.Event()

    def lock(self, task_id):
        """取得同一商品创建、查询与人工操作共用的短期互斥锁。"""
        return self._locks.setdefault(task_id, RLock())

    def create(self, task_id, revision, inputs):
        """先冻结完整素材和请求身份，网络操作交给后台。"""
        with self.lock(task_id):
            task = self.tasks.load(task_id)
            if task.state in PROTECTED:
                raise ValueError("当前商品状态不能创建生图任务")
            old = self.repository.get(task_id, revision)
            if old:
                if old.input != inputs:
                    raise ValueError("本生成版本已有不同输入，请使用新版本")
                return self.view(old)
            current = self.repository.get(task_id)
            if revision != (current.generation_revision + 1 if current else 1):
                raise ValueError("生成版本必须在当前版本上递增一次")
            if (
                current
                and current.phase not in {"stopped", "create_failed"}
                and (
                    current.remote is None
                    or current.remote.status not in {"done", "failed", "stopped"}
                )
            ):
                raise ValueError("请先停止旧生图任务并等待确认，再创建新版本")
            session = self.sessions.find_session_by_task_id(task_id, shop_id=task.shop_id)
            if session is None:
                raise ValueError("商品尚未关联 Session")
            materials = {}
            roles = {key: "product" for key in inputs.product_asset_ids}
            roles.update({key: "detail_input" for key in inputs.detail_asset_ids})
            roles.update(
                {v.image_asset_id: "sku_input" for v in inputs.variants if v.image_asset_id}
            )
            seen = set()
            for asset_id, kind in roles.items():
                asset = self.assets.get(session.session_id, asset_id)
                if not asset.media_type.startswith("image/"):
                    raise ValueError("生图原始素材必须是图片")
                content = self.assets.read(asset)
                if asset.sha256 in seen:
                    raise ValueError("相同图片不能重复上传冒充独立素材，请使用同规格引用")
                seen.add(asset.sha256)
                relative = f"image-api/g{revision}/inputs/{asset.stored_name}"
                self.artifacts.write_bytes(task_id, relative, content)
                materials[asset_id] = {
                    "kind": kind,
                    "path": relative,
                    "filename": asset.original_name,
                    "sha256": asset.sha256,
                }
            # 远端同时按商品号和版本查重。重新领取分配新商品号，同一次领取沿用。
            client_task_id = current.client_task_id if current else f"listing-{uuid4().hex}"
            identity = f"{client_task_id}:{revision}"
            request_id = "listing-" + sha256(identity.encode()).hexdigest()
            value = ImageGenerationRecord(
                task_id=task_id,
                session_id=session.session_id,
                generation_revision=revision,
                client_task_id=client_task_id,
                client_request_id=request_id,
                input=inputs,
                materials=materials,
            )
            self.repository.add(value)
            self.reviews.set_image_generation(task_id, revision, "pending")
            return self.view(value)

    def ensure_session(self, session):
        """从已提交 Session 为首次启用生图的商品准备意图。"""
        inputs = session.product_context.image_generation
        if (
            inputs is not None
            and session.active_task_id
            and self.repository.get(session.active_task_id) is None
        ):
            return self.create(session.active_task_id, 1, inputs)

    def view(self, value):
        """投影工作台所需状态，不返回服务鉴权凭证。"""
        return {
            "task_id": value.task_id,
            "generation_revision": value.generation_revision,
            "selected": value.selected,
            "phase": value.phase,
            "input": value.input.model_dump(mode="json"),
            "remote": value.remote.model_dump(mode="json") if value.remote else None,
            "last_error": value.last_error,
            "import_status": value.import_status,
            "delivery": value.delivery.model_dump(mode="json") if value.delivery else None,
            "sku_bindings": value.sku_bindings,
            "manual_takeover": value.manual_takeover,
            "stop_requested": value.stop_requested,
            "files": value.imported_files,
            "commands": [
                {k: c[k] for k in ("command_id", "operation", "status", "error")}
                for c in self.repository.commands(value.task_id, value.generation_revision)
            ],
        }

    def get(self, task_id, revision=None):
        """验证商品存在并读取指定生成版本。"""
        self.tasks.load(task_id)
        value = self.repository.get(task_id, revision)
        if value is None:
            raise KeyError("本商品没有生图任务")
        return self.view(value)

    def _snapshot(self, value, remote):
        """核对任务归属后保存远端事实。"""
        if (
            (remote.client_task_id, remote.client_request_id, remote.generation_revision)
            != (value.client_task_id, value.client_request_id, value.generation_revision)
            or value.remote
            and remote.task_id != value.remote.task_id
        ):
            raise ImageAPIError("task_identity_mismatch", "生图返回的任务关联不一致")
        value.remote = remote
        value.phase = "active"
        value.last_error = None
        self.repository.save(value)

    def _create_remote(self, value):
        """恢复创建只使用原键；先查询，再用同一冻结请求提交。"""
        if value.phase == "creating":
            try:
                self._snapshot(value, self.client.find(value.client_request_id))
                return
            except ImageAPIError as exc:
                if exc.status != 404:
                    raise
        capabilities = self.client.capabilities()
        for asset_id, material in value.materials.items():
            if asset_id in value.remote_materials:
                continue
            content = self.artifacts._resolve_path(value.task_id, material["path"]).read_bytes()
            if len(content) > capabilities["max_upload_bytes"]:
                raise ValueError("原图超过生图服务上传上限")
            info = self.client.upload(
                content,
                upload_key=f"{value.client_request_id}:{asset_id}",
                task_id=value.client_task_id,
                revision=value.generation_revision,
                kind=material["kind"],
                filename=material["filename"],
            )
            if info.sha256 != material["sha256"]:
                raise ValueError("上传后原图摘要发生变化")
            value.remote_materials[asset_id] = info
            self.repository.save(value)
        ids = {key: image.image_id for key, image in value.remote_materials.items()}
        inputs = value.input
        value.request = {
            "protocol_version": "2.0",
            "client_request_id": value.client_request_id,
            "client_task_id": value.client_task_id,
            "generation_revision": value.generation_revision,
            "input": {
                "product_name": inputs.product_name,
                "product_image_ids": [ids[key] for key in inputs.product_asset_ids],
                "front_image_id": ids[inputs.front_asset_id],
                "ai_mine_image_id": ids[inputs.ai_mine_asset_id or inputs.front_asset_id],
                "detail_image_ids": [ids[key] for key in inputs.detail_asset_ids],
                "skus": [
                    {
                        "color_name": v.color_name,
                        "is_main": v.is_main,
                        "image_id": ids[v.image_asset_id] if v.image_asset_id else None,
                        "reference_image_id": ids[v.reference_asset_id]
                        if v.reference_asset_id
                        else None,
                    }
                    for v in inputs.variants
                ],
                "params": inputs.params,
                "business_positioning": inputs.business_positioning,
                "claim_constraints": inputs.claim_constraints.model_dump(),
            },
            "variant_bindings": [
                {"client_variant_id": v.client_variant_id, "input_sku_index": i}
                for i, v in enumerate(inputs.variants, 1)
            ],
        }
        value.phase = "creating"
        self.repository.save(value)
        self._snapshot(value, self.client.create(value.request))

    def queue_command(self, task_id, revision, operation, payload):
        """先持久接受原命令，再交给后台发送。"""
        with self.lock(task_id):
            value = self.repository.get(task_id, revision)
            if value is None:
                raise KeyError("生图版本不存在")
            if operation == "resume" and value.remote is None:
                raise ValueError("此版本尚无可恢复的远端任务，请重新创建一个生成版本")
            if operation != "stop" and self.tasks.load(task_id).state in PROTECTED:
                raise ValueError("当前商品状态不能执行生图命令")
            command = self.repository.accept_command(task_id, revision, operation, payload)
            if command["status"] == "pending" and operation == "stop":
                value.stop_requested = True
                self.repository.save(value)
            elif command["status"] == "pending" and operation == "resume":
                value.stop_requested = False
                self.repository.save(value)
            return self.view(value)

    def stop_all(self, task_id):
        """为尚未结束的生成版本保存停止意图。"""
        for value in self.repository.list(task_id):
            if (
                value.phase in {"stopped", "create_failed"}
                or value.remote
                and value.remote.status in {"done", "stopped"}
            ):
                continue
            self.queue_command(
                task_id,
                value.generation_revision,
                "stop",
                {"command_id": f"{value.client_request_id}:stop-task"},
            )

    def manual(self, task_id, revision):
        """锁定人工接管并保存远端停止意图。"""
        with self.lock(task_id):
            value = self.repository.get(task_id, revision)
            if value is None:
                raise KeyError("生图版本不存在")
            value.manual_takeover = True
            self.repository.save(value)
            self.reviews.set_image_generation(task_id, revision, "manual", failure="已转人工补图")
            self.queue_command(
                task_id, revision, "stop", {"command_id": f"{value.client_request_id}:manual-stop"}
            )
            return self.view(value)

    def _image_scope(self, task_id, revision):
        """本地调用和 SQLite 读取同一生成版本的关联。"""
        value = self.repository.get(task_id, revision)
        if value is None or value.remote is None:
            raise ValueError("生图任务尚未创建成功")
        return {"remote_task_id": value.remote.task_id, "run_no": str(value.remote.run_no)}

    def review(self, task_id, revision, *, scope=None):
        """每次读取审核轮次都替换候选索引，不缓存审核凭据。"""
        scope = scope or self._image_scope(task_id, revision)
        remote_id = scope["remote_task_id"]
        if not remote_id:
            raise ValueError("生图任务尚未创建成功")
        result = self.client.review(remote_id)
        if (result["task_id"], result["generation_revision"]) != (remote_id, revision):
            raise ValueError("审核任务关联不一致")
        images = {
            attempt["image"]["image_id"]: RemoteImage.model_validate(attempt["image"])
            for slot in result["images"] for attempt in slot.get("history", []) if attempt["image"]
        }
        now = monotonic()
        with self.lock("_candidate_index"):
            self._candidates = {k: v for k, v in self._candidates.items() if v[0] > now}
            self._candidates[task_id, revision, remote_id, scope["run_no"]] = (now + 300, images)
        return result

    def replace_image(self, task_id, revision, image_key, expected_revision, content):
        """保存指定图位的人工成品，并在已交付时更新商品图片。"""
        with self.lock(task_id):
            value = self.repository.get(task_id, revision)
            if value is None or not value.selected:
                raise ValueError("请选择当前生成版本替换图片")
            review = self.reviews.get(task_id)
            self.reviews._check(review, expected_revision)
            slots = self.review(task_id, revision)["images"]
            slot = next((slot for slot in slots if slot["image_key"] == image_key), None)
            if slot is None:
                raise ValueError("图片图位不存在")
            media = self.reviews.upload_image(task_id, content)
            review = self.reviews.save_image_replacement(
                task_id, expected_revision, revision, slot, media
            )
            if value.delivery and value.import_status in {"ready", "adopted", "manual_required"}:
                self.adopt(task_id, revision, expected_revision=review.revision)
            return self.reviews.get(task_id)

    def preview(self, task_id, revision, image_id, *, scope=None, thumbnail=False):
        """按当前任务和轮次核对候选，原图与缩略图共用一次核验下载。"""
        scope = scope or self._image_scope(task_id, revision)
        remote_id = scope["remote_task_id"]
        key = task_id, revision, remote_id, scope["run_no"]
        expires, images = self._candidates.get(key, (0, {}))
        if expires <= monotonic():
            self.review(task_id, revision, scope=scope)
            _, images = self._candidates[key]
        info = images.get(image_id)
        if info is None:
            raise KeyError("图片不属于此任务的交付候选")
        relative = f"image-api/g{revision}/previews/{info.sha256}"
        original = self.artifacts._resolve_path(task_id, relative)
        with self.lock((task_id, revision, info.sha256)):
            if not original.is_file():
                content = self.client.download(remote_id, info)
                self.artifacts.write_bytes(task_id, relative, content)
            if not thumbnail:
                return original, info.mime
            relative += ".240.webp"
            small = self.artifacts._resolve_path(task_id, relative)
            if not small.is_file():
                buffer = BytesIO()
                with Image.open(original) as image:
                    image.thumbnail((240, 240), Image.Resampling.LANCZOS)
                    image.save(buffer, format="WEBP", quality=80)
                self.artifacts.write_bytes(task_id, relative, buffer.getvalue())
            return small, "image/webp"

    def tick(self, task_id, revision):
        """推进一个原有生成意图、命令或成品导入。"""
        with self.lock(task_id):
            value = self.repository.get(task_id, revision)
            if value is None:
                return
            task = self.tasks.load(task_id)
            if task.state in PROTECTED and task.state is not TaskState.WORKFLOW_STOPPED:
                return
            if self.shops is not None and not self.shops.get_shop(task.shop_id).is_active:
                # 暂停整个同步周期，重新启用后继续原任务和待发送命令。
                return
            if task.state is TaskState.WORKFLOW_STOPPED and not value.stop_requested:
                self.stop_all(task_id)
                value = self.repository.get(task_id, revision)
            try:
                # 尚未发创建请求时可以本地停止；响应未知则必须找回原任务后停止。
                if value.stop_requested and value.remote is None and value.phase != "creating":
                    value.phase = "stopped"
                    for command in self.repository.commands(task_id, revision):
                        if command["status"] == "pending":
                            self.repository.finish_command(command["command_id"], "accepted")
                    self.repository.save(value)
                    return
                if value.phase in {"create_failed", "stopped"}:
                    return
                if value.stop_requested and value.remote is None and value.phase == "creating":
                    try:
                        self._snapshot(value, self.client.find(value.client_request_id))
                    except ImageAPIError as exc:
                        if exc.status != 404:
                            raise
                        value.last_error = "创建结果尚未查到，继续按原键查找；找到后停止"
                        self.repository.save(value)
                        return
                if value.remote is None:
                    self._create_remote(value)
                for command in self.repository.commands(task_id, revision):
                    if command["status"] != "pending":
                        continue
                    if value.stop_requested and command["operation"] != "stop":
                        self.repository.finish_command(
                            command["command_id"], "cancelled", "已请求停止，未发送此命令"
                        )
                        continue
                    try:
                        snapshot = self.client.command(
                            value.remote.task_id,
                            command["operation"],
                            json.loads(command["payload"]),
                        )
                        self._snapshot(value, snapshot)
                        self.repository.finish_command(command["command_id"], "accepted")
                    except ImageAPIError as exc:
                        if exc.status in {400, 401, 403, 404, 409, 422}:
                            self.repository.finish_command(
                                command["command_id"], "rejected", str(exc)
                            )
                        raise
                self._snapshot(value, self.client.task(value.remote.task_id))
                if value.remote.status == "done" and value.delivery is None:
                    delivery = self.client.delivery(value.remote.task_id)
                    if (delivery.task_id, delivery.generation_revision) != (
                        value.remote.task_id,
                        revision,
                    ):
                        raise ValueError("交付与当前生图任务不匹配")
                    variants = {v.client_variant_id for v in value.input.variants}
                    if any(
                        i.role == "sku" and i.client_variant_id not in variants
                        for i in delivery.images + delivery.dropped
                    ):
                        raise ValueError("交付的规格关联不存在")
                    value.delivery = delivery
                    self.repository.save(value)
                if value.delivery and value.import_status in {"pending", "downloading"}:
                    self._import(value)
                if (
                    value.import_status == "ready"
                    and value.selected
                    and not value.manual_takeover
                    and self.reviews._load(task_id).collection_complete
                ):
                    self.adopt(task_id, revision, explicit=False)
                    value = self.repository.get(task_id, revision)
                if value.selected and not value.manual_takeover:
                    status = value.remote.status
                    if status in {"failed", "blocked", "stopped"}:
                        self.reviews.set_image_generation(
                            task_id,
                            revision,
                            "manual",
                            failure=(value.remote.reason or {}).get("message")
                            or "生图已中断，请人工补全",
                        )
                    elif value.import_status not in {"adopted", "manual_required"}:
                        self.reviews.set_image_generation(
                            task_id,
                            revision,
                            "ready" if value.import_status == "ready" else "pending",
                        )
            except (httpx.TransportError, ImageAPIError, ValueError, OSError) as exc:
                value.last_error = str(exc)
                if (
                    value.remote is None
                    and isinstance(exc, (ValueError, ImageAPIError))
                    and (
                        isinstance(exc, ValueError)
                        and value.phase != "creating"
                        or isinstance(exc, ImageAPIError)
                        and exc.status in {400, 413, 422}
                    )
                ):
                    value.phase = "create_failed"
                    if value.selected:
                        self.reviews.set_image_generation(
                            task_id, revision, "manual", failure=str(exc)
                        )
                self.repository.save(value)

    def _import(self, value):
        """原样归档成品，另外制作平台上传副本。"""
        value.import_status = "downloading"
        self.repository.save(value)
        for image in value.delivery.images:
            if image.image_id in value.imported_files:
                continue
            preview = self.artifacts._resolve_path(
                value.task_id, f"image-api/g{value.generation_revision}/previews/{image.sha256}"
            )
            content = self.client.download(value.remote.task_id, image, cached_path=preview)
            suffix = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}[image.mime]
            relative = f"image-api/g{value.generation_revision}/originals/{image.sha256}.{suffix}"
            original = self.artifacts.write_bytes(value.task_id, relative, content)
            media = self.reviews.upload_image(value.task_id, content)
            value.imported_files[image.image_id] = {**media, "original_path": str(original)}
            self.repository.save(value)
        value.import_status = "ready"
        self.repository.save(value)

    def bind(self, task_id, revision, bindings):
        """保存视觉规格到平台 SKU 的明确一对多关系。"""
        with self.lock(task_id):
            value = self.repository.get(task_id, revision)
            if value is None:
                raise KeyError("生图版本不存在")
            variants = {v.client_variant_id for v in value.input.variants}
            keys = [key for group in bindings.values() for key in group]
            if set(bindings) - variants or len(keys) != len(set(keys)):
                raise ValueError("视觉规格不存在或同一 SKU 关联了多个视觉规格")
            value.sku_bindings = bindings
            value.adopted_fingerprint = None
            self.repository.save(value)
            return self.view(value)

    def adopt(self, task_id, revision, *, explicit=True, expected_revision=None):
        """按资料版本和整组保护采用指定版本成品。"""
        with self.lock(task_id):
            value = self.repository.get(task_id, revision)
            if (
                value is None
                or value.delivery is None
                or value.import_status not in {"ready", "adopted", "manual_required"}
            ):
                raise ValueError("原始成品和上传副本尚未准备完成")
            fingerprint = sha256(
                json.dumps(
                    [value.delivery.delivery_revision, value.sku_bindings], sort_keys=True
                ).encode()
            ).hexdigest()
            if not explicit and value.adopted_fingerprint == fingerprint:
                return self.view(value)
            adopted = self.reviews.adopt_image_delivery(
                task_id, value, explicit=explicit, expected_revision=expected_revision
            )
            value.import_status = "adopted" if adopted else "manual_required"
            if adopted:
                value.adopted_fingerprint = fingerprint
            self.repository.save(value)
            return self.view(value)

    def poll_once(self):
        """逐个同步持久任务，单任务故障不阻断其他商品。"""
        for value in self.repository.list():
            try:
                if (
                    value.phase in {"stopped", "create_failed"}
                    or value.remote
                    and value.remote.status in {"stopped", "failed", "blocked"}
                    or value.remote
                    and value.remote.status == "done"
                    and value.import_status in {"adopted", "manual_required"}
                ) and not any(
                    c["status"] == "pending"
                    for c in self.repository.commands(value.task_id, value.generation_revision)
                ):
                    continue
                self.tick(value.task_id, value.generation_revision)
            except Exception:
                # 单个任务存储故障记录日志，不中断其他商品的后台查询。
                logger.exception(
                    "生图任务同步失败：%s / %s", value.task_id, value.generation_revision
                )

    async def run(self):
        """独立于页面和 Agent Run 持续查询未结束图片任务。"""
        self._stopping.clear()
        while not self._stopping.is_set():
            try:
                await asyncio.to_thread(self.poll_once)
            except Exception:
                logger.exception("生图任务列表读取失败，%.1f 秒后重新检查", self.poll_seconds)
            try:
                await asyncio.wait_for(self._stopping.wait(), timeout=self.poll_seconds)
            except TimeoutError:
                pass

    def shutdown(self):
        """请求停止本地后台查询，不伪装远端任务已停止。"""
        self._stopping.set()
