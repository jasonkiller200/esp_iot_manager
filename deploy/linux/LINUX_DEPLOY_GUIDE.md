# ESP IoT Manager — Linux 原生正式環境部屬手冊（免 Docker／台灣時區）

本手冊適用於 Ubuntu 22.04/24.04 或 Debian 12 原生 Linux 主機（主機可連外網、ESP 設備與員工瀏覽器走公司內網），對應最新 **Blynk.Console 2.0 自由拖拉看板 + 獨立帳號 RBAC + 獨立 MQTT Worker** 版本。

---

## 1. 設定系統時區為台灣（Asia/Taipei）並安裝基礎服務

```bash
sudo timedatectl set-timezone Asia/Taipei
sudo apt update
sudo apt install -y git python3 python3-venv python3-dev build-essential \
    postgresql postgresql-client redis-server mosquitto mosquitto-clients nginx curl
```

---

## 2. 建立專用系統帳號、拉取程式碼與設定目錄權限

```bash
sudo useradd --system --home-dir /opt/esp_iot_manager --shell /usr/sbin/nologin espiot
sudo mkdir -p /opt/esp_iot_manager /etc/esp_iot_manager \
    /var/lib/esp_iot_manager/firmware_uploads /var/backups/esp_iot_manager

# 拉取專案程式碼至 /opt/esp_iot_manager
sudo git clone https://github.com/jasonkiller200/esp_iot_manager.git /opt/esp_iot_manager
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

## 4. 安裝 Python 依賴與本地化前端靜態資源（零外網 CDN 依賴）

此步驟會在可連外網的 Linux 主機上一次下載 **Bootstrap 5.1.3、Bootstrap Icons 1.8.0、Chart.js 3.9.1、Socket.IO 4.5.4、GridStack 10.3.1** 至 `app/static/vendor/`，確保公司內網瀏覽器完全離線可用：

```bash
cd /opt/esp_iot_manager
sudo -u espiot python3 -m venv venv
sudo -u espiot ./venv/bin/pip install --upgrade pip
sudo -u espiot ./venv/bin/pip install -r requirements.txt

# 下載全部前端靜態依賴（含 GridStack 自由拖拉看板元件）
sudo -u espiot bash deploy/linux/download_vendor_assets.sh
```

---

## 5. 設定 `/etc/esp_iot_manager/.env`、執行資料庫遷移與建立首位管理員

```bash
sudo cp /opt/esp_iot_manager/.env.example /etc/esp_iot_manager/.env
sudo chown root:espiot /etc/esp_iot_manager/.env
sudo chmod 640 /etc/esp_iot_manager/.env

# 產生強隨機金鑰與 Token（可執行多次分別填入 SECRET_KEY / INGEST_API_TOKEN / WRITE_API_TOKEN / BLYNK_ADMIN_TOKEN）
python3 -c "import secrets; print(secrets.token_urlsafe(36))"
sudo nano /etc/esp_iot_manager/.env
```

> **提醒**：若內網暫時尚未配置 HTTPS 憑證，可先在 `.env` 設 `SESSION_COOKIE_SECURE=0` 進行內網試營運，啟用 Nginx HTTPS 後請務必改回 `SESSION_COOKIE_SECURE=1`。

執行 Alembic 資料庫遷移（自動建立 `device`、`firmware`、`data_stream`、`data_point`、`hourly_aggregate`、`device_command`、`users`、`dashboard_template`、`device_layout` 全部資料表）並建立第一位 Admin 帳號：

```bash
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

# 建立後端服務帳號（密碼須與 .env 中的 MQTT_PASSWORD 一致）
sudo mosquitto_passwd -c -b /etc/mosquitto/passwords.txt iot_server '<MQTT_SERVER_PASSWORD>'

# 建立 ESP 設備帳號（帳號名稱建議為設備 MAC，符合 ACL 的 devices/%u/... 隔離規則）
# sudo mosquitto_passwd -b /etc/mosquitto/passwords.txt 'AA:BB:CC:DD:EE:FF' '<DEVICE_PASSWORD>'

sudo chown mosquitto:mosquitto /etc/mosquitto/passwords.txt /etc/mosquitto/acl.conf
sudo chmod 640 /etc/mosquitto/passwords.txt /etc/mosquitto/acl.conf
sudo systemctl enable --now mosquitto
```

---

## 7. 啟用 systemd 服務、自動排程與 Nginx 反向代理

```bash
sudo cp /opt/esp_iot_manager/deploy/linux/systemd/esp-iot-*.service /etc/systemd/system/
sudo cp /opt/esp_iot_manager/deploy/linux/systemd/esp-iot-*.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now esp-iot-web.service esp-iot-mqtt.service \
    esp-iot-aggregate.timer esp-iot-backup.timer

