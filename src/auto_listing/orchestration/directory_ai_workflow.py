"""把受限本地目录输入转换后委托给既有 AI 工作流。"""

from pathlib import Path
from typing import Protocol

from pydantic import BaseModel

from auto_listing.domain.ai_workflows import (
    ImageWorkflowInput,
    RemoteRunResult,
    TitleWorkflowInput,
)
from auto_listing.domain.directory_workflows import (
    DirectoryImageWorkflowInput,
    DirectoryTitleWorkflowInput,
)
from auto_listing.services.input_image_service import (
    InputDirectoryResolver,
    discover_coze_input_images,
    encode_bailian_main_images,
)


class AiWorkflowSubmitter(Protocol):
    """声明目录适配器委托既有 AI 工作流所需的最小能力。"""

    def submit_title(
        self,
        task_id: str,
        value: TitleWorkflowInput,
        *,
        input_snapshot: BaseModel | None = None,
    ) -> RemoteRunResult:
        """提交标题远程任务并允许单独指定审计快照。"""
        ...

    def submit_images(
        self,
        task_id: str,
        value: ImageWorkflowInput,
        *,
        input_snapshot: BaseModel | None = None,
    ) -> RemoteRunResult:
        """提交图片远程任务并允许单独指定审计快照。"""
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
        input_directory = self.input_resolver.resolve(value.input_ref)
        remote_input = TitleWorkflowInput(
            image_url=encode_bailian_main_images(input_directory),
            **value.model_dump(exclude={"input_ref"}),
        )
        return self.ai_workflow.submit_title(
            task_id,
            remote_input,
            input_snapshot=value,
        )

    def submit_images(
        self,
        task_id: str,
        value: DirectoryImageWorkflowInput,
    ) -> RemoteRunResult:
        """扫描目录图片后委托既有 Coze 图片提交。"""
        input_directory = self.input_resolver.resolve(value.input_ref)
        remote_input = ImageWorkflowInput.model_validate(
            {
                **discover_coze_input_images(input_directory),
                **value.model_dump(exclude={"input_ref"}, by_alias=True),
            }
        )
        return self.ai_workflow.submit_images(
            task_id,
            remote_input,
            input_snapshot=value,
        )
