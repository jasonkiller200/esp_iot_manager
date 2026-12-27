# ESP IoT Manager — Linux 原生正式環境部屬手冊（免 Docker／台灣時區）

本手冊適用於 Ubuntu 22.04/24.04 或 Debian 12 原生 Linux 主機（主機可連外網、設備與員工瀏覽器走公司內網）。

---

## 1. 設定系統時區為台灣（Asia/Taipei）並安裝基礎服務

```bash
sudo timedatectl set-timezone Asia/Taipei
sudo apt update
sudo apt install -y python3 python3-venv python3-dev build-essential \
    postgresql postgresql-client redis-server mosquitto mosquitto-clients nginx curl
```

---

## 2. 建立專用系統帳號與目錄權限

```bash
sudo useradd --system --home-dir /opt/esp_iot_manager --shell /usr/sbin/nologin espiot
sudo mkdir -p /opt/esp_iot_manager /etc/esp_iot_manager \
    /var/lib/esp_iot_manager/firmware_uploads /var/backups/esp_iot_manager

# 將程式碼部屬至 /opt/esp_iot_manager 後設定權限
sudo chown -R espiot:espiot /opt/esp_iot_manager /var/lib/esp_iot_manager /var/backups/esp_iot_manager
```

---

## 3. 建立 PostgreSQL 資料庫

```bash
sudo -u postgres psql <<'SQL'
CREATE USER espiot WITH PASSWORD 'CHANGE_DB_PASSWORD';
CREATE DATABASE esp_iot_manager OWNER espiot ENCODING 'UTF8';
SQL
```

---

## 4. 安裝 Python 依賴與本地化前端靜態資源（零 CDN 依賴）

```bash
cd /opt/esp_iot_manager
sudo -u espiot python3 -m venv venv
sudo -u espiot ./venv/bin/pip install --upgrade pip
sudo -u espiot ./venv/bin/pip install -r requirements.txt

# 在可連外網的 Linux 主機上一次下載 Bootstrap/Icons/Chart.js/Socket.IO 至 app/static/vendor/
sudo -u espiot bash deploy/linux/download_vendor_assets.sh
```

---

## 5. 設定 `/etc/esp_iot_manager/.env` 與執行資料庫遷移、建立首位管理員

```bash
sudo cp /opt/esp_iot_manager/.env.example /etc/esp_iot_manager/.env
sudo chown root:espiot /etc/esp_iot_manager/.env
sudo chmod 640 /etc/esp_iot_manager/.env
# 請編輯 /etc/esp_iot_manager/.env 填入強隨機 SECRET_KEY、DB 密碼、API Tokens 與 MQTT 密碼

# 執行 Alembic 遷移與建立第一位 Admin 帳號
cd /opt/esp_iot_manager
sudo -u espiot bash -c 'set -a && source /etc/esp_iot_manager/.env && set +a && \
    FLASK_APP=wsgi.py ./venv/bin/flask db upgrade && \
    FLASK_APP=wsgi.py ./venv/bin/flask create-admin --username admin'
```

---

## 6. 設定 Mosquitto（強制認證 + Topic ACL）

```bash
sudo cp /opt/esp_iot_manager/deploy/linux/mosquitto-esp-iot.conf /etc/mosquitto/conf.d/esp_iot.conf
sudo cp /opt/esp_iot_manager/mosquitto/config/acl.conf /etc/mosquitto/acl.conf
sudo mosquitto_passwd -c -b /etc/mosquitto/passwords.txt iot_server '<MQTT_SERVER_PASSWORD>'
# 新增設備帳號（帳號名稱建議為設備 MAC）：
# sudo mosquitto_passwd -b /etc/mosquitto/passwords.txt 'AA:BB:CC:DD:EE:FF' '<DEVICE_PASSWORD>'
sudo chown mosquitto:mosquitto /etc/mosquitto/passwords.txt /etc/mosquitto/acl.conf
sudo chmod 640 /etc/mosquitto/passwords.txt /etc/mosquitto/acl.conf
sudo systemctl enable --now mosquitto
```

---

## 7. 啟用 systemd 服務、排程與 Nginx 反向代理

```bash
sudo cp /opt/esp_iot_manager/deploy/linux/systemd/esp-iot-*.service /etc/systemd/system/
sudo cp /opt/esp_iot_manager/deploy/linux/systemd/esp-iot-*.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now esp-iot-web.service esp-iot-mqtt.service \
    esp-iot-aggregate.timer esp-iot-backup.timer

# 設定 Nginx（請先將公司內部憑證放至 /etc/nginx/ssl/esp_iot.crt 與 .key）
sudo cp /opt/esp_iot_manager/deploy/linux/nginx-esp-iot.conf /etc/nginx/sites-available/esp-iot-manager
sudo ln -sf /etc/nginx/sites-available/esp-iot-manager /etc/nginx/sites-enabled/esp-iot-manager
sudo nginx -t && sudo systemctl reload nginx
```

---

## 8. 上線驗證清單

```bash
# 1. 服務與計時器狀態
systemctl status esp-iot-web esp-iot-mqtt --no-pager
systemctl list-timers 'esp-iot-*' --no-pager

# 2. 健康檢查
curl -s http://127.0.0.1:5000/api/health
curl -s http://127.0.0.1:5000/api/ready

# 3. 驗證未登入存取 Dashboard 會導向 /login (302) 且未帶 Token 呼叫 API 回 401
curl -I http://127.0.0.1:5000/dashboard/
curl -s -o /dev/null -w "%{http_code}\n" -X POST http://127.0.0.1:5000/api/update_status -H "Content-Type: application/json" -d '{"mac":"TEST"}'

# 4. 測試手動熱備份與聚合
sudo -u espiot bash -c 'set -a && source /etc/esp_iot_manager/.env && set +a && /opt/esp_iot_manager/venv/bin/python /opt/esp_iot_manager/scripts/backup_restore.py backup'
sudo -u espiot bash -c 'set -a && source /etc/esp_iot_manager/.env && set +a && /opt/esp_iot_manager/venv/bin/python /opt/esp_iot_manager/scripts/aggregate_data.py --dry-run'
```
