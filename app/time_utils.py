"""統一台灣時區（Asia/Taipei, UTC+8）時間工具。

資料庫內統一儲存 naive 台灣時間（不含 tzinfo），確保 SQLite 與 PostgreSQL
`TIMESTAMP WITHOUT TIME ZONE` 查詢與比較永遠一致，不會發生 naive/aware TypeError。
對外 JSON/API 序列化時加上 `+08:00` 時區標記。
"""

from datetime import datetime, timezone, timedelta

TAIPEI_TZ = timezone(timedelta(hours=8))


def now_taipei():
    """回傳帶 +08:00 時區資訊的台灣現在時間（aware datetime）。"""
    return datetime.now(TAIPEI_TZ)


def now_taipei_naive():
    """回傳不帶 tzinfo 的台灣現在時間（供資料庫欄位與比較使用）。"""
    return datetime.now(TAIPEI_TZ).replace(tzinfo=None)


def ensure_taipei_naive(dt):
    """將任意 datetime（aware 或 naive）正規化為 naive 台灣時間。"""
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(TAIPEI_TZ).replace(tzinfo=None)
    return dt


def format_taipei_iso(dt):
    """將資料庫 datetime 格式化為附帶 +08:00 的 ISO-8601 字串。"""
    if dt is None:
        return None
    naive = ensure_taipei_naive(dt)
    return naive.replace(tzinfo=TAIPEI_TZ).isoformat()
