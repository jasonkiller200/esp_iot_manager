import hashlib
import logging
import os
import uuid
from werkzeug.utils import secure_filename
from flask import (
    Blueprint,
    render_template,
    current_app,
    request,
    redirect,
    url_for,
    flash,
    send_from_directory,
    abort,
)
from app.models.device import Device
from app.models.firmware import Firmware
from app import db
from app.auth import require_role, require_write_token, require_ota_access
from app.rate_limit import rate_limit

logger = logging.getLogger(__name__)
main_bp = Blueprint("main", __name__)

VALID_CHIP_TYPES = {"ESP8266", "ESP32", "ESP32-S2", "ESP32-S3", "ESP32-C3", "ESP32-C6"}


def _safe_send_registered_firmware(filename):
    safe_name = secure_filename(filename or "")
    if not safe_name or safe_name != filename or not safe_name.lower().endswith(".bin"):
        abort(404)

    fw = Firmware.query.filter_by(filename=safe_name).first()
    if not fw:
        abort(404)

    upload_root = os.path.realpath(current_app.config["UPLOAD_FOLDER"])
    filepath = os.path.realpath(os.path.join(upload_root, safe_name))
    if not filepath.startswith(upload_root + os.sep) or not os.path.isfile(filepath):
        abort(404)

    return send_from_directory(upload_root, safe_name, as_attachment=True)


@main_bp.route("/")
@require_role("viewer")
def index():
    devices = Device.query.order_by(Device.last_seen.desc()).all()
    firmwares = Firmware.query.order_by(Firmware.uploaded_at.desc()).all()
    return render_template("index.html", devices=devices, firmwares=firmwares)


@main_bp.route("/ota/<filename>")
@require_ota_access()
def download_ota(filename):
    return _safe_send_registered_firmware(filename)


@main_bp.route("/upload", methods=["POST"])
@rate_limit("firmware_upload", "DASHBOARD_WRITE_RATE_LIMIT_MAX", 60)
@require_write_token("admin")
def upload_file():
    if "file" not in request.files:
        flash("沒有選擇檔案", "danger")
        return redirect(url_for("main.index"))

    file = request.files["file"]
    version = (request.form.get("version") or "1.0.0").strip()[:20]
    chip_type = (request.form.get("chip_type") or "ESP8266").strip().upper()[:20]
    description = (request.form.get("description") or "").strip()[:200]

    if not file.filename:
        flash("沒有選擇檔案", "danger")
        return redirect(url_for("main.index"))

    if chip_type not in VALID_CHIP_TYPES:
        flash(f"不支援的晶片類型：{chip_type}", "danger")
        return redirect(url_for("main.index"))

    safe_name = secure_filename(file.filename or "")
    if not safe_name or not safe_name.lower().endswith(".bin"):
        flash("只能上傳 .bin 檔案", "danger")
        return redirect(url_for("main.index"))

    raw_bytes = file.read()
    if not raw_bytes:
        flash("韌體檔案不可為空", "danger")
        return redirect(url_for("main.index"))

    strict_magic = current_app.config.get("STRICT_ESP_MAGIC_BYTE", True)
    if strict_magic and raw_bytes[0] != 0xE9:
        flash("檔案格式不符：ESP 韌體 .bin 開頭位元組必須為 0xE9", "danger")
        return redirect(url_for("main.index"))

    sha256_hex = hashlib.sha256(raw_bytes).hexdigest()
    file_size = len(raw_bytes)

    upload_root = os.path.realpath(current_app.config["UPLOAD_FOLDER"])
    os.makedirs(upload_root, exist_ok=True)

    # 避免覆蓋既有線上韌體檔案
    filename = safe_name
    filepath = os.path.realpath(os.path.join(upload_root, filename))
    if os.path.exists(filepath):
        stem, ext = os.path.splitext(safe_name)
        filename = f"{stem}_{uuid.uuid4().hex[:8]}{ext}"
        filepath = os.path.realpath(os.path.join(upload_root, filename))

    if not filepath.startswith(upload_root + os.sep):
        flash("上傳路徑不合法", "danger")
        return redirect(url_for("main.index"))

    try:
        with open(filepath, "wb") as out:
            out.write(raw_bytes)

        fw = Firmware(
            filename=filename,
            version=version,
            chip_type=chip_type,
            description=description,
            sha256=sha256_hex,
            file_size=file_size,
            is_active=False,
        )
        db.session.add(fw)
        db.session.commit()

        logger.info(
            "Uploaded firmware %s v%s (%s, %s bytes, sha256=%s)",
            filename,
            version,
            chip_type,
            file_size,
            sha256_hex[:12],
        )
        flash(f"上傳成功: {filename} (v{version}, SHA256: {sha256_hex[:12]}...)", "success")
    except Exception:
        db.session.rollback()
        if os.path.exists(filepath):
            try:
                os.remove(filepath)
            except OSError:
                pass
        logger.exception("Failed to upload firmware %s", filename)
        flash("上傳失敗，請檢查伺服器日誌", "danger")

    return redirect(url_for("main.index"))


