import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from config import Config
from app import create_app, db
from app.models.user import User
from app.models.device import Device
from app.models.datastream import DataStream, DataPoint
from app.models.dashboard_layout import DeviceLayout
from app.time_utils import now_taipei_naive
from app import rate_limit as rate_limit_module


class BlynkLayoutTestConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SECRET_KEY = "blynk-layout-test-secret-key-32-chars"
    WRITE_API_TOKEN = "write-token"
    INGEST_API_TOKEN = "ingest-token"
    CSRF_ENABLED = False


@pytest.fixture
def app():
    rate_limit_module._COUNTERS.clear()
    app = create_app(BlynkLayoutTestConfig, start_mqtt=False)
    with app.app_context():
        db.create_all()
        for uname, role in [("viewer1", "viewer"), ("op1", "operator"), ("admin1", "admin")]:
            u = User(username=uname, role=role, is_active=True)
            u.set_password("Password123!")
            db.session.add(u)
        db.session.add(Device(mac="AA:BB:CC:11:22:33", name="TestESP32", chip_type="ESP32"))
        db.session.flush()
        db.session.add_all(
            [
                DataStream(device_mac="AA:BB:CC:11:22:33", pin="V0", name="Temp", unit="°C"),
                DataStream(device_mac="AA:BB:CC:11:22:33", pin="V1", name="Hum", unit="%"),
            ]
        )
        db.session.add_all(
            [
                DataPoint(device_mac="AA:BB:CC:11:22:33", pin="V0", value="26.5", timestamp=now_taipei_naive()),
                DataPoint(device_mac="AA:BB:CC:11:22:33", pin="V1", value="60.0", timestamp=now_taipei_naive()),
            ]
        )
        db.session.commit()
        yield app
        db.drop_all()
        rate_limit_module._COUNTERS.clear()


def _login(client, username):
    resp = client.post("/login", data={"username": username, "password": "Password123!"})
    assert resp.status_code == 302


def _sample_layout():
    return {
        "schema_version": 1,
        "columns": 12,
        "cell_height": 72,
        "widgets": [
            {
                "id": "w_temp",
                "type": "gauge",
                "x": 0,
                "y": 0,
                "w": 3,
                "h": 3,
                "title": "溫度",
                "pin": "V0",
                "config": {"color": "#23C48E", "unit": "°C", "min": 0, "max": 50, "decimals": 1},
            },
            {
                "id": "w_sw",
                "type": "switch",
                "x": 3,
                "y": 0,
                "w": 3,
                "h": 2,
                "title": "風扇",
                "pin": "V10",
                "config": {"on_value": "ON", "off_value": "OFF", "color": "#23C48E"},
            },
        ],
    }


def test_auto_layout_fallback_and_device_page_renders(app):
    viewer = app.test_client()
    _login(viewer, "viewer1")

    res = viewer.get("/dashboard/api/device/AA:BB:CC:11:22:33/layout")
    assert res.status_code == 200
    body = res.get_json()
    assert body["source"] == "auto"
    assert len(body["layout"]["widgets"]) >= 2

    page = viewer.get("/dashboard/device/AA:BB:CC:11:22:33")
    assert page.status_code == 200
    assert b"blynkGrid" in page.data


def test_layout_save_rbac_validation_and_optimistic_lock(app):
    viewer = app.test_client()
    _login(viewer, "viewer1")
    r_deny = viewer.put(
        "/dashboard/api/device/AA:BB:CC:11:22:33/layout",
        json={"layout": _sample_layout()},
    )
    assert r_deny.status_code == 403

    op = app.test_client()
    _login(op, "op1")

    # 非法座標 (x + w > 12) 必須回 400
    bad = _sample_layout()
    bad["widgets"][0]["x"] = 10
    bad["widgets"][0]["w"] = 4
    r_bad = op.put("/dashboard/api/device/AA:BB:CC:11:22:33/layout", json={"layout": bad})
    assert r_bad.status_code == 400
    assert r_bad.get_json()["code"] == "INVALID_LAYOUT"

    # 正常儲存 version=1
    r_ok = op.put(
        "/dashboard/api/device/AA:BB:CC:11:22:33/layout",
        json={"layout": _sample_layout(), "expected_version": 0},
    )
    assert r_ok.status_code == 200
    assert r_ok.get_json()["version"] == 1

    # 過期版本 expected_version=0 必須觸發 409 CONFLICT
    r_conflict = op.put(
        "/dashboard/api/device/AA:BB:CC:11:22:33/layout",
        json={"layout": _sample_layout(), "expected_version": 0},
    )
    assert r_conflict.status_code == 409
    assert r_conflict.get_json()["code"] == "CONFLICT"


def test_template_workflow_and_batch_multipin_data(app):
    op = app.test_client()
    _login(op, "op1")
    admin = app.test_client()
    _login(admin, "admin1")

    # Operator 不可設為晶片預設樣板
    r_forbid = op.post(
        "/dashboard/api/templates",
        json={"name": "T1", "chip_type": "ESP32", "is_default_for_chip": True, "layout": _sample_layout()},
    )
    assert r_forbid.status_code == 403

    # Admin 建立 ESP32 預設樣板
    r_tpl = admin.post(
        "/dashboard/api/templates",
        json={"name": "ESP32 Default", "chip_type": "ESP32", "is_default_for_chip": True, "layout": _sample_layout()},
    )
    assert r_tpl.status_code == 201
    tpl_id = r_tpl.get_json()["template"]["id"]

    # 設備無自訂排版時自動繼承 ESP32 預設樣板
    r_get = op.get("/dashboard/api/device/AA:BB:CC:11:22:33/layout")
    assert r_get.status_code == 200
    assert r_get.get_json()["source"] == "template"

    # 套用樣板至單設備
    r_apply = op.post(
        "/dashboard/api/device/AA:BB:CC:11:22:33/layout/apply-template",
        json={"template_id": tpl_id},
    )
    assert r_apply.status_code == 200
    assert r_apply.get_json()["source"] == "device"

    # 批次多 Pin 歷史查詢
    r_batch = op.get("/dashboard/api/device/AA:BB:CC:11:22:33/data?pins=V0,V1&hours=24")
    assert r_batch.status_code == 200
    series = r_batch.get_json()["series"]
    assert len(series["V0"]) == 1
    assert len(series["V1"]) == 1

    # 刪除設備會同步清除 DeviceLayout
    r_del = admin.post("/dashboard/device/AA:BB:CC:11:22:33/delete")
    assert r_del.status_code == 200
    with app.app_context():
        assert DeviceLayout.query.filter_by(device_mac="AA:BB:CC:11:22:33").count() == 0
