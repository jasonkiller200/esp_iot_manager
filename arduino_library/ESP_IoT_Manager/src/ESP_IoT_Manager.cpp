#include "ESP_IoT_Manager.h"

ESP_IoT_Manager* ESP_IoT_Manager::_instance = nullptr;

static const unsigned long MIN_BACKOFF_MS = 2000;
static const unsigned long MAX_BACKOFF_MS = 60000;

ESP_IoT_Manager::ESP_IoT_Manager(const char* ssid, const char* password, const char* serverIP, int serverPort)
    : _mqttClient(_mqttWiFiClient) {
    _ssid = ssid;
    _password = password;
    _serverIP = serverIP;
    _serverPort = serverPort;
    _useHttps = false;
    _lastHeartbeat = 0;
    _heartbeatInterval = 30000;
    _lastWiFiRetry = 0;
    _wifiBackoffMs = MIN_BACKOFF_MS;
    _controlCallback = nullptr;
    _systemCallback = nullptr;
    _useProvisioning = false;
    _apNamePrefix = "ESP-IoT-Setup";
    _apPassword = "";
    _portalTimeoutSec = 180;
    _instance = this;
    _remoteControlEnabled = false;
    _mqttHost = serverIP ? String(serverIP) : String("127.0.0.1");
    _mqttPort = 1883;
    _lastMqttRetry = 0;
    _mqttBackoffMs = MIN_BACKOFF_MS;
    _controlMappingCount = 0;

#ifdef ESP32
    _chipType = "ESP32";
#else
    _chipType = "ESP8266";
#endif
}

ESP_IoT_Manager::ESP_IoT_Manager(const char* serverIP, int serverPort)
    : ESP_IoT_Manager(nullptr, nullptr, serverIP, serverPort) {}

void ESP_IoT_Manager::setApiTokens(const char* ingestToken, const char* adminToken) {
    _ingestToken = ingestToken ? String(ingestToken) : String("");
    _adminToken = adminToken ? String(adminToken) : String("");
}

void ESP_IoT_Manager::setMqttCredentials(const char* username, const char* password) {
    _mqttUser = username ? String(username) : String("");
    _mqttPass = password ? String(password) : String("");
}

void ESP_IoT_Manager::setUseHttps(bool useHttps) {
    _useHttps = useHttps;
}

bool ESP_IoT_Manager::begin(const char* deviceVersion) {
    Serial.begin(115200);
    delay(500);

    _deviceVersion = deviceVersion;
    Serial.println("\n=== ESP-IoT Manager Starting ===");
    Serial.printf("Version: %s | Chip: %s\n", _deviceVersion.c_str(), _chipType.c_str());

    if (!connectWiFi()) {
        return false;
    }

    _macAddress = WiFi.macAddress();
    Serial.printf("MAC: %s | IP: %s\n", _macAddress.c_str(), WiFi.localIP().toString().c_str());

#ifdef ESP32
    // 開機連網成功後標記目前 OTA partition 為有效，避免 Bootloader 回滾
    esp_ota_mark_app_valid_cancel_rollback();
#endif

    if (!reportStatus()) {
        Serial.println("[WARNING] Failed to report initial status");
    }

    _mqttClient.setServer(_mqttHost.c_str(), _mqttPort);
    _mqttClient.setCallback([](char* topic, byte* payload, unsigned int length) {
        if (_instance) {
            _instance->handleMqttMessage(topic, payload, length);
        }
    });

    Serial.println("=== Initialization Complete ===\n");
    return true;
}

void ESP_IoT_Manager::loop() {
#ifdef ESP32
    esp_task_wdt_reset();
#else
    ESP.wdtFeed();
#endif

    // Wi-Fi 指數退避重連（非阻塞）
    if (WiFi.status() != WL_CONNECTED) {
        if (millis() - _lastWiFiRetry >= _wifiBackoffMs) {
            _lastWiFiRetry = millis();
            Serial.printf("[WiFi] Disconnected, retrying (backoff=%lu ms)...\n", _wifiBackoffMs);
            WiFi.reconnect();
            _wifiBackoffMs = min(_wifiBackoffMs * 2, MAX_BACKOFF_MS);
        }
        return;
    }
    _wifiBackoffMs = MIN_BACKOFF_MS;

    if (_remoteControlEnabled) {
        ensureMqttConnection();
        _mqttClient.loop();
    }

    if (millis() - _lastHeartbeat >= _heartbeatInterval) {
        reportStatus();
        _lastHeartbeat = millis();
    }
}

