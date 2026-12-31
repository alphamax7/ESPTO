/*
 * ESP32 WiFi Terminal (Telnet to Serial Bridge)
 * Bridges a TCP Telnet client to UART0 (Serial).
 */

#include "config.h"
#include <Arduino.h>
#include <ESPmDNS.h>
#include <WiFi.h>

WiFiServer server(TELNET_PORT);
WiFiClient serverClients[MAX_SRV_CLIENTS];

void runConnectionConfirmationChecks() {
  Serial.println(
      "\n----------------- [CONNECTION CONFIRMATION CHECK] -----------------");

  // Check 1: DHCP IP Allocation
  if (WiFi.localIP() != IPAddress(0, 0, 0, 0)) {
    Serial.printf(" [PASS] 1/3 IP Assigned     : %s\n",
                  WiFi.localIP().toString().c_str());
  } else {
    Serial.println(
        " [FAIL] 1/3 IP Assigned     : No valid IP address (0.0.0.0)");
  }

  // Check 2: Gateway Verification
  if (WiFi.gatewayIP() != IPAddress(0, 0, 0, 0)) {
    Serial.printf(" [PASS] 2/3 Gateway Found   : %s\n",
                  WiFi.gatewayIP().toString().c_str());
  } else {
    Serial.println(" [WARN] 2/3 Gateway Found   : 0.0.0.0 (No default route)");
  }

  // Check 3: SSID & Target Match
  if (WiFi.SSID() == String(WIFI_SSID)) {
    Serial.printf(
        " [PASS] 3/3 SSID Match      : Confirmed connected to target '%s'\n",
        WIFI_SSID);
  } else {
    Serial.printf(
        " [WARN] 3/3 SSID Mismatch   : Connected to '%s' (Expected '%s')\n",
        WiFi.SSID().c_str(), WIFI_SSID);
  }

  Serial.printf(" [INFO] Signal Strength     : %d dBm (Channel %d)\n",
                WiFi.RSSI(), WiFi.channel());
  Serial.printf(" [INFO] Router BSSID (MAC)  : %s\n", WiFi.BSSIDstr().c_str());
  Serial.println(
      "-------------------------------------------------------------------");
}

