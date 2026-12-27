import logging
from datetime import timedelta
from flask import Blueprint, request, jsonify
from app import db
from app.models.device import Device
from app.models.datastream import DataStream, DataPoint
from app.auth import require_ingest_token, require_admin_token
from app.rate_limit import rate_limit
from app.response_utils import error_response
from app.time_utils import now_taipei_naive, ensure_taipei_naive, TAIPEI_TZ

logger = logging.getLogger(__name__)
blynk_bp = Blueprint("blynk", __name__)


def _parse_bounded_int(raw, default, min_val, max_val):
    if raw is None or raw == "":
        return default
    try:
        val = int(raw)
    except (TypeError, ValueError):
        return None
    return max(min_val, min(max_val, val))


# ==================== Blynk 相容 API ====================


@blynk_bp.route("/<device_token>/update/<pin>", methods=["GET"])
@rate_limit("blynk_ingest", "INGEST_RATE_LIMIT_MAX", 600)
@require_ingest_token()
def blynk_update_pin(device_token, pin):
    """GET /blynk/{token}/update/V0?value=25.5"""
    value = request.args.get("value")
    if value is None or value == "":
        return error_response(
            "value is required",
            code="INVALID_ARGUMENT",
            http_status=400,
        )

    device = Device.query.filter_by(mac=device_token).first()
    if not device:
        device = Device(mac=device_token, last_seen=now_taipei_naive())
        db.session.add(device)
        db.session.flush()

    datastream = DataStream.query.filter_by(device_mac=device.mac, pin=pin).first()
    if not datastream:
        datastream = DataStream(device_mac=device.mac, pin=pin, name=pin)
        db.session.add(datastream)

    data_point = DataPoint(
        device_mac=device.mac,
        pin=pin,
        value=str(value)[:100],
        timestamp=now_taipei_naive(),
    )
    db.session.add(data_point)
    device.last_seen = now_taipei_naive()
    db.session.commit()

    logger.debug("[Blynk API] %s/%s = %s", device_token, pin, value)

    try:
        from app.routes.dashboard import broadcast_data_update

        broadcast_data_update(device.mac, pin, value)
    except Exception as exc:
        logger.warning("Failed to broadcast Blynk update: %s", exc)

    return jsonify({"success": True})


@blynk_bp.route("/<device_token>/get/<pin>", methods=["GET"])
@rate_limit("blynk_ingest", "INGEST_RATE_LIMIT_MAX", 600)
@require_ingest_token()
def blynk_get_pin(device_token, pin):
    """GET /blynk/{token}/get/V0"""
    device = Device.query.filter_by(mac=device_token).first()
    if not device:
        return jsonify([])

    latest = (
        DataPoint.query.filter_by(device_mac=device.mac, pin=pin)
        .order_by(DataPoint.timestamp.desc())
        .first()
    )
    if not latest:
        return jsonify([])
    return jsonify([latest.value])


@blynk_bp.route("/<device_token>/data/<pin>", methods=["GET"])
@rate_limit("blynk_ingest", "INGEST_RATE_LIMIT_MAX", 600)
@require_ingest_token()
def blynk_get_data(device_token, pin):
    """GET /blynk/{token}/data/V0?period=day&limit=1000"""
    device = Device.query.filter_by(mac=device_token).first()
    if not device:
        return jsonify([])

    period = request.args.get("period", "day")
    limit = _parse_bounded_int(request.args.get("limit"), 1000, 1, 2000)
    if limit is None:
        return error_response(
            "limit must be an integer",
            code="INVALID_ARGUMENT",
            http_status=400,
        )

    now = now_taipei_naive()
    period_map = {
        "hour": timedelta(hours=1),
        "day": timedelta(days=1),
        "week": timedelta(weeks=1),
        "month": timedelta(days=30),
    }
    start_time = now - period_map.get(period, timedelta(days=1))

    data_points = (
        DataPoint.query.filter(
            DataPoint.device_mac == device.mac,
            DataPoint.pin == pin,
            DataPoint.timestamp >= start_time,
        )
        .order_by(DataPoint.timestamp.asc())
        .limit(limit)
        .all()
    )

    result = []
    for dp in data_points:
        aware_ts = ensure_taipei_naive(dp.timestamp).replace(tzinfo=TAIPEI_TZ)
        timestamp_ms = int(aware_ts.timestamp() * 1000)
        try:
            val = float(dp.value)
        except (TypeError, ValueError):
            val = dp.value
        result.append([timestamp_ms, val])

    return jsonify(result)


