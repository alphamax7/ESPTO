# ESPTO — ESP32 WiFi Terminal

This repository is a toolbox for a classic ESP32 development board (esp32dev). It holds **two independent projects** that share the board:

1. **Firmware (C++ / PlatformIO)** — a Telnet-to-UART bridge: `src/main.cpp` + `include/config.h`. Flash this with PlatformIO.
2. **MicroPython tooling (host-side Python)** — a `mpremote`-driven shell, a file manager, and a Wi-Fi image/video streamer for an SH1106 128×64 OLED (`terminal.py`, `manager.py`, `file_manager.py`, `esp32_fs/`, `ods/`). This expects a MicroPython build on the board, not the Arduino firmware.

Pick the half you need; they do not run on the same firmware.

---

## Repository layout

```text
.
├── src/main.cpp              # Firmware: Telnet <-> UART0 bridge (compiled by PlatformIO)
├── include/config.h          # Firmware: WiFi, ports, pins, OTA, logging
├── platformio.ini            # Build config (board esp32dev, framework arduino)
├── Makefile                  # Shortcuts: make build / upload / monitor / clean
├── main2.cpp                 # Older firmware draft — not compiled
├── main_3.cpp                # Older firmware draft (pre-OTA) — not compiled
├── PROCEDURE.md              # Step-by-step build, flash, connect guide
├── SUGGESTIONS.md            # Engineering roadmap
├── HARDWARE.md               # Board / SoC reference sheet
├── documentaion_xm.md        # Guide: MicroPython + mpremote fast code runner
│
├── terminal.py               # MicroPython host shell (mpremote-based, file sync)
├── manager.py                # Menu-driven mpremote file manager
├── file_manager.py           # File manager that runs ON the ESP32 (mpremote run)
├── esp32_fs/                 # Local mirror of the ESP32 filesystem (main.py, ...)
├── temp.py                   # Standalone Miller-Rabin prime generator — unrelated to ESPTO
├── uzi/                      # Separate project: smallest possible OS for this board
│   ├── project.md            # Target, tiers, milestones
│   └── capabilities.md       # Hardware capability ledger: block -> module -> byte cost
│
└── ods/                      # OLED image/video streamer (SH1106 128x64 over WiFi)
    ├── main.py               # ESP32 receiver (TCP :5000), runs under MicroPython
    ├── sh1106.py             # SH1106 driver (I2C/SPI)
    ├── ssd1306.py            # SSD1306 driver
    ├── wifi_config.py        # WiFi SSID / password for the receiver
    ├── pc_sender_wifi.py     # PC -> ESP32 still images (Pillow, optional NumPy)
    ├── video.py              # PC -> ESP32 video (OpenCV)
    ├── tempp.py              # PC -> ESP32 video + local preview with audio
    ├── README.txt            # OLED streamer quickstart
    └── Unix-for-Poets.md     # Unrelated text (test payload), not part of the build
```

---

## Part 1 — Firmware: Telnet ↔ UART bridge

### What it does

- Runs a Telnet server on port 23 and forwards client bytes to **UART0 (`Serial`)**, and UART0 back to every connected client.
- Strips Telnet IAC negotiation (WILL/WONT/DO/DONT, sub-negotiation) from the data path; escapes `0xFF` on the way back so binary data survives.
- Up to **2 simultaneous clients** (`MAX_SRV_CLIENTS`); extra connections get `Server busy` and are closed. TCP keepalive drops vanished clients in about 90 s.
- Event-driven WiFi reconnect with exponential backoff (5 s → 60 s), so a wrong password or missing AP recovers without a reboot.
- mDNS name `esp32-terminal.local`, and **ArduinoOTA** on port 3232 (password-protected if `OTA_PASSWORD` is non-empty).
- Status LED on GPIO 2: solid = WiFi up, fast blink (60 ms) = OTA flashing, 250 ms blink = disconnected.

### Configure

Edit `include/config.h` before the first build:

