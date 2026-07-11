"""定义商品任务顶层阶段和各并行分支的状态枚举。"""

from enum import StrEnum


class JobState(StrEnum):
    """表示单个商品任务当前所处的顶层业务阶段。"""

    CREATED = "CREATED"
    WAITING_CATEGORY_SELECTION = "WAITING_CATEGORY_SELECTION"
    WORKFLOWS_RUNNING = "WORKFLOWS_RUNNING"
    WAITING_ATTRIBUTES = "WAITING_ATTRIBUTES"
    DRAFT_REVIEW = "DRAFT_REVIEW"
    ASSET_PREPARING = "ASSET_PREPARING"
    READY_FOR_PUBLISH = "READY_FOR_PUBLISH"
    FAILED = "FAILED"


class BranchState(StrEnum):
    """表示类目、Schema 或远程工作流等独立分支的状态。"""

    NOT_STARTED = "NOT_STARTED"
    RUNNING = "RUNNING"
    WAITING_USER = "WAITING_USER"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
