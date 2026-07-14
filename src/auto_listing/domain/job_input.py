"""定义单任务 YAML 文件的安全输入模型和加载入口。"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from auto_listing.domain.ai_workflows import ImageWorkflowInput, TitleWorkflowInput
from auto_listing.domain.errors import YamlRunnerError


class CategoryYamlInput(BaseModel):
    """保存首次联调所需的类目搜索关键词。"""

    model_config = ConfigDict(extra="forbid")

    keyword: str = Field(min_length=1, max_length=100)


class CozeYamlInput(BaseModel):
    """保存可选的 Coze 图片工作流业务入参，不包含任何凭证。"""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    enabled: bool = False
    input_directory: Path | None = None
    category: str = ""
    main_image: list[str] = Field(default_factory=list)
    detail_image: list[str] = Field(default_factory=list)
    parameters: str = ""
    comimage: list[str] = Field(default_factory=list)
    sku_info: list[str] = Field(default_factory=list)
    platform: str = "1688"
    product_name: str = Field(default="", alias="Product_Name")
    filename: str = ""
    moban: str = ""

    @model_validator(mode="after")
    def validate_enabled_input(self) -> CozeYamlInput:
        """启用分支时立即验证正式 Coze 输入契约。"""
        if self.input_directory is not None and any(
            (
                self.main_image,
                self.detail_image,
                self.comimage,
                self.sku_info,
                self.moban,
            )
        ):
            raise ValueError("input_directory 不能同时与手工图片字段填写")
        if self.enabled:
            if self.input_directory is None:
                self.to_workflow_input()
            else:
                self._build_workflow_input(
                    {
                        "main_image": [],
                        "detail_image": [],
                        "comimage": [],
                        "sku_info": [],
                        "moban": "",
                    }
                )
        return self

    def to_workflow_input(
        self,
        discovered_images: Mapping[str, object] | None = None,
    ) -> ImageWorkflowInput | None:
        """在启用时转换为现有图片工作流输入，否则返回空值。"""
        if not self.enabled:
            return None
        if self.input_directory is not None:
            if discovered_images is None:
                raise YamlRunnerError("Coze 目录图片尚未发现，不能生成工作流输入")
            return self._build_workflow_input(discovered_images)
        return self._build_workflow_input(
            {
                "main_image": self.main_image,
                "detail_image": self.detail_image,
                "comimage": self.comimage,
                "sku_info": self.sku_info,
                "moban": self.moban,
            }
        )

    def _build_workflow_input(
        self,
        images: Mapping[str, object],
    ) -> ImageWorkflowInput:
        """合并非图片字段与已选定的图片来源。"""
        return ImageWorkflowInput(
            category=self.category,
            main_image=images["main_image"],
            detail_image=images["detail_image"],
            parameters=self.parameters,
            comimage=images["comimage"],
            sku_info=images["sku_info"],
            platform=self.platform,
            Product_Name=self.product_name,
            filename=self.filename,
            moban=images["moban"],
        )


class BailianYamlInput(BaseModel):
    """保存可选的百炼标题工作流业务入参，不包含任何凭证。"""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    input_directory: Path | None = None
    image_url: list[str] = Field(default_factory=list)
    product_info: str = ""
    current_title: str = ""
    task_type: str = "generate"
    max_results: int = 10
    top_k: int = 8
    candidate_count: int = 8
    brand_name: str = ""

    @model_validator(mode="after")
    def validate_enabled_input(self) -> BailianYamlInput:
        """启用分支时立即验证正式百炼输入契约。"""
        if self.input_directory is not None and self.image_url:
            raise ValueError("input_directory 不能同时与 image_url 填写")
        if self.enabled:
            if self.input_directory is None:
                self.to_workflow_input()
        return self

    def to_workflow_input(
        self,
        resolved_image_urls: list[str] | None = None,
    ) -> TitleWorkflowInput | None:
        """在启用时转换为现有标题工作流输入，否则返回空值。"""
        if not self.enabled:
            return None
        image_urls = resolved_image_urls
        if image_urls is None:
            if self.input_directory is not None:
                raise YamlRunnerError("百炼目录图片尚未准备，不能生成工作流输入")
            image_urls = self.image_url
        return TitleWorkflowInput(
            image_url=image_urls,
            product_info=self.product_info,
            current_title=self.current_title,
            task_type=self.task_type,
            max_results=self.max_results,
            top_k=self.top_k,
            candidate_count=self.candidate_count,
            brand_name=self.brand_name,
        )


class JobYamlInput(BaseModel):
    """聚合一个商品任务的类目和可选 AI 工作流输入。"""

    model_config = ConfigDict(extra="forbid")

    job_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    category: CategoryYamlInput
    coze: CozeYamlInput = Field(default_factory=CozeYamlInput)
    bailian: BailianYamlInput = Field(default_factory=BailianYamlInput)


def load_job_input(path: Path) -> JobYamlInput:
    """安全读取 UTF-8 YAML 并返回经过严格校验的任务输入。"""
    try:
        path = Path(path)
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise ValueError("任务 YAML 根节点必须是对象")
        job_input = JobYamlInput.model_validate(value)
        coze_directory = job_input.coze.input_directory
        if coze_directory is not None and not coze_directory.is_absolute():
            resolved_coze = job_input.coze.model_copy(
                update={"input_directory": (path.parent / coze_directory).resolve()}
            )
            job_input = job_input.model_copy(update={"coze": resolved_coze})
        bailian_directory = job_input.bailian.input_directory
        if bailian_directory is not None and not bailian_directory.is_absolute():
            resolved_bailian = job_input.bailian.model_copy(
                update={
                    "input_directory": (path.parent / bailian_directory).resolve()
                }
            )
            job_input = job_input.model_copy(update={"bailian": resolved_bailian})
        return job_input
    except (OSError, UnicodeError, yaml.YAMLError, ValueError) as exc:
        raise YamlRunnerError(f"读取任务 YAML 失败：{exc}") from exc
