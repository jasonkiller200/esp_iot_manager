"""
ESP-IoT Manager - MQTT 整合模組
處理 MQTT Broker 的訂閱與資料存儲（支援斷線自動重連、緩衝上限保護、台灣時區）
"""

import json
import logging
import threading
import time
import paho.mqtt.client as mqtt
from sqlalchemy import and_
from sqlalchemy.exc import IntegrityError

from app import db
from app.models.device import Device
from app.models.datastream import DataStream, DataPoint
from app.models.command import DeviceCommand
from app.time_utils import now_taipei_naive, format_taipei_iso

logger = logging.getLogger(__name__)


def _create_mqtt_client(client_id):
    """相容 paho-mqtt 1.x 與 2.x 的客戶端建立方式。"""
    callback_api = getattr(mqtt, "CallbackAPIVersion", None)
    if callback_api is not None:
        return mqtt.Client(callback_api.VERSION1, client_id=client_id)
    return mqtt.Client(client_id=client_id)


class MQTTManager:
    def __init__(self, app=None):
        self.app = app
        self.client = None
        self.connected = False

        # 寫入優化：資料點緩衝區（批次落盤 + 上限保護避免 OOM）
        self._data_buffer = []
        self._buffer_lock = threading.Lock()
        self._last_flush_ts = time.time()
        self._flush_batch_size = 100
        self._flush_interval_sec = 2
        self._max_buffer_size = 50000
        self.dropped_datapoints = 0
        self._stop_event = threading.Event()
        self._flusher_thread = None

        # 快取：降低每筆都 hit DB 查詢 device/datastream（執行緒安全）
        self._cache_lock = threading.Lock()
        self._known_devices = set()
        self._known_streams = set()

        if app is not None:
            self.init_app(app)

    def init_app(self, app):
        """初始化 MQTT 客戶端（使用 connect_async 避免啟動競態永久斷線）"""
        self.app = app

        mqtt_host = app.config.get("MQTT_BROKER_HOST", "localhost")
        mqtt_port = int(app.config.get("MQTT_BROKER_PORT", 1883))
        mqtt_user = app.config.get("MQTT_USERNAME")
        mqtt_pass = app.config.get("MQTT_PASSWORD")
        mqtt_client_id = app.config.get("MQTT_CLIENT_ID", "esp_iot_manager_worker")
        mqtt_use_tls = bool(app.config.get("MQTT_USE_TLS", False))
        mqtt_ca_certs = app.config.get("MQTT_CA_CERTS")

        self._flush_batch_size = int(app.config.get("MQTT_FLUSH_BATCH_SIZE", 100))
        self._flush_interval_sec = int(app.config.get("MQTT_FLUSH_INTERVAL_SEC", 2))
        self._max_buffer_size = int(app.config.get("MQTT_MAX_BUFFER_SIZE", 50000))

        self.client = _create_mqtt_client(client_id=mqtt_client_id)
        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message
        self.client.on_disconnect = self._on_disconnect
        self.client.reconnect_delay_set(min_delay=1, max_delay=60)

        if mqtt_user and mqtt_pass:
            self.client.username_pw_set(mqtt_user, mqtt_pass)

        if mqtt_use_tls:
            self.client.tls_set(ca_certs=mqtt_ca_certs)

        try:
            self.client.connect_async(mqtt_host, mqtt_port, 60)
            self.client.loop_start()
            logger.info(
                "MQTT Client (%s) connecting asynchronously to %s:%s (tls=%s)",
                mqtt_client_id,
                mqtt_host,
                mqtt_port,
                mqtt_use_tls,
            )
        except Exception as exc:
            logger.error("Failed to initialize MQTT async connection: %s", exc)
        finally:
            self._start_flusher_thread()

    def is_flusher_alive(self):
        return bool(self._flusher_thread and self._flusher_thread.is_alive())

    def invalidate_device_cache(self, mac_address):
        """刪除設備時同步清除記憶體快取，避免外鍵錯誤。"""
        with self._cache_lock:
            self._known_devices.discard(mac_address)
            prefix = f"{mac_address}:"
            self._known_streams = {
                k for k in self._known_streams if not k.startswith(prefix)
            }

    def _clear_all_cache(self):
        with self._cache_lock:
            self._known_devices.clear()
            self._known_streams.clear()

    def _start_flusher_thread(self):
        if self._flusher_thread and self._flusher_thread.is_alive():
            return

        self._stop_event.clear()

        def _worker():
            tick = 0
            while not self._stop_event.is_set():
                time.sleep(max(1, self._flush_interval_sec))
                self.flush_data_buffer()
                tick += 1
                if tick % 5 == 0:
                    self.mark_command_timeouts()

        self._flusher_thread = threading.Thread(
            target=_worker, name="mqtt-flusher", daemon=True
        )
        self._flusher_thread.start()

    def _on_connect(self, client, userdata, flags, rc):
        if rc == 0:
            self.connected = True
            logger.info("Connected to MQTT Broker")

            topics = [
                ("devices/+/data/+", 1),
                ("devices/+/status", 0),
                ("devices/+/log", 0),
            ]
            if self.client:
                self.client.subscribe(topics)
            logger.info("Subscribed to topics: %s", [t[0] for t in topics])
        else:
            self.connected = False
            logger.error("Failed to connect to MQTT Broker, return code: %s", rc)

    def _on_disconnect(self, client, userdata, rc):
        self.connected = False
        self.flush_data_buffer()
        if rc != 0:
            logger.warning("Unexpected MQTT disconnection, return code: %s", rc)

    def _on_message(self, client, userdata, msg):
        try:
            topic = msg.topic
            payload = msg.payload.decode("utf-8", errors="replace")
            logger.debug("Received MQTT message: %s = %s", topic, payload)

            parts = topic.split("/")
            if len(parts) >= 3:
                mac_address = parts[1]
                message_type = parts[2]

                if message_type == "data" and len(parts) == 4:
                    pin = parts[3]
                    self._handle_data_message(mac_address, pin, payload)
                elif message_type == "status":
                    self._handle_status_message(mac_address, payload)
                elif message_type == "log":
                    self._handle_log_message(mac_address, payload)
        except Exception as exc:
            logger.error("Error processing MQTT message: %s", exc)

    def _handle_data_message(self, mac_address, pin, value):
        if not self.app:
            return
        with self.app.app_context():
            try:
                self._ensure_device_and_stream(mac_address, pin)
                self._enqueue_data_point(mac_address, pin, value)
                self._flush_if_needed()

                try:
                    from app.routes.dashboard import broadcast_data_update

                    broadcast_data_update(mac_address, pin, value)
                except Exception as exc:
                    logger.error("Failed to broadcast data update: %s", exc)
            except Exception as exc:
                db.session.rollback()
                logger.error("Database error handling MQTT data: %s", exc)
            finally:
                db.session.remove()

    def _ensure_device_and_stream(self, mac_address, pin):
        device_key = mac_address
        stream_key = f"{mac_address}:{pin}"

        with self._cache_lock:
            need_device = device_key not in self._known_devices
            need_stream = stream_key not in self._known_streams

        if not need_device and not need_stream:
            return

        created = False
        if need_device:
            device = Device.query.filter_by(mac=mac_address).first()
            if not device:
                device = Device(mac=mac_address, last_seen=now_taipei_naive())
                db.session.add(device)
                created = True
                logger.warning("Unknown device via MQTT: %s, auto-registered", mac_address)

        if need_stream:
            datastream = DataStream.query.filter_by(
                device_mac=mac_address, pin=pin
            ).first()
            if not datastream:
                datastream = DataStream(device_mac=mac_address, pin=pin, name=pin)
                db.session.add(datastream)
                created = True

        if created:
            db.session.commit()

        with self._cache_lock:
            self._known_devices.add(device_key)
            self._known_streams.add(stream_key)

    def _enqueue_data_point(self, mac_address, pin, value):
        row = {
            "device_mac": mac_address,
            "pin": pin,
            "value": str(value)[:100],
            "timestamp": now_taipei_naive(),
        }
        with self._buffer_lock:
            if len(self._data_buffer) >= self._max_buffer_size:
                drop_count = max(1, self._max_buffer_size // 10)
                self._data_buffer = self._data_buffer[drop_count:]
                self.dropped_datapoints += drop_count
                logger.warning(
                    "MQTT buffer reached max (%s), dropped %s oldest datapoints (total dropped=%s)",
                    self._max_buffer_size,
                    drop_count,
                    self.dropped_datapoints,
                )
            self._data_buffer.append(row)

    def _flush_if_needed(self):
        with self._buffer_lock:
            size = len(self._data_buffer)
            expired = (time.time() - self._last_flush_ts) >= self._flush_interval_sec

        if size >= self._flush_batch_size or (size > 0 and expired):
            self.flush_data_buffer()

    def flush_data_buffer(self):
        if not self.app:
            return 0
        with self._buffer_lock:
            if not self._data_buffer:
                return 0
            rows = self._data_buffer
            self._data_buffer = []

        with self.app.app_context():
            try:
                db.session.bulk_insert_mappings(DataPoint, rows)
                db.session.commit()
                self._last_flush_ts = time.time()
                logger.debug("Flushed %s datapoints", len(rows))
                return len(rows)
            except IntegrityError as exc:
                db.session.rollback()
                self._clear_all_cache()
                logger.warning("IntegrityError flushing datapoints (cache cleared): %s", exc)
                return 0
            except Exception as exc:
                db.session.rollback()
                with self._buffer_lock:
                    combined = rows + self._data_buffer
                    if len(combined) > self._max_buffer_size:
                        overflow = len(combined) - self._max_buffer_size
                        combined = combined[overflow:]
                        self.dropped_datapoints += overflow
                    self._data_buffer = combined
                logger.error("Failed to flush datapoints: %s", exc)
                return 0
            finally:
                db.session.remove()

    def _handle_status_message(self, mac_address, payload):
        if not self.app:
            return
        with self.app.app_context():
            try:
                status = json.loads(payload)
                device = Device.query.filter_by(mac=mac_address).first()
                if device:
                    if "online" in status:
                        device.last_seen = now_taipei_naive()
                    if "ip" in status:
                        device.ip = status["ip"]
                    if "version" in status:
                        device.version = status["version"]

                    db.session.commit()
                    logger.info("Updated device status: %s", mac_address)

                    try:
                        from app.routes.dashboard import broadcast_device_status

                        broadcast_device_status(mac_address, status)
                    except Exception as exc:
                        logger.error("Failed to broadcast device status: %s", exc)

                    try:
                        self._update_command_ack(mac_address, status)
                    except Exception as exc:
                        logger.error("Failed to update command ack: %s", exc)
            except json.JSONDecodeError:
                logger.error("Invalid JSON in status message from %s: %s", mac_address, payload)
            except Exception as exc:
                db.session.rollback()
                logger.error("Error updating device status: %s", exc)
            finally:
                db.session.remove()

    def _handle_log_message(self, mac_address, payload):
        logger.info("[%s] %s", mac_address, payload)

    def publish(self, topic, payload, qos=0, retain=False):
        if self.connected and self.client:
            try:
                result = self.client.publish(topic, payload, qos, retain)
                if result.rc == mqtt.MQTT_ERR_SUCCESS:
                    logger.debug("Published MQTT: %s = %s", topic, payload)
                    return True
                logger.error("Failed to publish MQTT: rc=%s", result.rc)
                return False
            except Exception as exc:
                logger.error("MQTT publish error: %s", exc)
                return False
        logger.warning("MQTT not connected, cannot publish to %s", topic)
        return False

    def send_control_command(self, mac_address, pin, value, command_id=None):
        """發送控制指令到設備（附帶 command_id JSON 供裝置 ACK 對齊）"""
        topic = f"devices/{mac_address}/control/{pin}"
        if command_id:
            payload = json.dumps(
                {
                    "value": str(value),
                    "command_id": command_id,
                    "requested_at": format_taipei_iso(now_taipei_naive()),
                }
            )
        else:
            payload = str(value)
        return self.publish(topic, payload, qos=1)

    def _update_command_ack(self, mac_address, status_payload):
        event = status_payload.get("event")
        if not event:
            return

        message = status_payload.get("message", "")
        cmd_id = status_payload.get("command_id")

        query = DeviceCommand.query.filter_by(device_mac=mac_address)
        if cmd_id:
            command = query.filter_by(command_id=cmd_id).first()
        else:
            command = (
                query.filter(DeviceCommand.status.in_(["queued", "sent"]))
                .order_by(DeviceCommand.created_at.desc())
                .first()
            )

        if not command:
            return

        command.ack_event = str(event)[:40]
        command.ack_message = str(message)[:255]
        command.ack_at = now_taipei_naive()

        if event in ["ok", "connected", "reboot"]:
            command.status = "ack"
        elif event in ["error", "warn"]:
            command.status = "failed"
            command.error_message = str(message)[:255]
        else:
            command.status = "ack"

        db.session.commit()

    def mark_command_timeouts(self):
        """背景清理：將逾時的 queued/sent 命令標為 timeout"""
        if not self.app:
            return 0

        with self.app.app_context():
            try:
                now = now_taipei_naive()
                rows = DeviceCommand.query.filter(
                    and_(
                        DeviceCommand.status.in_(["queued", "sent"]),
                        DeviceCommand.timeout_at.isnot(None),
                        DeviceCommand.timeout_at < now,
                    )
                ).all()

                if not rows:
                    return 0

                for row in rows:
                    row.status = "timeout"
                    if not row.error_message:
                        row.error_message = "command timeout"

                db.session.commit()
                logger.info("Marked %s timed-out commands", len(rows))
                return len(rows)
            except Exception as exc:
                db.session.rollback()
                logger.error("Failed to mark command timeouts: %s", exc)
                return 0
            finally:
                db.session.remove()

    def disconnect(self):
        self._stop_event.set()
        self.flush_data_buffer()
        if self.client:
            self.client.loop_stop()
            self.client.disconnect()
            logger.info("MQTT Client disconnected")


mqtt_manager = MQTTManager()
