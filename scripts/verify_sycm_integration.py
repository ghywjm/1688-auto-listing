"""使用上架项目真实配置验证 SYCM 提交、长轮询和结果解析。"""

import argparse
from datetime import date, datetime
import json
import os
from pathlib import Path
import time
from zoneinfo import ZoneInfo

from auto_listing.adapters.sycm_collector_http import SycmCollectorHttpAdapter
from auto_listing.config import Settings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--product-name", required=True)
    parser.add_argument("--core-keyword", action="append", default=[])
    parser.add_argument("--max-wait-seconds", type=int, default=120)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    settings = Settings()
    started_at = datetime.now(ZoneInfo("Asia/Shanghai")).isoformat()
    with SycmCollectorHttpAdapter(
        settings.sycm_base_url,
        settings.sycm_api_token.get_secret_value(),
        shop_id=settings.sycm_shop_id or None,
    ) as adapter:
        started = time.perf_counter()
        result = adapter.query_batch_async(
            args.product_name,
            args.core_keyword,
            max_wait_seconds=args.max_wait_seconds,
        )
        elapsed = time.perf_counter() - started
    accepted = (
        result.status == "succeeded"
        and bool(result.results)
        and result.query_count == result.finished_count == len(result.results)
        and not result.skipped_queries
    )
    for row in result.results:
        window = (row.data_date_range or "").split("|")
        valid_window = (
            len(window) == 2
            and (date.fromisoformat(window[1]) - date.fromisoformat(window[0])).days == 29
        )
        accepted = accepted and row.success and row.complete and row.status == "ok" and valid_window
    report = {
        "started_at": started_at,
        "checked_at": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(),
        "date_range": "30d",
        "accepted": bool(accepted),
        "adapter_seconds": elapsed,
        "result": result.model_dump(mode="json"),
    }
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2)
    print(
        json.dumps(
            {
                **{k: v for k, v in report.items() if k != "result"},
                "status": result.status,
                "job_id": result.job_id,
                "shop_id": result.shop_id,
                "query_count": result.query_count,
                "finished_count": result.finished_count,
                "queries": [
                    {
                        "keyword": r.query_keyword,
                        "status": r.status,
                        "success": r.success,
                        "complete": r.complete,
                        "date_range": r.date_range,
                        "data_date_range": r.data_date_range,
                        "record_count": r.record_count,
                        "raw_count": r.raw_count,
                        "from_cache": r.from_cache,
                        "top3": [t.keyword for t in r.terms[:3]],
                    }
                    for r in result.results
                ],
                "output": str(args.output) if args.output else None,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if accepted else 1


if __name__ == "__main__":
    raise SystemExit(main())
