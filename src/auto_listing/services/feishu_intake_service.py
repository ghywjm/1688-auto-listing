"""把飞书里待接收的商品交给现有上架流程，建好任务后勾选来源行。"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from hashlib import sha256
from time import monotonic
from typing import cast

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, ValidationError, field_validator

from auto_listing.application.feishu import (
    SHOP_DETAIL_FIELD, FeishuAPIError, FeishuAttachment, FeishuRecord, FeishuRecordSource,
)
from auto_listing.application.ports import (
    AgentSessionRepository,
    SessionAssetRepository,
    TaskRepository,
)
from auto_listing.domain.agent_session import (
    AgentSession,
    ListingAction,
    ListingGoal,
    ProductContext,
    PublishPolicy,
    normalize_sku_colors,
)
from auto_listing.domain.errors import AssetValidationError, TaskNotFoundError, WorkflowInputError
from auto_listing.domain.image_generation import (
    ImageGenerationInput,
    ImageGenerationRecord,
    ImageVariant,
)
from auto_listing.domain.listing_shop import ListingShop
from auto_listing.domain.session_asset import SessionAsset
from auto_listing.domain.task import TaskState
from auto_listing.domain.task_input import MEASUREMENT_SLOTS, InputSlot
from auto_listing.services.agent_session_command_service import (
    AgentSessionCommandService,
    CommandResult,
)

logger = logging.getLogger(__name__)
_SESSION_PREFIX = "sess_feishu_"
_TASK_PREFIX = "FEISHU-"


class _ListingRow(BaseModel):
    """飞书商品字段验证在入队边界完成。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    product_name: str = Field(
        validation_alias=AliasChoices("名称", "名称（聚水潭款式编码）"), min_length=1
    )
    product_images: list[FeishuAttachment] = Field(alias="产品图", min_length=1, max_length=1)
    detail_images: list[FeishuAttachment] = Field(alias="细节图", min_length=1)
    colors: list[str] = Field(alias="sku", min_length=1)
    sku_codes: list[str] = Field(alias="商品编码", min_length=1)
    sku_images: list[FeishuAttachment] = Field(alias="sku图片", min_length=1)
    category: str = Field(alias="类目", min_length=1)
    specs: str = Field(alias="参数规格", min_length=1)
    main_color: str | None = Field(alias="主规格", default=None)
    weights: list[FeishuAttachment] = Field(alias="重量实测图", default_factory=list)
    dimensions: list[FeishuAttachment] = Field(alias="长宽高实测图", default_factory=list)

    @field_validator("weights", "dimensions", mode="before")
    @classmethod
    def optional_measurement_images(cls, value: object) -> object:
        """飞书空附件或空文本统一表示未提供实测图。"""
        return [] if value is None or isinstance(value, str) and not value.strip() else value

    @field_validator("colors", mode="before")
    @classmethod
    def split_colors(cls, value: object) -> list[str]:
        """接受运营在文本单元格中常用的颜色分隔符。"""
        return normalize_sku_colors(value.replace("、", ",") if isinstance(value, str) else value)

    @field_validator("sku_codes", mode="before")
    @classmethod
    def split_codes(cls, value: str) -> list[str]:
        if not isinstance(value, str):
            raise ValueError("商品编码须使用文本列")
        codes = [part.strip() for part in re.split(r"[,，、;；\n]", value.strip())]
        if not all(codes) or len(set(codes)) != len(codes):
            raise ValueError("商品编码不能空缺或重复")
        return codes


