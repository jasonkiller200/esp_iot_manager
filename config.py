import os
from datetime import timedelta


def _load_dotenv_file():
    """原生 Linux / 非 Docker 環境自動載入 .env（不覆蓋已存在環境變數）。"""
    try:
        from dotenv import load_dotenv

        env_path = os.getenv("ENV_FILE") or os.path.join(os.getcwd(), ".env")
        load_dotenv(env_path, override=False)
        return
    except ImportError:
        pass

    env_path = os.getenv("ENV_FILE") or os.path.join(os.getcwd(), ".env")
    if not os.path.isfile(env_path):
        return
    try:
        with open(env_path, "r", encoding="utf-8") as fh:
            for raw_line in fh:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = value
    except OSError:
        pass


_load_dotenv_file()


def _build_engine_options(db_uri):
    if db_uri.startswith("sqlite:"):
        return {"connect_args": {"timeout": 15}}
    return {
        "pool_pre_ping": True,
        "pool_size": int(os.getenv("DB_POOL_SIZE", "10")),
        "max_overflow": int(os.getenv("DB_MAX_OVERFLOW", "20")),
        "pool_recycle": int(os.getenv("DB_POOL_RECYCLE", "1800")),
    }


def _parse_cors_origins():
    raw = os.getenv("CORS_ALLOWED_ORIGINS", "").strip()
    if not raw:
        return []
    if raw == "*":
        return "*"
    return [item.strip() for item in raw.split(",") if item.strip()]


