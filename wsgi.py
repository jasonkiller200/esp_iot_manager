"""Gunicorn WSGI 正式環境入口（純 Web Worker，不啟動內嵌 MQTT 消費程序）。

啟動範例（由 systemd esp-iot-web.service 執行）：
  gunicorn --worker-class geventwebsocket.gunicorn.workers.GeventWebSocketWorker \
           -w 1 --bind 127.0.0.1:5000 wsgi:app
"""

import os

# 預設 Web Worker 不內嵌 MQTT Consumer，由獨立的 esp-iot-mqtt.service 負責
os.environ.setdefault("ENABLE_MQTT_WORKER", "0")

from app import create_app

app = create_app()
