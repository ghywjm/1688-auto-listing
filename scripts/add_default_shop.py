#!/usr/bin/env python3
"""添加默认店铺凭证到数据库（使用.env中的凭证）"""

import sys
from pathlib import Path

import httpx

# 添加项目路径
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from auto_listing.config import Settings
from auto_listing.services.shop_credential_manager import ShopCredentialManager
from auto_listing.storage.shop_credential_repository import ShopCredentialRepository


def main() -> int:
    """验证环境长效令牌并导入默认店铺。"""
    settings = Settings()

    # 从环境变量读取凭证
    app_key = settings.alibaba_app_key.get_secret_value() if settings.alibaba_app_key else None
    app_secret = settings.alibaba_app_secret.get_secret_value() if settings.alibaba_app_secret else None
    refresh_token = (
        settings.alibaba_refresh_token.get_secret_value()
        if settings.alibaba_refresh_token
        else None
    )

    if (
        not all([app_key, app_secret, refresh_token])
        or refresh_token == "PLACEHOLDER_REFRESH_TOKEN"
    ):
        print("❌ 环境变量中缺少1688完整凭证（包括真实长效令牌）")
        return 1

    # 先向 1688 验证长效令牌，成功后才保存真实过期时间和旋转令牌。
    data_dir = settings.resolved_output_dir / ".state"
    data_dir.mkdir(parents=True, exist_ok=True)
    db_path = data_dir / "shop_credentials.db"

    try:
        with httpx.Client(timeout=10.0) as http_client:
            manager = ShopCredentialManager(
                ShopCredentialRepository(db_path),
                http_client,
            )
            credential = manager.import_refresh_token(
                shop_id="default",
                shop_name="默认店铺（从环境变量导入）",
                app_key=app_key,
                app_secret=app_secret,
                refresh_token=refresh_token,
            )
        print("✅ 成功添加默认店铺")
        print(f"   店铺ID: {credential.shop_id}")
        print(f"   App Key: {credential.app_key}")
        print(f"   数据库: {db_path}")
        print("\n✅ refresh_token 已注入，可自动刷新")
        return 0
    except Exception as e:
        print(f"❌ 保存失败: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
