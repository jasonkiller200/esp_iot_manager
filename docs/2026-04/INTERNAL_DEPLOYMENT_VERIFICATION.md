# Internal Deployment Verification Runbook

部署完成後，請依序執行以下驗證。  
以下假設服務網址為 `http://127.0.0.1:5000`。

## 1) Health/Ready

```bash
curl -s http://127.0.0.1:5000/api/health
curl -s http://127.0.0.1:5000/api/ready
```

預期：`status` 分別為 `ok` / `ready`。

## 2) Ingest Auth (must reject unauthorized)

```bash
curl -s -X POST http://127.0.0.1:5000/api/update_status \
  -H 'Content-Type: application/json' \
  -d '{"mac":"AA:BB:CC:DD:EE:01","chip_type":"ESP32"}'
```

預期：HTTP `401`，回應 `code=UNAUTHORIZED`。

## 3) Ingest Auth (authorized)

```bash
curl -s -X POST http://127.0.0.1:5000/api/update_status \
  -H 'Content-Type: application/json' \
  -H 'X-Device-Token: <INGEST_API_TOKEN>' \
  -d '{"mac":"AA:BB:CC:DD:EE:01","chip_type":"ESP32","version":"1.0.0"}'
```

預期：HTTP `200`，回應 `status=ok`。

## 4) Dashboard Write Auth

```bash
curl -s -X POST http://127.0.0.1:5000/dashboard/device/AA:BB:CC:DD:EE:01/edit \
  -H 'Content-Type: application/json' \
  -d '{"name":"Lab Device"}'
```

預期：HTTP `401`，`code=UNAUTHORIZED`。

```bash
curl -s -X POST http://127.0.0.1:5000/dashboard/device/AA:BB:CC:DD:EE:01/edit \
  -H 'Content-Type: application/json' \
  -H 'X-API-Token: <WRITE_API_TOKEN>' \
  -d '{"name":"Lab Device"}'
```

預期：HTTP `200`，`status=ok`。

## 5) Blynk Admin Auth

```bash
curl -s -X POST http://127.0.0.1:5000/blynk/admin/datastream \
  -H 'Content-Type: application/json' \
  -d '{"device_mac":"AA:BB:CC:DD:EE:01","pin":"V0"}'
```

預期：HTTP `401`，`code=UNAUTHORIZED`。

## 6) Rate Limit Spot Check

對同一來源快速連續打超過上限請求，應回 HTTP `429` 與 `code=RATE_LIMITED`。

## 7) MQTT Control Path

1. 開啟 dashboard 裝置頁。
2. 送出控制命令。
3. 確認命令進入 `queued -> sent -> ack/timeout`。

## 8) OTA Upload Safety

1. 上傳合法 `.bin` 檔案可成功。
2. 非 `.bin` 副檔名應被拒絕。
3. 使用路徑字串（例如含 `../`）應被拒絕或安全化。
