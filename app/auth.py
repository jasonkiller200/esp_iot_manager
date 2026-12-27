from functools import wraps
import hmac
import secrets
from flask import current_app, g, request, flash, redirect, url_for, session
from app.response_utils import error_response


def _get_bearer_token():
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        return auth[7:].strip()
    return ""


def _get_header_token():
    """僅從 Header 取得 API Token，不再接受 URL Query String 或表單隱藏欄位。"""
    return (
        _get_bearer_token()
        or request.headers.get("X-API-Token", "").strip()
        or request.headers.get("X-Device-Token", "").strip()
    )


def _token_matches(required, provided):
    required_text = str(required or "")
    provided_text = str(provided or "")
    if not required_text or not provided_text:
        return False
    return hmac.compare_digest(required_text, provided_text)


def _is_auth_disabled():
    """僅限非 production / 測試環境且明確設定 AUTH_DISABLED=1 時允許跳過認證。"""
    if current_app.config.get("ENV") == "production" and not current_app.config.get("TESTING"):
        return False
    return bool(current_app.config.get("AUTH_DISABLED", False))


def _wants_json_response():
    if request.is_json:
        return True
    if request.path.startswith(("/api/", "/blynk/", "/dashboard/api/", "/dashboard/admin/", "/dashboard/datastream/")):
        return True
    if request.path.startswith("/dashboard/device/") and request.path.endswith(
        ("/edit", "/delete", "/control", "/reboot", "/commands")
    ):
        return True
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return True
    best = request.accept_mimetypes.best_match(["application/json", "text/html"])
    return best == "application/json" and request.accept_mimetypes[best] > request.accept_mimetypes["text/html"]


# ==================== Session 使用者與 CSRF ====================


def get_csrf_token():
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


def validate_csrf_token():
    if not current_app.config.get("CSRF_ENABLED", True):
        return True
    expected = session.get("_csrf_token", "")
    provided = (
        request.headers.get("X-CSRF-Token", "").strip()
        or request.form.get("csrf_token", "").strip()
    )
    if not expected or not provided:
        return False
    return hmac.compare_digest(expected, provided)


def load_current_user():
    from app import db
    from app.models.user import User

    user_id = session.get("user_id")
    if not user_id:
        g.current_user = None
        return None
    user = db.session.get(User, user_id)
    if not user or not user.is_active:
        session.pop("user_id", None)
        g.current_user = None
        return None
    g.current_user = user
    return user


def get_current_user():
    if not hasattr(g, "current_user"):
        return load_current_user()
    return g.current_user


def login_user_session(user):
    from app import db
    from app.time_utils import now_taipei_naive

    session.clear()
    session.permanent = True
    session["user_id"] = user.id
    session["role"] = user.role
    session["_csrf_token"] = secrets.token_urlsafe(32)
    user.last_login_at = now_taipei_naive()
    db.session.commit()
    g.current_user = user


def logout_user_session():
    session.clear()
    g.current_user = None


def _check_csrf_if_mutating():
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        return validate_csrf_token()
    return True


def _reject_unauthenticated():
    if _wants_json_response():
        return error_response(
            "unauthorized",
            code="UNAUTHORIZED",
            http_status=401,
        )
    flash("請先登入後再繼續操作", "warning")
    return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))


def _reject_forbidden(message="權限不足"):
    if _wants_json_response():
        return error_response(
            message,
            code="FORBIDDEN",
            http_status=403,
        )
    flash(message, "danger")
    return redirect(request.referrer or url_for("dashboard.index"))


def _match_any_configured_token(config_keys):
    provided = _get_header_token()
    if not provided:
        return False
    for key in config_keys:
        required = current_app.config.get(key, "")
        if required and _token_matches(required, provided):
            return True
    return False


# ==================== RBAC 與 API 裝飾器 ====================


def require_role(min_role="viewer", allow_tokens=("WRITE_API_TOKEN",)):
    """統一 RBAC 保護：支援已登入 Session（含 CSRF 檢查）或指定的管理 API Token。"""

    token_keys = tuple(allow_tokens or ())

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if _is_auth_disabled():
                return fn(*args, **kwargs)

            # 1. 若請求帶有有效 API Token Header，允許機器對機器呼叫（免 CSRF）
            if token_keys and _match_any_configured_token(token_keys):
                return fn(*args, **kwargs)

            # 2. 否則必須有已登入的 Web Session 使用者
            user = get_current_user()
            if not user:
                return _reject_unauthenticated()

            # 3. 寫入操作強制檢查 CSRF Token
            if not _check_csrf_if_mutating():
                if _wants_json_response():
                    return error_response(
                        "invalid csrf token",
                        code="CSRF_FAILED",
                        http_status=403,
                    )
                flash("表單驗證已過期，請重新整理後再試", "danger")
                return redirect(request.referrer or url_for("dashboard.index"))

            # 4. 檢查角色層級
            if not user.has_role(min_role):
                return _reject_forbidden(f"權限不足：需要 {min_role} 以上權限")

            return fn(*args, **kwargs)

        return wrapper

    return decorator


def login_required(fn):
    return require_role("viewer", allow_tokens=())(fn)


def require_write_token(min_role="operator"):
    """保護寫入/控制端點：接受指定角色以上的登入 Session 或 WRITE_API_TOKEN Header。"""
    return require_role(min_role=min_role, allow_tokens=("WRITE_API_TOKEN",))


def require_api_token(config_key, fallback_keys=None):
    """純 API Token 保護（Fail-Closed）：永遠回傳 JSON 401。"""

    keys = (config_key,) + tuple(fallback_keys or ())

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if _is_auth_disabled():
                return fn(*args, **kwargs)

            if _match_any_configured_token(keys):
                return fn(*args, **kwargs)

            return error_response(
                "unauthorized",
                code="UNAUTHORIZED",
                http_status=401,
            )

        return wrapper

    return decorator


def require_ingest_token():
    """設備資料上報專用 Token：嚴格獨立，不可 fallback 至 WRITE_API_TOKEN。"""
    return require_api_token("INGEST_API_TOKEN")


def require_admin_token():
    """管理 API：接受 Admin Session 或 BLYNK_ADMIN_TOKEN / WRITE_API_TOKEN。"""
    return require_role(
        min_role="admin", allow_tokens=("BLYNK_ADMIN_TOKEN", "WRITE_API_TOKEN")
    )


def require_ota_access():
    """OTA 韌體檢查與下載：接受設備 INGEST_API_TOKEN 或已登入 Viewer Session。"""
    return require_role(
        min_role="viewer", allow_tokens=("INGEST_API_TOKEN", "WRITE_API_TOKEN")
    )
