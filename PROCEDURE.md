# Step-by-Step Development and Deployment Procedure

This document provides an end-to-end procedural guide for building, flashing, monitoring, and operating the **ESP32 WiFi Terminal (Telnet to Serial Bridge)** using **PlatformIO** (CLI or VS Code) without the Arduino IDE.

---

## Phase 1: Prerequisites & Toolchain Setup

Choose either the **Command Line Interface (CLI)** or **Visual Studio Code**.

### Option A: PlatformIO Core CLI (Recommended for terminal workflows)
1. Ensure Python 3.8+ is installed on your system.
2. Install PlatformIO Core via pip:
   ```bash
   pip install -U platformio
   ```
3. Verify the installation:
   ```bash
   pio --version
   ```

### Option B: Visual Studio Code Extension
1. Install [Visual Studio Code](https://code.visualstudio.com/).
2. Open the Extensions pane (`Ctrl+Shift+X` on Windows/Linux).
3. Search for **PlatformIO IDE** and click **Install**.
4. Open the project folder (`wifi_esp32_terminal`) in VS Code. PlatformIO will automatically recognize `platformio.ini`.

### Hardware Drivers
Ensure you have the proper USB-to-UART bridge virtual COM port driver installed:
- **CP2102 / CP2104**: [Silicon Labs CP210x VCP Drivers](https://www.silabs.com/developers/usb-to-uart-bridge-vcp-drivers)
- **CH340 / CH341**: WCH CH340 Driver

---

## Phase 2: Hardware Connection & Port Identification

1. Connect the classic ESP32 development board to your computer via a data-capable Micro-USB or USB-C cable.
2. Identify the assigned serial port:
   ```bash
   pio device list
   ```
   *On Windows, this typically appears as `COM3`, `COM4`, etc.*

---

## Phase 3: Project Configuration

### 1. WiFi & Network Settings
Open [include/config.h](include/config.h) and set your 2.4 GHz WiFi network credentials:
```cpp
// WiFi Configuration
constexpr const char* WIFI_SSID = "YOUR_WIFI_SSID";
constexpr const char* WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";

// Terminal & Network Configuration
constexpr uint16_t TELNET_PORT = 23;
constexpr uint8_t MAX_SRV_CLIENTS = 1;
constexpr uint32_t SERIAL_BAUD = 115200;
constexpr size_t BUFFER_SIZE = 128;
```

### 2. Build & Upload Settings (`platformio.ini`)
The [platformio.ini](platformio.ini) file controls build flags, target chip configuration, and flashing speeds:
- `board = esp32dev`: Matches standard classic ESP32 modules (ESP-WROOM-32).
- `framework = arduino`: Uses the Espressif Arduino core framework.
- `monitor_speed = 115200`: Matches the UART0 baud rate defined in `config.h`.
- `upload_speed = 921600`: High-speed flashing rate.

*(Optional)* If you have multiple COM ports connected and want to target a specific port, you can explicitly append to `platformio.ini`:
```ini
upload_port = COM4
monitor_port = COM4
```

---

## Phase 4: Compiling the Firmware

Run the build command from the project root:
```bash
pio run
```
*(Or run `make build` if using GNU Make)*

PlatformIO will automatically download the Espressif32 toolchain, Arduino core libraries, and compile [src/main.cpp](src/main.cpp).

Expected output ends with:
```text
========================= [SUCCESS] Took X.XX seconds =========================
```

---

## Phase 5: Flashing the ESP32

Upload the compiled binary to the ESP32:
```bash
pio run --target upload
```
*(Or run `make upload`)*

> [!TIP]
> If the upload times out with `Connecting........_____.....`:
> Press and hold the **BOOT** (or **IO0**) button on your ESP32 board when the dots appear, then release once flashing begins.

---

## Phase 6: Monitoring Initial Boot & Obtaining IP

Open the serial monitor to view startup logs and the assigned IP address:
```bash
pio device monitor
```
*(Or run `make monitor`)*

You should see logs similar to:
```text
[SYSTEM] ESP32 WiFi Terminal initializing...
[WIFI] Connecting.....
[WIFI] Connected successfully.
[WIFI] IP Address: 192.168.1.105
[MDNS] Responder started: esp32-terminal.local
[READY] Connect via: telnet 192.168.1.105 23
[READY] Or via mDNS: telnet esp32-terminal.local 23
```
Note the IP address (e.g., `192.168.1.105`). Press `Ctrl+C` to exit the monitor.

---

## Phase 7: Connecting to the WiFi Terminal

Once the ESP32 is running on the network, any Telnet or TCP client on the same local network can connect to it.

> [!NOTE]
> On Windows 10/11, the native `telnet` command is disabled by default. Use one of the options below.

### Option 1: Built-in `curl` (Zero installation required)
Windows 10/11 includes `curl` with native Telnet support:
```powershell
curl telnet://192.168.1.105:23
```
*Or via mDNS:*
```powershell
curl telnet://esp32-terminal.local:23
```

### Option 2: Enable Windows Native Telnet Client
To use the traditional `telnet` command in PowerShell / CMD:
1. Open PowerShell or Command Prompt as **Administrator**.
2. Run:
   ```powershell
   Enable-WindowsOptionalFeature -Online -FeatureName TelnetClient
   ```
   *(Or in Command Prompt: `dism /online /Enable-Feature /FeatureName:TelnetClient`)*
3. Once enabled, run:
   ```cmd
   telnet 192.168.1.105 23
   ```

### Option 3: PuTTY (Recommended GUI for Windows)
1. Download and open [PuTTY](https://www.chiark.greenend.org.uk/~sgtatham/putty/).
2. Select **Connection type**: `Telnet` (or `Raw`).
3. Set **Host Name**: `192.168.1.105` (or `esp32-terminal.local`).
4. Set **Port**: `23`.
5. Click **Open**.

### Option 4: Netcat / Ncat
```bash
nc esp32-terminal.local 23
```

### Verification
- Any characters typed in your Telnet client will be forwarded directly to the ESP32's hardware UART (Serial RX/TX).
- Any data received by the ESP32 over its hardware Serial port will be streamed to the active Telnet client.

---

## Phase 8: Troubleshooting

| Issue | Cause | Solution |
| :--- | :--- | :--- |
| `A fatal error occurred: Failed to connect to ESP32` | Board not in bootloader mode or wrong COM port | Hold the **BOOT** button during connection. Check COM port with `pio device list`. |
| Serial output is garbled | Baud rate mismatch | Ensure `monitor_speed = 115200` in `platformio.ini` matches `SERIAL_BAUD` in `config.h`. |
| `[ERROR] Connection failed` | WiFi credentials or 5 GHz network | Verify SSID/Password in `include/config.h`. ESP32 only supports 2.4 GHz WiFi bands. |
| Cannot connect via Telnet | Firewall or client limits | Ensure client is on the same subnet/router. Only `MAX_SRV_CLIENTS` (default 1) can connect at a time. |
| mDNS (`esp32-terminal.local`) not resolving | Router / OS mDNS support | Use direct IP address instead, or ensure Bonjour / Apple mDNS services are enabled on Windows. |
