# Internal Deployment Env Checklist

本清單用於企業內部部署（非對外商用）環境，對應目前後端安全升級版本。

## Required

- `FLASK_ENV=production`
- `FLASK_DEBUG=0`
- `SECRET_KEY=<strong-random-string>`
- `DATABASE_URL=<production-db-url>`
- `WRITE_API_TOKEN=<admin-write-token>`
- `INGEST_API_TOKEN=<device-ingest-token>`

## Recommended

- `BLYNK_ADMIN_TOKEN=<admin-api-token>`  
  若未設定，會 fallback 到 `WRITE_API_TOKEN`。
- `MAX_CONTENT_LENGTH=33554432`  
  OTA 上傳大小限制（32MB）。
- `CONTROL_PIN_WHITELIST=V10,V11,system`

## Rate Limit Defaults

- `API_RATE_LIMIT_WINDOW_SEC=60`
- `INGEST_RATE_LIMIT_MAX=600`
- `BLYNK_ADMIN_RATE_LIMIT_MAX=120`
- `DASHBOARD_WRITE_RATE_LIMIT_MAX=180`

## MQTT

- `MQTT_BROKER_HOST=<broker-host>`
- `MQTT_BROKER_PORT=1883`
- `MQTT_USERNAME=<mqtt-user>`
- `MQTT_PASSWORD=<mqtt-password>`
- `MQTT_FLUSH_BATCH_SIZE=100`
- `MQTT_FLUSH_INTERVAL_SEC=2`

## Pre-Launch Confirmations

1. `WRITE_API_TOKEN` 與 `INGEST_API_TOKEN` 不可相同。
2. 測試環境 token 不得沿用到正式環境。
3. 確認 broker 帳號權限只允許必要 topics。
4. `.env` 不可提交到 Git。
