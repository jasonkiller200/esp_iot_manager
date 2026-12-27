"""
資料聚合與留存清理工具（台灣時區、分批處理防 OOM、不啟動 MQTT 避免踢線）

策略：
- Raw DataPoint: 預設保留 7 天，分日串流聚合至 HourlyAggregate 後分批刪除
- HourlyAggregate: 預設保留 730 天（2 年）
- DeviceCommand: 預設保留 90 天
"""

import argparse
import os
import sys
from datetime import timedelta
from sqlalchemy import func

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from app import create_app, db
from app.models.datastream import DataPoint, HourlyAggregate
from app.models.command import DeviceCommand
from app.time_utils import now_taipei_naive, ensure_taipei_naive, format_taipei_iso


def to_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def hour_floor(ts):
    return ensure_taipei_naive(ts).replace(minute=0, second=0, microsecond=0)


def _upsert_hourly_stats(device_mac, pin, bucket, count, min_v, max_v, avg_v, last_v):
    row = HourlyAggregate.query.filter_by(
        device_mac=device_mac,
        pin=pin,
        hour_bucket=bucket,
    ).first()
    if row is None:
        row = HourlyAggregate(
            device_mac=device_mac,
            pin=pin,
            hour_bucket=bucket,
        )
        db.session.add(row)

    row.count = count
    row.min_value = min_v
    row.max_value = max_v
    row.avg_value = avg_v
    row.last_value = str(last_v)[:100]


def _chunked_delete(model, time_col, cutoff, batch_size=5000):
    total_deleted = 0
    while True:
        id_rows = (
            db.session.query(model.id)
            .filter(time_col < cutoff)
            .limit(batch_size)
            .all()
        )
        if not id_rows:
            break
        ids = [r[0] for r in id_rows]
        deleted = (
            db.session.query(model)
            .filter(model.id.in_(ids))
            .delete(synchronize_session=False)
        )
        db.session.commit()
        total_deleted += deleted
        if len(ids) < batch_size:
            break
    return total_deleted


def aggregate_raw_to_hourly_safe(
    raw_keep_days=7,
    lookback_days=7,
    hourly_keep_days=730,
    command_keep_days=90,
    dry_run=False,
    force_delete_if_no_aggregate=False,
):
    now = now_taipei_naive()
    # 避免 lookback 超過 raw_keep_days 造成邊界殘餘資料覆蓋完整歷史聚合
    effective_lookback = min(lookback_days, raw_keep_days)
    agg_start = now - timedelta(days=effective_lookback)
    raw_delete_cutoff = now - timedelta(days=raw_keep_days)
    hourly_delete_cutoff = now - timedelta(days=hourly_keep_days)
    cmd_delete_cutoff = now - timedelta(days=command_keep_days)

    total_source_points = 0
    non_numeric_count = 0
    upsert_count = 0

    # 按 1 天為一個視窗分批聚合，避免 14 天全表拉進記憶體導致 OOM
    window_start = agg_start
    while window_start < now:
        window_end = min(window_start + timedelta(days=1), now)
        grouped = {}

        rows = (
            db.session.query(
                DataPoint.device_mac,
                DataPoint.pin,
                DataPoint.value,
                DataPoint.timestamp,
            )
            .filter(
                DataPoint.timestamp >= window_start,
                DataPoint.timestamp < window_end,
            )
            .order_by(DataPoint.timestamp.asc())
            .yield_per(2000)
        )

        for device_mac, pin, value, ts in rows:
            total_source_points += 1
            numeric = to_float(value)
            if numeric is None:
                non_numeric_count += 1
                continue

            bucket = hour_floor(ts)
            key = (device_mac, pin, bucket)
            item = grouped.get(key)
            if item is None:
                grouped[key] = {
                    "count": 1,
                    "min": numeric,
                    "max": numeric,
                    "sum": numeric,
                    "last": value,
                }
            else:
                item["count"] += 1
                if numeric < item["min"]:
                    item["min"] = numeric
                if numeric > item["max"]:
                    item["max"] = numeric
                item["sum"] += numeric
                item["last"] = value

        upsert_count += len(grouped)
        if not dry_run and grouped:
            for (device_mac, pin, bucket), item in grouped.items():
                _upsert_hourly_stats(
                    device_mac,
                    pin,
                    bucket,
                    item["count"],
                    item["min"],
                    item["max"],
                    item["sum"] / item["count"],
                    item["last"],
                )
            db.session.commit()

        window_start = window_end

    if dry_run:
        return {
            "dry_run": True,
            "source_points_in_lookback": total_source_points,
            "non_numeric_points": non_numeric_count,
            "would_upsert_hourly": upsert_count,
            "would_delete_raw": DataPoint.query.filter(
                DataPoint.timestamp < raw_delete_cutoff
            ).count(),
            "would_delete_hourly": HourlyAggregate.query.filter(
                HourlyAggregate.hour_bucket < hourly_delete_cutoff
            ).count(),
            "would_delete_commands": DeviceCommand.query.filter(
                DeviceCommand.created_at < cmd_delete_cutoff
            ).count(),
        }

    raw_target = DataPoint.query.filter(DataPoint.timestamp < raw_delete_cutoff).count()
    if raw_target > 0 and upsert_count == 0 and not force_delete_if_no_aggregate:
        deleted_raw = 0
        delete_skipped = True
    else:
        deleted_raw = _chunked_delete(DataPoint, DataPoint.timestamp, raw_delete_cutoff)
        delete_skipped = False

    deleted_hourly = _chunked_delete(
        HourlyAggregate, HourlyAggregate.hour_bucket, hourly_delete_cutoff
    )
    deleted_commands = _chunked_delete(
        DeviceCommand, DeviceCommand.created_at, cmd_delete_cutoff
    )

    return {
        "upserted_hourly": upsert_count,
        "deleted_raw": deleted_raw,
        "delete_skipped": delete_skipped,
        "deleted_hourly": deleted_hourly,
        "deleted_commands": deleted_commands,
        "source_points_in_lookback": total_source_points,
        "non_numeric_points": non_numeric_count,
        "raw_keep_days": raw_keep_days,
        "hourly_keep_days": hourly_keep_days,
        "command_keep_days": command_keep_days,
    }


def show_stats():
    raw_count = DataPoint.query.count()
    hourly_count = HourlyAggregate.query.count()
    latest_hour = db.session.query(func.max(HourlyAggregate.hour_bucket)).scalar()
    return {
        "raw_count": raw_count,
        "hourly_count": hourly_count,
        "latest_hour_bucket": format_taipei_iso(latest_hour),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Aggregate DataPoint to HourlyAggregate and prune expired data"
    )
    parser.add_argument("--raw-keep-days", type=int, default=7)
    parser.add_argument("--lookback-days", type=int, default=7)
    parser.add_argument("--hourly-keep-days", type=int, default=730)
    parser.add_argument("--command-keep-days", type=int, default=90)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force-delete-if-no-aggregate", action="store_true")
    args = parser.parse_args()

    # 關鍵：start_mqtt=False 避免 CLI 腳本搶奪正式服務 MQTT client_id
    app = create_app(start_mqtt=False)
    with app.app_context():
        result = aggregate_raw_to_hourly_safe(
            raw_keep_days=args.raw_keep_days,
            lookback_days=args.lookback_days,
            hourly_keep_days=args.hourly_keep_days,
            command_keep_days=args.command_keep_days,
            dry_run=args.dry_run,
            force_delete_if_no_aggregate=args.force_delete_if_no_aggregate,
        )
        print("[aggregate] done:", result)
        print("[stats]", show_stats())