class Config:
    ENV = os.getenv("FLASK_ENV", "production")
    DEBUG = os.getenv("FLASK_DEBUG", "0") == "1"

    SQLALCHEMY_DATABASE_URI = os.getenv("DATABASE_URL", "sqlite:///devices.db")
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = _build_engine_options(SQLALCHEMY_DATABASE_URI)

    # 獨立於 firmware/ 原始碼目錄，避免 /ota/ 意外提供 .ino 等檔案
    UPLOAD_FOLDER = os.getenv(
        "UPLOAD_FOLDER", os.path.join(os.getcwd(), "instance", "firmware_uploads")
    )
    SECRET_KEY = os.getenv("SECRET_KEY", "change-this-in-production")

    # Session 與 Cookie 安全設定
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = os.getenv("SESSION_COOKIE_SAMESITE", "Lax")
    SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "0") == "1"
    PERMANENT_SESSION_LIFETIME = timedelta(
        hours=int(os.getenv("SESSION_LIFETIME_HOURS", "12"))
    )

    # 僅限本機開發/測試明確開啟，production 永遠強制 Fail-Closed
    AUTH_DISABLED = os.getenv("AUTH_DISABLED", "0") == "1"
    CSRF_ENABLED = os.getenv("CSRF_ENABLED", "1") == "1"

    # 機器對機器 API Token（寫入 / 設備上報 / 管理）
    WRITE_API_TOKEN = os.getenv("WRITE_API_TOKEN", "")
    INGEST_API_TOKEN = os.getenv("INGEST_API_TOKEN", "")
    BLYNK_ADMIN_TOKEN = os.getenv("BLYNK_ADMIN_TOKEN", "")
    MAX_CONTENT_LENGTH = int(os.getenv("MAX_CONTENT_LENGTH", str(32 * 1024 * 1024)))

    # 反向代理、CORS、SocketIO、Redis
    TRUSTED_PROXY_COUNT = int(os.getenv("TRUSTED_PROXY_COUNT", "0"))
    CORS_ALLOWED_ORIGINS = _parse_cors_origins()
    REDIS_URL = os.getenv("REDIS_URL", "").strip() or None
    SOCKETIO_ASYNC_MODE = os.getenv("SOCKETIO_ASYNC_MODE", "threading")
    SOCKETIO_MESSAGE_QUEUE = os.getenv("SOCKETIO_MESSAGE_QUEUE", "").strip() or REDIS_URL

    # MQTT 設定（正式環境建議由獨立 systemd worker 啟動，Web 端設 ENABLE_MQTT_WORKER=0）
    ENABLE_MQTT_WORKER = os.getenv("ENABLE_MQTT_WORKER", "1") == "1"
    MQTT_BROKER_HOST = os.getenv("MQTT_BROKER_HOST", "localhost")
    MQTT_BROKER_PORT = int(os.getenv("MQTT_BROKER_PORT", "1883"))
    MQTT_USERNAME = os.getenv("MQTT_USERNAME")
    MQTT_PASSWORD = os.getenv("MQTT_PASSWORD")
    MQTT_USE_TLS = os.getenv("MQTT_USE_TLS", "0") == "1"
    MQTT_CA_CERTS = os.getenv("MQTT_CA_CERTS", "") or None
    MQTT_CLIENT_ID = os.getenv("MQTT_CLIENT_ID", "esp_iot_manager_worker")
    MQTT_FLUSH_BATCH_SIZE = int(os.getenv("MQTT_FLUSH_BATCH_SIZE", "100"))
    MQTT_FLUSH_INTERVAL_SEC = int(os.getenv("MQTT_FLUSH_INTERVAL_SEC", "2"))
    MQTT_MAX_BUFFER_SIZE = int(os.getenv("MQTT_MAX_BUFFER_SIZE", "50000"))

    # Rate Limit 設定
    API_RATE_LIMIT_WINDOW_SEC = int(os.getenv("API_RATE_LIMIT_WINDOW_SEC", "60"))
    LOGIN_RATE_LIMIT_MAX = int(os.getenv("LOGIN_RATE_LIMIT_MAX", "15"))
    INGEST_RATE_LIMIT_MAX = int(os.getenv("INGEST_RATE_LIMIT_MAX", "600"))
    BLYNK_ADMIN_RATE_LIMIT_MAX = int(os.getenv("BLYNK_ADMIN_RATE_LIMIT_MAX", "120"))
    DASHBOARD_WRITE_RATE_LIMIT_MAX = int(
        os.getenv("DASHBOARD_WRITE_RATE_LIMIT_MAX", "180")
    )

    # 控制命令白名單（逗號分隔，例如 V10,V11,system）
    CONTROL_PIN_WHITELIST = os.getenv("CONTROL_PIN_WHITELIST", "")

    # 日誌等級
    LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")

    @classmethod
    def validate_security(cls, config_mapping=None):
        """回傳 (errors, warnings)。正式環境若存在 errors 應 Fail-Fast 拒絕啟動。"""
        cfg = config_mapping if config_mapping is not None else cls.__dict__

        def _get(key, default=None):
            if isinstance(cfg, dict):
                return cfg.get(key, default)
            return getattr(cfg, key, default)

        errors = []
        warnings = []
        env = _get("ENV", "production")
        testing = bool(_get("TESTING", False))

        if env == "production" and not testing:
            secret_key = _get("SECRET_KEY", "")
            if not secret_key or secret_key == "change-this-in-production" or len(secret_key) < 24:
                errors.append("SECRET_KEY 未設定或強度不足（正式環境至少 24 字元且不可用預設值）")
            if _get("AUTH_DISABLED", False):
                errors.append("正式環境禁止開啟 AUTH_DISABLED=1")
            if not _get("INGEST_API_TOKEN", ""):
                errors.append("正式環境必須設定 INGEST_API_TOKEN")
            if not _get("WRITE_API_TOKEN", ""):
                warnings.append("WRITE_API_TOKEN 未設定（自動化寫入 API 將僅接受已登入管理員 Session）")
            if _get("WRITE_API_TOKEN") and _get("WRITE_API_TOKEN") == _get("INGEST_API_TOKEN"):
                errors.append("WRITE_API_TOKEN 與 INGEST_API_TOKEN 不可相同")
            if not _get("MQTT_USERNAME") or not _get("MQTT_PASSWORD"):
                warnings.append("MQTT_USERNAME / MQTT_PASSWORD 未設定，請確認 Broker 權限控管")
            if _get("CORS_ALLOWED_ORIGINS") == "*":
                warnings.append("CORS_ALLOWED_ORIGINS 設為 '*'，建議改為明確的內網網域清單")
            if str(_get("SQLALCHEMY_DATABASE_URI", "")).startswith("sqlite:"):
                warnings.append("正式環境建議切換至 PostgreSQL 以避免多程序寫入鎖定")

        return errors, warnings
