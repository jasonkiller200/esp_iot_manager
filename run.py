"""本機開發專用啟動入口（正式環境請使用 wsgi.py + Gunicorn 與 mqtt_worker.py）。"""

from app import create_app, socketio

app = create_app()

if __name__ == "__main__":
    socketio.run(
        app,
        host="0.0.0.0",
        port=5000,
        debug=app.config.get("DEBUG", False),
        allow_unsafe_werkzeug=app.config.get("DEBUG", False),
    )
