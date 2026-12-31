# Engineering Suggestions & Feature Roadmap

This document outlines architectural improvements, system hardening recommendations, and advanced feature proposals for the **ESP32 WiFi Terminal (Telnet to Serial Bridge)**.

---

## 1. Architectural & Performance Improvements

### 1.1 Chunk-Buffered Network I/O
- **Current Behavior:** The Telnet-to-Serial bridge reads bytes individually (`serverClients[i].read()`), adding substantial TCP packet overhead and CPU cycles.
- **Improvement:** Read network packets in bulk chunks (e.g., 128 to 512 bytes) using `serverClients[i].read(buf, len)` and stream directly using `Serial.write(buf, len)`. This drastically increases throughput and eliminates UART buffer overflow under high traffic.

### 1.2 Dual-Core FreeRTOS Task Separation
- **Current Behavior:** Both WiFi network polling and Serial UART streaming run on Core 1 inside the single-threaded Arduino `loop()`.
- **Improvement:** Leverage the dual Xtensa LX6 cores of the ESP32:
  - **Core 0 Task:** Dedicated solely to the TCP/IP network stack, client acceptance, and Telnet communication.
  - **Core 1 Task:** Dedicated to high-speed hardware UART polling and buffer management.
  - **Inter-core Communication:** Connected using FreeRTOS lock-free ring buffers (`ringbuf.h`) to guarantee zero dropped bytes even at 921,600 baud.

### 1.3 Non-Blocking Network State Machine
- **Current Behavior:** When WiFi connection drops, `delay(500)` halts the main loop, blocking incoming serial processing and risking serial FIFO overflow.
- **Improvement:** Implement a non-blocking `millis()` timer or an asynchronous event-driven network handler using `WiFi.onEvent()` to keep UART processing alive during reconnection attempts.

### 1.4 Hardware Task Watchdog (WDT)
- **Improvement:** Initialize the ESP32 hardware watchdog timer (`esp_task_wdt_init`). If an uncaught network freeze, socket deadlock, or loop lock occurs, the watchdog will safely reset the microcontroller and restore service automatically.

---

## 2. Protocol & Security Hardening

### 2.1 Telnet IAC Negotiation Filter
- **Current Behavior:** Standard Telnet clients (PuTTY, Unix `telnet`) transmit Telnet IAC command bytes (`0xFF`, `DO`, `DONT`, `WILL`, `WONT`) upon initial connection to negotiate terminal settings. Currently, these raw binary control codes are echoed onto UART0.
- **Improvement:** Implement an IAC protocol filter that intercepts and negotiates or strips `0xFF` command sequences, ensuring only pure ASCII/binary application data reaches the serial bus.

### 2.2 Password Authentication & Session Lock
- **Improvement:** Prompt new client connections with an authentication challenge (`Password: `) before granting access to the serial bridge. Connections that fail authentication after 3 attempts or time out after 15 seconds are forcefully closed.

### 2.3 Credential Separation (`secrets.ini`)
- **Improvement:** Separate network credentials from source code by storing them in a local `secrets.ini` (added to `.gitignore`) or injecting them via PlatformIO environment variables (`-D WIFI_SSID="..."`).

---

## 3. High-Value Feature Suggestions

### 3.1 Web-Based Browser Terminal (WebSocket + xterm.js)
- **Concept:** Serve a lightweight HTML5 terminal directly from the ESP32's SPIFFS/LittleFS filesystem or PROGMEM.
- **Benefit:** Allows any smartphone, tablet, or PC to open an interactive serial terminal directly in Chrome/Safari without installing Telnet or PuTTY. Powered by a WebSocket server on port 80/81.

### 3.2 In-Band Escape Commands (`~commands`)
- **Concept:** Allow commands typed inside the active terminal session to control the bridge hardware without modifying external wires:
  - `~status`: Output WiFi RSSI signal strength, active clients, CPU temperature, and free heap.
  - `~baud <rate>`: Dynamically reconfigure the UART baud rate (e.g., `~baud 9600`) without rebooting.
  - `~restart`: Trigger a soft reset of the ESP32.
  - `~gpio <pin> <val>`: Toggle GPIO pins (useful for resetting connected target microcontrollers like Arduino, STM32, or Raspberry Pi).

### 3.3 Over-The-Air (OTA) Wireless Firmware Updates
- **Concept:** Integrate `ArduinoOTA` or a browser-based `ElegantOTA` web portal.
- **Benefit:** Update ESP32 firmware remotely over WiFi without connecting a USB cable or pressing the bootloader button. Enables `pio run --target upload` directly over the local network.

### 3.4 Captive Portal & Fallback Access Point (AP Mode)
- **Concept:** If pre-configured WiFi credentials fail or the router is offline, the ESP32 automatically starts its own Wi-Fi Access Point (e.g. `ESP32-Terminal-AP`) with a captive portal.
- **Benefit:** Users can connect from their phone and input new WiFi network credentials without having to reflash the board.

### 3.5 Local Flash / SD Card Serial Logging
- **Concept:** Store timestamped serial input and output logs onto internal Flash memory using **LittleFS** or an attached MicroSD card SPI reader.
- **Benefit:** Functions as a black-box data recorder for long-running serial telemetry, capturing crashes and debugging information even when no client is connected.

### 3.6 Multi-UART Bridge Support
- **Concept:** The classic ESP32 includes 3 hardware UART controllers (`UART0`, `UART1`, and `UART2`).
- **Benefit:** Expose independent Telnet ports for each physical UART:
  - Port `23` -> `UART0` (Default Serial)
  - Port `24` -> `UART1` (Configurable GPIOs)
  - Port `25` -> `UART2` (Configurable GPIOs)

### 3.7 MQTT Serial Gateway
- **Concept:** Provide an alternate mode to publish serial incoming lines to an MQTT topic (`devices/esp32/rx`) and subscribe to an outgoing topic (`devices/esp32/tx`).
- **Benefit:** Allows direct integration into Home Assistant, Node-RED, or custom cloud dashboards.

### 3.8 Hardware Flow Control (RTS/CTS)
- **Concept:** Enable hardware flow control on UART pins (`UART_HW_FLOWCTRL_CTS_RTS`).
- **Benefit:** Prevents buffer overflow when bridging high-speed communications with flow-control-capable MCUs or modems.

### 3.9 Status LED Feedback Pattern
- **Concept:** Drive the onboard LED (GPIO 2):
  - **Slow Pulsing (1 Hz):** Connecting to WiFi.
  - **Solid ON:** Connected to WiFi, ready for connections.
  - **Rapid Blinking (10 Hz):** Active data transmission between network and serial.

---

## 4. Priority Implementation Matrix

| Phase | Proposal | Impact | Effort |
| :--- | :--- | :--- | :--- |
| **Immediate** | Chunked Network Reads & IAC Filter | High | Low |
| **Immediate** | Non-blocking WiFi & Task Watchdog | High | Low |
| **Medium-term** | Telnet Password Authentication | Medium | Low |
| **Medium-term** | Over-The-Air (OTA) Updates | High | Medium |
| **Medium-term** | In-Band Escape Commands (`~status`, `~baud`) | High | Medium |
| **Long-term** | Web Browser Terminal (WebSocket) | High | Medium |
| **Long-term** | Multi-UART & Dual-Core FreeRTOS Architecture | Medium | High |
