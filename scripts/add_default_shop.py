#!/usr/bin/env python3
"""添加默认店铺凭证到数据库（使用.env中的凭证）"""

import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

# 添加项目路径
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from auto_listing.config import Settings
from auto_listing.domain.shop_credential import ShopCredential
from auto_listing.storage.shop_credential_repository import ShopCredentialRepository
from pydantic import SecretStr


def main():
    settings = Settings()

    # 从环境变量读取凭证
    app_key = settings.alibaba_app_key.get_secret_value() if settings.alibaba_app_key else None
    app_secret = settings.alibaba_app_secret.get_secret_value() if settings.alibaba_app_secret else None
    access_token = settings.alibaba_access_token.get_secret_value() if settings.alibaba_access_token else None

    if not all([app_key, app_secret, access_token]):
        print("❌ 环境变量中缺少1688凭证")
        return 1

    # 创建默认店铺凭证（使用占位符refresh_token）
    now = datetime.utcnow()
    credential = ShopCredential(
        shop_id="default",
        shop_name="默认店铺（从环境变量导入）",
        member_id="unknown",  # 未知会员ID
        app_key=app_key,
        app_secret=SecretStr(app_secret),
        access_token=SecretStr(access_token),
        refresh_token=SecretStr("PLACEHOLDER_REFRESH_TOKEN"),  # 占位符
        access_token_expires_at=now + timedelta(hours=10),  # 假设还有10小时
        refresh_token_expires_at=now + timedelta(days=180),  # 6个月
        is_active=True,
        created_at=now,
        updated_at=now,
        last_refresh_at=None,
    )

    # 保存到数据库
    data_dir = settings.resolved_output_dir / ".state"
    data_dir.mkdir(parents=True, exist_ok=True)
    db_path = data_dir / "shop_credentials.db"

    repository = ShopCredentialRepository(db_path)

    try:
        repository.save(credential)
        print(f"✅ 成功添加默认店铺")
        print(f"   店铺ID: {credential.shop_id}")
        print(f"   App Key: {credential.app_key}")
        print(f"   数据库: {db_path}")
        print(f"\n⚠️  注意：此店铺使用占位符refresh_token，无法自动刷新")
        print(f"   建议：完成店铺选择器后，通过OAuth重新授权此店铺")
        return 0
    except Exception as e:
        print(f"❌ 保存失败: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
