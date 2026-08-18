"""Token自动刷新后台服务。"""

from __future__ import annotations

import logging
import threading
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from auto_listing.services.shop_credential_manager import ShopCredentialManager

logger = logging.getLogger(__name__)


class TokenRefreshService:
    """Token自动刷新后台服务，定期检查并刷新即将过期的token。"""

    def __init__(
        self,
        shop_credential_manager: ShopCredentialManager,
        interval_seconds: int = 7200,  # 默认2小时检查一次
    ) -> None:
        """初始化Token刷新服务。

        Args:
            shop_credential_manager: 店铺凭证管理器
            interval_seconds: 检查间隔（秒）
        """
        self.manager = shop_credential_manager
        self.interval_seconds = interval_seconds
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()

    def start(self) -> None:
        """启动后台刷新任务。"""
        if self._thread is not None and self._thread.is_alive():
            logger.warning("Token刷新服务已经在运行")
            return

        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()
        logger.info(f"Token刷新服务已启动，检查间隔: {self.interval_seconds}秒")

    def stop(self) -> None:
        """停止后台刷新任务。"""
        if self._thread is None or not self._thread.is_alive():
            return

        logger.info("正在停止Token刷新服务...")
        self._stop_event.set()
        self._thread.join(timeout=5.0)
        logger.info("Token刷新服务已停止")

    def _run_loop(self) -> None:
        """后台循环：定期刷新即将过期的token。"""
        while not self._stop_event.is_set():
            try:
                logger.debug("开始检查需要刷新的Token")
                results = self.manager.refresh_all_shops()

                success_count = sum(1 for v in results.values() if v == "success")
                error_count = sum(1 for v in results.values() if v.startswith("error"))
                skipped_count = sum(1 for v in results.values() if v == "skipped")

                if success_count > 0 or error_count > 0:
                    logger.info(
                        f"Token刷新完成: 成功={success_count}, 失败={error_count}, 跳过={skipped_count}"
                    )

                # 记录失败详情
                for shop_id, result in results.items():
                    if result.startswith("error"):
                        logger.error(f"店铺 {shop_id} 刷新失败: {result}")

            except Exception as e:
                logger.exception(f"Token刷新服务异常: {e}")

            # 等待下一次检查
            self._stop_event.wait(self.interval_seconds)


def build_token_refresh_service(
    shop_credential_manager: ShopCredentialManager,
    interval_seconds: int = 7200,
) -> TokenRefreshService:
    """构建Token自动刷新服务。

    Args:
        shop_credential_manager: 店铺凭证管理器
        interval_seconds: 检查间隔（秒），默认2小时

    Returns:
        Token刷新服务实例
    """
    return TokenRefreshService(shop_credential_manager, interval_seconds)