class FeishuIntakeService:
    """依次接收飞书记录，标题和属性告一段落后再接收下一件商品。"""

    def __init__(
        self,
        source: FeishuRecordSource,
        sessions: AgentSessionRepository,
        assets: SessionAssetRepository,
        tasks: TaskRepository,
        list_images: Callable[[], list[ImageGenerationRecord]],
        commands: AgentSessionCommandService,
        *,
        received_field: str,
        poll_seconds: float,
        max_active_tasks: int,
        shop_id: str = "jumiao",
    ) -> None:
        """保存入队所需的读取、存储、调度和配额配置。"""
        self.source = source
        self.sessions = sessions
        self.assets = assets
        self.tasks = tasks
        self.list_images = list_images
        self.commands = commands
        self.received_field = received_field
        self.poll_seconds = poll_seconds
        self.max_active_tasks = max_active_tasks
        self.shop_id = shop_id

    async def run(self) -> None:
        """在 API 服务存续期间轮询，临时故障留到下一轮。"""
        try:
            while True:
                next_scan = monotonic() + self.poll_seconds
                try:
                    await self.sync_once()
                except FeishuAPIError as exc:
                    logger.warning("飞书自动入队：%s", exc)
                except Exception:
                    logger.exception("飞书自动入队执行失败")
                await asyncio.sleep(max(0.0, next_scan - monotonic()))
        finally:
            await self.source.aclose()

    async def sync_once(
        self,
        *,
        reserved_task_ids: set[str] | None = None,
    ) -> CommandResult | None:
        """按队列配额恢复一次未完成入队，或接收下一条有效记录。"""
        automatic_images = {
            image.task_id
            for image in self.list_images()
            if image.task_id.startswith(_TASK_PREFIX)
            and image.phase not in {"create_failed", "stopped"}
            and (image.remote is None or image.remote.status in {"queued", "running", "stopping"})
        }
        active_shop_runs = any(
            run.session_id.startswith(_SESSION_PREFIX)
            for run in self.sessions.list_runnable_agent_runs(shop_id=self.shop_id)
        )
        can_receive = (
            len(automatic_images | (reserved_task_ids or set())) < self.max_active_tasks
            and not active_shop_runs
        )
        if can_receive:
            for session in self.sessions.list_unstarted_source_sessions(
                "feishu", shop_id=self.shop_id
            ):
                if session.session_id != self._session_id(session.metadata["source_record_id"]):
                    continue
                if session.active_task_id:
                    try:
                        task = self.tasks.load(session.active_task_id)
                    except TaskNotFoundError:
                        continue
                    if task.state is TaskState.WORKFLOW_STOPPED:
                        continue
                elif not await self.source.detail_images():
                    logger.info("店铺 %s 尚未配置%s，暂缓领取", self.shop_id, SHOP_DETAIL_FIELD)
                    return None
                return await self._submit(session)

        checked_details = False
        unchecked_records = 0
        async for record in self.source.unreceived_records(self.received_field):
            unchecked_records += 1
            session_id = self._session_id(record.record_id)
            if self.sessions.exists(session_id):
                session = self.sessions.load(session_id)
                if session.shop_id != self.shop_id:
                    continue
                task_id = session.active_task_id
                if task_id:
                    await self._mark_received(record.record_id, task_id)
                continue
            if not can_receive or not any(
                value for key, value in record.fields.items() if key != SHOP_DETAIL_FIELD
            ):
                continue
            if not checked_details:
                if not await self.source.detail_images():
                    logger.info("店铺 %s 尚未配置%s，暂缓领取", self.shop_id, SHOP_DETAIL_FIELD)
                    can_receive = False
                    continue
                checked_details = True
            try:
                session = await self._prepare(session_id, record)
            except ValidationError as exc:
                issues = ", ".join(
                    f"{'.'.join(map(str, error['loc']))} {error['msg']}"
                    for error in exc.errors(include_input=False, include_url=False)
                )
                logger.warning("飞书记录 %s 待补资料：%s", record.record_id, issues)
                continue
            except (FeishuAPIError, WorkflowInputError, AssetValidationError, ValueError) as exc:
                logger.warning("飞书记录 %s 暂缓入队：%s", record.record_id, exc)
                continue
            self.sessions.save(session)
            return await self._submit(session)
        logger.info("飞书扫描完成，未勾选 %d 条，本轮新增 0 条任务", unchecked_records)
        return None

    def _session_id(self, record_id: str) -> str:
        """用当前来源表和记录定位首次接收时的 Session。"""
        source_key = f"{self.source.base_token}:{self.source.table_id}:{record_id}"
        return f"{_SESSION_PREFIX}{sha256(source_key.encode()).hexdigest()[:24]}"

    async def _mark_received(self, record_id: str, task_id: str) -> None:
        """回写已建任务的记录，暂时失败的复选框留待下轮补勾。"""
        try:
            await self.source.mark_received(record_id, self.received_field)
        except FeishuAPIError as exc:
            logger.warning("飞书记录 %s 的任务 %s 已创建，勾选待重试，%s", record_id, task_id, exc)
            return
        logger.info("飞书记录 %s 已勾选，任务 %s", record_id, task_id)

    async def _submit(self, session: AgentSession) -> CommandResult:
        """成功提交任务后回写飞书，并用已固定的输入启动首次 Run。"""
        record_id = session.metadata["source_record_id"]
        task_id = session.active_task_id
        if not task_id:
            task_id = f"{_TASK_PREFIX}{session.session_id.removeprefix(_SESSION_PREFIX)}"
            await self.commands.commit_task(session.session_id, task_id=task_id)
            self.sessions.append_event(
                session.session_id,
                "FEISHU_RECORD_ACCEPTED",
                {"record_id": record_id, "task_id": task_id},
            )
        await self._mark_received(record_id, task_id)
        goal = cast(ListingGoal, session.goal)
        result = await self.commands.start_run(
            session.session_id, user_instruction=goal.instruction
        )
        logger.info(
            "飞书记录 %s 已入队，任务 %s", session.metadata["source_record_id"], result.task_id
        )
        return result

    async def _prepare(self, session_id: str, record: FeishuRecord) -> AgentSession:
        """校验商品行，将验真照片与生图素材分开提交。"""
        missing = [
            key for key, value in record.fields.items()
            if key not in (self.received_field, SHOP_DETAIL_FIELD, "重量实测图", "长宽高实测图")
            and (value is None or value == [] or isinstance(value, str) and not value.strip())
        ]
        if missing:
            raise ValueError("待补字段：" + "、".join(missing))
        row = _ListingRow.model_validate(record.fields)
        if len(row.colors) != len(row.sku_images):
            raise ValueError("SKU 颜色与 SKU 图片数量必须相同，按表内顺序对应")
        if len(row.sku_codes) != len(row.colors):
            raise ValueError("商品编码、sku 和 sku图片数量必须相同，按表内顺序对应")
        if row.main_color and row.main_color not in row.colors:
            raise ValueError("「主规格」必须填写已有的 SKU 颜色")

        by_token: dict[str, SessionAsset] = {}
        by_digest: dict[str, SessionAsset] = {}

        async def save_image(attachment: FeishuAttachment, slot: InputSlot) -> SessionAsset:
            """优先复用同一附件，下载后也复用相同字节的图片。"""
            if attachment.file_token not in by_token:
                content = await self.source.download(attachment.file_token)
                digest = sha256(content).hexdigest()
                if digest not in by_digest:
                    by_digest[digest] = self.assets.add(
                        session_id, slot=slot, filename=attachment.name, content=content
                    )
                by_token[attachment.file_token] = by_digest[digest]
            return by_token[attachment.file_token]

        main = await save_image(row.product_images[0], "main")
        detail_ids = dict.fromkeys(
            [(await save_image(item, "detail_image")).asset_id for item in row.detail_images]
        )
        detail_ids.pop(main.asset_id, None)
        sku_assets = [await save_image(item, "sku") for item in row.sku_images]
        if row.main_color:
            main_index = row.colors.index(row.main_color)
        elif len(row.colors) == 1:
            main_index = 0
        else:
            same_image = [
                i for i, asset in enumerate(sku_assets) if asset.asset_id == main.asset_id
            ]
            if len(same_image) != 1:
                raise ValueError("产品图需与一张 SKU 图片相同，或用「主规格」指定对应颜色")
            main_index = same_image[0]
        image_input = ImageGenerationInput(
            product_name=row.product_name,
            product_asset_ids=[main.asset_id],
            front_asset_id=main.asset_id,
            detail_asset_ids=list(detail_ids),
            variants=[
                ImageVariant(
                    client_variant_id=f"sku-{index + 1}",
                    color_name=color,
                    image_asset_id=asset.asset_id if asset.slot == "sku" else None,
                    reference_asset_id=asset.asset_id if asset.slot != "sku" else None,
                    is_main=index == main_index,
                )
                for index, (color, asset) in enumerate(zip(row.colors, sku_assets, strict=True))
            ],
            params={"参数规格": row.specs} if row.specs else {},
        )
        # 未提交记录修正后重试时，快照只纳入这次实际引用的素材。
        used_asset_ids = {asset.asset_id for asset in by_digest.values()}
        for slot, photos in zip(MEASUREMENT_SLOTS, (row.weights, row.dimensions), strict=True):
            for photo in photos:
                asset = self.assets.add(
                    session_id, slot=slot, filename=photo.name,
                    content=await self.source.download(photo.file_token),
                )
                used_asset_ids.add(asset.asset_id)
        for asset in self.assets.list(session_id):
            if asset.asset_id not in used_asset_ids:
                self.assets.delete(session_id, asset.asset_id)

        instruction = f"商品名称为{row.product_name}。"
        if row.category:
            instruction += f"类目为{row.category}。"
        return AgentSession(
            session_id=session_id,
            shop_id=self.shop_id,
            goal=ListingGoal(
                action=ListingAction.CREATE_LISTING,
                publish_policy=PublishPolicy.CONFIRM_BEFORE_PUBLISH,
                instruction=instruction,
            ),
            product_context=ProductContext(
                product_name=row.product_name,
                category_intent=row.category,
                sku_colors=row.colors,
                sku_codes=row.sku_codes,
                image_generation=image_input,
            ),
            metadata={
                "source": "feishu",
                "source_record_id": record.record_id,
            },
        )


