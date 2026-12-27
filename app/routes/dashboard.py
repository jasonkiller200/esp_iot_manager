import json
import logging
import re
from datetime import timedelta
from flask import Blueprint, render_template, jsonify, request, current_app
from flask_socketio import emit, join_room
from sqlalchemy import func, and_

from app import db, socketio
from app.mqtt_manager import mqtt_manager
from app.auth import (
    require_role,
    require_write_token,
    require_admin_token,
    get_current_user,
    _is_auth_disabled,
    _match_any_configured_token,
)
from app.rate_limit import rate_limit
from app.response_utils import error_response
from app.models.device import Device
from app.models.datastream import DataStream, DataPoint, HourlyAggregate
from app.models.command import DeviceCommand
from app.models.dashboard_layout import DashboardTemplate, DeviceLayout
from app.validators.layout_schema import (
    LayoutValidationError,
    validate_and_normalize_layout,
    build_auto_layout,
)
from app.time_utils import (
    now_taipei_naive,
    ensure_taipei_naive,
    format_taipei_iso,
)

logger = logging.getLogger(__name__)
dashboard_bp = Blueprint("dashboard", __name__)

COLOR_HEX_PATTERN = re.compile(r"^#[0-9a-fA-F]{6}$")


def _parse_bounded_int(raw, default, min_val, max_val):
    if raw is None or raw == "":
        return default
    try:
        val = int(raw)
    except (TypeError, ValueError):
        return None
    return max(min_val, min(max_val, val))


def _request_actor():
    user = get_current_user()
    if user:
        return user.username[:64]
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
    if re.match(r"^-?\d+(\.\d+)?$", text):
        return True
    if text.upper() in {"ON", "OFF", "HIGH", "LOW", "TRUE", "FALSE"}:
        return True
    return False


def _latest_datapoints_map(device_macs=None):
    """批次取得每個 (device_mac, pin) 的最新一筆 DataPoint，消除 N+1 查詢。"""
    subq = db.session.query(
        DataPoint.device_mac.label("device_mac"),
        DataPoint.pin.label("pin"),
        func.max(DataPoint.id).label("max_id"),
    )
    if device_macs is not None:
        if not device_macs:
            return {}
        subq = subq.filter(DataPoint.device_mac.in_(device_macs))
    subq = subq.group_by(DataPoint.device_mac, DataPoint.pin).subquery()

    rows = (
        db.session.query(DataPoint)
        .join(subq, DataPoint.id == subq.c.max_id)
        .all()
    )
    return {(r.device_mac, r.pin): r for r in rows}


@dashboard_bp.route("/")
@require_role("viewer")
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
@require_role("viewer")
def device_detail(device_mac):
    """設備詳細頁面 - 顯示即時數據和圖表"""
    device = Device.query.filter_by(mac=device_mac).first_or_404()
    devices = Device.query.order_by(Device.last_seen.desc()).all()
    datastreams = DataStream.query.filter_by(device_mac=device_mac).all()

    devices_json = [
        {"mac": d.mac, "name": d.name, "chip_type": d.chip_type} for d in devices
    ]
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
@require_role("viewer")
def api_devices():
    """API: 獲取所有設備狀態"""
    devices = Device.query.order_by(Device.last_seen.desc()).all()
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
                "last_seen": format_taipei_iso(device.last_seen),
                "is_online": device.is_online(),
                "pins": sorted(set(device_pins.get(device.mac, []))),
            }
        )
    return jsonify(result)


