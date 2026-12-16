"""从本店飞书表读取详情前两张图片，复用同一账号相册中的图片。"""

from hashlib import sha256
from io import BytesIO
from typing import Protocol

from PIL import Image

from auto_listing.application.feishu import SHOP_DETAIL_FIELD, FeishuAPIError, FeishuAttachment
from auto_listing.services.asset_service import AlbumClientProtocol
from auto_listing.application.ports import ArtifactRepository


class DetailImageSource(Protocol):
    """声明读取店铺详情图所需的飞书接口。"""

    async def detail_images(self) -> list[FeishuAttachment]:
        """按配置顺序列出店铺通用详情图。"""
        ...

    async def download(self, file_token: str) -> bytes:
        """下载指定附件的原图。"""
        ...


async def shop_detail_urls(
    source: DetailImageSource,
    shop_id: str,
    member_id: str,
    cache: ArtifactRepository,
    album: AlbumClientProtocol,
    album_name: str,
) -> tuple[str, ...]:
    """附件顺序决定展示顺序。缓存只留文件标识的摘要和正式相册地址。"""
    images = await source.detail_images()
    urls = []
    for item in images:
        key = sha256(f"{member_id}:{item.file_token}".encode()).hexdigest()
        path = f"{key}.json"
        if cache.exists(shop_id, path):
            urls.append(str(cache.read_json(shop_id, path)))
            continue
        content = await source.download(item.file_token)
        if len(content) > 2 * 1024 * 1024:
            raise FeishuAPIError(f"「{SHOP_DETAIL_FIELD}」单张图片不能超过 2MB")
        try:
            with Image.open(BytesIO(content), formats=["JPEG", "PNG"]) as image:
                suffix = "jpg" if image.format == "JPEG" else "png"
                image.verify()
        except (OSError, SyntaxError):
            raise FeishuAPIError(f"「{SHOP_DETAIL_FIELD}」请使用完整的 JPG 或 PNG 图片") from None
        _, url = album.upload_photo(album_name, f"shop-{key[:16]}.{suffix}", content)
        cache.write_json(shop_id, path, url)
        urls.append(url)
    return tuple(urls)