void ESP_IoT_Manager::enableProvisioning(
    bool enable,
    const char* apNamePrefix,
    const char* apPassword,
    uint16_t portalTimeoutSec
) {
    _useProvisioning = enable;
    _apNamePrefix = apNamePrefix ? apNamePrefix : "ESP-IoT-Setup";
    _apPassword = apPassword ? apPassword : "";
    _portalTimeoutSec = portalTimeoutSec;
}

void ESP_IoT_Manager::setWiFiCredentials(const char* ssid, const char* password) {
    _ssid = ssid;
    _password = password;
}

void ESP_IoT_Manager::clearWiFiCredentials() {
    WiFiManager wm;
    wm.resetSettings();
    Serial.println("[WiFi] Cleared saved WiFi settings");
}

bool ESP_IoT_Manager::connectWiFi() {
    WiFi.mode(WIFI_STA);

    if (_useProvisioning) {
        WiFiManager wm;
        wm.setConfigPortalTimeout(_portalTimeoutSec);

        String apName = _apNamePrefix;
        String mac = WiFi.macAddress();
        mac.replace(":", "");
        if (mac.length() >= 4) {
            apName += "-" + mac.substring(mac.length() - 4);
        }

        Serial.printf("[WiFi] Starting provisioning portal: %s\n", apName.c_str());
        bool connected = (_apPassword.length() >= 8)
            ? wm.autoConnect(apName.c_str(), _apPassword.c_str())
            : wm.autoConnect(apName.c_str());

        if (connected && WiFi.status() == WL_CONNECTED) {
            Serial.println("[WiFi] Provisioning success");
            return true;
        }
        Serial.println("[WiFi] Provisioning timeout or failed");
        return false;
    }

    if (_ssid == nullptr || _ssid[0] == '\0') {
        Serial.println("[WiFi] SSID is empty and provisioning is disabled");
        return false;
    }

    Serial.printf("Connecting to %s...", _ssid);
    WiFi.begin(_ssid, _password);

    int attempts = 0;
    while (WiFi.status() != WL_CONNECTED && attempts < 30) {
        delay(500);
        Serial.print(".");
        attempts++;
    }

    if (WiFi.status() == WL_CONNECTED) {
        Serial.println(" Connected!");
        return true;
    }
    Serial.println(" Failed!");
    return false;
}

bool ESP_IoT_Manager::reportStatus() {
    if (WiFi.status() != WL_CONNECTED) {
        return false;
    }

    StaticJsonDocument<256> doc;
    doc["mac"] = _macAddress;
    doc["ip"] = WiFi.localIP().toString();
    doc["version"] = _deviceVersion;
    doc["chip_type"] = _chipType;

    String payload;
    serializeJson(doc, payload);

    int httpCode = 0;
    String response;
    bool success = httpPostJson("/api/update_status", payload, &httpCode, &response, false);

    if (!success) {
        Serial.printf("[HTTP] Status report failed (Code: %d)\n", httpCode);
        return false;
    }

    Serial.printf("[HTTP] Status reported (Code: %d)\n", httpCode);

    // 解析回應檢查是否有強制或新版 OTA 更新
    if (response.length() > 0) {
        StaticJsonDocument<512> respDoc;
        if (deserializeJson(respDoc, response) == DeserializationError::Ok) {
            JsonObject fw = respDoc["firmware"];
            if (!fw.isNull() && fw["update_available"] == true) {
                String url = fw["url"] | "";
                size_t expectedSize = fw["file_size"] | 0;
                if (url.length() > 0) {
                    Serial.printf("[OTA] Update available: v%s (%s)\n", (const char*)(fw["version"] | "?"), url.c_str());
                    performOTA(url, expectedSize);
                }
            }
        }
    }
    return true;
}

bool ESP_IoT_Manager::sendData(const char* pin, float value) {
    char buf[32];
    snprintf(buf, sizeof(buf), "%.2f", value);
    return sendData(pin, buf);
}

bool ESP_IoT_Manager::sendData(const char* pin, int value) {
    char buf[24];
    snprintf(buf, sizeof(buf), "%d", value);
    return sendData(pin, buf);
}

bool ESP_IoT_Manager::sendData(const char* pin, const char* value) {
    const char* pins[1] = { pin };
    const char* values[1] = { value };
    return sendMultiple(pins, values, 1);
}

bool ESP_IoT_Manager::sendMultiple(const char* pins[], const char* values[], int count) {
    if (WiFi.status() != WL_CONNECTED || count <= 0) {
        return false;
    }

    StaticJsonDocument<512> doc;
    for (int i = 0; i < count; i++) {
        if (pins[i] && values[i]) {
            doc[pins[i]] = values[i];
        }
    }
    String payload;
    serializeJson(doc, payload);

    String path = "/blynk/" + _macAddress + "/update";
    int httpCode = 0;
    bool ok = httpPostJson(path, payload, &httpCode, nullptr, false);
    if (!ok) {
        Serial.printf("[DATA] Batch update failed (Code: %d)\n", httpCode);
    }
    return ok;
}

