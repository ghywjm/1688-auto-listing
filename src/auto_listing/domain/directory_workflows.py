"""定义从受限本地目录提交 AI 工作流的严格请求契约。"""

from pathlib import Path, PureWindowsPath

from pydantic import BaseModel, ConfigDict, Field, field_validator


class DirectoryInputFile(BaseModel):
    """表示单个本地输入文件的可迁移内容证据。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    relative_path: str = Field(min_length=1)
    size_bytes: int = Field(gt=0)
    media_type: str = Field(pattern=r"^image/[a-z0-9.+-]+$")
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("relative_path")
    @classmethod
    def validate_relative_path(cls, value: str) -> str:
        """确保清单路径可跨机器迁移且不能跳出输入目录。"""
        path = Path(value)
        windows_path = PureWindowsPath(value)
        if (
            not value.strip()
            or value == "."
            or "\\" in value
            or path.is_absolute()
            or windows_path.is_absolute()
            or bool(windows_path.drive)
            or ".." in path.parts
            or ".." in windows_path.parts
        ):
            raise ValueError("目录输入文件必须使用安全的 POSIX 相对路径")
        return value


class DirectoryInputManifest(BaseModel):
    """表示一次目录工作流真正读取并发送的图片集合。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    input_ref: str = Field(min_length=1)
    files: list[DirectoryInputFile] = Field(min_length=1)


class DirectoryWorkflowReference(BaseModel):
    """表示目录工作流接口唯一需要接收的商品目录引用。"""

    model_config = ConfigDict(extra="forbid")

    input_ref: str


class DirectoryTitleWorkflowParameters(BaseModel):
    """表示 workflow.json 中的百炼标题非图片参数。"""

    model_config = ConfigDict(extra="forbid")

    product_info: str = Field(min_length=1)
    current_title: str = ""
    task_type: str = ""
    max_results: int = Field(default=10, ge=1)
    top_k: int = Field(default=10, ge=1)
    candidate_count: int = Field(default=5, ge=1)
    brand_name: str = ""


class DirectoryImageWorkflowParameters(BaseModel):
    """表示 workflow.json 中的 Coze 图片非图片参数。"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    parameters: str = ""
    platform: str = "1688"
    product_name: str = Field(alias="Product_Name", min_length=1)
    filename: str = ""


class DirectoryAttributeWorkflowParameters(BaseModel):
    """表示 workflow.json 中的百炼属性非图片参数。"""

    model_config = ConfigDict(extra="forbid")

    product_name: str = Field(min_length=1)
    lieu: str = Field(min_length=1)


class DirectoryAttributeWorkflowInput(BaseModel):
    """表示百炼属性目录提交中的目录引用和产品编码。"""

    model_config = ConfigDict(extra="forbid")

    input_ref: str
    product_code: str = Field(min_length=1)


class DirectoryWorkflowParameters(BaseModel):
    """表示商品目录内 workflow.json 的固定三段结构。"""

    model_config = ConfigDict(extra="ignore")

    title: DirectoryTitleWorkflowParameters
    images: DirectoryImageWorkflowParameters
    shuxing: DirectoryAttributeWorkflowParameters


class DirectoryTitleWorkflowInput(DirectoryTitleWorkflowParameters):
    """表示解析参数文件后保存的百炼标题目录输入快照。"""

    input_ref: str


class DirectoryImageWorkflowInput(DirectoryImageWorkflowParameters):
    """表示解析参数文件后保存的 Coze 图片目录输入快照。"""

    input_ref: str