```cpp
constexpr const char *WIFI_SSID = "YOUR_WIFI_SSID";   // 2.4 GHz band, WPA2-Personal
constexpr const char *WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";
constexpr const char *MDNS_HOSTNAME = "esp32-terminal";

constexpr uint16_t TELNET_PORT = 23;
constexpr uint8_t  MAX_SRV_CLIENTS = 2;
constexpr uint32_t SERIAL_BAUD = 115200;      // bridged UART speed
constexpr size_t   SERIAL_RX_BUFFER = 2048;   // UART RX ring buffer
constexpr const char *OTA_PASSWORD = "a-real-password";  // "" disables auth
constexpr uint16_t OTA_PORT = 3232;
#define DEBUG_TO_USB 0   // 0 = logs on Serial1 (GPIO 17), 1 = logs on UART0 (mixes into the bridge)
#define DEBUG_TX_PIN 17  // Serial1 TX pin for logs; -1 disables logging
```

Also set your own serial port in `platformio.ini` (it is pinned to `COM6`):

```ini
upload_port = COM6
monitor_port = COM6
```

### Build and flash

Requires PlatformIO Core (`pip install -U platformio`) or the PlatformIO IDE extension, plus the CP210x / CH340 USB-UART driver.

```bash
pio run                          # build
pio run --target upload          # flash
pio device monitor               # serial monitor @ 115200
```

or the Makefile shortcuts: `make build`, `make upload`, `make monitor`, `make upload-monitor`, `make clean`.

After boot the serial log prints a connection check (IP, gateway, SSID match, RSSI, BSSID) and the line:

```
[READY] telnet 192.168.x.x 23
```

### Connect

From any machine on the same network:

```bash
curl telnet://192.168.x.x:23          # built-in on Windows 10+
curl telnet://esp32-terminal.local:23 # via mDNS
telnet 192.168.x.x 23
nc esp32-terminal.local 23
```

PuTTY: Connection type **Telnet**, host = the ESP32 IP (or `esp32-terminal.local`), port 23.

On connect the client receives a short banner, then everything typed goes to the target's UART and everything the target prints comes back.

### OTA update

The firmware starts `ArduinoOTA` on port 3232 at hostname `esp32-terminal`. `platformio.ini` currently sets no `upload_protocol`, so plain `pio run -t upload` still uses USB. For over-the-air flashing add:

```ini
upload_protocol = espota
upload_port = esp32-terminal.local
upload_flags = --auth=<OTA_PASSWORD>
```

then `pio run --target upload`. The upload is password-protected with `OTA_PASSWORD`; while flashing, Telnet clients are disconnected and bridging pauses.

### Logging

`LOG(...)` writes to `Serial1` on `DEBUG_TX_PIN` (GPIO 17, 115200) when `DEBUG_TO_USB` is 0 — that is the correct setting for normal use. With `DEBUG_TO_USB 1`, logs go to UART0, which is also the bridged port: they show up in `pio device monitor` but are also sent to Telnet clients, so they appear inside the data stream. Use it only while debugging.

---

## Part 2 — MicroPython tooling

Requires a MicroPython build on the ESP32 (`esptool` + `mpremote`; see `documentaion_xm.md` for flashing a `ESP32_GENERIC-*.bin` and the `mpremote run` workflow):

```bash
pip install esptool mpremote
```

### terminal.py — host shell with file sync

```bash
python terminal.py                      # port "auto", mirrors ./esp32_fs
python terminal.py -p COM6 -d esp32_fs
```

It keeps a local directory (`esp32_fs/` by default) in sync with the ESP32 filesystem and runs commands on the board through `mpremote`. Type `help` for the full list; the main ones:

| Command | Effect |
| --- | --- |
| `py FILE [args]` | Push the local file, then run it on the ESP32 (`mpremote run`) |
| `sync [push\|pull]` | Sync the whole local mirror ↔ ESP32 |
| `ls`, `cd`, `pwd`, `cat`, `head`, `tail`, `find`, `df` | Inspect the device filesystem |
| `mkdir`, `touch`, `rm [-r]`, `cp`, `mv` | Change it (local mirror and device) |
| `echo TEXT [> FILE \| >> FILE]` | Print, or write/append to a file |
| `nvim FILE` | Edit locally and auto-push on save |
| `reboot`, `clear`, `exit` | — |

