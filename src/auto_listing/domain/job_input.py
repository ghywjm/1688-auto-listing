"""定义单任务 YAML 文件的安全输入模型和加载入口。"""

from __future__ import annotations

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
        if self.enabled:
            self.to_workflow_input()
        return self

    def to_workflow_input(self) -> ImageWorkflowInput | None:
        """在启用时转换为现有图片工作流输入，否则返回空值。"""
        if not self.enabled:
            return None
        return ImageWorkflowInput(
            category=self.category,
            main_image=self.main_image,
            detail_image=self.detail_image,
            parameters=self.parameters,
            comimage=self.comimage,
            sku_info=self.sku_info,
            platform=self.platform,
            Product_Name=self.product_name,
            filename=self.filename,
            moban=self.moban,
        )


class BailianYamlInput(BaseModel):
    """保存可选的百炼标题工作流业务入参，不包含任何凭证。"""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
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
        if self.enabled:
            self.to_workflow_input()
        return self

    def to_workflow_input(self) -> TitleWorkflowInput | None:
        """在启用时转换为现有标题工作流输入，否则返回空值。"""
        if not self.enabled:
            return None
        return TitleWorkflowInput(
            image_url=self.image_url,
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
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise ValueError("任务 YAML 根节点必须是对象")
        return JobYamlInput.model_validate(value)
    except (OSError, UnicodeError, yaml.YAMLError, ValueError) as exc:
        raise YamlRunnerError(f"读取任务 YAML 失败：{exc}") from exc