@main_bp.route("/firmware/delete/<int:fw_id>", methods=["POST"])
@rate_limit("firmware_write", "DASHBOARD_WRITE_RATE_LIMIT_MAX", 60)
@require_write_token("admin")
def delete_firmware(fw_id):
    fw = Firmware.query.get_or_404(fw_id)
    try:
        upload_root = os.path.realpath(current_app.config["UPLOAD_FOLDER"])
        filepath = os.path.realpath(os.path.join(upload_root, fw.filename))
        if filepath.startswith(upload_root + os.sep) and os.path.isfile(filepath):
            os.remove(filepath)
        db.session.delete(fw)
        db.session.commit()
        flash(f"已刪除: {fw.filename} (v{fw.version})", "success")
    except Exception:
        db.session.rollback()
        logger.exception("Failed to delete firmware id=%s", fw_id)
        flash("刪除韌體失敗，請檢查伺服器日誌", "danger")
    return redirect(url_for("main.index"))


@main_bp.route("/firmware/set_latest/<int:fw_id>", methods=["POST"])
@rate_limit("firmware_write", "DASHBOARD_WRITE_RATE_LIMIT_MAX", 60)
@require_write_token("admin")
def set_latest_version(fw_id):
    fw = Firmware.query.get_or_404(fw_id)
    try:
        # 僅停用同晶片類型的其他版本，避免設 ESP32 最新時誤關 ESP8266
        Firmware.query.filter_by(chip_type=fw.chip_type).update({"is_active": False})
        fw.is_active = True
        db.session.commit()
        flash(f"已設定 {fw.chip_type} 最新版本: v{fw.version}", "success")
    except Exception:
        db.session.rollback()
        logger.exception("Failed to set latest firmware id=%s", fw_id)
        flash("設定最新版本失敗，請檢查伺服器日誌", "danger")
    return redirect(url_for("main.index"))


@main_bp.route("/device/push_update/<int:device_id>", methods=["POST"])
@rate_limit("firmware_write", "DASHBOARD_WRITE_RATE_LIMIT_MAX", 60)
@require_write_token("admin")
def push_update(device_id):
    device = Device.query.get_or_404(device_id)
    version = (request.form.get("version") or "").strip()

    if not version:
        flash("請選擇要推送的版本", "danger")
        return redirect(url_for("main.index"))

    try:
        # 嚴格精確比對版本號與晶片類型，杜絕跨晶片推送導致裝置變磚
        fw = Firmware.query.filter_by(
            version=version, chip_type=(device.chip_type or "").upper()
        ).first()

        if not fw:
            flash(
                f"找不到符合晶片 {device.chip_type} 的精確版本 (v{version})，已中止推送以避免變磚",
                "danger",
            )
            return redirect(url_for("main.index"))

        device.pending_update = True
        device.target_version = fw.version
        db.session.commit()

        logger.info(
            "Queued OTA push device=%s chip=%s target_version=%s",
            device.mac,
            device.chip_type,
            fw.version,
        )
        flash(
            f"已排程更新 {device.mac} ({device.chip_type}) 至 v{fw.version}，等待設備下次心跳執行",
            "success",
        )
    except Exception:
        db.session.rollback()
        logger.exception("Failed to queue OTA push for device_id=%s", device_id)
        flash("發送更新請求失敗，請檢查伺服器日誌", "danger")

    return redirect(url_for("main.index"))
