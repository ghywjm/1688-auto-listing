"""SessionAssetStore 的持久化、幂等和安全边界测试。"""

from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from auto_listing.domain.errors import WorkflowInputError
from auto_listing.storage.session_asset_store import SessionAssetStore


def _png_bytes(color: str) -> bytes:
    """执行 _png_bytes 对应的处理逻辑。"""
    stream = BytesIO()
    Image.new("RGB", (2, 2), color).save(stream, format="PNG")
    return stream.getvalue()


def test_asset_store_is_idempotent_and_survives_restart(tmp_path: Path) -> None:
    """验证 test_asset_store_is_idempotent_and_survives_restart 对应的业务约束。"""
    store = SessionAssetStore(tmp_path)
    first = store.add(
        "SESSION-001",
        slot="sku",
        filename="商品图.png",
        content=_png_bytes("red"),
    )
    replay = store.add(
        "SESSION-001",
        slot="sku",
        filename="重复名称.png",
        content=_png_bytes("red"),
    )

    assert replay.asset_id == first.asset_id
    assert SessionAssetStore(tmp_path).list("SESSION-001") == [first]
    assert SessionAssetStore(tmp_path).read(first) == _png_bytes("red")


def test_asset_store_lists_and_deletes_assets(tmp_path: Path) -> None:
    """验证 test_asset_store_lists_and_deletes_assets 对应的业务约束。"""
    store = SessionAssetStore(tmp_path)
    sku = store.add(
        "SESSION-001", slot="sku", filename="sku.png", content=_png_bytes("red")
    )
    main = store.add(
        "SESSION-001", slot="main", filename="main.png", content=_png_bytes("blue")
    )

    assert {asset.asset_id for asset in store.list("SESSION-001")} == {
        sku.asset_id,
        main.asset_id,
    }
    assert store.delete("SESSION-001", sku.asset_id) is True
    assert store.delete("SESSION-001", sku.asset_id) is False
    assert store.list("SESSION-001") == [main]


@pytest.mark.parametrize("session_id", ["../escape", "bad/session", ""])
def test_asset_store_rejects_unsafe_session_id(
    tmp_path: Path, session_id: str
) -> None:
    """验证 test_asset_store_rejects_unsafe_session_id 对应的业务约束。"""
    with pytest.raises(WorkflowInputError):
        SessionAssetStore(tmp_path).list(session_id)


def test_asset_store_reuses_upload_validation(tmp_path: Path) -> None:
    """验证 test_asset_store_reuses_upload_validation 对应的业务约束。"""
    with pytest.raises(WorkflowInputError):
        SessionAssetStore(tmp_path).add(
            "SESSION-001", slot="sku", filename="fake.png", content=b"not-image"
        )