@blynk_bp.route("/<device_token>/update", methods=["GET", "POST"])
@rate_limit("blynk_ingest", "INGEST_RATE_LIMIT_MAX", 600)
@require_ingest_token()
def blynk_batch_update(device_token):
    """GET /blynk/{token}/update?V0=25.5&V1=60 或 POST JSON body"""
    device = Device.query.filter_by(mac=device_token).first()
    if not device:
        device = Device(mac=device_token, last_seen=now_taipei_naive())
        db.session.add(device)
        db.session.flush()

    if request.method == "GET":
        pin_values = request.args.to_dict()
    else:
        pin_values = request.get_json(silent=True) or {}

    valid_items = [(k, v) for k, v in pin_values.items() if str(k).startswith("V")]
    existing_pins = {
        row[0]
        for row in db.session.query(DataStream.pin)
        .filter_by(device_mac=device.mac)
        .all()
    }

    now = now_taipei_naive()
    for pin, value in valid_items:
        if pin not in existing_pins:
            db.session.add(DataStream(device_mac=device.mac, pin=pin, name=pin))
            existing_pins.add(pin)
        db.session.add(
            DataPoint(
                device_mac=device.mac,
                pin=pin,
                value=str(value)[:100],
                timestamp=now,
            )
        )

    device.last_seen = now
    db.session.commit()

    logger.debug("[Blynk API] %s batch updated %s pins", device_token, len(valid_items))

    try:
        from app.routes.dashboard import broadcast_data_update

        for pin, value in valid_items:
            broadcast_data_update(device.mac, pin, str(value))
    except Exception as exc:
        logger.warning("Failed to broadcast batch update: %s", exc)

    return jsonify({"success": True, "pins_updated": len(valid_items)})


@blynk_bp.route("/<device_token>/project", methods=["GET"])
@rate_limit("blynk_ingest", "INGEST_RATE_LIMIT_MAX", 600)
@require_ingest_token()
def blynk_get_project(device_token):
    device = Device.query.filter_by(mac=device_token).first()
    if not device:
        return error_response("Device not found", code="NOT_FOUND", http_status=404)

    datastreams = DataStream.query.filter_by(device_mac=device.mac).all()
    pins = [
        {
            "pin": ds.pin,
            "name": ds.name,
            "dataType": ds.data_type,
            "min": ds.min_value,
            "max": ds.max_value,
            "unit": ds.unit,
        }
        for ds in datastreams
    ]
    return jsonify({"id": device.id, "name": device.mac, "dataStreams": pins})


# ==================== 管理 API ====================


@blynk_bp.route("/admin/datastream", methods=["POST"])
@rate_limit("blynk_admin", "BLYNK_ADMIN_RATE_LIMIT_MAX", 120)
@require_admin_token()
def create_datastream():
    data = request.get_json(silent=True) or {}

    if not data.get("device_mac") or not data.get("pin"):
        return error_response(
            "device_mac and pin are required",
            code="INVALID_ARGUMENT",
            http_status=400,
        )

    datastream = DataStream.query.filter_by(
        device_mac=data["device_mac"], pin=data["pin"]
    ).first()
    if not datastream:
        datastream = DataStream(
            device_mac=data["device_mac"], pin=data["pin"]
        )
        db.session.add(datastream)

    datastream.name = str(data.get("name", datastream.pin))[:50]
    datastream.data_type = str(data.get("data_type", "double"))[:20]
    datastream.min_value = data.get("min", 0)
    datastream.max_value = data.get("max", 100)
    datastream.unit = str(data.get("unit", ""))[:20]

    db.session.commit()
    return jsonify({"success": True, "id": datastream.id})


@blynk_bp.route("/admin/datastreams/<device_mac>", methods=["GET"])
@rate_limit("blynk_admin", "BLYNK_ADMIN_RATE_LIMIT_MAX", 120)
@require_admin_token()
def list_datastreams(device_mac):
    datastreams = DataStream.query.filter_by(device_mac=device_mac).all()
    return jsonify(
        [
            {
                "id": ds.id,
                "pin": ds.pin,
                "name": ds.name,
                "data_type": ds.data_type,
                "min": ds.min_value,
                "max": ds.max_value,
                "unit": ds.unit,
            }
            for ds in datastreams
        ]
    )


@blynk_bp.route("/admin/data/stats/<device_mac>/<pin>", methods=["GET"])
@rate_limit("blynk_admin", "BLYNK_ADMIN_RATE_LIMIT_MAX", 120)
@require_admin_token()
def get_data_stats(device_mac, pin):
    hours = _parse_bounded_int(request.args.get("hours"), 24, 1, 720)
    if hours is None:
        return error_response(
            "hours must be an integer",
            code="INVALID_ARGUMENT",
            http_status=400,
        )

    cutoff = now_taipei_naive() - timedelta(hours=hours)
    points = (
        DataPoint.query.filter(
            DataPoint.device_mac == device_mac,
            DataPoint.pin == pin,
            DataPoint.timestamp >= cutoff,
        )
        .order_by(DataPoint.timestamp.desc())
        .limit(5000)
        .all()
    )

    if not points:
        return jsonify({"count": 0, "min": None, "max": None, "avg": None})

    values = []
    for p in points:
        try:
            values.append(float(p.value))
        except (TypeError, ValueError):
            pass

    if not values:
        return jsonify({"count": len(points), "min": None, "max": None, "avg": None})

    return jsonify(
        {
            "count": len(points),
            "min": min(values),
            "max": max(values),
            "avg": sum(values) / len(values),
            "latest": values[0],
        }
    )