bool ESP_IoT_Manager::registerDatastream(
    const char* pin,
    const char* name,
    float minValue,
    float maxValue,
    const char* unit,
    const char* dataType
) {
    if (WiFi.status() != WL_CONNECTED) {
        return false;
    }

    StaticJsonDocument<320> doc;
    doc["device_mac"] = _macAddress;
    doc["pin"] = pin;
    doc["name"] = name;
    doc["data_type"] = dataType;
    doc["min"] = minValue;
    doc["max"] = maxValue;
    doc["unit"] = unit;

    String payload;
    serializeJson(doc, payload);

    int httpCode = 0;
    return httpPostJson("/blynk/admin/datastream", payload, &httpCode, nullptr, true);
}

void ESP_IoT_Manager::onControlMessage(void (*callback)(String pin, String value)) {
    _controlCallback = callback;
}

void ESP_IoT_Manager::onSystemCommand(void (*callback)(String action, String payload)) {
    _systemCallback = callback;
}

void ESP_IoT_Manager::enableRemoteControl(bool enable, const char* mqttHost, uint16_t mqttPort) {
    _remoteControlEnabled = enable;
    if (mqttHost != nullptr && mqttHost[0] != '\0') {
        _mqttHost = mqttHost;
    }
    if (mqttPort > 0) {
        _mqttPort = mqttPort;
    }
    _mqttClient.setServer(_mqttHost.c_str(), _mqttPort);
}

void ESP_IoT_Manager::setMqttServer(const char* mqttHost, uint16_t mqttPort) {
    if (mqttHost != nullptr && mqttHost[0] != '\0') {
        _mqttHost = mqttHost;
    }
    if (mqttPort > 0) {
        _mqttPort = mqttPort;
    }
    _mqttClient.setServer(_mqttHost.c_str(), _mqttPort);
}

void ESP_IoT_Manager::mapControlPin(const char* virtualPin, uint8_t gpio, uint8_t mode, int minValue, int maxValue) {
    if (virtualPin == nullptr || virtualPin[0] == '\0') {
        return;
    }
    for (int i = 0; i < _controlMappingCount; i++) {
        if (_controlMappings[i].virtualPin.equalsIgnoreCase(virtualPin)) {
            _controlMappings[i].gpio = gpio;
            _controlMappings[i].mode = mode;
            _controlMappings[i].minValue = minValue;
            _controlMappings[i].maxValue = maxValue;
            pinMode(gpio, OUTPUT);
            return;
        }
    }
    if (_controlMappingCount >= MAX_CONTROL_MAPPINGS) {
        return;
    }
    _controlMappings[_controlMappingCount].virtualPin = virtualPin;
    _controlMappings[_controlMappingCount].gpio = gpio;
    _controlMappings[_controlMappingCount].mode = mode;
    _controlMappings[_controlMappingCount].minValue = minValue;
    _controlMappings[_controlMappingCount].maxValue = maxValue;
    _controlMappingCount++;
    pinMode(gpio, OUTPUT);
}

void ESP_IoT_Manager::clearControlPinMappings() {
    _controlMappingCount = 0;
}

void ESP_IoT_Manager::checkOTA() {
    String path = "/api/firmware/check?chip_type=" + _chipType + "&version=" + _deviceVersion;
    int httpCode = 0;
    String response;
    if (!httpGet(path, &httpCode, &response, false)) {
        Serial.printf("[OTA] Firmware check failed (Code: %d)\n", httpCode);
        return;
    }

    StaticJsonDocument<512> doc;
    if (deserializeJson(doc, response) != DeserializationError::Ok) {
        Serial.println("[OTA] Invalid firmware check response");
        return;
    }

    if (doc["update_available"] != true) {
        Serial.println("[OTA] No updates available");
        return;
    }

    String url = doc["url"] | "";
    size_t expectedSize = doc["file_size"] | 0;
    if (url.length() > 0) {
        performOTA(url, expectedSize);
    }
}

