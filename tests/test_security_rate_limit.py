import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from config import Config
from app import create_app, db
from app.mqtt_manager import MQTTManager
from app import rate_limit as rate_limit_module
from app.models.device import Device


class TestConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SECRET_KEY = "test-secret"
    WRITE_API_TOKEN = "write-token"
    INGEST_API_TOKEN = "ingest-token"
    BLYNK_ADMIN_TOKEN = "admin-token"
    INGEST_RATE_LIMIT_MAX = 2
    BLYNK_ADMIN_RATE_LIMIT_MAX = 2
    DASHBOARD_WRITE_RATE_LIMIT_MAX = 2
    API_RATE_LIMIT_WINDOW_SEC = 60


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setattr(MQTTManager, "init_app", lambda self, app: None)
    rate_limit_module._COUNTERS.clear()

    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
        yield app
        db.drop_all()
        rate_limit_module._COUNTERS.clear()


@pytest.fixture
def client(app):
    return app.test_client()


def test_update_status_requires_ingest_token(client):
    response = client.post("/api/update_status", json={"mac": "AA:BB:CC:DD:EE:FF"})
    assert response.status_code == 401
    body = response.get_json()
    assert body["code"] == "UNAUTHORIZED"


def test_update_status_with_ingest_token_ok(client):
    response = client.post(
        "/api/update_status",
        json={"mac": "AA:BB:CC:DD:EE:FF", "chip_type": "esp32"},
        headers={"X-Device-Token": "ingest-token"},
    )
    assert response.status_code == 200
    body = response.get_json()
    assert body["status"] == "ok"


def test_blynk_admin_requires_admin_token(client):
    response = client.post(
        "/blynk/admin/datastream",
        json={"device_mac": "AA:BB:CC:DD:EE:FF", "pin": "V0"},
        headers={"X-Device-Token": "ingest-token"},
    )
    assert response.status_code == 401
    body = response.get_json()
    assert body["code"] == "UNAUTHORIZED"


def test_ingest_rate_limit_returns_429(client):
    headers = {"X-Device-Token": "ingest-token"}
    payload = {"mac": "AA:BB:CC:DD:EE:11"}

    r1 = client.post("/api/update_status", json=payload, headers=headers)
    r2 = client.post("/api/update_status", json=payload, headers=headers)
    r3 = client.post("/api/update_status", json=payload, headers=headers)

    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r3.status_code == 429
    body = r3.get_json()
    assert body["code"] == "RATE_LIMITED"


def test_dashboard_write_requires_write_token(client, app):
    with app.app_context():
        db.session.add(Device(mac="AA:BB:CC:DD:EE:77"))
        db.session.commit()

    response = client.post(
        "/dashboard/device/AA:BB:CC:DD:EE:77/edit",
        json={"name": "Lab Device"},
    )
    assert response.status_code == 401
    body = response.get_json()
    assert body["code"] == "UNAUTHORIZED"


def test_dashboard_write_rate_limit_returns_429(client, app):
    with app.app_context():
        db.session.add(Device(mac="AA:BB:CC:DD:EE:88"))
        db.session.commit()

    headers = {"X-API-Token": "write-token"}
    payload = {"name": "Device A"}

    r1 = client.post(
        "/dashboard/device/AA:BB:CC:DD:EE:88/edit",
        json=payload,
        headers=headers,
    )
    r2 = client.post(
        "/dashboard/device/AA:BB:CC:DD:EE:88/edit",
        json=payload,
        headers=headers,
    )
    r3 = client.post(
        "/dashboard/device/AA:BB:CC:DD:EE:88/edit",
        json=payload,
        headers=headers,
    )

    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r3.status_code == 429
    body = r3.get_json()
    assert body["code"] == "RATE_LIMITED"
