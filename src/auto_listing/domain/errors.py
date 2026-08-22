"""定义自动上架任务在领域层可识别和处理的异常。"""

from collections.abc import Sequence


class AutoListingError(Exception):
    """作为自动上架项目全部可预期领域异常的基类。"""


class InvalidStateTransitionError(AutoListingError):
    """表示任务尝试执行设计规格未允许的状态迁移。"""


class RevisionConflictError(AutoListingError):
    """表示保存任务时使用的 revision 已经过期。"""


class WorkflowExecutionLimitError(AutoListingError):
    """表示某一路远端工作流已经耗尽严格三次执行预算。"""


class InvalidJobIdError(AutoListingError):
    """表示任务标识包含不安全字符或路径片段。"""


class TaskNotFoundError(AutoListingError):
    """表示新流水线任务尚未创建或已经被生命周期清理。"""


class TaskAlreadyExistsError(AutoListingError):
    """表示新流水线中已经存在相同任务标识。"""


class TaskDeletionNotAllowedError(AutoListingError):
    """表示任务当前状态受保护，不允许手动删除。"""


class TaskExecutionStoppedError(AutoListingError):
    """表示用户已持久停止任务，禁止迟到请求继续写入。"""


class AlibabaApiError(AutoListingError):
    """表示 1688 开放平台返回了明确的接口或业务失败。"""


class AlibabaResponseError(AutoListingError):
    """表示 1688 响应缺少字段或包含无法解析的数据。"""


class JushuitanApiError(AutoListingError):
    """表示聚水潭开放平台返回了明确的接口或业务失败。"""


class JushuitanResponseError(AutoListingError):
    """表示聚水潭响应缺少必需字段或结构不合法。"""


class UnsupportedCategoryTypeError(AutoListingError):
    """表示类目类型无法映射到新版商品发布场景。"""


class ArtifactPathError(AutoListingError):
    """表示任务产物路径试图逃逸当前任务目录。"""


class SchemaStructureError(AutoListingError):
    """表示 Schema hierarchy 包含环或不合法的结构。"""


class CategorySelectionError(AutoListingError):
    """表示工作流提交的类目不在候选中或无法用于商品发布。"""


class ExternalConfigurationError(AutoListingError):
    """表示外部平台凭证只配置了一部分或无法安全启用。"""


class ExternalWorkflowError(AutoListingError):
    """表示外部属性工作流的请求或契约校验失败。"""


class WorkflowInputError(AutoListingError):
    """表示标题或图片工作流的本地输入不完整或不可读取。"""


class InputSnapshotConflictError(WorkflowInputError):
    """表示同一任务试图用不同内容覆盖不可变输入快照。"""


class WorkflowOutputError(AutoListingError):
    """表示标题或图片工作流返回了无法可靠解释的结果。"""


class WorkflowNotSubmittedError(WorkflowOutputError):
    """表示某路工作流仍在排队提交，尚未取得可查询的远程 ID。"""


class DraftNotFoundError(AutoListingError):
    """表示指定任务尚未初始化内部商品草稿。"""


class DraftAlreadyExistsError(AutoListingError):
    """表示初始化动作试图覆盖已经存在的商品草稿。"""


class DraftValidationError(AutoListingError):
    """表示内部商品草稿包含一个或多个可定位的业务校验问题。"""

    def __init__(self, issues: Sequence[object] | str) -> None:
        """保存结构化问题，并把问题消息连接为便于日志展示的异常文本。"""
        self.issues: list[object] = [issues] if isinstance(issues, str) else list(issues)
        messages = [str(getattr(issue, "message", issue)) for issue in self.issues]
        super().__init__("；".join(messages) or "商品草稿校验失败")


class AssetValidationError(AutoListingError):
    """表示下载图片或准备相册上传时发现不可安全继续的资产问题。"""


class AssetPendingError(AutoListingError):
    """表示资产已提交且正在处理，后续应继续自动检查。"""

    def __init__(self, message: str, *, retry_after_seconds: float) -> None:
        """保存提示文本和建议的下次检查间隔。"""
        self.retry_after_seconds = retry_after_seconds
        super().__init__(message)


class PayloadValidationError(AutoListingError):
    """表示最终发布参数存在阻断问题，不能进入可发布状态。"""

    def __init__(self, issues: Sequence[object] | str) -> None:
        """保存结构化问题并形成便于 API 与日志显示的错误文本。"""
        self.issues: list[object] = [issues] if isinstance(issues, str) else list(issues)
        messages = [str(getattr(issue, "message", issue)) for issue in self.issues]
        super().__init__("；".join(messages) or "发布参数校验失败")


class PublishUnknownError(AutoListingError):
    """表示发布未确认或远程写入结果不确定，禁止自动重试。"""


class PublishPreconditionError(AutoListingError):
    """表示任务、草稿或发布清单不满足远程发布的安全前置条件。"""


class PublishRejectedError(AutoListingError):
    """表示 1688 已明确拒绝发布，修正参数后可以再次提交。"""
