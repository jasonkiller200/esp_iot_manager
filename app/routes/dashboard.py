from flask import Blueprint, render_template, jsonify, request, current_app
from flask_socketio import emit
from app import db, socketio
from app.mqtt_manager import mqtt_manager
from app.auth import require_write_token
from app.rate_limit import rate_limit
from app.response_utils import error_response
from app.models.device import Device
from app.models.datastream import DataStream, DataPoint, HourlyAggregate
from app.models.command import DeviceCommand
from datetime import datetime, timezone, timedelta
from sqlalchemy import func
import json
import re

dashboard_bp = Blueprint("dashboard", __name__)

TAIPEI_TZ = timezone(timedelta(hours=8))


def _request_actor():
    actor = request.headers.get("X-Actor")
    if actor:
        return actor[:64]
    return "api_token"


def _pin_whitelist():
    raw = current_app.config.get("CONTROL_PIN_WHITELIST", "")
    return {p.strip() for p in raw.split(",") if p.strip()}


def _validate_pin(pin):
    if not pin:
        return False
    return re.match(r"^[A-Za-z0-9_\-]{1,20}$", pin) is not None


def _validate_control_value(value):
    text = str(value)
    if len(text) > 32:
        return False
    # 允許數字、ON/OFF/HIGH/LOW/true/false
    if re.match(r"^-?\d+(\.\d+)?$", text):
        return True
    if text.upper() in {"ON", "OFF", "HIGH", "LOW", "TRUE", "FALSE"}:
        return True
    return False


@dashboard_bp.route("/")
def index():
    """儀表板首頁 - 顯示所有設備"""
    devices = Device.query.order_by(Device.last_seen.desc()).all()

    datastream_rows = db.session.query(DataStream.device_mac, DataStream.pin).all()
    device_pins = {}
    available_pins = set()
    for device_mac, pin in datastream_rows:
        device_pins.setdefault(device_mac, []).append(pin)
        available_pins.add(pin)

    for mac in device_pins:
        device_pins[mac] = sorted(set(device_pins[mac]))

    # 計算設備統計
    total_devices = len(devices)
    online_devices = sum(1 for d in devices if d.is_online())

    return render_template(
        "dashboard.html",
        devices=devices,
        device_pins=device_pins,
        available_pins=sorted(available_pins),
        total_devices=total_devices,
        online_devices=online_devices,
    )


@dashboard_bp.route("/device/<device_mac>")
def device_detail(device_mac):
    """設備詳細頁面 - 顯示即時數據和圖表"""
    device = Device.query.filter_by(mac=device_mac).first_or_404()
    devices = Device.query.order_by(Device.last_seen.desc()).all()
    datastreams = DataStream.query.filter_by(device_mac=device_mac).all()

    devices_json = [
        {
            "mac": d.mac,
            "name": d.name,
            "chip_type": d.chip_type,
        }
        for d in devices
    ]

    # 將 DataStream 轉換為可序列化的字典列表
    datastreams_json = [
        {
            "id": ds.id,
            "pin": ds.pin,
            "name": ds.name,
            "data_type": ds.data_type,
            "min_value": ds.min_value,
            "max_value": ds.max_value,
            "unit": ds.unit,
            "color": ds.color,
        }
        for ds in datastreams
    ]

    return render_template(
        "device_detail.html",
        device=device,
        devices=devices,
        devices_json=devices_json,
        datastreams=datastreams,
        datastreams_json=datastreams_json,
    )


@dashboard_bp.route("/api/devices")
def api_devices():
    """API: 獲取所有設備狀態"""
    devices = Device.query.all()
    datastream_rows = db.session.query(DataStream.device_mac, DataStream.pin).all()
    device_pins = {}
    for device_mac, pin in datastream_rows:
        device_pins.setdefault(device_mac, []).append(pin)

    result = []

    for device in devices:
        result.append(
            {
                "mac": device.mac,
                "name": device.name,
                "ip": device.ip,
                "version": device.version,
                "chip_type": device.chip_type,
                "last_seen": device.last_seen.isoformat() if device.last_seen else None,
                "is_online": device.is_online(),
                "pins": sorted(set(device_pins.get(device.mac, []))),
            }
        )

    return jsonify(result)


