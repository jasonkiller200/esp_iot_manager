from flask import jsonify


def error_response(message, code="ERROR", http_status=400, extra=None):
    payload = {
        "status": "error",
        "code": code,
        "message": message,
    }
    if extra and isinstance(extra, dict):
        payload.update(extra)
    return jsonify(payload), http_status
