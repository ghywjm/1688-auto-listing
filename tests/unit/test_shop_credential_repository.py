"""测试店铺凭证管理功能。"""

from datetime import datetime, timedelta
from pathlib import Path

import pytest
from pydantic import SecretStr

from auto_listing.domain.shop_credential import ShopCredential
from auto_listing.storage.shop_credential_repository import (
    ShopCredentialNotFoundError,
    ShopCredentialRepository,
)


@pytest.fixture
def temp_db(tmp_path: Path) -> Path:
    """创建临时数据库文件。"""
    return tmp_path / "test_shop_credentials.db"


@pytest.fixture
def repository(temp_db: Path) -> ShopCredentialRepository:
    """创建Repository实例。"""
    return ShopCredentialRepository(temp_db)


@pytest.fixture
def sample_credential() -> ShopCredential:
    """创建示例凭证。"""
    now = datetime.utcnow()
    return ShopCredential(
        shop_id="test_shop_001",
        shop_name="测试店铺",
        member_id="b2b-123456",
        app_key="82360075",
        app_secret=SecretStr("test_secret"),
        access_token=SecretStr("test_access_token"),
        refresh_token=SecretStr("test_refresh_token"),
        access_token_expires_at=now + timedelta(hours=10),
        refresh_token_expires_at=now + timedelta(days=180),
        is_active=True,
        created_at=now,
        updated_at=now,
        last_refresh_at=None,
    )


def test_initialize_database(repository: ShopCredentialRepository, temp_db: Path):
    """测试数据库初始化。"""
    assert temp_db.exists()
    assert repository.list_all() == []


def test_save_and_load_credential(
    repository: ShopCredentialRepository,
    sample_credential: ShopCredential,
):
    """测试保存和加载凭证。"""
    # 保存
    repository.save(sample_credential)

    # 加载
    loaded = repository.load(sample_credential.shop_id)

    assert loaded.shop_id == sample_credential.shop_id
    assert loaded.shop_name == sample_credential.shop_name
    assert loaded.member_id == sample_credential.member_id
    assert loaded.app_key == sample_credential.app_key
    assert loaded.app_secret.get_secret_value() == sample_credential.app_secret.get_secret_value()
    assert loaded.access_token.get_secret_value() == sample_credential.access_token.get_secret_value()
    assert loaded.refresh_token.get_secret_value() == sample_credential.refresh_token.get_secret_value()
    assert loaded.is_active == sample_credential.is_active


def test_update_credential(
    repository: ShopCredentialRepository,
    sample_credential: ShopCredential,
):
    """测试更新凭证。"""
    # 保存原始凭证
    repository.save(sample_credential)

    # 修改并保存
    updated_credential = sample_credential.model_copy()
    updated_credential.access_token = SecretStr("new_access_token")
    updated_credential.updated_at = datetime.utcnow()
    repository.save(updated_credential)

    # 验证更新
    loaded = repository.load(sample_credential.shop_id)
    assert loaded.access_token.get_secret_value() == "new_access_token"


def test_load_nonexistent_credential(repository: ShopCredentialRepository):
    """测试加载不存在的凭证。"""
    with pytest.raises(ShopCredentialNotFoundError):
        repository.load("nonexistent_shop")


def test_load_by_member_id(
    repository: ShopCredentialRepository,
    sample_credential: ShopCredential,
):
    """测试通过会员ID加载凭证。"""
    repository.save(sample_credential)

    loaded = repository.load_by_member_id(sample_credential.member_id)
    assert loaded.shop_id == sample_credential.shop_id


def test_list_all_credentials(
    repository: ShopCredentialRepository,
    sample_credential: ShopCredential,
):
    """测试列出所有凭证。"""
    # 保存多个凭证
    repository.save(sample_credential)

    credential2 = sample_credential.model_copy()
    credential2.shop_id = "test_shop_002"
    credential2.shop_name = "测试店铺2"
    credential2.member_id = "b2b-654321"
    repository.save(credential2)

    # 列出所有
    all_credentials = repository.list_all(active_only=False)
    assert len(all_credentials) == 2


def test_list_active_only(
    repository: ShopCredentialRepository,
    sample_credential: ShopCredential,
):
    """测试只列出启用的凭证。"""
    # 保存启用的凭证
    repository.save(sample_credential)

    # 保存禁用的凭证
    inactive_credential = sample_credential.model_copy()
    inactive_credential.shop_id = "inactive_shop"
    inactive_credential.is_active = False
    repository.save(inactive_credential)

    # 只列出启用的
    active_credentials = repository.list_all(active_only=True)
    assert len(active_credentials) == 1
    assert active_credentials[0].shop_id == sample_credential.shop_id


def test_exists(
    repository: ShopCredentialRepository,
    sample_credential: ShopCredential,
):
    """测试检查凭证是否存在。"""
    assert not repository.exists(sample_credential.shop_id)

    repository.save(sample_credential)

    assert repository.exists(sample_credential.shop_id)


def test_delete_credential(
    repository: ShopCredentialRepository,
    sample_credential: ShopCredential,
):
    """测试删除凭证。"""
    repository.save(sample_credential)
    assert repository.exists(sample_credential.shop_id)

    repository.delete(sample_credential.shop_id)
    assert not repository.exists(sample_credential.shop_id)


def test_set_active(
    repository: ShopCredentialRepository,
    sample_credential: ShopCredential,
):
    """测试设置启用状态。"""
    repository.save(sample_credential)

    # 禁用
    repository.set_active(sample_credential.shop_id, False)
    loaded = repository.load(sample_credential.shop_id)
    assert not loaded.is_active

    # 启用
    repository.set_active(sample_credential.shop_id, True)
    loaded = repository.load(sample_credential.shop_id)
    assert loaded.is_active


def test_set_active_nonexistent(repository: ShopCredentialRepository):
    """测试设置不存在凭证的状态。"""
    with pytest.raises(ShopCredentialNotFoundError):
        repository.set_active("nonexistent_shop", True)


def test_concurrent_updates(
    repository: ShopCredentialRepository,
    sample_credential: ShopCredential,
):
    """测试并发更新（基本的ACID测试）。"""
    repository.save(sample_credential)

    # 模拟两个并发更新
    credential1 = repository.load(sample_credential.shop_id)
    credential2 = repository.load(sample_credential.shop_id)

    credential1.access_token = SecretStr("token1")
    credential2.access_token = SecretStr("token2")

    repository.save(credential1)
    repository.save(credential2)

    # 最后一次保存应该生效
    loaded = repository.load(sample_credential.shop_id)
    assert loaded.access_token.get_secret_value() == "token2"