@dashboard_bp.route("/api/device/<device_mac>/datastreams")
def api_device_datastreams(device_mac):
    """API: 獲取設備的所有 DataStream"""
    datastreams = DataStream.query.filter_by(device_mac=device_mac).all()

    result = []
    for ds in datastreams:
        # 獲取最新值
        latest = (
            DataPoint.query.filter_by(device_mac=device_mac, pin=ds.pin)
            .order_by(DataPoint.timestamp.desc())
            .first()
        )

        result.append(
            {
                "id": ds.id,
                "pin": ds.pin,
                "name": ds.name,
                "data_type": ds.data_type,
                "min": ds.min_value,
                "max": ds.max_value,
                "unit": ds.unit,
                "color": ds.color,
                "latest_value": latest.value if latest else None,
                "latest_time": latest.timestamp.isoformat() if latest else None,
            }
        )

    return jsonify(result)


@dashboard_bp.route("/api/device/<device_mac>/data/<pin>")
def api_device_data(device_mac, pin):
    """API: 獲取指定 Pin 的歷史數據"""
    hours = int(request.args.get("hours", 1))
    limit = int(request.args.get("limit", 500))
    source = request.args.get("source", "raw")
    bucket_minutes = max(1, int(request.args.get("bucket_minutes", 5)))

    cutoff = datetime.now(TAIPEI_TZ) - timedelta(hours=hours)

    # 自動來源切換：長時段優先查詢小時聚合
    if source == "auto":
        source = "hourly" if hours > 24 else "raw"

    if source == "hourly":
        rows = (
            HourlyAggregate.query.filter(
                HourlyAggregate.device_mac == device_mac,
                HourlyAggregate.pin == pin,
                HourlyAggregate.hour_bucket >= cutoff,
            )
            .order_by(HourlyAggregate.hour_bucket.asc())
            .limit(limit)
            .all()
        )

        result = []
        for row in rows:
            result.append(
                {
                    "timestamp": row.hour_bucket.isoformat(),
                    "value": row.avg_value,
                    "count": row.count,
                    "min": row.min_value,
                    "max": row.max_value,
                    "last": row.last_value,
                }
            )
        return jsonify(result)

    data_points = (
        DataPoint.query.filter(
            DataPoint.device_mac == device_mac,
            DataPoint.pin == pin,
            DataPoint.timestamp >= cutoff,
        )
        .order_by(DataPoint.timestamp.asc())
        .limit(limit)
        .all()
    )

    def parse_value(raw_value):
        try:
            return float(raw_value)
        except (TypeError, ValueError):
            return None

    if source == "aggregated":
        buckets = {}
        for dp in data_points:
            numeric = parse_value(dp.value)
            if numeric is None:
                continue

            ts = dp.timestamp
            minute_slot = (ts.minute // bucket_minutes) * bucket_minutes
            bucket_ts = ts.replace(minute=minute_slot, second=0, microsecond=0)
            key = bucket_ts.isoformat()

            bucket = buckets.get(key)
            if bucket is None:
                buckets[key] = {
                    "timestamp": bucket_ts.isoformat(),
                    "sum": numeric,
                    "count": 1,
                }
            else:
                bucket["sum"] += numeric
                bucket["count"] += 1

        result = []
        for key in sorted(buckets.keys()):
            item = buckets[key]
            result.append(
                {
                    "timestamp": item["timestamp"],
                    "value": item["sum"] / item["count"],
                    "count": item["count"],
                }
            )
        return jsonify(result)

    result = []
    for dp in data_points:
        result.append({"timestamp": dp.timestamp.isoformat(), "value": dp.value})

    return jsonify(result)


@dashboard_bp.route("/api/device/<device_mac>/stats")
def api_device_stats(device_mac):
    """API: 獲取設備數據統計"""
    hours = int(request.args.get("hours", 24))
    cutoff = datetime.now(TAIPEI_TZ) - timedelta(hours=hours)

    # 獲取所有 DataStream
    datastreams = DataStream.query.filter_by(device_mac=device_mac).all()

    result = {}
    for ds in datastreams:
        points = DataPoint.query.filter(
            DataPoint.device_mac == device_mac,
            DataPoint.pin == ds.pin,
            DataPoint.timestamp >= cutoff,
        ).all()

        if not points:
            continue

        values = []
        for p in points:
            try:
                values.append(float(p.value))
            except ValueError:
                pass

        if values:
            result[ds.pin] = {
                "name": ds.name,
                "count": len(points),
                "min": min(values),
                "max": max(values),
                "avg": sum(values) / len(values),
                "latest": values[-1],
            }

    return jsonify(result)


@dashboard_bp.route("/device/<device_mac>/edit", methods=["POST"])
@rate_limit("dashboard_write", "DASHBOARD_WRITE_RATE_LIMIT_MAX", 180)
@require_write_token()
def edit_device(device_mac):
    """編輯設備資訊"""
    device = Device.query.filter_by(mac=device_mac).first_or_404()
    data = request.get_json(silent=True) or {}

    if "name" in data:
        device.name = data["name"]

    db.session.commit()
    return jsonify({"status": "ok", "name": device.name})


@dashboard_bp.route("/device/<device_mac>/delete", methods=["POST"])
@rate_limit("dashboard_write", "DASHBOARD_WRITE_RATE_LIMIT_MAX", 180)
@require_write_token()
def delete_device(device_mac):
    """刪除設備及其所有數據"""
    device = Device.query.filter_by(mac=device_mac).first_or_404()

    # 刪除關聯的數據點和數據流
    DeviceCommand.query.filter_by(device_mac=device_mac).delete()
    DataPoint.query.filter_by(device_mac=device_mac).delete()
    HourlyAggregate.query.filter_by(device_mac=device_mac).delete()
    DataStream.query.filter_by(device_mac=device_mac).delete()

    db.session.delete(device)
    db.session.commit()

    return jsonify({"status": "ok"})


@dashboard_bp.route("/admin/db-health", methods=["GET"])
def db_health():
    """簡易 DB 健康檢查（供維運與排程驗證）"""
    try:
        raw_count = DataPoint.query.count()
        hourly_count = HourlyAggregate.query.count()
        latest_raw = db.session.query(func.max(DataPoint.timestamp)).scalar()
        latest_hourly = db.session.query(func.max(HourlyAggregate.hour_bucket)).scalar()

        return jsonify(
            {
                "status": "ok",
                "raw_count": raw_count,
                "hourly_count": hourly_count,
                "latest_raw": latest_raw.isoformat() if latest_raw else None,
                "latest_hourly": latest_hourly.isoformat() if latest_hourly else None,
            }
        )
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


@dashboard_bp.route("/datastream/<int:ds_id>/edit", methods=["POST"])
@rate_limit("dashboard_write", "DASHBOARD_WRITE_RATE_LIMIT_MAX", 180)
@require_write_token()
def edit_datastream(ds_id):
    """編輯數據流設定"""
    ds = DataStream.query.get_or_404(ds_id)
    data = request.get_json(silent=True) or {}

    if "name" in data:
        ds.name = data["name"]
    if "unit" in data:
        ds.unit = data["unit"]
    if "color" in data:
        ds.color = data["color"]
    if "min_value" in data:
        try:
            ds.min_value = float(data["min_value"])
        except (TypeError, ValueError):
            return error_response(
                "min_value must be numeric",
                code="INVALID_ARGUMENT",
                http_status=400,
            )
    if "max_value" in data:
        try:
            ds.max_value = float(data["max_value"])
        except (TypeError, ValueError):
            return error_response(
                "max_value must be numeric",
                code="INVALID_ARGUMENT",
                http_status=400,
            )

    db.session.commit()
    return jsonify(
        {"status": "ok", "name": ds.name, "unit": ds.unit, "color": ds.color}
    )


@dashboard_bp.route("/device/<device_mac>/control", methods=["POST"])
@rate_limit("dashboard_write", "DASHBOARD_WRITE_RATE_LIMIT_MAX", 180)
@require_write_token()
def control_device(device_mac):
    """透過 MQTT 發送設備控制指令"""
    device = Device.query.filter_by(mac=device_mac).first_or_404()
    data = request.json or {}

    pin = (data.get("pin") or "").strip()
    value = data.get("value")

    if not pin:
        return error_response(
            "pin is required",
            code="INVALID_ARGUMENT",
            http_status=400,
        )

    if value is None:
        return error_response(
            "value is required",
            code="INVALID_ARGUMENT",
            http_status=400,
        )

    if not _validate_pin(pin):
        return error_response(
            "invalid pin",
            code="INVALID_ARGUMENT",
            http_status=400,
        )

    if not _validate_control_value(value):
        return error_response(
            "invalid control value",
            code="INVALID_ARGUMENT",
            http_status=400,
        )

    whitelist = _pin_whitelist()
    if whitelist and pin not in whitelist:
        return error_response(
            "pin is not allowed",
            code="FORBIDDEN",
            http_status=403,
        )

    if not mqtt_manager.connected:
        return error_response(
            "MQTT broker not connected",
            code="BROKER_DOWN",
            http_status=503,
        )

    command_id = DeviceCommand.new_command_id()
    command = DeviceCommand()
    command.command_id = command_id
    command.device_mac = device.mac
    command.command_type = "control"
    command.pin = pin
    command.value = str(value)
    command.status = "queued"
    command.requested_by = _request_actor()
    db.session.add(command)
    db.session.commit()

    ok = mqtt_manager.send_control_command(device.mac, pin, value)
    if not ok:
        command.status = "failed"
        command.error_message = "failed to publish command"
        db.session.commit()
        return error_response(
            "failed to publish command",
            code="PUBLISH_FAILED",
            http_status=500,
        )

    command.status = "sent"
    command.sent_at = datetime.now(TAIPEI_TZ)
    command.timeout_at = datetime.now(TAIPEI_TZ) + timedelta(seconds=20)
    db.session.commit()

    return jsonify(
        {
            "status": "ok",
            "message": "command sent",
            "command_id": command.command_id,
            "topic": f"devices/{device.mac}/control/{pin}",
            "pin": pin,
            "value": value,
        }
    )


@dashboard_bp.route("/device/<device_mac>/reboot", methods=["POST"])
@rate_limit("dashboard_write", "DASHBOARD_WRITE_RATE_LIMIT_MAX", 180)
@require_write_token()
def reboot_device(device_mac):
    """透過 MQTT 發送設備重啟指令"""
    device = Device.query.filter_by(mac=device_mac).first_or_404()

    if not mqtt_manager.connected:
        return error_response(
            "MQTT broker not connected",
            code="BROKER_DOWN",
            http_status=503,
        )

    whitelist = _pin_whitelist()
    if whitelist and "system" not in whitelist:
        return error_response(
            "system control is not allowed",
            code="FORBIDDEN",
            http_status=403,
        )

    topic = f"devices/{device.mac}/control/system"
    command_id = DeviceCommand.new_command_id()

    command = DeviceCommand()
    command.command_id = command_id
    command.device_mac = device.mac
    command.command_type = "reboot"
    command.pin = "system"
    command.value = "reboot"
    command.status = "queued"
    command.requested_by = _request_actor()
    db.session.add(command)
    db.session.commit()

    payload = json.dumps(
        {
            "action": "reboot",
            "command_id": command_id,
            "requested_at": datetime.now(TAIPEI_TZ).isoformat(),
        }
    )

    ok = mqtt_manager.publish(topic, payload, qos=1)
    if not ok:
        command.status = "failed"
        command.error_message = "failed to publish reboot"
        db.session.commit()
        return error_response(
            "failed to publish reboot",
            code="PUBLISH_FAILED",
            http_status=500,
        )

    command.status = "sent"
    command.sent_at = datetime.now(TAIPEI_TZ)
    command.timeout_at = datetime.now(TAIPEI_TZ) + timedelta(seconds=20)
    db.session.commit()

    return jsonify(
        {
            "status": "ok",
            "message": "reboot command sent",
            "command_id": command.command_id,
            "topic": topic,
        }
    )


@dashboard_bp.route("/device/<device_mac>/commands", methods=["GET"])
def list_device_commands(device_mac):
    """列出設備命令 lifecycle"""
    limit = min(100, int(request.args.get("limit", 20)))
    status_filter = (request.args.get("status") or "").strip()
    type_filter = (request.args.get("type") or "").strip()

    query = DeviceCommand.query.filter_by(device_mac=device_mac)

    if status_filter:
        query = query.filter(DeviceCommand.status == status_filter)

    if type_filter:
        query = query.filter(DeviceCommand.command_type == type_filter)

    rows = query.order_by(DeviceCommand.created_at.desc()).limit(limit).all()

    # 逾時命令標記
    now = datetime.now(TAIPEI_TZ)
    changed = 0
    for row in rows:
        if row.status in ["queued", "sent"] and row.timeout_at and row.timeout_at < now:
            row.status = "timeout"
            changed += 1
    if changed:
        db.session.commit()

    return jsonify([r.to_dict() for r in rows])


@dashboard_bp.route("/live")
def live_dashboard():
    """即時全螢幕儀表板"""
    devices = Device.query.all()
    return render_template("live_dashboard.html", devices=devices)


# ==================== WebSocket Events ====================


@socketio.on("connect")
def handle_connect():
    """客戶端連接"""
    print("[WebSocket] Client connected")
    emit("status", {"status": "connected"})


@socketio.on("disconnect")
def handle_disconnect():
    """客戶端斷開"""
    print("[WebSocket] Client disconnected")


@socketio.on("subscribe_device")
def handle_subscribe_device(data):
    """訂閱設備數據更新"""
    device_mac = data.get("device_mac")
    print(f"[WebSocket] Client subscribed to device: {device_mac}")
    emit("subscribed", {"device_mac": device_mac})


@socketio.on("request_data")
def handle_request_data(data):
    """請求即時數據"""
    device_mac = data.get("device_mac")
    pin = data.get("pin")

    if not device_mac or not pin:
        return

    # 獲取最新數據點
    latest = (
        DataPoint.query.filter_by(device_mac=device_mac, pin=pin)
        .order_by(DataPoint.timestamp.desc())
        .first()
    )

    if latest:
        emit(
            "data_update",
            {
                "device_mac": device_mac,
                "pin": pin,
                "value": latest.value,
                "timestamp": latest.timestamp.isoformat(),
            },
        )


def broadcast_data_update(device_mac, pin, value):
    """廣播數據更新到所有連接的客戶端"""
    socketio.emit(
        "data_update",
        {
            "device_mac": device_mac,
            "pin": pin,
            "value": value,
            "timestamp": datetime.now(TAIPEI_TZ).isoformat(),
        },
        namespace="/",
    )


def broadcast_device_status(device_mac, status):
    """廣播設備狀態更新"""
    socketio.emit(
        "device_status",
        {
            "device_mac": device_mac,
            "status": status,
            "timestamp": datetime.now(TAIPEI_TZ).isoformat(),
        },
        namespace="/",
    )