bool ESP_IoT_Manager::performOTA(const String& path, size_t expectedSize) {
    HTTPClient http;
    String url = buildUrl(path);
    Serial.printf("[OTA] Downloading %s\n", url.c_str());

#ifdef ESP32
    http.begin(url);
#else
    WiFiClient client;
    http.begin(client, url);
#endif
    http.setTimeout(15000);
    if (_ingestToken.length() > 0) {
        http.addHeader("X-API-Token", _ingestToken);
    }

    int httpCode = http.GET();
    if (httpCode != 200) {
        Serial.printf("[OTA] Download failed (HTTP %d)\n", httpCode);
        http.end();
        return false;
    }

    int contentLength = http.getSize();
    if (contentLength <= 0 || (expectedSize > 0 && (size_t)contentLength != expectedSize)) {
        Serial.printf("[OTA] Size mismatch: got=%d expected=%u\n", contentLength, (unsigned int)expectedSize);
        http.end();
        return false;
    }

    if (!Update.begin((size_t)contentLength)) {
        Serial.println("[OTA] Not enough flash space for update");
        http.end();
        return false;
    }

    WiFiClient* stream = http.getStreamPtr();
    size_t written = Update.writeStream(*stream);
    http.end();

    if (written != (size_t)contentLength) {
        Serial.printf("[OTA] Incomplete write: %u / %d bytes, aborting\n", (unsigned int)written, contentLength);
        Update.end(false);
        return false;
    }

    if (!Update.end(true) || !Update.isFinished()) {
        Serial.println("[OTA] Update verification failed, aborting");
        return false;
    }

    Serial.println("[OTA] Update complete! Rebooting...");
    delay(300);
    ESP.restart();
    return true;
}

void ESP_IoT_Manager::ensureMqttConnection() {
    if (!_remoteControlEnabled || _mqttClient.connected()) {
        return;
    }

    if (millis() - _lastMqttRetry < _mqttBackoffMs) {
        return;
    }
    _lastMqttRetry = millis();

    String clientId = "esp-iot-" + _macAddress;
    clientId.replace(":", "");

    Serial.printf("[MQTT] Connecting to %s:%d (backoff=%lu ms)...\n", _mqttHost.c_str(), _mqttPort, _mqttBackoffMs);
    bool ok = false;
    if (_mqttUser.length() > 0) {
        ok = _mqttClient.connect(clientId.c_str(), _mqttUser.c_str(), _mqttPass.c_str());
    } else {
        ok = _mqttClient.connect(clientId.c_str());
    }

    if (!ok) {
        Serial.printf("[MQTT] Connect failed rc=%d\n", _mqttClient.state());
        _mqttBackoffMs = min(_mqttBackoffMs * 2, MAX_BACKOFF_MS);
        return;
    }

    _mqttBackoffMs = MIN_BACKOFF_MS;
    String controlTopic = "devices/" + _macAddress + "/control/+";
    if (_mqttClient.subscribe(controlTopic.c_str(), 1)) {
        Serial.printf("[MQTT] Subscribed %s\n", controlTopic.c_str());
        publishControlAck("connected", "remote control online");
    }
}

void ESP_IoT_Manager::handleMqttMessage(char* topic, byte* payload, unsigned int length) {
    String topicStr = topic ? String(topic) : String();
    String payloadStr;
    payloadStr.reserve(length + 1);
    for (unsigned int i = 0; i < length; i++) {
        payloadStr += (char)payload[i];
    }
    handleControlTopic(topicStr, payloadStr);
}

void ESP_IoT_Manager::handleControlTopic(const String& topic, const String& payload) {
    String prefix = "devices/" + _macAddress + "/control/";
    if (!topic.startsWith(prefix)) {
        return;
    }

    String controlPin = topic.substring(prefix.length());
    Serial.printf("[CTRL] %s = %s\n", controlPin.c_str(), payload.c_str());

    if (controlPin.equalsIgnoreCase("system")) {
        StaticJsonDocument<256> doc;
        if (deserializeJson(doc, payload) != DeserializationError::Ok) {
            publishControlAck("error", "invalid system payload");
            return;
        }
        String action = doc["action"] | "";
        String cmdId = doc["command_id"] | "";
        if (action.length() == 0) {
            publishControlAck("error", "system action missing", cmdId);
            return;
        }

        if (action.equalsIgnoreCase("reboot")) {
            // 無論是否註冊 callback，重啟前皆先送出 ACK 並 flush
            publishControlAck("reboot", "restarting", cmdId);
            _mqttClient.loop();
            delay(150);
        }

        if (_systemCallback) {
            _systemCallback(action, payload);
        } else if (action.equalsIgnoreCase("reboot")) {
#ifdef ESP32
            ESP.restart();
#else
            ESP.reset();
#endif
        }
        return;
    }

    // 支援新版 JSON 格式 {"value":"...", "command_id":"..."} 並向下相容純字串
    String actualValue = payload;
    String cmdId = "";
    if (payload.startsWith("{")) {
        StaticJsonDocument<256> doc;
        if (deserializeJson(doc, payload) == DeserializationError::Ok && doc.containsKey("value")) {
            actualValue = doc["value"].as<String>();
            cmdId = doc["command_id"] | "";
        }
    }

    bool mapped = applyMappedControl(controlPin, actualValue);
    if (_controlCallback) {
        _controlCallback(controlPin, actualValue);
    }

    if (mapped || _controlCallback != nullptr) {
        publishControlAck("ok", controlPin + "=" + actualValue, cmdId);
    } else {
        publishControlAck("warn", "unhandled control pin " + controlPin, cmdId);
    }
}

