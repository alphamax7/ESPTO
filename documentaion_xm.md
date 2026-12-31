# Sub-Second Code Runner on ESP32 (`mpremote run`)

Comprehensive guide for writing code on your PC, shipping it to the ESP32 in ~100 ms, running it directly in RAM, and viewing output instantly in your terminal.

---

## 1. Overview & Architecture

### The Problem
Traditional microcontroller workflows (C++/Arduino/ESP-IDF) require a multi-step pipeline for every single code change:
1. Compile source files into an ELF binary (10–30 s)
2. Generate partition tables and flash images (2–5 s)
3. Put the chip into bootloader mode and flash flash memory over UART (15–30 s)
4. Reboot the chip and wait for serial re-enumeration (3–5 s)

**Total turnaround per code tweak: 30 to 70 seconds.**

### The Solution: Direct RAM Injection via `mpremote`
With MicroPython and `mpremote`, your code bypasses the flash write cycle completely:

```text
+-----------------------+                    +---------------------------+
|      Host PC          |                    |          ESP32            |
|                       |                    |                           |
|  [ editor / VS Code ] |                    |   MicroPython Engine      |
|           │           |                    |             │             |
|  `mpremote run test.py`──[ UART / Wi-Fi ]─►│   Injected into RAM       |
|           │           |     (~100 ms)      |             │             |
|           ▼           |                    |      Executes Instantly   |
|   Terminal Output     |◄──[ stdout stream ]┤             │             |
|   (print / errors)    |      (<10 ms)      |   Hardware GPIO / Periphs |
+-----------------------+                    +---------------------------+
```

- **Zero Flash Wear:** Code is parsed and executed directly in RAM without flashing the SPI flash chips.
- **Turnaround Time:** **0.3 to 0.8 seconds** from pressing Enter to viewing execution output.
- **Near-Native Hardware Speed:** Intensive code loops can use `@micropython.viper` to compile on-the-fly into native Xtensa machine instructions at 240 MHz.

---

## 2. One-Time Setup

### Step 1: Install Tools on PC
Open PowerShell / Command Prompt and install `esptool` and `mpremote`:

```powershell
pip install esptool mpremote
```

Verify installation:
```powershell
mpremote --version
```

