import logging
from flask import Blueprint, request, jsonify, current_app
from app import db
from app.models.device import Device
from app.models.firmware import Firmware
from app.auth import require_ingest_token, require_ota_access
from app.rate_limit import rate_limit
from app.response_utils import error_response
from app.time_utils import now_taipei_naive
from app.routes.main import _safe_send_registered_firmware

logger = logging.getLogger(__name__)
api_bp = Blueprint("api", __name__)


def _serialize_firmware_payload(fw, update_available, force_update=False):
    payload = {
        "version": fw.version,
        "filename": fw.filename,
        "url": f"/api/ota/{fw.filename}",
        "sha256": fw.sha256,
        "file_size": fw.file_size,
        "update_available": bool(update_available),
    }
    if force_update:
        payload["force_update"] = True
    return payload


@api_bp.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok"})


@api_bp.route("/ready", methods=["GET"])
def ready():
    try:
        db.session.execute(db.text("SELECT 1"))
    except Exception:
        logger.exception("Readiness check failed: database unreachable")
        return jsonify({"status": "not_ready", "component": "database"}), 503

    mqtt_enabled = bool(current_app.config.get("ENABLE_MQTT_WORKER", True))
    mqtt_status = "external"
    if mqtt_enabled and not current_app.config.get("TESTING", False):
        from app.mqtt_manager import mqtt_manager

        mqtt_status = (
            "connected"
            if (mqtt_manager.connected and mqtt_manager.is_flusher_alive())
            else "degraded"
        )

    return jsonify({"status": "ready", "database": "ok", "mqtt": mqtt_status})


@api_bp.route("/update_status", methods=["POST"])
@rate_limit("ingest", "INGEST_RATE_LIMIT_MAX", 600)
@require_ingest_token()
def update_status():
    data = request.get_json(silent=True) or {}
    mac = (data.get("mac") or "").strip()
    if not mac or len(mac) > 20:
        return error_response(
            "mac is required",
            code="INVALID_ARGUMENT",
            http_status=400,
        )

    device = Device.query.filter_by(mac=mac).first()
    if not device:
        device = Device(mac=mac)
        db.session.add(device)

    device.ip = (data.get("ip") or device.ip or "")[:20]
    device.version = (data.get("version") or device.version or "")[:20]
    chip_raw = data.get("chip_type")
    if chip_raw:
        device.chip_type = str(chip_raw).strip().upper()[:20]
    device.last_seen = now_taipei_naive()

    force_target_version = None
    if device.pending_update:
        force_target_version = device.target_version
        device.pending_update = False

    db.session.commit()

    response = {"status": "ok"}

    if force_target_version:
        latest_fw = Firmware.query.filter_by(
            chip_type=device.chip_type, version=force_target_version
        ).first()
        if latest_fw:
            response["firmware"] = _serialize_firmware_payload(
                latest_fw, update_available=True, force_update=True
            )
        return jsonify(response)

    latest_fw = Firmware.query.filter_by(
        chip_type=device.chip_type, is_active=True
    ).first()
    if latest_fw:
        response["firmware"] = _serialize_firmware_payload(
            latest_fw, update_available=(latest_fw.version != device.version)
        )

    return jsonify(response)


@api_bp.route("/ota/<filename>")
@require_ota_access()
def download_ota(filename):
    return _safe_send_registered_firmware(filename)


@api_bp.route("/firmware/check", methods=["GET"])
@require_ota_access()
def check_firmware():
    chip_type = (request.args.get("chip_type") or "ESP8266").strip().upper()
    current_version = (request.args.get("version") or "0.0.0").strip()

    latest_fw = Firmware.query.filter_by(chip_type=chip_type, is_active=True).first()
    if not latest_fw:
        return jsonify({"update_available": False})

    payload = _serialize_firmware_payload(
        latest_fw, update_available=(latest_fw.version != current_version)
    )
    payload["description"] = latest_fw.description
    return jsonify(payload)
