/*
 * ESP32 WiFi Terminal (Telnet <-> UART0 bridge)
 *
 * - Serial (UART0) is used ONLY for the bridged data.
 * - Debug logs go to Serial1 (see DEBUG_TX_PIN in config.h).
 * - Telnet IAC negotiation is stripped from the data going to UART.
 * - WiFi (re)connection is event driven and non-blocking, with backoff.
 */

#include "config.h"
#include <Arduino.h>
#include <ArduinoOTA.h>
#include <ESPmDNS.h>
#include <WiFi.h>
#include <lwip/sockets.h>

// ---------------------------------------------------------------------------
// Logging (never touches the bridged UART)
// ---------------------------------------------------------------------------
#if DEBUG_TO_USB
// Logs share UART0 with the bridge: they show in `pio device monitor` but are
// ALSO forwarded to telnet clients. Development use only.
#define LOG(...) Serial.printf(__VA_ARGS__)
#elif DEBUG_TX_PIN >= 0
#define LOG(...) Serial1.printf(__VA_ARGS__)
#else
#define LOG(...)                                                               \
  do {                                                                         \
  } while (0)
#endif

// ---------------------------------------------------------------------------
// Compatibility: accept() replaces available() in arduino-esp32 3.x
// ---------------------------------------------------------------------------
#if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
#define SERVER_ACCEPT() server.accept()
#else
#define SERVER_ACCEPT() server.available()
#endif

// ---------------------------------------------------------------------------
// Telnet constants
// ---------------------------------------------------------------------------
static const uint8_t T_IAC = 255, T_DONT = 254, T_DO = 253, T_WONT = 252,
                     T_WILL = 251, T_SB = 250, T_SE = 240;
static const uint8_t O_ECHO = 1, O_SGA = 3, O_LINEMODE = 34;

enum TelnetState : uint8_t { ST_DATA, ST_IAC, ST_OPT, ST_SB, ST_SB_IAC };

struct TelnetClient {
  WiFiClient sock;
  TelnetState state = ST_DATA;
  bool lastCR = false;
};

// ---------------------------------------------------------------------------
// Globals
// ---------------------------------------------------------------------------
static const char *const kSsid = WIFI_SSID;
static const char *const kPassword = WIFI_PASSWORD;

WiFiServer server(TELNET_PORT);
TelnetClient clients[MAX_SRV_CLIENTS];

static volatile bool evGotIp = false;
static volatile bool evLost = false;
static bool wifiUp = false;
static bool serverStarted = false;
static bool otaStarted = false;
static bool otaBusy = false; // true while an OTA upload is in progress
static uint32_t lastAttemptMs = 0;
static uint32_t retryDelayMs = WIFI_RETRY_MIN_MS;
static uint8_t retryCount = 0;

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------
static void setLed(bool on) {
  if (STATUS_LED_PIN >= 0)
    digitalWrite(STATUS_LED_PIN, on ? HIGH : LOW);
}

static void updateLed() {
  if (STATUS_LED_PIN < 0)
    return;
  if (otaBusy) {
    setLed((millis() / 60) % 2); // fast blink while flashing
  } else if (wifiUp) {
    setLed(true);
  } else {
    setLed((millis() / 250) % 2); // non-blocking blink while disconnected
  }
}

static void dropClient(TelnetClient &c) {
  if (c.sock)
    c.sock.stop();
  c.state = ST_DATA;
  c.lastCR = false;
}

static void dropAllClients() {
  for (auto &c : clients)
    dropClient(c);
}

// Runs in the WiFi event task: only set flags here.
static void onWifiEvent(arduino_event_id_t event) {
  if (event == ARDUINO_EVENT_WIFI_STA_GOT_IP)
    evGotIp = true;
  else if (event == ARDUINO_EVENT_WIFI_STA_DISCONNECTED)
    evLost = true;
}

