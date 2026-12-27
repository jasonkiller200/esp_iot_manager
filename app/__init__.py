import os
import logging
import click
from flask import Flask, request
from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate
from flask_socketio import SocketIO
from sqlalchemy import event
from sqlalchemy.engine import Engine
from werkzeug.middleware.proxy_fix import ProxyFix

from config import Config
from app.response_utils import error_response

db = SQLAlchemy()
migrate = Migrate()
socketio = SocketIO()


def _configure_logging(app):
    level_name = str(app.config.get("LOG_LEVEL", "INFO")).upper()
    level = getattr(logging, level_name, logging.INFO)
    root_logger = logging.getLogger()
    if not root_logger.handlers:
        logging.basicConfig(
            level=level,
            format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    else:
        root_logger.setLevel(level)


@event.listens_for(Engine, "connect")
def _configure_sqlite_pragmas(dbapi_connection, _connection_record):
    """若仍使用 SQLite，強制啟用 WAL、busy_timeout 與外鍵約束以降低鎖庫風險。"""
    module_name = type(dbapi_connection).__module__
    if "sqlite3" in module_name:
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA busy_timeout=10000")
            cursor.execute("PRAGMA foreign_keys=ON")
        finally:
            cursor.close()


def create_app(config_class=Config, start_mqtt=None):
    app = Flask(__name__)
    app.config.from_object(config_class)

    _configure_logging(app)
    logger = logging.getLogger(__name__)

    # 確保韌體上傳目錄存在
    upload_folder = app.config.get("UPLOAD_FOLDER")
    if upload_folder:
        os.makedirs(upload_folder, exist_ok=True)

    # 正式環境安全檢查（Fail-Fast）
    errors, warnings = Config.validate_security(app.config)
    for warning in warnings:
        logger.warning("[SECURITY] %s", warning)
    if errors:
        for err in errors:
            logger.error("[SECURITY] %s", err)
        raise RuntimeError("Security validation failed: " + "; ".join(errors))

    # 若部署在 Nginx 等反向代理後方，啟用 ProxyFix 取得正確 client IP / proto
    proxy_count = int(app.config.get("TRUSTED_PROXY_COUNT", 0) or 0)
    if proxy_count > 0:
        app.wsgi_app = ProxyFix(
            app.wsgi_app,
            x_for=proxy_count,
            x_proto=proxy_count,
            x_host=proxy_count,
            x_prefix=proxy_count,
        )

    db.init_app(app)
    migrate.init_app(app, db)

    cors_origins = app.config.get("CORS_ALLOWED_ORIGINS")
    if not cors_origins and app.config.get("ENV") != "production":
        cors_origins = "*"
    socketio.init_app(
        app,
        cors_allowed_origins=cors_origins,
        async_mode=app.config.get("SOCKETIO_ASYNC_MODE", "threading"),
        message_queue=app.config.get("SOCKETIO_MESSAGE_QUEUE"),
    )

    # 初始化 MQTT Manager（CLI 腳本或純 Web Worker 可透過 start_mqtt=False / ENABLE_MQTT_WORKER=0 停用）
    should_start_mqtt = (
        app.config.get("ENABLE_MQTT_WORKER", True)
        if start_mqtt is None
        else bool(start_mqtt)
    )
    if should_start_mqtt and not app.config.get("TESTING", False):
        from app.mqtt_manager import mqtt_manager

        mqtt_manager.init_app(app)

    # 註冊請求前載入使用者與模板變數
    from app.auth import load_current_user, get_current_user, get_csrf_token

    @app.before_request
    def _load_user():
        load_current_user()

    @app.context_processor
    def _inject_auth_context():
        return {
            "current_user": get_current_user(),
            "csrf_token": get_csrf_token,
        }

    @app.after_request
    def _set_security_headers(response):
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "font-src 'self' data:; connect-src 'self' ws: wss:;",
        )
        return response

    # 統一 API JSON 錯誤處理
    def _is_api_path():
        return request.path.startswith(("/api/", "/blynk/", "/dashboard/api/", "/dashboard/admin/"))

    @app.errorhandler(400)
    def _handle_400(err):
        if _is_api_path():
            return error_response("bad request", code="BAD_REQUEST", http_status=400)
        return err

    @app.errorhandler(404)
    def _handle_404(err):
        if _is_api_path():
            return error_response("not found", code="NOT_FOUND", http_status=404)
        return err

    @app.errorhandler(405)
    def _handle_405(err):
        if _is_api_path():
            return error_response("method not allowed", code="METHOD_NOT_ALLOWED", http_status=405)
        return err

    @app.errorhandler(500)
    def _handle_500(err):
        logger.exception("Unhandled server error on %s", request.path)
        if _is_api_path():
            return error_response("internal server error", code="INTERNAL_ERROR", http_status=500)
        return err

    # 註冊 Blueprints
    from app.routes.auth_routes import auth_bp
    from app.routes.main import main_bp
    from app.routes.api import api_bp
    from app.routes.blynk_api import blynk_bp
    from app.routes.dashboard import dashboard_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(api_bp, url_prefix="/api")
    app.register_blueprint(blynk_bp, url_prefix="/blynk")
    app.register_blueprint(dashboard_bp, url_prefix="/dashboard")

    # 註冊管理員建立 CLI：flask create-admin --username admin
    @app.cli.command("create-admin")
    @click.option("--username", prompt="Admin username", help="管理員帳號")
    @click.option(
        "--password",
        prompt=True,
        hide_input=True,
        confirmation_prompt=True,
        help="管理員密碼（至少 8 字元）",
    )
    def create_admin_cmd(username, password):
        """建立或重設初始系統管理員帳號。"""
        from app.models.user import User

        uname = username.strip()
        user = User.query.filter_by(username=uname).first()
        if user:
            user.role = "admin"
            user.is_active = True
            user.set_password(password)
            db.session.commit()
            click.echo(f"已更新管理員帳號：{uname}")
        else:
            user = User(username=uname, role="admin", is_active=True)
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            click.echo(f"已建立管理員帳號：{uname}")

    return app
