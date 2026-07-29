"""定义从受限本地目录提交 AI 工作流的严格请求契约。"""

from pydantic import BaseModel, ConfigDict, Field


class DirectoryTitleWorkflowInput(BaseModel):
    """表示百炼标题目录提交中的目录引用和非图片业务字段。"""

    model_config = ConfigDict(extra="forbid")

    input_ref: str = Field(min_length=1)
    product_info: str = Field(min_length=1)
    current_title: str = ""
    task_type: str = Field(min_length=1)
    max_results: int = Field(default=10, ge=1)
    top_k: int = Field(default=8, ge=1)
    candidate_count: int = Field(default=8, ge=1)
    brand_name: str = ""


class DirectoryImageWorkflowInput(BaseModel):
    """表示 Coze 图片目录提交中的目录引用和非图片业务字段。"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    input_ref: str = Field(min_length=1)
    category: str = Field(min_length=1)
    parameters: str = ""
    platform: str = "1688"
    product_name: str = Field(alias="Product_Name", min_length=1)
    filename: str = Field(min_length=1)
