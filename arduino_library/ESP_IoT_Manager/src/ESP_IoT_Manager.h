#ifndef ESP_IOT_MANAGER_H
#define ESP_IOT_MANAGER_H

#include <Arduino.h>

#ifdef ESP32
  #include <WiFi.h>
  #include <HTTPClient.h>
  #include <Update.h>
  #include <esp_ota_ops.h>
  #include <esp_task_wdt.h>
#else
  #include <ESP8266WiFi.h>
  #include <ESP8266HTTPClient.h>
  #include <Updater.h>
#endif

#include <ArduinoJson.h>
#include <WiFiManager.h>
#include <PubSubClient.h>

#define OUTPUT_DIGITAL 0
#define OUTPUT_PWM 1

class ESP_IoT_Manager {
public:
    ESP_IoT_Manager(const char* ssid, const char* password, const char* serverIP, int serverPort = 5000);
    ESP_IoT_Manager(const char* serverIP, int serverPort = 5000);

    bool begin(const char* deviceVersion = "1.0.0");

    // 啟用配網引導（Captive Portal）
    void enableProvisioning(
        bool enable = true,
        const char* apNamePrefix = "ESP-IoT-Setup",
        const char* apPassword = nullptr,
        uint16_t portalTimeoutSec = 180
    );

    void setWiFiCredentials(const char* ssid, const char* password);
    void clearWiFiCredentials();

    // 正式環境認證設定（API Token + MQTT 帳密）
    void setApiTokens(const char* ingestToken, const char* adminToken = nullptr);
    void setMqttCredentials(const char* username, const char* password);
    void setUseHttps(bool useHttps);

    // 主循環（處理 Wi-Fi/MQTT 指數退避重連、心跳、Watchdog）
    void loop();

    // 發送數據到 Virtual Pin（Blynk 相容）
    bool sendData(const char* pin, float value);
    bool sendData(const char* pin, int value);
    bool sendData(const char* pin, const char* value);

    // 批量發送多個 Pin（改採 POST JSON 避免 URL 編碼問題）
    bool sendMultiple(const char* pins[], const char* values[], int count);

    // 註冊 Datastream 定義
    bool registerDatastream(
        const char* pin,
        const char* name,
        float minValue,
        float maxValue,
        const char* unit,
        const char* dataType = "double"
    );

    void onControlMessage(void (*callback)(String pin, String value));
    void onSystemCommand(void (*callback)(String action, String payload));

    void enableRemoteControl(bool enable = true, const char* mqttHost = nullptr, uint16_t mqttPort = 1883);
    void setMqttServer(const char* mqttHost, uint16_t mqttPort = 1883);

    void mapControlPin(const char* virtualPin, uint8_t gpio, uint8_t mode = OUTPUT_DIGITAL, int minValue = 0, int maxValue = 255);
    void clearControlPinMappings();

    // 手動觸發 OTA 更新檢查（對齊後端 /api/firmware/check 與 /api/ota/<filename>）
    void checkOTA();

    bool isConnected();
    bool isRemoteControlEnabled();
    String getMacAddress();
    String getLocalIP();

private:
    const char* _ssid;
    const char* _password;
    const char* _serverIP;
    int _serverPort;
    bool _useHttps;
    String _deviceVersion;
    String _macAddress;
    String _chipType;

    // API 與 MQTT 認證憑證
    String _ingestToken;
    String _adminToken;
    String _mqttUser;
    String _mqttPass;

    // MQTT 客戶端（遠端控制）
    WiFiClient _mqttWiFiClient;
    PubSubClient _mqttClient;
    bool _remoteControlEnabled;
    String _mqttHost;
    uint16_t _mqttPort;
    unsigned long _lastMqttRetry;
    unsigned long _mqttBackoffMs;

    // 控制映射
    static const int MAX_CONTROL_MAPPINGS = 16;
    struct ControlPinMapping {
        String virtualPin;
        uint8_t gpio;
        uint8_t mode;
        int minValue;
        int maxValue;
    };
    ControlPinMapping _controlMappings[MAX_CONTROL_MAPPINGS];
    int _controlMappingCount;

    // 配網設定
    bool _useProvisioning;
    String _apNamePrefix;
    String _apPassword;
    uint16_t _portalTimeoutSec;

    // 心跳與 Wi-Fi 退避計時器
    unsigned long _lastHeartbeat;
    unsigned long _heartbeatInterval;
    unsigned long _lastWiFiRetry;
    unsigned long _wifiBackoffMs;

    void (*_controlCallback)(String pin, String value);
    void (*_systemCallback)(String action, String payload);

    bool connectWiFi();
    bool reportStatus();
    bool performOTA(const String& path, size_t expectedSize = 0);
    void ensureMqttConnection();
    void handleMqttMessage(char* topic, byte* payload, unsigned int length);
    void handleControlTopic(const String& topic, const String& payload);
    bool applyMappedControl(const String& pin, const String& value);
    void publishControlAck(const String& event, const String& message, const String& commandId = "");
    String buildUrl(const String& path);
    bool httpGet(const String& path, int* code = nullptr, String* response = nullptr, bool useAdminToken = false);
    bool httpPostJson(const String& path, const String& body, int* code = nullptr, String* response = nullptr, bool useAdminToken = false);

    static ESP_IoT_Manager* _instance;
};

#endif