### Step 2: Download Official MicroPython Firmware
Download the latest standard firmware binary for classic ESP32:
- Official download page: [micropython.org/download/ESP32_GENERIC](https://micropython.org/download/ESP32_GENERIC/)
- Recommended stable version: `ESP32_GENERIC-*.bin` (e.g. `ESP32_GENERIC-20240222-v1.22.2.bin`).

### Step 3: Flash Firmware to ESP32
Connect your ESP32 via USB and identify your COM port (e.g., `COM6`).

1. **Erase existing flash:**
   ```powershell
   esptool --port COM6 erase_flash
   ```
   *(If it times out, hold the **BOOT** button on the ESP32 until the erase begins).*

2. **Flash MicroPython:**
   ```powershell
   esptool --chip esp32 --port COM6 --baud 460800 write_flash -z 0x1000 ESP32_GENERIC-*.bin
   ```

3. **Verify:**
   ```powershell
   mpremote connect COM6 repl
   ```
   You should see the `>>>` interactive prompt. Press `Ctrl+]` to exit.

---

## 3. Daily Workflow: Writing & Running Code Instantly

### 1. Create a Test Script on your PC
Create a standard Python file anywhere on your computer (e.g. `test_run.py`):

```python
# test_run.py (lives on your PC, not on the ESP32)
import time
from machine import Pin

# Built-in LED on GPIO2 for standard ESP32
led = Pin(2, Pin.OUT)

print("--> Starting LED test from PC...")

for i in range(5):
    led.value(1)
    time.sleep(0.1)
    led.value(0)
    time.sleep(0.1)

print("--> Finished! Sensor calculation result:", 123 * 456)
```

### 2. Run with One Command
Execute the script on the connected ESP32:

```powershell
mpremote run test_run.py
```

### What happens:
- The script is streamed to the ESP32.
- The ESP32 executes it immediately in RAM.
- All `print()` statements and errors stream back to your PC terminal.
- The command terminates when the script finishes, leaving your terminal clean.

---

## 4. Running Wirelessly Over Wi-Fi

You can execute scripts over your local Wi-Fi network without plugging in a USB cable:

### 1. Enable WebREPL on ESP32 (One-time)
Open the REPL via USB once:
```powershell
mpremote repl
```
Run the setup wizard:
```python
>>> import webrepl_setup
# Follow prompts: enable on boot, set a password (e.g., "1234"), and reboot.
```

Connect your ESP32 to your local Wi-Fi network in `boot.py`:
```python
import network
wlan = network.WLAN(network.STA_IF)
wlan.active(True)
wlan.connect("YOUR_WIFI_SSID", "YOUR_WIFI_PASSWORD")
```

### 2. Ship and Run Over Network
Once connected, find the ESP32's IP address (e.g., `192.168.1.105`):

```powershell
mpremote connect 192.168.1.105 run test_run.py
```

---

## 5. Maximum Performance: `@micropython.viper` (Native Assembly)

MicroPython includes an integrated native assembler. When you need high-speed computations (bit-banging protocols, signal generation, mathematical algorithms), annotate functions with `@micropython.viper`:

```python
# fast_benchmark.py
import time

# 1. Standard interpreted Python
def calc_standard():
    total = 0
    for i in range(100000):
        total += i
    return total

# 2. Native Xtensa machine code compiled at runtime
@micropython.viper
def calc_viper() -> int:
    total: int = 0
    for i in range(100000):
        total += i
    return total

t0 = time.ticks_us()
r1 = calc_standard()
t1 = time.ticks_us()
print("Standard Python :", time.ticks_diff(t1, t0), "us")

t2 = time.ticks_us()
r2 = calc_viper()
t3 = time.ticks_us()
print("Viper Native ASM:", time.ticks_diff(t3, t2), "us")
```

Run it:
```powershell
mpremote run fast_benchmark.py
```
*Result: The `@micropython.viper` function runs **10x to 50x faster**, matching pure native C compiled code.*

---

## 6. Live Project Mount (`mpremote mount`)

If your project consists of multiple modules, libraries, or files, you don't need to copy them to the ESP32 flash:

```powershell
mpremote mount .
```

### How it works:
- Mounts your current PC directory as a virtual filesystem on the ESP32 at `/remote`.
- Your ESP32 code can import any `.py` file stored on your PC in real-time.
- Any changes you save on your PC in VS Code are reflected on the ESP32 **instantly without copying**.

---

## 7. Automating in VS Code (Run on Save / Single Keypress)

You can assign a keyboard shortcut (e.g. `F5` or `Ctrl+B`) to run the active file instantly on the ESP32.

Add this task to `.vscode/tasks.json`:

```json
{
  "version": "2.0.0",
  "tasks": [
    {
      "label": "Run Active File on ESP32",
      "type": "shell",
      "command": "mpremote run ${file}",
      "group": {
        "kind": "build",
        "isDefault": true
      },
      "presentation": {
        "reveal": "always",
        "panel": "shared",
        "clear": true
      },
      "problemMatcher": []
    }
  ]
}
```

Now, pressing **`Ctrl+Shift+B`** (or your mapped shortcut) will immediately ship your current open file to the ESP32 and display the output in the bottom terminal panel.

---

## 8. Essential `mpremote` Command Reference

| Command | Action |
| :--- | :--- |
| `mpremote run <file.py>` | Execute local PC file directly in ESP32 RAM (sub-second) |
| `mpremote exec "print(1+1)"` | Execute a one-line command and print output |
| `mpremote mount <dir>` | Mount local PC folder into ESP32 filesystem |
| `mpremote repl` | Open live interactive Python terminal |
| `mpremote ls` | List files on ESP32 flash |
| `mpremote cp <local> :<dest>` | Copy a file from PC to ESP32 flash memory |
| `mpremote cp :<remote> <local>` | Copy a file from ESP32 to PC |
| `mpremote rm :<file>` | Delete a file from ESP32 flash |
| `mpremote reset` | Soft reboot the ESP32 |

---

## 9. Performance Comparison

| Metric | Traditional C++ (USB) | C++ WiFi OTA | **MicroPython `mpremote run`** |
| :--- | :--- | :--- | :--- |
| **Compile Time** | 10–30 s | 5–15 s | **0.0 s** |
| **Transfer Time** | 15–20 s | 3–5 s | **0.1 s** |
| **Reboot Overhead** | 3–5 s | 3–5 s | **0.0 s (Executes in RAM)** |
| **Total Cycle** | **30–60 s** | **10–25 s** | **< 0.5 s** |
| **Flash Degradation** | High (every test) | High (every test) | **Zero (RAM only)** |