@dashboard_bp.route("/api/devices/summary")
@require_role("viewer")
def api_devices_summary():
    """批次 API: 一次回傳所有設備與其 DataStream 最新值（供即時監控牆避免 N+1 請求）"""
    devices = Device.query.order_by(Device.last_seen.desc()).all()
    macs = [d.mac for d in devices]
    datastreams = DataStream.query.filter(DataStream.device_mac.in_(macs)).all() if macs else []
    latest_map = _latest_datapoints_map(macs)

    streams_by_mac = {}
    for ds in datastreams:
        latest = latest_map.get((ds.device_mac, ds.pin))
        streams_by_mac.setdefault(ds.device_mac, []).append(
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
                "latest_time": format_taipei_iso(latest.timestamp) if latest else None,
            }
        )

    result = []
    for d in devices:
        result.append(
            {
                "mac": d.mac,
                "name": d.name,
                "ip": d.ip,
                "version": d.version,
                "chip_type": d.chip_type,
                "last_seen": format_taipei_iso(d.last_seen),
                "is_online": d.is_online(),
                "datastreams": streams_by_mac.get(d.mac, []),
            }
        )
    return jsonify(result)


@dashboard_bp.route("/api/device/<device_mac>/datastreams")
@require_role("viewer")
def api_device_datastreams(device_mac):
    """API: 獲取設備的所有 DataStream 與最新值（單次批次查詢）"""
    datastreams = DataStream.query.filter_by(device_mac=device_mac).all()
    latest_map = _latest_datapoints_map([device_mac])

    result = []
    for ds in datastreams:
        latest = latest_map.get((device_mac, ds.pin))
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
                "latest_time": format_taipei_iso(latest.timestamp) if latest else None,
            }
        )
    return jsonify(result)


