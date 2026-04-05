from functools import wraps
import hmac
from flask import current_app, request, flash, redirect, url_for
from app.response_utils import error_response


def _get_bearer_token():
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        return auth[7:].strip()
    return ""


def _get_request_token():
    return (
        _get_bearer_token()
        or request.headers.get("X-API-Token", "")
        or request.headers.get("X-Device-Token", "")
        or request.form.get("write_token", "")
        or request.args.get("token", "")
    )


def _token_matches(required, provided):
    required_text = str(required or "")
    provided_text = str(provided or "")
    if not required_text:
        return True
    if not provided_text:
        return False
    return hmac.compare_digest(required_text, provided_text)


def require_write_token():
    """保護寫入/控制端點：Bearer token 或 X-API-Token"""

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            required = current_app.config.get("WRITE_API_TOKEN", "")
            if not required:
                # 沒設定 token 時，維持向後相容（開發用）
                return fn(*args, **kwargs)

            provided = _get_request_token()
            if not _token_matches(required, provided):
                if not request.is_json:
                    flash("未授權：請先設定 WRITE_API_TOKEN", "danger")
                    return redirect(request.referrer or url_for("main.index"))
                return error_response(
                    "unauthorized",
                    code="UNAUTHORIZED",
                    http_status=401,
                )

            return fn(*args, **kwargs)

        return wrapper

    return decorator


def require_api_token(config_key, fallback_keys=None):
    """API 專用 token 保護：永遠回傳 JSON 401，不做 redirect。"""

    fallback_keys = tuple(fallback_keys or ())

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            required = current_app.config.get(config_key, "")
            if not required:
                for key in fallback_keys:
                    candidate = current_app.config.get(key, "")
                    if candidate:
                        required = candidate
                        break

            # 未設定保護 token 時，維持向後相容（開發用）
            if not required:
                return fn(*args, **kwargs)

            provided = _get_request_token()
            if not _token_matches(required, provided):
                return error_response(
                    "unauthorized",
                    code="UNAUTHORIZED",
                    http_status=401,
                )

            return fn(*args, **kwargs)

        return wrapper

    return decorator


def require_ingest_token():
    return require_api_token("INGEST_API_TOKEN", fallback_keys=("WRITE_API_TOKEN",))


def require_admin_token():
    return require_api_token("BLYNK_ADMIN_TOKEN", fallback_keys=("WRITE_API_TOKEN",))
