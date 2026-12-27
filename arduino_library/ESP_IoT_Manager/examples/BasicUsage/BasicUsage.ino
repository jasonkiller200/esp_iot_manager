#include <ESP_IoT_Manager.h>

// 設定你的 WiFi、內網伺服器與 API Token（禁止提交真實憑證至 Git）
const char* ssid = "YOUR_WIFI_SSID";
const char* password = "YOUR_WIFI_PASSWORD";
const char* serverIP = "YOUR_SERVER_IP";
const int serverPort = 5000;
const char* ingestToken = "YOUR_INGEST_API_TOKEN";

ESP_IoT_Manager iot(ssid, password, serverIP, serverPort);

unsigned long lastSend = 0;
const unsigned long sendInterval = 10000;

void setup() {
  // 設定設備上報專用 Token（對應伺服器 .env 的 INGEST_API_TOKEN）
  iot.setApiTokens(ingestToken);

  if (!iot.begin("1.0.0")) {
    Serial.println("WiFi/Init failed!");
    return;
  }

  Serial.println("Device ready!");
  Serial.print("MAC: ");
  Serial.println(iot.getMacAddress());
}

void loop() {
  // 必須持續非阻塞呼叫（處理 Wi-Fi 重連、心跳與 Watchdog）
  iot.loop();

  if (iot.isConnected() && millis() - lastSend >= sendInterval) {
    lastSend = millis();

    float temperature = random(200, 300) / 10.0;
    int humidity = random(40, 80);

    const char* pins[] = {"V0", "V1", "V2"};
    String tStr = String(temperature, 1);
    String hStr = String(humidity);
    const char* values[] = {tStr.c_str(), hStr.c_str(), "Online"};

    iot.sendMultiple(pins, values, 3);
    Serial.printf("Sent: Temp=%.1f°C, Humidity=%d%%\n", temperature, humidity);
  }
}