@dashboard_bp.route("/api/device/<device_mac>/data/<pin>")
@require_role("viewer")
def api_device_data(device_mac, pin):
    """API: 獲取指定 Pin 的歷史數據（附參數邊界保護）"""
    hours = _parse_bounded_int(request.args.get("hours"), 1, 1, 720)
    limit = _parse_bounded_int(request.args.get("limit"), 500, 1, 2000)
    bucket_minutes = _parse_bounded_int(request.args.get("bucket_minutes"), 5, 1, 1440)
    if hours is None or limit is None or bucket_minutes is None:
        return error_response(
            "hours, limit, and bucket_minutes must be integers",
            code="INVALID_ARGUMENT",
            http_status=400,
        )

    source = (request.args.get("source") or "raw").strip().lower()
    cutoff = now_taipei_naive() - timedelta(hours=hours)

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
        return jsonify(
            [
                {
                    "timestamp": format_taipei_iso(row.hour_bucket),
                    "value": row.avg_value,
                    "count": row.count,
                    "min": row.min_value,
                    "max": row.max_value,
                    "last": row.last_value,
                }
                for row in rows
            ]
        )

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

    if source == "aggregated":
        buckets = {}
        for dp in data_points:
            try:
                numeric = float(dp.value)
            except (TypeError, ValueError):
                continue
            ts = ensure_taipei_naive(dp.timestamp)
            minute_slot = (ts.minute // bucket_minutes) * bucket_minutes
            bucket_ts = ts.replace(minute=minute_slot, second=0, microsecond=0)
            key = format_taipei_iso(bucket_ts)
            bucket = buckets.get(key)
            if bucket is None:
                buckets[key] = {"timestamp": key, "sum": numeric, "count": 1}
            else:
                bucket["sum"] += numeric
                bucket["count"] += 1

        return jsonify(
            [
                {
                    "timestamp": buckets[k]["timestamp"],
                    "value": buckets[k]["sum"] / buckets[k]["count"],
                    "count": buckets[k]["count"],
                }
                for k in sorted(buckets.keys())
            ]
        )

    return jsonify(
        [
            {"timestamp": format_taipei_iso(dp.timestamp), "value": dp.value}
            for dp in data_points
        ]
    )


@dashboard_bp.route("/api/device/<device_mac>/stats")
@require_role("viewer")
def api_device_stats(device_mac):
    """API: 獲取設備數據統計（長時段優先用 HourlyAggregate，避免全表載入記憶體）"""
    hours = _parse_bounded_int(request.args.get("hours"), 24, 1, 720)
    if hours is None:
        return error_response(
            "hours must be an integer",
            code="INVALID_ARGUMENT",
            http_status=400,
        )

    cutoff = now_taipei_naive() - timedelta(hours=hours)
    datastreams = DataStream.query.filter_by(device_mac=device_mac).all()
    latest_map = _latest_datapoints_map([device_mac])

    result = {}
    if hours > 24:
        agg_rows = (
            db.session.query(
                HourlyAggregate.pin,
                func.sum(HourlyAggregate.count),
                func.min(HourlyAggregate.min_value),
                func.max(HourlyAggregate.max_value),
                func.avg(HourlyAggregate.avg_value),
            )
            .filter(
                HourlyAggregate.device_mac == device_mac,
                HourlyAggregate.hour_bucket >= cutoff,
            )
            .group_by(HourlyAggregate.pin)
            .all()
        )
        ds_by_pin = {ds.pin: ds for ds in datastreams}
        for pin, cnt, min_v, max_v, avg_v in agg_rows:
            if not cnt:
                continue
            latest_dp = latest_map.get((device_mac, pin))
            latest_val = None
            if latest_dp:
                try:
                    latest_val = float(latest_dp.value)
                except (TypeError, ValueError):
                    latest_val = None
            result[pin] = {
                "name": ds_by_pin[pin].name if pin in ds_by_pin else pin,
                "count": int(cnt),
                "min": float(min_v) if min_v is not None else None,
                "max": float(max_v) if max_v is not None else None,
                "avg": float(avg_v) if avg_v is not None else None,
                "latest": latest_val,
            }
        return jsonify(result)

    for ds in datastreams:
        points = (
            DataPoint.query.filter(
                DataPoint.device_mac == device_mac,
                DataPoint.pin == ds.pin,
                DataPoint.timestamp >= cutoff,
            )
            .order_by(DataPoint.timestamp.desc())
            .limit(5000)
            .all()
        )
        if not points:
            continue

        values = []
        for p in points:
            try:
                values.append(float(p.value))
            except (TypeError, ValueError):
                pass

        if values:
            result[ds.pin] = {
                "name": ds.name,
                "count": len(points),
                "min": min(values),
                "max": max(values),
                "avg": sum(values) / len(values),
                "latest": values[0],
            }

    return jsonify(result)


@dashboard_bp.route("/device/<device_mac>/edit", methods=["POST"])
@rate_limit("dashboard_write", "DASHBOARD_WRITE_RATE_LIMIT_MAX", 180)
@require_write_token("operator")
def edit_device(device_mac):
    """編輯設備資訊（Operator 以上）"""
    device = Device.query.filter_by(mac=device_mac).first_or_404()
    data = request.get_json(silent=True) or {}

    if "name" in data:
        device.name = str(data["name"]).strip()[:50]

    db.session.commit()
    return jsonify({"status": "ok", "name": device.name})


@dashboard_bp.route("/device/<device_mac>/delete", methods=["POST"])
@rate_limit("dashboard_write", "DASHBOARD_WRITE_RATE_LIMIT_MAX", 180)
@require_write_token("admin")
def delete_device(device_mac):
    """刪除設備及其所有數據（僅 Admin）"""
    device = Device.query.filter_by(mac=device_mac).first_or_404()

    try:
        DeviceLayout.query.filter_by(device_mac=device_mac).delete()
        DeviceCommand.query.filter_by(device_mac=device_mac).delete()
        DataPoint.query.filter_by(device_mac=device_mac).delete()
        HourlyAggregate.query.filter_by(device_mac=device_mac).delete()
        DataStream.query.filter_by(device_mac=device_mac).delete()
        db.session.delete(device)
        db.session.commit()
        mqtt_manager.invalidate_device_cache(device_mac)
    except Exception:
        db.session.rollback()
        logger.exception("Failed to delete device %s", device_mac)
        return error_response(
            "failed to delete device",
            code="INTERNAL_ERROR",
            http_status=500,
        )

    return jsonify({"status": "ok"})


@dashboard_bp.route("/admin/db-health", methods=["GET"])
@rate_limit("admin_health", "BLYNK_ADMIN_RATE_LIMIT_MAX", 60)
@require_admin_token()
def db_health():
    """DB 健康檢查（僅 Admin，避免未授權全表掃描與錯誤細節外洩）"""
    try:
        db.session.execute(db.text("SELECT 1"))
        latest_raw = db.session.query(func.max(DataPoint.timestamp)).scalar()
        latest_hourly = db.session.query(func.max(HourlyAggregate.hour_bucket)).scalar()
        device_count = Device.query.count()

        return jsonify(
            {
                "status": "ok",
                "device_count": device_count,
                "latest_raw": format_taipei_iso(latest_raw),
                "latest_hourly": format_taipei_iso(latest_hourly),
            }
        )
    except Exception:
        logger.exception("DB health check failed")
        return error_response(
            "database health check failed",
            code="DB_UNHEALTHY",
            http_status=500,
        )


@dashboard_bp.route("/datastream/<int:ds_id>/edit", methods=["POST"])
@rate_limit("dashboard_write", "DASHBOARD_WRITE_RATE_LIMIT_MAX", 180)
@require_write_token("operator")
def edit_datastream(ds_id):
    """編輯數據流設定（Operator 以上）"""
    ds = DataStream.query.get_or_404(ds_id)
    data = request.get_json(silent=True) or {}

    if "name" in data:
        ds.name = str(data["name"]).strip()[:50]
    if "unit" in data:
        ds.unit = str(data["unit"]).strip()[:20]
    if "color" in data:
        color = str(data["color"]).strip()
        if not COLOR_HEX_PATTERN.match(color):
            return error_response(
                "color must be hex format (#RRGGBB)",
                code="INVALID_ARGUMENT",
                http_status=400,
            )
        ds.color = color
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
@require_write_token("operator")
def control_device(device_mac):
    """透過 MQTT 發送設備控制指令（Operator 以上）"""
    device = Device.query.filter_by(mac=device_mac).first_or_404()
    data = request.get_json(silent=True) or {}

    pin = (data.get("pin") or "").strip()
    value = data.get("value")

    if not pin:
        return error_response("pin is required", code="INVALID_ARGUMENT", http_status=400)
    if value is None:
        return error_response("value is required", code="INVALID_ARGUMENT", http_status=400)
    if not _validate_pin(pin):
        return error_response("invalid pin", code="INVALID_ARGUMENT", http_status=400)
    if not _validate_control_value(value):
        return error_response("invalid control value", code="INVALID_ARGUMENT", http_status=400)

    whitelist = _pin_whitelist()
    if whitelist and pin not in whitelist:
        return error_response("pin is not allowed", code="FORBIDDEN", http_status=403)

    if not mqtt_manager.connected:
        return error_response("MQTT broker not connected", code="BROKER_DOWN", http_status=503)

    now = now_taipei_naive()
    command_id = DeviceCommand.new_command_id()
    command = DeviceCommand(
        command_id=command_id,
        device_mac=device.mac,
        command_type="control",
        pin=pin,
        value=str(value),
        status="queued",
        requested_by=_request_actor(),
        timeout_at=now + timedelta(seconds=20),
    )
    db.session.add(command)
    db.session.commit()

    ok = mqtt_manager.send_control_command(device.mac, pin, value, command_id=command_id)
    if not ok:
        command.status = "failed"
        command.error_message = "failed to publish command"
        db.session.commit()
        return error_response("failed to publish command", code="PUBLISH_FAILED", http_status=500)

    command.status = "sent"
    command.sent_at = now_taipei_naive()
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
@require_write_token("operator")
def reboot_device(device_mac):
    """透過 MQTT 發送設備重啟指令（Operator 以上）"""
    device = Device.query.filter_by(mac=device_mac).first_or_404()

    if not mqtt_manager.connected:
        return error_response("MQTT broker not connected", code="BROKER_DOWN", http_status=503)

    whitelist = _pin_whitelist()
    if whitelist and "system" not in whitelist:
        return error_response("system control is not allowed", code="FORBIDDEN", http_status=403)

    topic = f"devices/{device.mac}/control/system"
    command_id = DeviceCommand.new_command_id()
    now = now_taipei_naive()

    command = DeviceCommand(
        command_id=command_id,
        device_mac=device.mac,
        command_type="reboot",
        pin="system",
        value="reboot",
        status="queued",
        requested_by=_request_actor(),
        timeout_at=now + timedelta(seconds=20),
    )
    db.session.add(command)
    db.session.commit()

    payload = json.dumps(
        {
            "action": "reboot",
            "command_id": command_id,
            "requested_at": format_taipei_iso(now),
        }
    )

    ok = mqtt_manager.publish(topic, payload, qos=1)
    if not ok:
        command.status = "failed"
        command.error_message = "failed to publish reboot"
        db.session.commit()
        return error_response("failed to publish reboot", code="PUBLISH_FAILED", http_status=500)

    command.status = "sent"
    command.sent_at = now_taipei_naive()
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
@require_role("viewer")
def list_device_commands(device_mac):
    """列出設備命令 lifecycle（唯讀，不在 GET 內執行 DB 寫入）"""
    limit = _parse_bounded_int(request.args.get("limit"), 20, 1, 100)
    if limit is None:
        return error_response("limit must be an integer", code="INVALID_ARGUMENT", http_status=400)

    status_filter = (request.args.get("status") or "").strip()
    type_filter = (request.args.get("type") or "").strip()

    query = DeviceCommand.query.filter_by(device_mac=device_mac)
    if status_filter:
        query = query.filter(DeviceCommand.status == status_filter)
    if type_filter:
        query = query.filter(DeviceCommand.command_type == type_filter)

    rows = query.order_by(DeviceCommand.created_at.desc()).limit(limit).all()

    now = now_taipei_naive()
    items = []
    for row in rows:
        item = row.to_dict()
        if (
            row.status in ("queued", "sent")
            and row.timeout_at
            and ensure_taipei_naive(row.timeout_at) < now
        ):
            item["status"] = "timeout"
        items.append(item)

    return jsonify(items)


@dashboard_bp.route("/live")
@require_role("viewer")
def live_dashboard():
    """即時全螢幕儀表板"""
    devices = Device.query.order_by(Device.last_seen.desc()).all()
    return render_template("live_dashboard.html", devices=devices)


# ==================== Blynk 自由排版 Layout & Template API ====================


@dashboard_bp.route("/api/device/<device_mac>/data", methods=["GET"])
@require_role("viewer")
def api_device_data_batch(device_mac):
    """批次多 Pin 歷史查詢（供 SuperChart 單次請求載入多條曲線）"""
    raw_pins = (request.args.get("pins") or "").strip()
    pins = [p.strip() for p in raw_pins.split(",") if p.strip()][:8]
    if not pins:
        return jsonify({})

    hours = _parse_bounded_int(request.args.get("hours"), 24, 1, 720)
    limit = _parse_bounded_int(request.args.get("limit"), 500, 1, 2000)
    if hours is None or limit is None:
        return error_response(
            "hours and limit must be integers",
            code="INVALID_ARGUMENT",
            http_status=400,
        )

    source = (request.args.get("source") or "auto").strip().lower()
    if source == "auto":
        source = "hourly" if hours > 24 else "raw"

    cutoff = now_taipei_naive() - timedelta(hours=hours)
    result = {pin: [] for pin in pins}

    if source == "hourly":
        rows = (
            HourlyAggregate.query.filter(
                HourlyAggregate.device_mac == device_mac,
                HourlyAggregate.pin.in_(pins),
                HourlyAggregate.hour_bucket >= cutoff,
            )
            .order_by(HourlyAggregate.hour_bucket.asc())
            .limit(limit * len(pins))
            .all()
        )
        for r in rows:
            if len(result[r.pin]) < limit:
                result[r.pin].append(
                    {
                        "timestamp": format_taipei_iso(r.hour_bucket),
                        "value": r.avg_value,
                        "min": r.min_value,
                        "max": r.max_value,
                        "count": r.count,
                    }
                )
        return jsonify({"source": "hourly", "series": result})

    rows = (
        DataPoint.query.filter(
            DataPoint.device_mac == device_mac,
            DataPoint.pin.in_(pins),
            DataPoint.timestamp >= cutoff,
        )
        .order_by(DataPoint.timestamp.asc())
        .limit(limit * len(pins))
        .all()
    )
    for dp in rows:
        if len(result[dp.pin]) < limit:
            result[dp.pin].append(
                {
                    "timestamp": format_taipei_iso(dp.timestamp),
                    "value": dp.value,
                }
            )
    return jsonify({"source": "raw", "series": result})


@dashboard_bp.route("/api/device/<device_mac>/layout", methods=["GET"])
@require_role("viewer")
def api_get_device_layout(device_mac):
    """取得設備儀表板排版（優先順序：單設備自訂 -> 晶片預設樣板 -> 自動生成）"""
    device = Device.query.filter_by(mac=device_mac).first_or_404()

    custom = DeviceLayout.query.filter_by(device_mac=device_mac).first()
    if custom:
        return jsonify(custom.to_dict())

    if device.chip_type:
        tpl = DashboardTemplate.query.filter_by(
            chip_type=device.chip_type.upper(), is_default_for_chip=True
        ).first()
        if tpl:
            return jsonify(
                {
                    "device_mac": device_mac,
                    "template_id": tpl.id,
                    "template_name": tpl.name,
                    "source": "template",
                    "version": 0,
                    "schema_version": tpl.schema_version,
                    "updated_by": tpl.updated_by,
                    "updated_at": format_taipei_iso(tpl.updated_at),
                    "layout": tpl.get_layout(),
                }
            )

    datastreams = DataStream.query.filter_by(device_mac=device_mac).all()
    return jsonify(
        {
            "device_mac": device_mac,
            "template_id": None,
            "source": "auto",
            "version": 0,
            "schema_version": 1,
            "updated_by": None,
            "updated_at": None,
            "layout": build_auto_layout(datastreams),
        }
    )


@dashboard_bp.route("/api/device/<device_mac>/layout", methods=["PUT"])
@rate_limit("dashboard_write", "DASHBOARD_WRITE_RATE_LIMIT_MAX", 180)
@require_write_token("operator")
def api_save_device_layout(device_mac):
    """儲存單一設備自訂排版（含嚴格 Schema 驗證與 version 樂觀鎖）"""
    Device.query.filter_by(mac=device_mac).first_or_404()
    body = request.get_json(silent=True) or {}
    raw_layout = body.get("layout", body)
    expected_version = body.get("expected_version")

    try:
        normalized = validate_and_normalize_layout(raw_layout)
    except LayoutValidationError as exc:
        return error_response(str(exc), code="INVALID_LAYOUT", http_status=400)

    row = DeviceLayout.query.filter_by(device_mac=device_mac).first()
    if row is None:
        if expected_version not in (None, 0):
            return error_response(
                "layout version conflict", code="CONFLICT", http_status=409
            )
        row = DeviceLayout(
            device_mac=device_mac,
            layout_json=json.dumps(normalized, ensure_ascii=False),
            schema_version=1,
            version=1,
            updated_by=_request_actor(),
        )
        db.session.add(row)
    else:
        if expected_version is not None and int(expected_version) != row.version:
            return error_response(
                "排版已被其他人更新，請重新整理後再儲存",
                code="CONFLICT",
                http_status=409,
                extra={"current_version": row.version},
            )
        row.layout_json = json.dumps(normalized, ensure_ascii=False)
        row.version += 1
        row.updated_by = _request_actor()
        row.updated_at = now_taipei_naive()

    db.session.commit()
    return jsonify({"status": "ok", **row.to_dict()})


@dashboard_bp.route("/api/device/<device_mac>/layout", methods=["DELETE"])
@rate_limit("dashboard_write", "DASHBOARD_WRITE_RATE_LIMIT_MAX", 180)
@require_write_token("operator")
def api_reset_device_layout(device_mac):
    """重設設備排版（刪除自訂排版，退回預設樣板或自動生成）"""
    Device.query.filter_by(mac=device_mac).first_or_404()
    DeviceLayout.query.filter_by(device_mac=device_mac).delete()
    db.session.commit()
    return jsonify({"status": "ok"})


@dashboard_bp.route("/api/device/<device_mac>/layout/apply-template", methods=["POST"])
@rate_limit("dashboard_write", "DASHBOARD_WRITE_RATE_LIMIT_MAX", 180)
@require_write_token("operator")
def api_apply_template_to_device(device_mac):
    """套用指定樣板至該設備"""
    Device.query.filter_by(mac=device_mac).first_or_404()
    body = request.get_json(silent=True) or {}
    template_id = body.get("template_id")
    if not template_id:
        return error_response("template_id is required", code="INVALID_ARGUMENT", http_status=400)

    tpl = db.session.get(DashboardTemplate, int(template_id))
    if not tpl:
        return error_response("template not found", code="NOT_FOUND", http_status=404)

    row = DeviceLayout.query.filter_by(device_mac=device_mac).first()
    if row is None:
        row = DeviceLayout(
            device_mac=device_mac,
            template_id=tpl.id,
            layout_json=tpl.layout_json,
            schema_version=tpl.schema_version,
            version=1,
            updated_by=_request_actor(),
        )
        db.session.add(row)
    else:
        row.template_id = tpl.id
        row.layout_json = tpl.layout_json
        row.version += 1
        row.updated_by = _request_actor()
        row.updated_at = now_taipei_naive()

    db.session.commit()
    return jsonify({"status": "ok", **row.to_dict()})


@dashboard_bp.route("/api/templates", methods=["GET"])
@require_role("viewer")
def api_list_templates():
    """列出可用儀表板樣板"""
    chip_type = (request.args.get("chip_type") or "").strip().upper()
    query = DashboardTemplate.query
    if chip_type:
        query = query.filter(
            (DashboardTemplate.chip_type == chip_type)
            | (DashboardTemplate.chip_type.is_(None))
            | (DashboardTemplate.chip_type == "")
        )
    rows = query.order_by(DashboardTemplate.updated_at.desc()).all()
    return jsonify([r.to_dict(include_layout=False) for r in rows])


@dashboard_bp.route("/api/templates", methods=["POST"])
@rate_limit("dashboard_write", "DASHBOARD_WRITE_RATE_LIMIT_MAX", 180)
@require_write_token("operator")
def api_create_template():
    """新增儀表板樣板（設為晶片預設樣板需 Admin 權限）"""
    body = request.get_json(silent=True) or {}
    name = str(body.get("name") or "").strip()[:80]
    if not name:
        return error_response("name is required", code="INVALID_ARGUMENT", http_status=400)

    if DashboardTemplate.query.filter_by(name=name).first():
        return error_response("樣板名稱已存在", code="CONFLICT", http_status=409)

    try:
        normalized = validate_and_normalize_layout(body.get("layout"))
    except LayoutValidationError as exc:
        return error_response(str(exc), code="INVALID_LAYOUT", http_status=400)

    chip_type = str(body.get("chip_type") or "").strip().upper()[:20] or None
    is_default = bool(body.get("is_default_for_chip", False))

    user = get_current_user()
    if is_default and user and not user.has_role("admin"):
        return error_response(
            "僅 Admin 可設定晶片預設樣板", code="FORBIDDEN", http_status=403
        )

    if is_default and chip_type:
        DashboardTemplate.query.filter_by(chip_type=chip_type).update(
            {"is_default_for_chip": False}
        )

    tpl = DashboardTemplate(
        name=name,
        description=str(body.get("description") or "").strip()[:255],
        chip_type=chip_type,
        is_default_for_chip=is_default,
        layout_json=json.dumps(normalized, ensure_ascii=False),
        schema_version=1,
        updated_by=_request_actor(),
    )
    db.session.add(tpl)
    db.session.commit()
    return jsonify({"status": "ok", "template": tpl.to_dict()}), 201


@dashboard_bp.route("/api/templates/<int:tpl_id>", methods=["DELETE"])
@rate_limit("dashboard_write", "DASHBOARD_WRITE_RATE_LIMIT_MAX", 180)
@require_write_token("admin")
def api_delete_template(tpl_id):
    """刪除儀表板樣板（僅 Admin）"""
    tpl = db.session.get(DashboardTemplate, tpl_id)
    if not tpl:
        return error_response("template not found", code="NOT_FOUND", http_status=404)
    db.session.delete(tpl)
    db.session.commit()
    return jsonify({"status": "ok"})


# ==================== WebSocket Events ====================


def _is_ws_authenticated():
    if _is_auth_disabled():
        return True
    user = get_current_user()
    if user and user.has_role("viewer"):
        return True
    if _match_any_configured_token(("WRITE_API_TOKEN", "BLYNK_ADMIN_TOKEN")):
        return True
    return False


@socketio.on("connect")
def handle_connect():
    """客戶端連接（強制驗證登入 Session 或管理 Token）"""
    if not _is_ws_authenticated():
        logger.warning("[WebSocket] Rejected unauthenticated connection from %s", request.remote_addr)
        return False
    logger.debug("[WebSocket] Client connected")
    emit("status", {"status": "connected"})


@socketio.on("disconnect")
def handle_disconnect():
    logger.debug("[WebSocket] Client disconnected")


@socketio.on("subscribe_live")
def handle_subscribe_live():
    """訂閱全域監控牆（live_dashboard / dashboard 使用）"""
    if not _is_ws_authenticated():
        return
    join_room("live_all")
    emit("subscribed", {"room": "live_all"})


@socketio.on("subscribe_device")
def handle_subscribe_device(data):
    """訂閱單一設備房間，避免無差別全域廣播"""
    if not _is_ws_authenticated():
        return
    device_mac = (data or {}).get("device_mac")
    if not device_mac:
        return
    join_room(f"device:{device_mac}")
    logger.debug("[WebSocket] Client joined room device:%s", device_mac)
    emit("subscribed", {"device_mac": device_mac})


@socketio.on("request_data")
def handle_request_data(data):
    if not _is_ws_authenticated():
        return
    device_mac = (data or {}).get("device_mac")
    pin = (data or {}).get("pin")
    if not device_mac or not pin:
        return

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
                "timestamp": format_taipei_iso(latest.timestamp),
            },
        )


def broadcast_data_update(device_mac, pin, value):
    """精準推播至訂閱該設備與即時監控牆的房間"""
    payload = {
        "device_mac": device_mac,
        "pin": pin,
        "value": value,
        "timestamp": format_taipei_iso(now_taipei_naive()),
    }
    socketio.emit("data_update", payload, room=f"device:{device_mac}", namespace="/")
    socketio.emit("data_update", payload, room="live_all", namespace="/")


def broadcast_device_status(device_mac, status):
    """精準推播設備狀態更新"""
    payload = {
        "device_mac": device_mac,
        "status": status,
        "timestamp": format_taipei_iso(now_taipei_naive()),
    }
    socketio.emit("device_status", payload, room=f"device:{device_mac}", namespace="/")
    socketio.emit("device_status", payload, room="live_all", namespace="/")
