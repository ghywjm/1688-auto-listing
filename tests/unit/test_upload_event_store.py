"""验证相册上传动作能够按图片逐条持久化审计事件。"""

import json
from pathlib import Path

from auto_listing.storage.upload_event_store import UploadEventStore


def test_append_writes_jsonl_event_without_secret(tmp_path: Path) -> None:
    """上传开始和成功事件应按顺序写入任务目录 JSONL 文件。"""
    store = UploadEventStore(tmp_path)

    store.append(
        "JOB-1", event="album_upload_started", role="main", index=1, file_name="main-01.jpg"
    )
    store.append(
        "JOB-1",
        event="album_upload_succeeded",
        role="main",
        index=1,
        image_id="100",
        image_url="img/a.jpg",
    )

    lines = (tmp_path / "JOB-1" / "upload_events.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["event"] for line in lines] == [
        "album_upload_started",
        "album_upload_succeeded",
    ]
    assert "token" not in "".join(lines).lower()
