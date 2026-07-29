"""把受限本地目录输入转换后委托给既有 AI 工作流。"""

from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel

from auto_listing.domain.ai_workflows import (
    ImageWorkflowInput,
    RemoteRunResult,
    TitleWorkflowInput,
)
from auto_listing.domain.directory_workflows import (
    DirectoryInputManifest,
    DirectoryImageWorkflowInput,
    DirectoryTitleWorkflowInput,
)
from auto_listing.services.input_image_service import (
    InputDirectoryResolver,
    PreparedCozeInputImages,
    prepare_bailian_main_images,
    prepare_coze_input_images,
)


class AiWorkflowSubmitter(Protocol):
    """声明目录适配器委托既有 AI 工作流所需的最小能力。"""

    def submit_title_deferred(
        self,
        task_id: str,
        input_snapshot: BaseModel,
        prepare: Callable[[], tuple[TitleWorkflowInput, BaseModel]],
    ) -> RemoteRunResult:
        """延迟构建并提交标题远程任务。"""
        ...

    def submit_images_deferred(
        self,
        task_id: str,
        input_snapshot: BaseModel,
        prepare: Callable[[], tuple[ImageWorkflowInput, BaseModel]],
    ) -> RemoteRunResult:
        """延迟构建并提交图片远程任务。"""
        ...


class DirectoryAiWorkflow:
    """将安全目录引用适配为现有百炼和 Coze 输入。"""

    def __init__(self, ai_workflow: AiWorkflowSubmitter, input_root: Path) -> None:
        """保存既有工作流并创建受输入根目录约束的解析器。"""
        self.ai_workflow = ai_workflow
        self.input_resolver = InputDirectoryResolver(input_root)

    def submit_title(
        self,
        task_id: str,
        value: DirectoryTitleWorkflowInput,
    ) -> RemoteRunResult:
        """编码目录主图后委托既有百炼标题提交。"""

        def prepare() -> tuple[TitleWorkflowInput, BaseModel]:
            """仅在底层幂等预检未命中时读取并编码本地图片。"""
            input_directory = self.input_resolver.resolve(value.input_ref)
            prepared = prepare_bailian_main_images(input_directory)
            remote_input = TitleWorkflowInput(
                image_url=prepared.image_urls,
                **value.model_dump(exclude={"input_ref"}),
            )
            manifest = DirectoryInputManifest(
                input_ref=value.input_ref,
                files=prepared.files,
            )
            return remote_input, manifest

        return self.ai_workflow.submit_title_deferred(task_id, value, prepare)

    def submit_images(
        self,
        task_id: str,
        value: DirectoryImageWorkflowInput,
    ) -> RemoteRunResult:
        """扫描目录图片后委托既有 Coze 图片提交。"""
        prepared_inputs: list[PreparedCozeInputImages] = []

        def prepare() -> tuple[ImageWorkflowInput, BaseModel]:
            """仅在底层幂等预检未命中时扫描并校验本地图片。"""
            input_directory = self.input_resolver.resolve(value.input_ref)
            prepared = prepare_coze_input_images(input_directory)
            prepared_inputs.append(prepared)
            remote_input = ImageWorkflowInput.model_validate(
                {
                    **prepared.parameters,
                    **value.model_dump(exclude={"input_ref"}, by_alias=True),
                }
            )
            manifest = DirectoryInputManifest(
                input_ref=value.input_ref,
                files=prepared.files,
            )
            return remote_input, manifest

        try:
            return self.ai_workflow.submit_images_deferred(task_id, value, prepare)
        finally:
            for prepared in prepared_inputs:
                prepared.cleanup()
