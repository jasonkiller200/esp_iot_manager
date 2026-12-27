import time
import threading
import logging
from functools import wraps
from flask import current_app, request

from app.response_utils import error_response

logger = logging.getLogger(__name__)

_LOCK = threading.Lock()
_COUNTERS = {}
_LAST_PRUNE = 0.0
_PRUNE_INTERVAL_SEC = 120.0
_MAX_IN_MEMORY_KEYS = 20000

_REDIS_CLIENT = None
_REDIS_INIT_DONE = False


def _get_redis_client():
    global _REDIS_CLIENT, _REDIS_INIT_DONE
    if _REDIS_INIT_DONE:
        return _REDIS_CLIENT
    redis_url = current_app.config.get("REDIS_URL")
    if not redis_url:
        _REDIS_INIT_DONE = True
        return None
    try:
        import redis

        client = redis.Redis.from_url(redis_url, socket_connect_timeout=1, socket_timeout=1)
        client.ping()
        _REDIS_CLIENT = client
        logger.info("[RateLimit] Using Redis backend")
    except Exception as exc:
        logger.warning("[RateLimit] Redis unavailable, falling back to memory: %s", exc)
        _REDIS_CLIENT = None
    _REDIS_INIT_DONE = True
    return _REDIS_CLIENT


def _client_ip():
    """使用 request.remote_addr（搭配 Werkzeug ProxyFix 取得可信代理後的真實 IP，避免 X-Forwarded-For 偽造）。"""
    return request.remote_addr or "unknown"


def _counter_key(scope):
    return f"rl:{scope}:{_client_ip()}"


def _prune_expired_locked(now):
    global _LAST_PRUNE
    if now - _LAST_PRUNE < _PRUNE_INTERVAL_SEC and len(_COUNTERS) < _MAX_IN_MEMORY_KEYS:
        return
    expired = [k for k, v in _COUNTERS.items() if now >= v["reset_at"]]
    for k in expired:
        _COUNTERS.pop(k, None)
    # 若仍超過上限，移除最早過期者避免記憶體無限膨脹
    if len(_COUNTERS) >= _MAX_IN_MEMORY_KEYS:
        by_expiry = sorted(_COUNTERS.items(), key=lambda kv: kv[1]["reset_at"])
        for k, _ in by_expiry[: len(_COUNTERS) // 2]:
            _COUNTERS.pop(k, None)
    _LAST_PRUNE = now


def _allow_redis(client, key, max_requests, window_sec):
    pipe = client.pipeline()
    pipe.incr(key)
    pipe.ttl(key)
    count, ttl = pipe.execute()
    if count == 1 or ttl < 0:
        client.expire(key, window_sec)
        ttl = window_sec
    if count > max_requests:
        return False, max(1, int(ttl))
    return True, 0


def _allow_memory(key, max_requests, window_sec):
    now = time.time()
    with _LOCK:
        _prune_expired_locked(now)
        row = _COUNTERS.get(key)
        if not row or now >= row["reset_at"]:
            _COUNTERS[key] = {"count": 1, "reset_at": now + window_sec}
            return True, 0

        if row["count"] >= max_requests:
            retry_after = max(1, int(row["reset_at"] - now))
            return False, retry_after

        row["count"] += 1
        return True, 0


def _allow(scope, max_requests, window_sec):
    key = _counter_key(scope)
    redis_client = _get_redis_client()
    if redis_client is not None:
        try:
            return _allow_redis(redis_client, key, max_requests, window_sec)
        except Exception as exc:
            logger.warning("[RateLimit] Redis error, falling back to memory: %s", exc)
    return _allow_memory(key, max_requests, window_sec)


def rate_limit(
    scope,
    max_config_key,
    default_max,
    window_config_key="API_RATE_LIMIT_WINDOW_SEC",
    default_window=60,
):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            max_requests = int(current_app.config.get(max_config_key, default_max))
            window_sec = int(current_app.config.get(window_config_key, default_window))

            if max_requests <= 0 or window_sec <= 0:
                return fn(*args, **kwargs)

            ok, retry_after = _allow(scope, max_requests, window_sec)
            if not ok:
                return error_response(
                    "rate limit exceeded",
                    code="RATE_LIMITED",
                    http_status=429,
                    extra={"retry_after_sec": retry_after},
                )
            return fn(*args, **kwargs)

        return wrapper

    return decorator
