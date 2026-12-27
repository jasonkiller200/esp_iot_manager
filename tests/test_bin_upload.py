import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from io import BytesIO
import pytest
from config import Config
from app import create_app, db
from app.models.firmware import Firmware
from app.models.user import User
from app import rate_limit as rate_limit_module


class UploadTestConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SECRET_KEY = "test-secret-key-for-upload-tests"
    WRITE_API_TOKEN = "test-write-token"
    INGEST_API_TOKEN = "test-ingest-token"
    CSRF_ENABLED = False


@pytest.fixture
def app(tmp_path):
    rate_limit_module._COUNTERS.clear()
    app = create_app(UploadTestConfig, start_mqtt=False)
    app.config["UPLOAD_FOLDER"] = str(tmp_path / "uploads")
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

    with app.app_context():
        db.create_all()
        admin = User(username="admin", role="admin", is_active=True)
        admin.set_password("AdminPass123!")
        db.session.add(admin)
        db.session.commit()
        yield app
        db.drop_all()
        rate_limit_module._COUNTERS.clear()


@pytest.fixture
def client(app):
    c = app.test_client()
    resp = c.post("/login", data={"username": "admin", "password": "AdminPass123!"})
    assert resp.status_code == 302
    return c


class TestBinUpload:
    def test_upload_valid_bin_with_sha256(self, client, app):
        # ESP 韌體 .bin 開頭位元組必須為 0xE9
        content = b"\xe9\x01\x02\x03test esp firmware"
        data = {
            "file": (BytesIO(content), "test_led_blink.bin"),
            "version": "1.2.3",
            "chip_type": "ESP8266",
        }
        response = client.post("/upload", data=data, content_type="multipart/form-data")
        assert response.status_code == 302

        firmware_path = os.path.join(app.config["UPLOAD_FOLDER"], "test_led_blink.bin")
        assert os.path.exists(firmware_path)

        with app.app_context():
            fw = Firmware.query.filter_by(filename="test_led_blink.bin").first()
            assert fw is not None
            assert fw.file_size == len(content)
            assert fw.sha256 and len(fw.sha256) == 64

    def test_upload_rejects_invalid_magic_byte(self, client, app):
        data = {
            "file": (BytesIO(b"\x00\x01\x02not-esp"), "bad.bin"),
            "version": "1.0.0",
            "chip_type": "ESP32",
        }
        response = client.post(
            "/upload",
            data=data,
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        assert response.status_code == 200
        assert "0xE9".encode("utf-8") in response.data

    def test_upload_invalid_extension(self, client):
        data = {"file": (BytesIO(b"test content"), "test.txt")}
        response = client.post(
            "/upload",
            data=data,
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        assert response.status_code == 200
        assert "只能上傳 .bin 檔案".encode("utf-8") in response.data

    def test_upload_no_file(self, client):
        response = client.post(
            "/upload",
            data={},
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        assert response.status_code == 200
        assert "沒有選擇檔案".encode("utf-8") in response.data

    def test_list_firmwares(self, client, app):
        with app.app_context():
            fw = Firmware(
                filename="firmware.bin",
                version="1.0.0",
                chip_type="ESP8266",
                sha256="a" * 64,
                file_size=16,
            )
            db.session.add(fw)
            db.session.commit()

        response = client.get("/")
        assert response.status_code == 200
        assert b"firmware.bin" in response.data
