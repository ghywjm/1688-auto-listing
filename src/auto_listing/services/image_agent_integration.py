"""连接只读的生图模块：父图拥有执行断点，生图模块拥有图位和图片。"""

from hashlib import sha256

from langgraph.graph import END, START, StateGraph
from langgraph.config import get_config
from typing_extensions import TypedDict

from auto_listing.domain.ai_workflows import ImageGroups
from auto_listing.domain.agent_session import ListingExecutionInput


class ImageIntegrationState(TypedDict, total=False):
    """父子图之间共享的任务关联与交付字段。"""
    listing_task_id: str
    session_id: str
    parent_thread_id: str
    task_id: str
    run_no: int
    inputs: dict
    inputs_validated: bool
    flags: dict
    result: dict
    image_result: ImageGroups


class ImageAgentIntegration:
    """装配生图子图并转换上架素材与审核决定。"""
    def __init__(self, runtime, sessions, assets, artifacts):
        """将输入准备、生图和成品收集接入同一子图。"""
        from image_agent.flow.main_graph import build_graph

        self.runtime = runtime
        self.sessions, self.assets, self.artifacts = sessions, assets, artifacts
        graph = StateGraph(ImageIntegrationState)
        graph.add_node("prepare_images", self.prepare)
        graph.add_node("image_agent", build_graph(runtime).compile())
        graph.add_node("collect_images", self.collect)
        graph.add_edge(START, "prepare_images")
        graph.add_edge("prepare_images", "image_agent")
        graph.add_edge("image_agent", "collect_images")
        graph.add_edge("collect_images", END)
        self.graph = graph.compile()

    def prepare(self, state):
        """从已提交输入建立生图任务，不猜测 SKU 素材关联。"""
        from image_agent.flow.entry import create_task_state

        listing_id = state["listing_task_id"]
        task_id = "it_" + sha256(listing_id.encode()).hexdigest()[:24]
        store = self.runtime.store
        try:
            task = store.get_task(task_id)
        except KeyError:
            task = None
        if task is not None:
            if task["flags"].get("parent_thread_id") != state["parent_thread_id"]:
                raise ValueError("生图任务属于其他父图")
            self.artifacts.write_json(listing_id, "image_agent/task.json", {"task_id": task_id, "inputs": task["input"]})
            return {"task_id": task_id, "run_no": task["run_no"], "inputs": task["input"], "inputs_validated": True, "flags": task["flags"]}

        session = self.sessions.load(state["session_id"])
        intent = next(row for row in self.sessions.list_commit_intents(session.session_id) if row.task_id == listing_id)
        context = ListingExecutionInput.model_validate_json(intent.execution_input_json)
        assets = self.assets.list(session.session_id)
        by_id = {asset.asset_id: asset for asset in assets}
        selected = context.sku_image_bindings
        if set(selected) != set(context.sku_colors):
            raise ValueError("请为每个 SKU 颜色明确选择对应的原图")
        if any(asset_id not in by_id or by_id[asset_id].slot not in {"main", "sku", "detail_image"} for asset_id in selected.values()):
            raise ValueError("SKU 绑定的原图不存在或不是商品图片，请重新选择")
        products = [asset for asset in assets if asset.slot == "main"]
        details = [asset for asset in assets if asset.slot == "detail_image"]
        ids, by_digest = {}, {}
        for asset in [*products, *details]:
            source = "product" if asset.slot == "main" else "detail_input"
            ids[asset.asset_id] = store.save_image(self.assets.read(asset), source)
            by_digest[asset.sha256] = ids[asset.asset_id]
        skus = []
        for index, color in enumerate(context.sku_colors):
            asset = by_id[selected[color]]
            row = {"color_name": color, "is_main": index == 0}
            if asset.sha256 in by_digest:
                row["reference_image_id"] = by_digest[asset.sha256]
            else:
                row["image_id"] = store.save_image(self.assets.read(asset), "sku_input")
            skus.append(row)
        inputs = {
            "product_name": context.product_name,
            "product_image_ids": [ids[asset.asset_id] for asset in products],
            "detail_image_ids": [ids[asset.asset_id] for asset in details],
            "skus": skus,
        }
        initial = create_task_state(self.runtime, inputs, task_id, parent_thread_id=state["parent_thread_id"])
        self.artifacts.write_json(listing_id, "image_agent/task.json", {"task_id": task_id, "inputs": inputs})
        return initial

    def collect(self, state):
        """按正式交付图位保存原始成品并绑定 SKU 颜色。"""
        store = self.runtime.store
        targets = {row["image_key"]: row for row in store.targets(state["task_id"])}
        main, detail, sku, bindings = [], [], [], {}
        for item in state["result"]["images"]:
            key, image_id = item["image_key"], item["image_id"]
            info = store.image_info([image_id])[image_id]
            suffix = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}[info["mime"]]
            path = str(self.artifacts.write_bytes(state["listing_task_id"], f"image_agent/media/{image_id}.{suffix}", store.read_image(image_id)))
            if item["image_type"] == "sku":
                sku.append(path)
                index = targets[key]["plan"]["sku_index"] - 1
                bindings[state["inputs"]["skus"][index]["color_name"]] = path
            elif key.startswith("main_"):
                main.append(path)
            elif key.startswith("detail_"):
                detail.append(path)
        groups = ImageGroups(
            image_urls=main + detail + sku,
            image_urls_id=[str(len(main)), str(len(detail)), str(len(sku))],
            main_images=main, detail_images=detail, sku_images=sku,
            sku_image_bindings=bindings,
            complete=state["result"]["complete"],
            issues=[f"放弃图位：{key}" for key in state["result"]["dropped"]],
        )
        self.artifacts.write_json(state["listing_task_id"], "image_agent/delivery.json", groups.model_dump(mode="json"))
        return {"image_result": groups}

    async def __call__(self, state):
        """继承父图 checkpoint 与事件配置执行生图子图。"""
        config = get_config()
        config = {**config, "recursion_limit": 100, "metadata": {**config.get("metadata", {}), "listing_scope": "images"}}
        output = await self.graph.ainvoke({
            "listing_task_id": state["task_id"], "session_id": state["session_id"],
            "parent_thread_id": config["configurable"]["thread_id"],
        }, config=config)
        return output["image_result"]

    def review_snapshot(self, task_id):
        """读取当前任务的候选图、尝试和未决请求。"""
        reference = self.artifacts.read_json(task_id, "image_agent/task.json")
        store = self.runtime.store
        return {
            "task_id": reference["task_id"],
            "targets": store.targets(reference["task_id"]),
            "attempts": {row["image_key"]: store.attempts(reference["task_id"], row["image_key"]) for row in store.targets(reference["task_id"])},
            "has_unresolved_requests": bool(store.unresolved_requests(reference["task_id"])),
        }

    def prepare_review(self, task_id, decision):
        """在审核入口按生图契约校验决定并生成更新。"""
        from image_agent.schemas.inputs import ReviewInput
        from image_agent.flow.nodes.final_review import review_updates

        current = self.review_snapshot(task_id)
        if current["has_unresolved_requests"]:
            raise ValueError("生图存在结果未决的外部请求，请先在生图项目核实")
        value = ReviewInput.model_validate(decision)
        updates = review_updates(value, current["targets"], current["attempts"])
        return {"value": value.model_dump(), "updates": updates}