static void runConnectionChecks() {
  LOG("\n------------- [CONNECTION CONFIRMATION CHECK] -------------\n");

  IPAddress zero(0, 0, 0, 0);
  if (WiFi.localIP() != zero)
    LOG(" [PASS] 1/3 IP Assigned   : %s\n", WiFi.localIP().toString().c_str());
  else
    LOG(" [FAIL] 1/3 IP Assigned   : 0.0.0.0\n");

  if (WiFi.gatewayIP() != zero)
    LOG(" [PASS] 2/3 Gateway Found : %s\n",
        WiFi.gatewayIP().toString().c_str());
  else
    LOG(" [WARN] 2/3 Gateway Found : 0.0.0.0 (no default route)\n");

  String ssid = WiFi.SSID();
  if (ssid == kSsid)
    LOG(" [PASS] 3/3 SSID Match    : '%s'\n", kSsid);
  else
    LOG(" [WARN] 3/3 SSID Mismatch : '%s' (expected '%s')\n", ssid.c_str(),
        kSsid);

  LOG(" [INFO] Signal : %d dBm (channel %d)\n", (int)WiFi.RSSI(),
      (int)WiFi.channel());
  LOG(" [INFO] BSSID  : %s\n", WiFi.BSSIDstr().c_str());
  LOG("-----------------------------------------------------------\n");
}

static void startOta() {
  if (otaStarted)
    ArduinoOTA.end(); // re-arm cleanly after a WiFi reconnect

  ArduinoOTA.setPort(OTA_PORT);
  ArduinoOTA.setHostname(MDNS_HOSTNAME);
  ArduinoOTA.setMdnsEnabled(false); // we manage mDNS ourselves (see onWifiUp)
  if (OTA_PASSWORD[0] != '\0')
    ArduinoOTA.setPassword(OTA_PASSWORD);

  ArduinoOTA.onStart([]() {
    otaBusy = true;
    dropAllClients(); // stop bridging while flashing
    LOG("[OTA] Start (%s)\n",
        ArduinoOTA.getCommand() == U_FLASH ? "firmware" : "filesystem");
  });
  ArduinoOTA.onEnd([]() {
    LOG("[OTA] Done, rebooting\n");
    otaBusy = false;
  });
  ArduinoOTA.onProgress([](unsigned int done, unsigned int total) {
    static uint8_t lastPct = 255;
    uint8_t pct = total ? (done * 100UL) / total : 0;
    if (pct / 10 != lastPct / 10) {
      LOG("[OTA] %u%%\n", pct);
      lastPct = pct;
    }
  });
  ArduinoOTA.onError([](ota_error_t err) {
    LOG("[OTA] Error %u\n", (unsigned)err);
    otaBusy = false;
  });

  ArduinoOTA.begin();
  otaStarted = true;
  LOG("[OTA] Ready on %s.local:%u%s\n", MDNS_HOSTNAME, (unsigned)OTA_PORT,
      OTA_PASSWORD[0] ? " (password protected)" : " (NO PASSWORD)");
}

static void onWifiUp() {
  wifiUp = true;
  retryDelayMs = WIFI_RETRY_MIN_MS;
  retryCount = 0;
  setLed(true);
  runConnectionChecks();

  // Restart mDNS on every (re)connect so the name keeps resolving.
  MDNS.end();
  if (MDNS.begin(MDNS_HOSTNAME)) {
    MDNS.addService("telnet", "tcp", TELNET_PORT);
    MDNS.enableArduino(OTA_PORT, OTA_PASSWORD[0] != '\0'); // IDE discovery
    LOG("[MDNS] %s.local\n", MDNS_HOSTNAME);
  }

  startOta();

  if (!serverStarted) {
    server.begin();
    server.setNoDelay(true);
    serverStarted = true;
  }

  LOG("[READY] telnet %s %u\n", WiFi.localIP().toString().c_str(), TELNET_PORT);
}

static void onWifiDown() {
  wifiUp = false;
  otaBusy = false;
  dropAllClients();
  lastAttemptMs = millis();
  LOG("[WIFI] Disconnected\n");
}