bool ESP_IoT_Manager::applyMappedControl(const String& pin, const String& value) {
    for (int i = 0; i < _controlMappingCount; i++) {
        if (!_controlMappings[i].virtualPin.equalsIgnoreCase(pin)) {
            continue;
        }

        int gpio = _controlMappings[i].gpio;
        uint8_t mode = _controlMappings[i].mode;
        int numeric = value.toInt();

        if (mode == OUTPUT_PWM) {
            int minV = _controlMappings[i].minValue;
            int maxV = _controlMappings[i].maxValue;
            int pwm = constrain(numeric, minV, maxV);
#ifdef ESP32
            int duty = (minV == maxV) ? 0 : map(pwm, minV, maxV, 0, 255);
            analogWrite(gpio, duty);
#else
            analogWrite(gpio, pwm);
#endif
        } else {
            bool isOn = (numeric > 0) || value.equalsIgnoreCase("ON") || value.equalsIgnoreCase("HIGH") || value.equalsIgnoreCase("true");
            digitalWrite(gpio, isOn ? HIGH : LOW);
        }
        return true;
    }
    return false;
}

void ESP_IoT_Manager::publishControlAck(const String& event, const String& message, const String& commandId) {
    if (!_mqttClient.connected()) {
        return;
    }

    String topic = "devices/" + _macAddress + "/status";
    StaticJsonDocument<256> doc;
    doc["event"] = event;
    doc["message"] = message;
    if (commandId.length() > 0) {
        doc["command_id"] = commandId;
    }
    doc["ip"] = WiFi.localIP().toString();
    doc["version"] = _deviceVersion;
    doc["online"] = true;

    String payload;
    serializeJson(doc, payload);
    _mqttClient.publish(topic.c_str(), payload.c_str(), false);
}

String ESP_IoT_Manager::buildUrl(const String& path) {
    String scheme = _useHttps ? "https://" : "http://";
    return scheme + String(_serverIP) + ":" + String(_serverPort) + path;
}

bool ESP_IoT_Manager::httpGet(const String& path, int* code, String* response, bool useAdminToken) {
    HTTPClient http;
    String url = buildUrl(path);

#ifdef ESP32
    http.begin(url);
#else
    WiFiClient client;
    http.begin(client, url);
#endif

    http.setTimeout(5000);
    const String& token = (useAdminToken && _adminToken.length() > 0) ? _adminToken : _ingestToken;
    if (token.length() > 0) {
        http.addHeader("X-API-Token", token);
    }

    int httpCode = http.GET();
    if (response != nullptr && httpCode > 0) {
        *response = http.getString();
    }
    if (code != nullptr) {
        *code = httpCode;
    }

    http.end();
    return httpCode >= 200 && httpCode < 300;
}

bool ESP_IoT_Manager::httpPostJson(const String& path, const String& body, int* code, String* response, bool useAdminToken) {
    HTTPClient http;
    String url = buildUrl(path);

#ifdef ESP32
    http.begin(url);
#else
    WiFiClient client;
    http.begin(client, url);
#endif

    http.setTimeout(5000);
    http.addHeader("Content-Type", "application/json");
    const String& token = (useAdminToken && _adminToken.length() > 0) ? _adminToken : _ingestToken;
    if (token.length() > 0) {
        http.addHeader("X-API-Token", token);
    }

    int httpCode = http.POST(body);
    if (response != nullptr && httpCode > 0) {
        *response = http.getString();
    }
    if (code != nullptr) {
        *code = httpCode;
    }

    http.end();
    return httpCode >= 200 && httpCode < 300;
}

bool ESP_IoT_Manager::isConnected() {
    return WiFi.status() == WL_CONNECTED;
}

bool ESP_IoT_Manager::isRemoteControlEnabled() {
    return _remoteControlEnabled;
}

String ESP_IoT_Manager::getMacAddress() {
    return _macAddress;
}

String ESP_IoT_Manager::getLocalIP() {
    return WiFi.localIP().toString();
}
