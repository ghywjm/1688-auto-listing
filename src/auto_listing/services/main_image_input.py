"""为模型和同行上传复用同一份已选定的主图。"""
import base64
import mimetypes
from pathlib import Path
from urllib.parse import urlparse


def model_image_url(value: str, max_bytes: int = 20 * 1024 * 1024) -> str:
    if urlparse(value).scheme in {"http", "https", "data"}:
        return value
    path = Path(value)
    if not path.is_absolute() or not path.is_file():
        raise ValueError("主图路径必须是已存在的绝对路径")
    media = mimetypes.guess_type(path.name)[0]
    if media not in {"image/jpeg", "image/png", "image/webp"}:
        raise ValueError("主图仅支持 JPEG、PNG 或 WebP")
    if not 0 < path.stat().st_size <= max_bytes:
        raise ValueError("主图为空或超过上传限制")
    return f"data:{media};base64," + base64.b64encode(path.read_bytes()).decode()