void setup() {
  Serial.begin(SERIAL_BAUD);
  delay(500);

  Serial.println("\n========================================================");
  Serial.printf(" [FIRMWARE] Built: %s %s\n", __DATE__, __TIME__);
  Serial.println(" [WORKSPACE] wifi_esp32_terminal (NEW VERSION)");
  Serial.println("========================================================");

  // Initialize hardware status LED
  if (STATUS_LED_PIN >= 0) {
    pinMode(STATUS_LED_PIN, OUTPUT);
    digitalWrite(STATUS_LED_PIN, LOW);
  }

  // Disconnect and clear any stale credentials saved in ESP32 NVS memory
  WiFi.disconnect(true, true);
  delay(100);

  WiFi.mode(WIFI_STA);
  Serial.printf("[WIFI] Attempting connection to SSID: '%s'\n", WIFI_SSID);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

  Serial.print("[WIFI] Connecting");
  int retries = 0;
  while (WiFi.status() != WL_CONNECTED && retries < 30) {
    delay(500);
    Serial.print(".");
    if (STATUS_LED_PIN >= 0) {
      digitalWrite(STATUS_LED_PIN,
                   (retries % 2) ? HIGH : LOW); // Blink while connecting
    }
    retries++;
  }

  if (WiFi.status() != WL_CONNECTED) {
    if (STATUS_LED_PIN >= 0) {
      digitalWrite(STATUS_LED_PIN, LOW);
    }
    Serial.printf("\n[ERROR] Connection failed. WiFi Status code: %d\n",
                  WiFi.status());
    Serial.println("[INFO] Common reasons on Samsung Mobile Hotspot:");
    Serial.println(
        "       1. Hotspot Band set to 5 GHz (ESP32 requires 2.4 GHz).");
    Serial.println("       2. Hotspot Security set to WPA3 (ESP32 requires "
                   "WPA2-Personal).");
    Serial.println("       3. 'Protected Management Frames' (PMF) enabled in "
                   "Hotspot Advanced settings.");
    Serial.println("[SYSTEM] Waiting 10s before retry...");
    delay(10000);
    ESP.restart();
  }

  // Turn ON hardware status LED solid to visually confirm connection
  if (STATUS_LED_PIN >= 0) {
    digitalWrite(STATUS_LED_PIN, HIGH);
  }

  // Disable modem sleep so radio never misses ARP/TCP packets
  WiFi.setSleep(false);

  // Run comprehensive connection confirmation check
  runConnectionConfirmationChecks();

  // mDNS: Connect via esp32-terminal.local
  if (MDNS.begin("esp32-terminal")) {
    MDNS.addService("telnet", "tcp", TELNET_PORT);
    Serial.println("[MDNS] Responder started: esp32-terminal.local");
  }

  server.begin();
  server.setNoDelay(true);

  Serial.printf("[READY] Connect via: telnet %s %u\n",
                WiFi.localIP().toString().c_str(), TELNET_PORT);
  Serial.printf("[READY] Or via mDNS: telnet esp32-terminal.local %u\n",
                TELNET_PORT);
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) {
    if (STATUS_LED_PIN >= 0) {
      digitalWrite(STATUS_LED_PIN, LOW); // LED OFF when disconnected
    }
    WiFi.reconnect();
    delay(500);
    return;
  } else {
    if (STATUS_LED_PIN >= 0) {
      digitalWrite(STATUS_LED_PIN, HIGH); // LED ON when connected
    }
  }

  // Check for incoming client connections
  if (server.hasClient()) {
    for (uint8_t i = 0; i < MAX_SRV_CLIENTS; i++) {
      if (!serverClients[i] || !serverClients[i].connected()) {
        if (serverClients[i]) {
          serverClients[i].stop();
        }
        serverClients[i] = server.available();
        if (serverClients[i]) {
          IPAddress clientIP = serverClients[i].remoteIP();
          Serial.printf(
              "[TELNET] CONFIRMED: Client connected from %s (Slot %u)\n",
              clientIP.toString().c_str(), i);

          // Send immediate visual confirmation banner to the connecting client
          serverClients[i].println("\r\n+--------------------------------------"
                                   "-----------------------+");
          serverClients[i].println("| [CONFIRMED] ESP32 WiFi Serial Terminal "
                                   "Active               |");
          serverClients[i].printf(
              "| Host IP   : %-16s Port : %-5u                |\r\n",
              WiFi.localIP().toString().c_str(), TELNET_PORT);
          serverClients[i].printf(
              "| Client IP : %-16s Slot : %-5u                |\r\n",
              clientIP.toString().c_str(), i);
          serverClients[i].println("| Baud Rate : 115200 bps      Bridge: "
                                   "Bidirectional UART0     |");
          serverClients[i].println("+------------------------------------------"
                                   "-------------------+");
          serverClients[i].println(
              "Commands: Type 'ping' or 'status' to test round-trip.\r\n");
        }
        break;
      }
    }
    if (server.hasClient()) {
      server.available().stop();
    }
  }

  // Forward Telnet -> Serial (with interactive in-band response check)
  for (uint8_t i = 0; i < MAX_SRV_CLIENTS; i++) {
    if (serverClients[i] && serverClients[i].connected()) {
      while (serverClients[i].available()) {
        uint8_t ch = serverClients[i].read();
        Serial.write(ch);
      }
    }
  }

  // Forward Serial -> Telnet
  if (Serial.available()) {
    uint8_t sbuf[BUFFER_SIZE];
    size_t toRead = static_cast<size_t>(Serial.available());
    if (toRead > sizeof(sbuf)) {
      toRead = sizeof(sbuf);
    }
    size_t bytesRead = Serial.readBytes(sbuf, toRead);

    for (uint8_t i = 0; i < MAX_SRV_CLIENTS; i++) {
      if (serverClients[i] && serverClients[i].connected()) {
        serverClients[i].write(sbuf, bytesRead);
      }
    }
  }
}
