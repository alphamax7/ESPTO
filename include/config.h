#pragma once
#include <cstddef>
#include <cstdint>

// WiFi Configuration
constexpr const char *WIFI_SSID = "M31";
constexpr const char *WIFI_PASSWORD = "00000000";
constexpr const char *MDNS_HOSTNAME = "esp32-terminal";

// Terminal & Network Configuration
constexpr uint16_t TELNET_PORT = 23;
constexpr uint8_t MAX_SRV_CLIENTS = 2;
constexpr uint32_t SERIAL_BAUD = 115200;
constexpr size_t BUFFER_SIZE = 128;       // chunk size per forwarding pass
constexpr size_t SERIAL_RX_BUFFER = 2048; // UART RX ring buffer (default 256)
constexpr int8_t STATUS_LED_PIN = 2;      // Built-in blue LED on classic ESP32

// OTA updates
// Use a real password: anyone on your network can otherwise flash the device.
constexpr const char *OTA_PASSWORD =
    "change-me-ota"; // "" disables auth (not recommended)
constexpr uint16_t OTA_PORT = 3232;

// WiFi reconnect backoff
constexpr uint32_t WIFI_RETRY_MIN_MS = 5000;
constexpr uint32_t WIFI_RETRY_MAX_MS = 60000;

// Debug logging
// DEBUG_TO_USB 1: log on UART0 (visible in `pio device monitor`), but logs are
//                 also forwarded to telnet clients. Development only.
// DEBUG_TO_USB 0: log on Serial1 / DEBUG_TX_PIN (needs a USB-serial adapter).
#define DEBUG_TO_USB 1
// Serial (UART0) is the bridge, so logs must NOT go there. Logs go to Serial1
// on this TX pin. Set to -1 to disable logging.
// NOTE: this one must stay a #define (not constexpr) because main.cpp tests it
// with the preprocessor (#if DEBUG_TX_PIN >= 0).
#define DEBUG_TX_PIN 17
constexpr uint32_t DEBUG_BAUD = 115200;