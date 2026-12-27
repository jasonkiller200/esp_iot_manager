"""獨立 MQTT Consumer Worker 入口（供 Linux systemd esp-iot-mqtt.service 執行）。

單一常駐程序負責：
1. 訂閱 devices/+/data/+、devices/+/status、devices/+/log
2. 批次落盤 DataPoint 與更新 DeviceCommand ACK / Timeout
3. 透過 Redis SocketIO Message Queue 推播即時事件給 Web Workers
"""

import logging
import signal
import threading

from app import create_app
from app.mqtt_manager import mqtt_manager

logger = logging.getLogger(__name__)


def main():
    stop_event = threading.Event()
    app = create_app(start_mqtt=True)

    def _handle_signal(signum, _frame):
        logger.info("Received signal %s, shutting down MQTT worker...", signum)
        stop_event.set()

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    logger.info("ESP-IoT MQTT Worker started (client_id=%s)", app.config.get("MQTT_CLIENT_ID"))
    try:
        while not stop_event.is_set():
            stop_event.wait(timeout=1.0)
    finally:
        mqtt_manager.disconnect()
        logger.info("ESP-IoT MQTT Worker exited cleanly")


if __name__ == "__main__":
    main()