// Non-blocking retry with exponential backoff (covers wrong-password /
// AP-not-found cases where auto-reconnect gives up).
static void serviceWifi() {
  if (evGotIp) {
    evGotIp = false;
    onWifiUp();
  }
  if (evLost) {
    evLost = false;
    if (wifiUp)
      onWifiDown();
  }

  if (!wifiUp && (millis() - lastAttemptMs) >= retryDelayMs) {
    lastAttemptMs = millis();
    if (retryCount == 0) {
      LOG("[WIFI] Not connected. Check: 2.4 GHz band, WPA2-Personal "
          "(not WPA3), PMF off on hotspot.\n");
    }
    LOG("[WIFI] Retry #%u (next in %lu ms)\n", ++retryCount,
        (unsigned long)min<uint32_t>(retryDelayMs * 2, WIFI_RETRY_MAX_MS));
    WiFi.disconnect();
    WiFi.begin(kSsid, kPassword);
    retryDelayMs = min<uint32_t>(retryDelayMs * 2, WIFI_RETRY_MAX_MS);
  }
}

// ---------------------------------------------------------------------------
// Telnet handling
// ---------------------------------------------------------------------------

// Strips IAC sequences. `out` must be at least `n` bytes. Returns bytes
// written.
static size_t filterTelnet(TelnetClient &c, const uint8_t *in, size_t n,
                           uint8_t *out) {
  size_t o = 0;
  for (size_t i = 0; i < n; i++) {
    uint8_t b = in[i];
    switch (c.state) {
    case ST_DATA:
      if (b == T_IAC) {
        c.state = ST_IAC;
      } else if (c.lastCR && b == 0) {
        c.lastCR = false; // telnet sends CR NUL for bare CR
      } else {
        c.lastCR = (b == '\r');
        out[o++] = b;
      }
      break;
    case ST_IAC:
      if (b == T_IAC) {
        out[o++] = 0xFF; // escaped literal 0xFF
        c.state = ST_DATA;
      } else if (b >= T_WILL && b <= T_DONT) {
        c.state = ST_OPT;
      } else if (b == T_SB) {
        c.state = ST_SB;
      } else {
        c.state = ST_DATA;
      }
      break;
    case ST_OPT:
      c.state = ST_DATA; // swallow the option byte
      break;
    case ST_SB:
      if (b == T_IAC)
        c.state = ST_SB_IAC;
      break;
    case ST_SB_IAC:
      c.state = (b == T_SE) ? ST_DATA : ST_SB;
      break;
    }
  }
  return o;
}

// TCP keepalive via lwip sockets (WiFiClient::keepAlive() is not available on
// every arduino-esp32 core version).
static void enableKeepAlive(WiFiClient &sock) {
  int fd = sock.fd();
  if (fd < 0)
    return;
  int on = 1, idle = 60, intvl = 10, cnt = 3;
  setsockopt(fd, SOL_SOCKET, SO_KEEPALIVE, &on, sizeof(on));
  setsockopt(fd, IPPROTO_TCP, TCP_KEEPIDLE, &idle, sizeof(idle));
  setsockopt(fd, IPPROTO_TCP, TCP_KEEPINTVL, &intvl, sizeof(intvl));
  setsockopt(fd, IPPROTO_TCP, TCP_KEEPCNT, &cnt, sizeof(cnt));
}

static void greetClient(TelnetClient &c, uint8_t slot) {
  // Ask the client for character-at-a-time mode; the serial device does echo.
  const uint8_t negotiate[] = {T_IAC, T_WILL, O_ECHO, T_IAC,     T_WILL,
                               O_SGA, T_IAC,  T_DONT, O_LINEMODE};
  c.sock.write(negotiate, sizeof(negotiate));
  c.sock.printf("\r\n[ESP32 serial bridge] %s:%u  %u baud  slot %u\r\n\r\n",
                WiFi.localIP().toString().c_str(), TELNET_PORT,
                (unsigned)SERIAL_BAUD, slot);
}

