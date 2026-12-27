import re
import logging
from urllib.parse import urlparse
from flask import Blueprint, render_template, request, redirect, url_for, flash
from app import db
from app.models.user import User
from app.auth import (
    login_user_session,
    logout_user_session,
    get_current_user,
    login_required,
    require_role,
    validate_csrf_token,
)
from app.rate_limit import rate_limit

logger = logging.getLogger(__name__)

auth_bp = Blueprint("auth", __name__)

USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.\-]{3,64}$")


def _safe_next_url(target):
    if not target:
        return url_for("dashboard.index")
    parsed = urlparse(target)
    if parsed.scheme or parsed.netloc or not target.startswith("/"):
        return url_for("dashboard.index")
    if target.startswith("//"):
        return url_for("dashboard.index")
    return target


@auth_bp.route("/login", methods=["GET", "POST"])
@rate_limit("login", "LOGIN_RATE_LIMIT_MAX", 15)
def login():
    if get_current_user():
        return redirect(url_for("dashboard.index"))

    next_url = _safe_next_url(request.args.get("next") or request.form.get("next"))

    if request.method == "POST":
        if not validate_csrf_token():
            flash("登入表單已過期，請重新送出", "danger")
            return render_template("login.html", next_url=next_url), 403

        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        user = User.query.filter_by(username=username).first()
        if not user or not user.is_active or not user.check_password(password):
            logger.warning("[AUTH] Failed login attempt for username=%s from ip=%s", username, request.remote_addr)
            flash("帳號或密碼錯誤，或帳號已停用", "danger")
            return render_template("login.html", next_url=next_url), 401

        login_user_session(user)
        logger.info("[AUTH] User logged in: username=%s role=%s", user.username, user.role)
        flash(f"歡迎回來，{user.username}", "success")
        return redirect(next_url)

    return render_template("login.html", next_url=next_url)


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    user = get_current_user()
    if user:
        logger.info("[AUTH] User logged out: username=%s", user.username)
    logout_user_session()
    flash("您已安全登出", "info")
    return redirect(url_for("auth.login"))


@auth_bp.route("/account/password", methods=["GET", "POST"])
@login_required
def change_password():
    user = get_current_user()
    if request.method == "POST":
        current_pw = request.form.get("current_password") or ""
        new_pw = request.form.get("new_password") or ""
        confirm_pw = request.form.get("confirm_password") or ""

        if not user.check_password(current_pw):
            flash("目前密碼不正確", "danger")
            return render_template("change_password.html"), 400
        if new_pw != confirm_pw:
            flash("兩次輸入的新密碼不一致", "danger")
            return render_template("change_password.html"), 400
        try:
            user.set_password(new_pw)
            db.session.commit()
            logger.info("[AUTH] Password changed by username=%s", user.username)
            flash("密碼已更新", "success")
            return redirect(url_for("dashboard.index"))
        except ValueError as exc:
            flash(str(exc), "danger")
            return render_template("change_password.html"), 400

    return render_template("change_password.html")


@auth_bp.route("/admin/users", methods=["GET"])
@require_role("admin", allow_tokens=())
def admin_users():
    users = User.query.order_by(User.id.asc()).all()
    return render_template("admin_users.html", users=users, valid_roles=User.VALID_ROLES)


@auth_bp.route("/admin/users/create", methods=["POST"])
@require_role("admin", allow_tokens=())
def create_user():
    username = (request.form.get("username") or "").strip()
    password = request.form.get("password") or ""
    role = (request.form.get("role") or "viewer").strip().lower()

    if not USERNAME_PATTERN.match(username):
        flash("帳號格式不合法（需 3-64 碼英數字、._-）", "danger")
        return redirect(url_for("auth.admin_users"))
    if role not in User.VALID_ROLES:
        flash("角色不合法", "danger")
        return redirect(url_for("auth.admin_users"))
    if User.query.filter_by(username=username).first():
        flash("此帳號已存在", "danger")
        return redirect(url_for("auth.admin_users"))

    try:
        user = User(username=username, role=role, is_active=True)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        logger.info("[AUTH] Admin created user=%s role=%s", username, role)
        flash(f"已建立帳號 {username} ({role})", "success")
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "danger")
    except Exception:
        db.session.rollback()
        logger.exception("[AUTH] Failed to create user=%s", username)
        flash("建立帳號失敗", "danger")

    return redirect(url_for("auth.admin_users"))


@auth_bp.route("/admin/users/<int:user_id>/role", methods=["POST"])
@require_role("admin", allow_tokens=())
def update_user_role(user_id):
    target = User.query.get_or_404(user_id)
    actor = get_current_user()
    new_role = (request.form.get("role") or "").strip().lower()

    if new_role not in User.VALID_ROLES:
        flash("角色不合法", "danger")
        return redirect(url_for("auth.admin_users"))
    if actor and target.id == actor.id and new_role != "admin":
        flash("無法降級自己的管理員權限", "danger")
        return redirect(url_for("auth.admin_users"))

    target.role = new_role
    db.session.commit()
    logger.info("[AUTH] Role updated user=%s role=%s by=%s", target.username, new_role, actor.username if actor else "token")
    flash(f"已將 {target.username} 角色更新為 {new_role}", "success")
    return redirect(url_for("auth.admin_users"))


@auth_bp.route("/admin/users/<int:user_id>/toggle", methods=["POST"])
@require_role("admin", allow_tokens=())
def toggle_user_active(user_id):
    target = User.query.get_or_404(user_id)
    actor = get_current_user()
    if actor and target.id == actor.id:
        flash("無法停用自己目前登入的帳號", "danger")
        return redirect(url_for("auth.admin_users"))

    target.is_active = not target.is_active
    db.session.commit()
    state = "啟用" if target.is_active else "停用"
    logger.info("[AUTH] User %s toggled to %s by=%s", target.username, state, actor.username if actor else "token")
    flash(f"已{state}帳號 {target.username}", "success")
    return redirect(url_for("auth.admin_users"))


@auth_bp.route("/admin/users/<int:user_id>/reset-password", methods=["POST"])
@require_role("admin", allow_tokens=())
def reset_user_password(user_id):
    target = User.query.get_or_404(user_id)
    new_password = request.form.get("new_password") or ""
    try:
        target.set_password(new_password)
        db.session.commit()
        logger.info("[AUTH] Password reset for user=%s", target.username)
        flash(f"已重設 {target.username} 的密碼", "success")
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "danger")
    return redirect(url_for("auth.admin_users"))
