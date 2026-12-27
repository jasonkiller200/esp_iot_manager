import os
import sys
from datetime import timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from config import Config
from app import create_app, db
from app.models.user import User
from app.models.device import Device
from app.models.firmware import Firmware
from app.models.datastream import DataStream, DataPoint
from app.models.command import DeviceCommand
from app.time_utils import now_taipei_naive
from app import rate_limit as rate_limit_module
from scripts.aggregate_data import aggregate_raw_to_hourly_safe


class ProdTestConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SECRET_KEY = "unit-test-secret-key-at-least-32-chars"
    WRITE_API_TOKEN = "write-secret-token"
    INGEST_API_TOKEN = "ingest-secret-token"
    BLYNK_ADMIN_TOKEN = "admin-secret-token"
    CSRF_ENABLED = False


@pytest.fixture
def app(tmp_path):
    rate_limit_module._COUNTERS.clear()
    app = create_app(ProdTestConfig, start_mqtt=False)
    app.config["UPLOAD_FOLDER"] = str(tmp_path / "uploads")
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

    with app.app_context():
        db.create_all()
        for uname, role in [("viewer1", "viewer"), ("op1", "operator"), ("admin1", "admin")]:
            u = User(username=uname, role=role, is_active=True)
            u.set_password("Password123!")
            db.session.add(u)
        db.session.add(Device(mac="AA:BB:CC:00:00:01", chip_type="ESP32", version="1.0.0"))
        db.session.commit()
        yield app
        db.drop_all()
        rate_limit_module._COUNTERS.clear()


def _login(client, username):
    resp = client.post("/login", data={"username": username, "password": "Password123!"})
    assert resp.status_code == 302


def test_fail_closed_security_validation():
    errors, _ = Config.validate_security(
        {
            "ENV": "production",
            "TESTING": False,
            "SECRET_KEY": "change-this-in-production",
            "INGEST_API_TOKEN": "",
            "WRITE_API_TOKEN": "",
            "AUTH_DISABLED": True,
        }
    )
    assert len(errors) >= 3


def test_unauthenticated_dashboard_redirects_to_login(app):
    client = app.test_client()
    resp = client.get("/dashboard/")
    assert resp.status_code == 302
    assert "/login" in resp.headers["Location"]


def test_rbac_viewer_operator_admin(app):
    viewer = app.test_client()
    _login(viewer, "viewer1")
    assert viewer.get("/dashboard/").status_code == 200
    assert viewer.get("/dashboard/api/devices").status_code == 200
    assert viewer.post("/dashboard/device/AA:BB:CC:00:00:01/edit", json={"name": "X"}).status_code == 403
    assert viewer.get("/dashboard/admin/db-health").status_code == 403

    op = app.test_client()
    _login(op, "op1")
    assert op.post("/dashboard/device/AA:BB:CC:00:00:01/edit", json={"name": "Lab-1"}).status_code == 200
    assert op.post("/dashboard/device/AA:BB:CC:00:00:01/delete").status_code == 403

    admin = app.test_client()
    _login(admin, "admin1")
    assert admin.get("/dashboard/admin/db-health").status_code == 200
    assert admin.get("/admin/users").status_code == 200


def test_taipei_timezone_commands_no_typeerror(app):
    admin = app.test_client()
    _login(admin, "admin1")

    with app.app_context():
        cmd = DeviceCommand(
            command_id=DeviceCommand.new_command_id(),
            device_mac="AA:BB:CC:00:00:01",
            command_type="control",
            pin="V10",
            value="1",
            status="sent",
            requested_by="admin1",
            timeout_at=now_taipei_naive() - timedelta(seconds=30),
        )
        db.session.add(cmd)
        db.session.commit()

    resp = admin.get("/dashboard/device/AA:BB:CC:00:00:01/commands")
    assert resp.status_code == 200
    rows = resp.get_json()
    assert len(rows) == 1
    assert rows[0]["status"] == "timeout"
    assert rows[0]["created_at"].endswith("+08:00")


def test_ota_cross_chip_isolation_and_auth(app):
    admin = app.test_client()
    _login(admin, "admin1")

    with app.app_context():
        fw32 = Firmware(filename="esp32_v2.bin", version="2.0.0", chip_type="ESP32", is_active=False)
        fw8266 = Firmware(filename="esp8266_v1.bin", version="1.0.0", chip_type="ESP8266", is_active=True)
        db.session.add_all([fw32, fw8266])
        db.session.commit()
        fw32_id = fw32.id

    # 設定 ESP32 最新不應關閉 ESP8266 的 active 狀態
    resp = admin.post(f"/firmware/set_latest/{fw32_id}")
    assert resp.status_code == 302

    with app.app_context():
        assert Firmware.query.filter_by(chip_type="ESP32", is_active=True).count() == 1
        assert Firmware.query.filter_by(chip_type="ESP8266", is_active=True).count() == 1

    # 未認證不可下載 OTA
    anon = app.test_client()
    assert anon.get("/api/ota/esp32_v2.bin").status_code == 401
    # 未註冊檔案即使帶 Token 也回 404（防止下載 .ino）
    assert anon.get("/api/ota/secret.ino", headers={"X-API-Token": "ingest-secret-token"}).status_code == 404


def test_chunked_aggregation_taipei(app):
    with app.app_context():
        db.session.add(DataStream(device_mac="AA:BB:CC:00:00:01", pin="V0", name="Temp"))
        now = now_taipei_naive()
        db.session.add_all(
            [
                DataPoint(device_mac="AA:BB:CC:00:00:01", pin="V0", value="25.0", timestamp=now - timedelta(minutes=10)),
                DataPoint(device_mac="AA:BB:CC:00:00:01", pin="V0", value="27.0", timestamp=now - timedelta(minutes=5)),
            ]
        )
        db.session.commit()

        result = aggregate_raw_to_hourly_safe(raw_keep_days=7, lookback_days=7)
        assert result["upserted_hourly"] >= 1
