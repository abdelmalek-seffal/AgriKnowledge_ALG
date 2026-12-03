/*
  AgriVision AI ESP32 sensor node
  Optional DHT22 on GPIO 4; soil moisture analog on GPIO 34.
  Set WiFi credentials and PC server IP before upload.
*/
#include <WiFi.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>
#include "DHT.h"

#define DHT_PIN 4
#define DHT_TYPE DHT22
#define SOIL_PIN 34
#define LIGHT_PIN 35
#define DEVICE_ID "esp32-agri-node-01"

const char* WIFI_SSID = "YOUR_WIFI_NAME";
const char* WIFI_PASS = "YOUR_WIFI_PASSWORD";
const char* API_URL = "http://192.168.1.100:8000/api/telemetry"; // Change to PC LAN IP
DHT dht(DHT_PIN, DHT_TYPE);
unsigned long lastSend = 0;

void connectWiFi() {
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  Serial.print("Connecting");
  unsigned long start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < 20000) {
    delay(500); Serial.print(".");
  }
  Serial.println(WiFi.status() == WL_CONNECTED ? "\nWiFi connected" : "\nWiFi timeout");
  if (WiFi.status() == WL_CONNECTED) Serial.println(WiFi.localIP());
}
void setup() {
  Serial.begin(115200);
  dht.begin();
  analogReadResolution(12);
  connectWiFi();
}
void loop() {
  if (WiFi.status() != WL_CONNECTED) connectWiFi();
  if (millis() - lastSend >= 10000) {
    lastSend = millis();
    float temp = dht.readTemperature();
    float humidity = dht.readHumidity();
    int soilRaw = analogRead(SOIL_PIN);
    int lightRaw = analogRead(LIGHT_PIN);
    // Calibrate these endpoints for your exact sensor.
    float soilPct = constrain(map(soilRaw, 3500, 1200, 0, 100), 0, 100);
    StaticJsonDocument<256> doc;
    doc["device_id"] = DEVICE_ID;
    if (!isnan(temp)) doc["temperature"] = temp;
    if (!isnan(humidity)) doc["humidity"] = humidity;
    doc["soil_moisture"] = soilPct;
    doc["light_level"] = lightRaw;
    String body; serializeJson(doc, body);
    if (WiFi.status() == WL_CONNECTED) {
      HTTPClient http;
      http.begin(API_URL);
      http.addHeader("Content-Type", "application/json");
      int code = http.POST(body);
      Serial.printf("POST %d: %s\n", code, body.c_str());
      http.end();
    }
  }
  delay(100);
}
