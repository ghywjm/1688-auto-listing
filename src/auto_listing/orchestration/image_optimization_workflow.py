"""编排图片人工审核和优化的工作流。"""

from pathlib import Path

from auto_listing.adapters.coze_client import CozeAsyncClient
from auto_listing.application.ports import DraftRepository, TaskRepository
from auto_listing.domain.draft import ImageOptimizationTarget, ProductDraft
from auto_listing.services.image_optimization_service import ImageOptimizationService


class ImageOptimizationWorkflow:
    """协调图片审核、优化请求和草稿更新。"""

    def __init__(
        self,
        task_repository: TaskRepository,
        draft_repository: DraftRepository,
        service: ImageOptimizationService,
        coze_client: CozeAsyncClient | None = None,
        coze_workflow_id: str = "",
        output_dir: Path | None = None,
    ) -> None:
        """保存任务、草稿仓储和优化服务。"""
        self._task_repository = task_repository
        self._draft_repository = draft_repository
        self._service = service
        self._coze_client = coze_client
        self._coze_workflow_id = coze_workflow_id
        self._output_dir = output_dir

    def submit_optimization(
        self,
        job_id: str,
        targets: list[ImageOptimizationTarget],
    ) -> ProductDraft:
        """提交图片优化请求，调用 Coze 工作流重新生成，并回填新图片。"""
        # 加载任务和草稿
        self._task_repository.load(job_id)
        draft = self._draft_repository.load(job_id)

        # 标记优化目标
        updated = self._service.submit_optimization_request(draft, targets)

        # 如果配置了 Coze 客户端，立即调用优化工作流
        if self._coze_client and self._coze_workflow_id:
            updated = self._run_coze_optimization(updated, targets)

        # 保存草稿（乐观锁）
        return self._draft_repository.save(updated, expected_revision=draft.revision)

    def approve_images(self, job_id: str) -> ProductDraft:
        """审核通过，标记图片已确认。"""
        # 加载任务和草稿
        self._task_repository.load(job_id)
        draft = self._draft_repository.load(job_id)

        # 标记审核通过
        updated = self._service.approve_images(draft)

        # 保存草稿（乐观锁）
        return self._draft_repository.save(updated, expected_revision=draft.revision)

    def _run_coze_optimization(
        self,
        draft: ProductDraft,
        targets: list[ImageOptimizationTarget],
    ) -> ProductDraft:
        """调用 Coze 图片工作流（优化模式）并回填新图片。"""
        # 构建槽位到URL的映射
        slot_to_url = self._service.get_slot_to_url_mapping(draft)

        # 组装 optimization_items 数组
        optimization_items = []
        for target in targets:
            if target.slot not in slot_to_url:
                raise ValueError(f"槽位 {target.slot} 在草稿中不存在")

            # 组装问题描述
            issue = ", ".join(target.reason_tags)
            if target.reason_text:
                issue += f": {target.reason_text}"

            # 解析参考图路径（转换为绝对路径）
            reimage_paths = []
            for ref_path in target.reference_images:
                if self._output_dir and not Path(ref_path).is_absolute():
                    # 相对路径，拼接 output_dir
                    reimage_paths.append(str(self._output_dir / ref_path))
                else:
                    reimage_paths.append(ref_path)

            optimization_items.append({
                "image": slot_to_url[target.slot],  # 原图URL
                "issue": issue,                      # 问题描述
                "reimage": reimage_paths,            # 参考图路径列表
            })

        # 调用 Coze 图片工作流（优化模式）
        # 注意：这里需要等待工作流完成，可能需要轮询
        # 暂时先提交，后续需要实现轮询逻辑
        parameters = {
            "job_id": draft.job_id,
            "optimization_items": optimization_items,
            # TODO: 可能还需要传递其他上下文参数
        }

        # 上传本地图片文件（如果有）
        parameters = self._coze_client.upload_parameters(parameters)

        # 提交工作流
        run_result = self._coze_client.submit(self._coze_workflow_id, parameters)

        # TODO: 实现轮询等待工作流完成
        # TODO: 解析返回结果，按槽位名回填新图片
        # 这里暂时返回未修改的草稿，后续完善

        return draft
