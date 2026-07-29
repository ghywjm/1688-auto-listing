"""集中定义跨存储一致的安全任务标识规则。"""

import re

from auto_listing.domain.errors import InvalidJobIdError

SAFE_TASK_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")


def validate_task_id(task_id: str) -> None:
    """拒绝可能造成路径逃逸或跨系统主键歧义的任务标识。"""
    if not SAFE_TASK_ID_PATTERN.fullmatch(task_id):
        raise InvalidJobIdError("任务标识只能包含英文字母、数字、短横线和下划线")
