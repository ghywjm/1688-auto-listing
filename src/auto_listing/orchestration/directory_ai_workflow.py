"""把受限本地目录输入转换后委托给既有 AI 工作流。"""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, ValidationError

from auto_listing.domain.ai_workflows import (
    ImageGroups,
    ImageWorkflowInput,
    RemoteRunResult,
    RemoteRunStatus,
    TitleWorkflowInput,
)
from auto_listing.domain.attribute_workflows import AttributeWorkflowTaskInputV2
from auto_listing.domain.directory_workflows import (
    DirectoryAttributeWorkflowInput,
    DirectoryInputManifest,
    DirectoryImageWorkflowInput,
    DirectoryTitleWorkflowInput,
    DirectoryWorkflowParameters,
    DirectoryWorkflowReference,
)
from auto_listing.domain.errors import (
    AssetPendingError,
    ExternalConfigurationError,
    ExternalWorkflowError,
    WorkflowInputError,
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

    def load_title_input_snapshot(self, task_id: str) -> object:
        """读取标题分支已锁定的目录输入快照。"""
        ...

    def retry_title_deferred(
        self,
        task_id: str,
        failed: RemoteRunResult,
        input_snapshot: BaseModel,
        prepare: Callable[[], tuple[TitleWorkflowInput, BaseModel]],
    ) -> RemoteRunResult:
        """在目录输入重建成功后提交一次标题重试。"""
        ...


class AttributeWorkflowSubmitter(Protocol):
    """声明目录适配器提交属性工作流所需的预处理边界。"""

    def submit_prepared(
        self,
        task_id: str,
        value: AttributeWorkflowTaskInputV2,
        biz_params: dict[str, object],
        manifest: DirectoryInputManifest,
    ) -> RemoteRunResult:
        """提交真实百炼入参，同时仅持久化无 Base64 的输入证据。"""
        ...

    def load_input_snapshot(self, task_id: str) -> object:
        """读取属性分支已锁定的 V2 输入快照。"""
        ...

    def retry_prepared(
        self,
        task_id: str,
        failed: RemoteRunResult,
        value: AttributeWorkflowTaskInputV2,
        biz_params: dict[str, object],
        manifest: DirectoryInputManifest,
    ) -> RemoteRunResult:
        """用目录层重建的真实参数安全重提属性执行。"""
        ...


class ImageDirectoryCapability:
    """把 Agent 任务目录适配为一次 Coze 图片提交或查询 tick。"""

    def __init__(
        self,
        workflow: object,
        input_root: Path,
        *,
        retry_after_seconds: float = 10.0,
    ) -> None:
        if retry_after_seconds < 0:
            raise ValueError("图片轮询间隔不能为负数")
        self.workflow = workflow
        self.input_resolver = InputDirectoryResolver(input_root)
        self.retry_after_seconds = retry_after_seconds

    def __call__(self, state: dict[str, object]) -> ImageGroups:
        task_id = str(state.get("task_id") or "").strip()
        if not task_id:
            raise WorkflowInputError("图片能力缺少 ListingTask ID")
        if self.workflow.has_image_groups(task_id):
            return self.workflow.load_image_groups(task_id)

        if self.workflow.has_image_submission(task_id):
            result = self.workflow.refresh_images(task_id)
        else:
            result = self._submit(task_id, state)

        if result.status is RemoteRunStatus.COMPLETED:
            if not self.workflow.has_image_groups(task_id):
                result = self.workflow.refresh_images(task_id)
            if self.workflow.has_image_groups(task_id):
                return self.workflow.load_image_groups(task_id)
        if result.status in {RemoteRunStatus.QUEUED, RemoteRunStatus.RUNNING}:
            raise AssetPendingError(
                "图片任务等待外部完成",
                retry_after_seconds=self.retry_after_seconds,
            )
        raise ExternalWorkflowError(
            result.error_message or f"Coze 图片任务失败：{result.status.value}"
        )

    def _submit(
        self,
        task_id: str,
        state: dict[str, object],
    ) -> RemoteRunResult:
        input_directory = self.input_resolver.resolve(task_id)
        input_snapshot = DirectoryImageWorkflowInput(
            input_ref=task_id,
            parameters=str(state.get("image_instruction") or ""),
            platform="1688",
            Product_Name=str(state.get("product_name") or ""),
            filename=str(state.get("product_code") or ""),
        )
        prepared_inputs: list[PreparedCozeInputImages] = []

        def prepare() -> tuple[ImageWorkflowInput, BaseModel]:
            prepared = prepare_coze_input_images(input_directory)
            prepared_inputs.append(prepared)
            remote_input = ImageWorkflowInput.model_validate(
                {
                    **prepared.parameters,
                    **input_snapshot.model_dump(
                        exclude={"input_ref"},
                        by_alias=True,
                    ),
                }
            )
            manifest = DirectoryInputManifest(
                input_ref=task_id,
                files=prepared.files,
            )
            return remote_input, manifest

        try:
            return self.workflow.submit_images_deferred(
                task_id,
                input_snapshot,
                prepare,
            )
        finally:
            for prepared in prepared_inputs:
                prepared.cleanup()


class DirectoryAiWorkflow:
    """将安全目录引用适配为现有百炼和 Coze 输入。"""

    def __init__(
        self,
        ai_workflow: AiWorkflowSubmitter | None,
        input_root: Path,
        *,
        attribute_ai_workflow: AttributeWorkflowSubmitter | None = None,
    ) -> None:
        """保存既有工作流并创建受输入根目录约束的解析器。"""
        self.ai_workflow = ai_workflow
        self.attribute_ai_workflow = attribute_ai_workflow
        self.input_resolver = InputDirectoryResolver(input_root)

    def submit_title(
        self,
        task_id: str,
        value: DirectoryWorkflowReference,
    ) -> RemoteRunResult:
        """编码目录主图后委托既有百炼标题提交。"""
        if self.ai_workflow is None:
            raise ExternalConfigurationError("百炼标题目录工作流尚未配置")
        input_directory = self.input_resolver.resolve(value.input_ref)
        parameters = _load_workflow_parameters(input_directory)
        input_snapshot = DirectoryTitleWorkflowInput(
            input_ref=value.input_ref,
            **parameters.title.model_dump(),
        )

        def prepare() -> tuple[TitleWorkflowInput, BaseModel]:
            """仅在底层幂等预检未命中时读取并编码本地图片。"""
            prepared = prepare_bailian_main_images(input_directory)
            remote_input = TitleWorkflowInput(
                image_url=prepared.image_urls,
                **input_snapshot.model_dump(exclude={"input_ref"}),
            )
            manifest = DirectoryInputManifest(
                input_ref=value.input_ref,
                files=prepared.files,
            )
            return remote_input, manifest

        return self.ai_workflow.submit_title_deferred(task_id, input_snapshot, prepare)

    def retry_title(
        self,
        task_id: str,
        failed: RemoteRunResult,
    ) -> RemoteRunResult:
        """从已锁定目录快照重新读取主图，并安全重提失败的标题执行。"""
        if self.ai_workflow is None:
            raise ExternalConfigurationError("百炼标题目录工作流尚未配置")
        try:
            input_snapshot = DirectoryTitleWorkflowInput.model_validate(
                self.ai_workflow.load_title_input_snapshot(task_id)
            )
        except ValidationError as exc:
            raise WorkflowInputError(
                f"标题工作流已锁定目录输入快照无效：{exc}"
            ) from exc
        input_directory = self.input_resolver.resolve(input_snapshot.input_ref)
        parameters = _load_workflow_parameters(input_directory)
        current_snapshot = DirectoryTitleWorkflowInput(
            input_ref=input_snapshot.input_ref,
            **parameters.title.model_dump(),
        )
        if current_snapshot != input_snapshot:
            raise WorkflowInputError("标题工作流目录参数与已锁定输入快照不一致")

        def prepare() -> tuple[TitleWorkflowInput, BaseModel]:
            """在预算预留以前重新读取图片并生成可审计输入清单。"""
            prepared = prepare_bailian_main_images(input_directory)
            remote_input = TitleWorkflowInput(
                image_url=prepared.image_urls,
                **input_snapshot.model_dump(exclude={"input_ref"}),
            )
            manifest = DirectoryInputManifest(
                input_ref=input_snapshot.input_ref,
                files=prepared.files,
            )
            return remote_input, manifest

        return self.ai_workflow.retry_title_deferred(
            task_id,
            failed,
            input_snapshot,
            prepare,
        )

    def submit_attributes(
        self,
        task_id: str,
        value: DirectoryAttributeWorkflowInput,
    ) -> RemoteRunResult:
        """读取 workflow.json 的 shuxing 节和标题共同主图并映射属性工作流入参。"""
        if self.attribute_ai_workflow is None:
            raise ExternalConfigurationError("百炼属性目录工作流尚未配置")
        input_directory = self.input_resolver.resolve(value.input_ref)
        parameters = _load_workflow_parameters(input_directory)
        prepared = prepare_bailian_main_images(input_directory)
        remote_input = AttributeWorkflowTaskInputV2(
            job_id=task_id,
            product_code=value.product_code,
            product_name=parameters.shuxing.product_name,
            input_ref=value.input_ref,
            facts={"lieu": parameters.shuxing.lieu},
        )
        manifest = DirectoryInputManifest(
            input_ref=value.input_ref,
            files=prepared.files,
        )
        return self.attribute_ai_workflow.submit_prepared(
            task_id,
            remote_input,
            {
                "image": [
                    {"name": f"image-{i + 1}.jpg", "url": url}
                    for i, url in enumerate(prepared.image_urls)
                ],
                "lieu": parameters.shuxing.lieu,
                "product_name": parameters.shuxing.product_name,
            },
            manifest,
        )

    def retry_attributes(
        self,
        task_id: str,
        failed: RemoteRunResult,
    ) -> RemoteRunResult:
        """从已锁定属性快照重新读取主图，并安全重提失败执行。"""
        if self.attribute_ai_workflow is None:
            raise ExternalConfigurationError("百炼属性目录工作流尚未配置")
        try:
            input_snapshot = AttributeWorkflowTaskInputV2.model_validate(
                self.attribute_ai_workflow.load_input_snapshot(task_id)
            )
        except ValidationError as exc:
            raise WorkflowInputError(
                f"属性工作流已锁定输入快照无效：{exc}"
            ) from exc
        input_directory = self.input_resolver.resolve(input_snapshot.input_ref)
        parameters = _load_workflow_parameters(input_directory)
        current_snapshot = AttributeWorkflowTaskInputV2(
            job_id=task_id,
            product_code=input_snapshot.product_code,
            product_name=parameters.shuxing.product_name,
            input_ref=input_snapshot.input_ref,
            facts={"lieu": parameters.shuxing.lieu},
        )
        if current_snapshot != input_snapshot:
            raise WorkflowInputError("属性工作流目录参数与已锁定输入快照不一致")
        prepared = prepare_bailian_main_images(input_directory)
        manifest = DirectoryInputManifest(
            input_ref=input_snapshot.input_ref,
            files=prepared.files,
        )
        return self.attribute_ai_workflow.retry_prepared(
            task_id,
            failed,
            input_snapshot,
            {
                "image": [
                    {"name": f"image-{i + 1}.jpg", "url": url}
                    for i, url in enumerate(prepared.image_urls)
                ],
                "lieu": parameters.shuxing.lieu,
                "product_name": parameters.shuxing.product_name,
            },
            manifest,
        )

    def submit_images(
        self,
        task_id: str,
        value: DirectoryWorkflowReference,
    ) -> RemoteRunResult:
        """扫描目录图片后委托既有 Coze 图片提交。"""
        if self.ai_workflow is None:
            raise ExternalConfigurationError("Coze 图片目录工作流尚未配置")
        input_directory = self.input_resolver.resolve(value.input_ref)
        parameters = _load_workflow_parameters(input_directory)
        input_snapshot = DirectoryImageWorkflowInput.model_validate(
            {
                "input_ref": value.input_ref,
                **parameters.images.model_dump(by_alias=True),
            }
        )
        prepared_inputs: list[PreparedCozeInputImages] = []

        def prepare() -> tuple[ImageWorkflowInput, BaseModel]:
            """仅在底层幂等预检未命中时扫描并校验本地图片。"""
            prepared = prepare_coze_input_images(input_directory)
            prepared_inputs.append(prepared)
            remote_input = ImageWorkflowInput.model_validate(
                {
                    **prepared.parameters,
                    **input_snapshot.model_dump(
                        exclude={"input_ref"}, by_alias=True
                    ),
                }
            )
            manifest = DirectoryInputManifest(
                input_ref=value.input_ref,
                files=prepared.files,
            )
            return remote_input, manifest

        try:
            return self.ai_workflow.submit_images_deferred(
                task_id,
                input_snapshot,
                prepare,
            )
        finally:
            for prepared in prepared_inputs:
                prepared.cleanup()


def _load_workflow_parameters(input_directory: Path) -> DirectoryWorkflowParameters:
    """读取并严格校验商品目录中的 workflow.json。"""
    path = input_directory / "workflow.json"
    if path.is_symlink():
        raise WorkflowInputError(f"工作流参数文件不得是符号链接：{path}")
    try:
        content = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise WorkflowInputError(f"工作流参数文件 workflow.json 不存在：{path}") from exc
    except UnicodeDecodeError as exc:
        raise WorkflowInputError(
            f"工作流参数文件 workflow.json 必须使用 UTF-8 编码：{path}"
        ) from exc
    except OSError as exc:
        raise WorkflowInputError(f"工作流参数文件 workflow.json 不可读取：{path}") from exc

    try:
        payload = json.loads(content)
    except json.JSONDecodeError as exc:
        raise WorkflowInputError(
            f"工作流参数文件 workflow.json 不是合法 JSON：第 {exc.lineno} 行第 {exc.colno} 列"
        ) from exc

    try:
        return DirectoryWorkflowParameters.model_validate(payload)
    except ValidationError as exc:
        raise WorkflowInputError(f"工作流参数文件 workflow.json 字段校验失败：{exc}") from exc
