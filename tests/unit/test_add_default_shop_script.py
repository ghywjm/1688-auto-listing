"""验证默认店铺初始化脚本拒绝写入占位长效令牌。"""

import importlib.util
from pathlib import Path
from types import SimpleNamespace

from pydantic import SecretStr


SCRIPT_PATH = Path(__file__).parents[2] / "scripts" / "add_default_shop.py"
SPEC = importlib.util.spec_from_file_location("add_default_shop", SCRIPT_PATH)
assert SPEC is not None and SPEC.loader is not None
add_default_shop = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(add_default_shop)


def test_default_shop_script_rejects_missing_refresh_token(
    tmp_path: Path,
    monkeypatch,
) -> None:
    """缺少真实长效令牌时不得创建店铺凭证库。"""
    settings = SimpleNamespace(
        alibaba_app_key=SecretStr("app-key"),
        alibaba_app_secret=SecretStr("app-secret"),
        alibaba_access_token=SecretStr("access-token"),
        alibaba_refresh_token=None,
        resolved_output_dir=tmp_path,
    )
    monkeypatch.setattr(add_default_shop, "Settings", lambda: settings)

    assert add_default_shop.main() == 1
    assert not (tmp_path / ".state" / "shop_credentials.db").exists()


def test_default_shop_script_rejects_placeholder_refresh_token(
    tmp_path: Path,
    monkeypatch,
) -> None:
    """脚本收到历史占位令牌时不得创建凭证库。"""
    settings = SimpleNamespace(
        alibaba_app_key=SecretStr("app-key"),
        alibaba_app_secret=SecretStr("app-secret"),
        alibaba_access_token=SecretStr("access-token"),
        alibaba_refresh_token=SecretStr("PLACEHOLDER_REFRESH_TOKEN"),
        resolved_output_dir=tmp_path,
    )
    monkeypatch.setattr(add_default_shop, "Settings", lambda: settings)

    assert add_default_shop.main() == 1
    assert not (tmp_path / ".state" / "shop_credentials.db").exists()
