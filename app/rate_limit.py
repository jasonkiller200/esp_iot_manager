import time
import threading
from functools import wraps
from flask import current_app, request

from app.response_utils import error_response

_LOCK = threading.Lock()
_COUNTERS = {}


def _client_ip():
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.remote_addr or "unknown"


def _counter_key(scope):
    return f"{scope}:{_client_ip()}"


def _allow(scope, max_requests, window_sec):
    now = time.time()
    key = _counter_key(scope)
    with _LOCK:
        row = _COUNTERS.get(key)
        if not row or now >= row["reset_at"]:
            _COUNTERS[key] = {"count": 1, "reset_at": now + window_sec}
            return True, 0

        if row["count"] >= max_requests:
            retry_after = max(1, int(row["reset_at"] - now))
            return False, retry_after

        row["count"] += 1
        return True, 0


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