static void acceptClients() {
  if (!server.hasClient())
    return;

  WiFiClient nc = SERVER_ACCEPT();
  if (!nc)
    return;

  for (uint8_t i = 0; i < MAX_SRV_CLIENTS; i++) {
    TelnetClient &c = clients[i];
    if (!c.sock || !c.sock.connected()) {
      dropClient(c);
      c.sock = nc;
      c.sock.setNoDelay(true);
      enableKeepAlive(c.sock); // detect vanished clients (~90 s)
      LOG("[TELNET] Client %s -> slot %u\n",
          c.sock.remoteIP().toString().c_str(), i);
      greetClient(c, i);
      return;
    }
  }

  LOG("[TELNET] Rejected %s (server full)\n", nc.remoteIP().toString().c_str());
  nc.print("Server busy\r\n");
  nc.stop();
}

static bool telnetToSerial() {
  bool activity = false;
  uint8_t in[BUFFER_SIZE];
  uint8_t out[BUFFER_SIZE];

  for (auto &c : clients) {
    if (!c.sock)
      continue;
    if (!c.sock.connected()) {
      LOG("[TELNET] Client disconnected\n");
      dropClient(c);
      continue;
    }
    int avail = c.sock.available();
    if (avail <= 0)
      continue;

    int n = c.sock.read(in, min(avail, (int)sizeof(in)));
    if (n <= 0)
      continue;

    size_t o = filterTelnet(c, in, (size_t)n, out);
    if (o)
      Serial.write(out, o);
    activity = true;
  }
  return activity;
}

static bool serialToTelnet() {
  int avail = Serial.available();
  if (avail <= 0)
    return false;

  uint8_t sbuf[BUFFER_SIZE];
  uint8_t ebuf[BUFFER_SIZE * 2];

  size_t toRead = min((size_t)avail, sizeof(sbuf));
  size_t n = Serial.readBytes(sbuf, toRead);
  if (n == 0)
    return false;

  // Escape 0xFF as IAC IAC so telnet clients don't misinterpret binary data.
  size_t e = 0;
  for (size_t i = 0; i < n; i++) {
    ebuf[e++] = sbuf[i];
    if (sbuf[i] == T_IAC)
      ebuf[e++] = T_IAC;
  }

  for (auto &c : clients) {
    if (!c.sock || !c.sock.connected())
      continue;
    size_t written = c.sock.write(ebuf, e);
    if (written != e) {
      // Client can't keep up: drop it rather than silently corrupting the
      // stream.
      LOG("[TELNET] Short write (%u/%u), dropping client\n", (unsigned)written,
          (unsigned)e);
      dropClient(c);
    }
  }
  return true;
}

// ---------------------------------------------------------------------------
// Arduino entry points
// ---------------------------------------------------------------------------
void setup() {
  // Bridge UART. RX buffer size must be set BEFORE begin().
  Serial.setRxBufferSize(SERIAL_RX_BUFFER);
  Serial.begin(SERIAL_BAUD);
  Serial.setTimeout(1);

#if !DEBUG_TO_USB && DEBUG_TX_PIN >= 0
  Serial1.begin(DEBUG_BAUD, SERIAL_8N1, -1, DEBUG_TX_PIN);
  delay(100);
#endif

  LOG("\n==================================================\n");
  LOG(" [FIRMWARE] wifi_esp32_terminal  built %s %s\n", __DATE__, __TIME__);
  LOG("==================================================\n");

  if (STATUS_LED_PIN >= 0) {
    pinMode(STATUS_LED_PIN, OUTPUT);
    setLed(false);
  }

  WiFi.persistent(false); // don't write credentials to flash on every boot
  WiFi.onEvent(onWifiEvent);
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.setSleep(false); // keep the radio awake so ARP/TCP isn't missed

  LOG("[WIFI] Connecting to '%s'\n", kSsid);
  WiFi.begin(kSsid, kPassword);
  lastAttemptMs = millis();
}

void loop() {
  serviceWifi();
  updateLed();

  if (!wifiUp) {
    delay(10);
    return;
  }

  ArduinoOTA.handle();
  if (otaBusy)
    return; // don't touch UART/telnet while flashing

  acceptClients();
  bool a = telnetToSerial();
  bool b = serialToTelnet();

  if (!a && !b)
    delay(1); // yield to the WiFi stack / idle task when idle
}