### manager.py — menu-driven file manager

```bash
python manager.py -p COM6
```

Numbered menu: list (tree), upload, download, delete, mkdir, cat, storage info, connected devices.

### file_manager.py — file manager that runs on the ESP32

```bash
mpremote connect COM6 run file_manager.py
```

Interactive shell on the device: `ls`, `tree`, `cat`, `write`, `append`, `cd`, `pwd`, `mkdir`, `rm`, `cp`, `mv`, `run <file.py>`, `df`, `clear`, `help`, `exit`.

### ods/ — SH1106 OLED Wi-Fi image streamer

A 128×64 monochrome (SH1106, I2C: SDA=GPIO21, SCL=GPIO22, addr 0x3C) receiver that accepts 1024-byte MONO_VLSB frames over TCP port 5000 and refreshes at up to ~30 fps. Protocol: 4-byte header `IMG1` + 1024-byte frame (ACKed), `PING` → `PONG`.

ESP32 side: copy `sh1106.py`, `wifi_config.py` and `main.py` to the board (edit `wifi_config.py` first), then reset. The OLED shows the IP.

```bash
mpremote connect COM6 fs cp sh1106.py :sh1106.py
mpremote connect COM6 fs cp wifi_config.py :wifi_config.py
mpremote connect COM6 fs cp main.py :main.py
mpremote connect COM6 reset
```

PC side (Windows/Linux, Python 3):

```bash
pip install pillow numpy            # pc_sender_wifi.py (NumPy optional, faster)
pip install opencv-python numpy pillow   # video.py
pip install pillow numpy opencv-python-headless pygame   # tempp.py (also needs ffmpeg)

python ods/pc_sender_wifi.py --ip <ESP32_IP> --image photo.jpg
python ods/pc_sender_wifi.py --ip <ESP32_IP> --image photo.jpg --repeat --fps 30
python ods/video.py --ip <ESP32_IP> --video clip.mp4 --fps 10
```

`tempp.py` additionally plays the video locally with audio in sync. The PC and the ESP32 must be on the same LAN; allow TCP 5000 through the PC firewall.

---

## Documentation

| File | Contents |
| --- | --- |
| `PROCEDURE.md` | End-to-end PlatformIO setup, flashing, connecting, troubleshooting |
| `SUGGESTIONS.md` | Improvement roadmap (chunked I/O, dual-core, watchdog, auth, WebSocket terminal, MQTT, ...) |
| `HARDWARE.md` | ESP32 board reference: SoC, radio, memory, power, pinout |
| `documentaion_xm.md` | MicroPython + `mpremote` fast code-run workflow (RAM execution, viper, mount) |
| `ods/README.txt` | OLED streamer quickstart |

---

## Security notes — read before exposing the device

- **Credentials are committed.** `include/config.h` and `ods/wifi_config.py` in this repository contain real-looking SSID/password values. Treat them as leaked: change the network passwords, and move your own values to a gitignored file or PlatformIO `-D` build flags (`-D WIFI_SSID=...`).
- **`OTA_PASSWORD` is the placeholder `change-me-ota`.** Set a real one; with the placeholder anyone on the LAN can flash the board.
- **Telnet port 23 has no authentication.** Anyone on the network who can reach the ESP32 gets the serial line. Keep it on a trusted LAN, or add authentication before exposing it.
- `DEBUG_TO_USB` should stay `0` in normal use (see Logging above).

---

## Notes on the tree

- Only `src/main.cpp` is compiled. `main2.cpp` and `main_3.cpp` are earlier drafts kept for reference; they are not built by PlatformIO.
- `temp.py` is a standalone Miller-Rabin random-prime generator and is unrelated to ESPTO.
- `ods/Unix-for-Poets.md` is an unrelated text file (useful as a test payload), not part of the build.

## License

No license file is included in this repository. Add one (e.g. MIT) before redistributing.