class MultiShopIntakeService:
    """轮流扫描启用的店铺，各店来源与未完成任务保持独立。"""

    def __init__(
        self,
        list_shops: Callable[[], list[ListingShop]],
        source_factory: Callable[[ListingShop], FeishuRecordSource],
        sessions: AgentSessionRepository,
        assets: SessionAssetRepository,
        tasks: TaskRepository,
        list_images: Callable[[], list[ImageGenerationRecord]],
        commands: AgentSessionCommandService,
        *,
        poll_seconds: float,
        max_active_tasks: int,
    ) -> None:
        """按轮次读取动态店铺配置，共用任务仓储和生图配额。"""
        self.list_shops = list_shops
        self.source_factory = source_factory
        self.sessions = sessions
        self.assets = assets
        self.tasks = tasks
        self.list_images = list_images
        self.commands = commands
        self.poll_seconds = poll_seconds
        self.max_active_tasks = max_active_tasks
        self._next_shop = 0

    async def run(self) -> None:
        """按固定间隔轮询所有店铺，单店异常留待下一轮。"""
        while True:
            next_scan = monotonic() + self.poll_seconds
            try:
                await self.sync_once()
            except Exception:
                logger.exception("飞书店铺配置读取失败，本轮暂缓接收")
            await asyncio.sleep(max(0.0, next_scan - monotonic()))

    async def sync_once(self) -> list[CommandResult]:
        """轮流处理各店已有恢复任务并新接收商品，飞书故障按店隔离。"""
        shops = self.list_shops()
        if not shops:
            return []
        start = self._next_shop % len(shops)
        ordered_shops = shops[start:] + shops[:start]
        self._next_shop = (start + 1) % len(shops)
        results: list[CommandResult] = []
        accepted_task_ids: set[str] = set()

        for shop in ordered_shops:
            source: FeishuRecordSource | None = None
            try:
                source = self.source_factory(shop)
                intake = FeishuIntakeService(
                    source,
                    self.sessions,
                    self.assets,
                    self.tasks,
                    self.list_images,
                    self.commands,
                    received_field=shop.feishu_ready_field,
                    poll_seconds=self.poll_seconds,
                    max_active_tasks=self.max_active_tasks,
                    shop_id=shop.shop_id,
                )
                result = await intake.sync_once(reserved_task_ids=accepted_task_ids)
                if result is not None:
                    results.append(result)
                    if result.task_id:
                        accepted_task_ids.add(result.task_id)
            except FeishuAPIError as exc:
                logger.warning("店铺 %s 飞书自动接收：%s", shop.shop_id, exc)
            except Exception:
                logger.exception("店铺 %s 飞书自动接收执行失败", shop.shop_id)
            finally:
                if source is not None:
                    try:
                        await source.aclose()
                    except Exception:
                        logger.exception("关闭店铺 %s 飞书连接失败", shop.shop_id)

        return results