# 設定 Nginx（請先將公司內部憑證放至 /etc/nginx/ssl/esp_iot.crt 與 .key，並修改 server_name）
sudo cp /opt/esp_iot_manager/deploy/linux/nginx-esp-iot.conf /etc/nginx/sites-available/esp-iot-manager
sudo ln -sf /etc/nginx/sites-available/esp-iot-manager /etc/nginx/sites-enabled/esp-iot-manager
sudo nginx -t && sudo systemctl reload nginx
```

---

## 8. 上線驗證清單

### A. 系統與 API 驗證
```bash
# 1. 服務與計時器狀態
systemctl status esp-iot-web esp-iot-mqtt --no-pager
systemctl list-timers 'esp-iot-*' --no-pager

# 2. 健康檢查
curl -s http://127.0.0.1:5000/api/health
curl -s http://127.0.0.1:5000/api/ready

# 3. 驗證安全閘門：未登入 Dashboard 回 302 導向 /login；未帶 Token 呼叫 API 回 401
curl -I http://127.0.0.1:5000/dashboard/
curl -s -o /dev/null -w "%{http_code}\n" -X POST http://127.0.0.1:5000/api/update_status \
    -H "Content-Type: application/json" -d '{"mac":"TEST"}'

# 4. 驗證本地化前端靜態檔是否齊全（含 GridStack）
ls -lh /opt/esp_iot_manager/app/static/vendor/gridstack/

# 5. 測試手動熱備份與聚合
sudo -u espiot bash -c 'set -a && source /etc/esp_iot_manager/.env && set +a && /opt/esp_iot_manager/venv/bin/python /opt/esp_iot_manager/scripts/backup_restore.py backup'
sudo -u espiot bash -c 'set -a && source /etc/esp_iot_manager/.env && set +a && /opt/esp_iot_manager/venv/bin/python /opt/esp_iot_manager/scripts/aggregate_data.py --dry-run'
```

### B. 瀏覽器與 Blynk 看板驗證
1. 開啟瀏覽器造訪內網網址，確認自動導向 `/login`，以步驟 5 建立的 `admin` 帳號登入。
2. 確認左側深色側邊欄、頂部 WebSocket 狀態膠囊顯示「即時連線」、且**無任何外部 CDN 請求**（開啟 F12 Network 確認全部靜態資源皆來自本機 `/static/vendor/`）。
3. 進入任一設備詳情頁，點擊右上角「**編輯儀表板**」，測試從左側 Widget Box 新增元件、拖拉縮放、右側調整屬性並按「**儲存排版**」，重新整理確認排版持久化生效。
4. 於「**帳號與角色**」建立 `operator` 與 `viewer` 測試帳號，確認 `viewer` 登入後僅能檢視（隱藏編輯儀表板與控制鎖定）。

### C. ESP 裝置端接軌提醒
- 韌體請更新使用最新 `ESP_IoT_Manager` 函式庫，並於 `setup()` 呼叫：
  - `iot.setApiTokens(ingestToken, adminToken);`（對應 `.env` 的 `INGEST_API_TOKEN` / `BLYNK_ADMIN_TOKEN`）
  - `iot.setMqttCredentials(mqttUser, mqttPass);`（對應步驟 6 建立的 Mosquitto 帳號密碼）

---

## 9. 日後版本更新標準流程

```bash
cd /opt/esp_iot_manager
# 1. 更新前先執行熱備份
sudo -u espiot bash -c 'set -a && source /etc/esp_iot_manager/.env && set +a && ./venv/bin/python scripts/backup_restore.py backup'

# 2. 拉取最新程式碼並更新依賴與前端靜態檔
sudo -u espiot git pull origin master
sudo -u espiot ./venv/bin/pip install -r requirements.txt
sudo -u espiot bash deploy/linux/download_vendor_assets.sh

# 3. 執行資料庫遷移並重啟服務
sudo -u espiot bash -c 'set -a && source /etc/esp_iot_manager/.env && set +a && FLASK_APP=wsgi.py ./venv/bin/flask db upgrade'
sudo systemctl restart esp-iot-web esp-iot-mqtt
curl -s http://127.0.0.1:5000/api/ready
```
