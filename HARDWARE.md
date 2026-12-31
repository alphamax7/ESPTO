# Hardware Product Description

## Product Name
ESP32 WiFi+BT SoC Development Board (ISM 2.4G, 802.11 b/g/n)

## Product Label Text
"ESP32 WIFI+BT S/OC INSIDE ISM2.4G 802.11/b/g/n"

## Overview
This product is a compact development board built around the Espressif ESP32 series System-on-Chip (SoC). The label on the shielding can indicates that the board integrates Wi-Fi and Bluetooth (BT) radio functions inside a single SoC, operating in the 2.4 GHz ISM band, and supporting IEEE 802.11 b/g/n Wi-Fi standards.

## Core SoC
- **Chip Type**: ESP32-D0WD-V3
- **Silicon Revision**: Revision v3.1 (ECO V3)
- **Chip Family**: Espressif ESP32 series (classic ESP32, e.g., ESP32-WROOM-32D / ESP32-WROOM-32E modules)
- **Architecture**: Dual-core 32-bit Xtensa LX6 microprocessors (PRO_CPU and APP_CPU)
- **Adjustable Clock Frequency**: 80 MHz, 160 MHz, up to 240 MHz
- **Package**: QFN48 (5 × 5 mm)
- **Integrated Radios**: Wi-Fi (802.11 b/g/n) + Bluetooth (Classic BR/EDR + BLE v4.2 BR/EDR) inside the SoC
- **Manufacturing Process**: TSMC 40 nm
- **Silicon Revision v3.1 / ECO V3 Enhancements**:
  - **Secure Boot v2**: Hardware RSA-3072 signature verification (resolving Secure Boot v1 fault injection vulnerabilities present in earlier revisions).
  - **Flash Encryption**: Hardware-hardened against physical side-channel fault injection.
  - **PSRAM Cache Bug Fix**: Resolved external PSRAM memory access errata present in rev 0/1 chips.
  - **Crystal Oscillator Stability**: Improved startup stability after deep-sleep wakeups.

## Calculation & Computational Capabilities

| Feature / Metric | Specification & Capabilities |
| :--- | :--- |
| **Compute Throughput** | Up to **600 DMIPS** aggregate performance (~2.5 DMIPS/MHz per core at 240 MHz). |
| **Floating Point Unit (FPU)** | Dedicated single-precision hardware FPU (IEEE 754-1985 compliant) on each core. Hardware-accelerated 32-bit `float` operations (add, sub, multiply, FMA). Double precision (`double`, 64-bit) handled via software emulation. |
| **Integer Math Units** | 32-bit hardware integer multiplier and hardware divider. |
| **DSP & SIMD Instructions** | Xtensa instruction extensions supporting 16-bit × 16-bit Multiply-Accumulate (MAC) in a single cycle. Supports DSP math libraries and vector operations. |
| **Hardware Cryptographic Acceleration** | - **AES**: Dedicated engine supporting AES-128, AES-192, and AES-256.<br>- **SHA**: Hardware hashing accelerator for SHA-1, SHA-256, SHA-384, and SHA-512.<br>- **RSA**: Large modular exponentiation accelerator up to 4096-bit.<br>- **TRNG**: True Random Number Generator sampling thermal noise from the RF receiver. |
| **ULP Co-processor** | Ultra-Low-Power FSM / RISC co-processor capable of basic arithmetic, bit manipulation, and peripheral monitoring while the main cores sleep (~10 µA). |

## Wireless Specifications
| Parameter | Value |
| :--- | :--- |
| Wi-Fi Standards | IEEE 802.11 b/g/n |
| Wi-Fi Frequency Band | 2.4 GHz ISM band (2400–2483.5 MHz) |
| Bluetooth | Bluetooth Classic (BR/EDR) + Bluetooth Low Energy (BLE) |
| Antenna | On-board PCB antenna or IPEX connector (depends on module variant) |
| Max Wi-Fi Data Rate | Up to 150 Mbps (802.11n, HT40) |

## Memory & Storage
| Parameter | Value |
| :--- | :--- |
| Internal SRAM | 520 KB |
| External PSRAM | Optional (varies by module; typically 4 MB or 8 MB on WROVER variants) |
| Flash | Typically 4 MB SPI Flash (varies by board) |
| ROM | 448 KB |

## Power
| Parameter | Value |
| :--- | :--- |
| Operating Voltage | 3.3 V (logic and SoC) |
| Input Power | 5 V via USB or Vin pin (on-board regulator) |
| Current Consumption | ~80 mA average (Wi-Fi active), peaks up to ~240 mA |
| Deep Sleep Current | ~10 µA |

## Peripherals & Interfaces
- **GPIO**: Up to 34 programmable GPIO pins (varies by module).
- **ADC**: 18 channels, 12-bit SAR ADC.
- **DAC**: 2 × 8-bit DAC.
- **UART**: 3 × UART.
- **SPI**: 4 × SPI.
- **I2C**: 2 × I2C.
- **I2S**: 2 × I2S.
- **CAN**: 1 × CAN 2.0.
- **PWM**: 16-channel LED PWM.
- **Timers**: 4 × 64-bit general-purpose timers.
- **Touch**: 10 × capacitive touch sensors.
- **USB**: Micro-USB or USB-C (for power and UART bridge only; **no native USB Host/OTG** on classic ESP32).

## Physical & Environmental
| Parameter | Value |
| :--- | :--- |
| Board Dimensions | Typically ~48 × 26 mm (varies by manufacturer) |
| Operating Temperature | –40 °C to +85 °C |
| Storage Temperature | –40 °C to +125 °C |
| Mounting | 2.54 mm pitch pin headers |

## Key Limitations (Important for Product Selection)
- **No Native USB Host**: The classic ESP32 cannot directly host a USB keyboard or USB storage device. Only PS/2 keyboards or serial input are supported.
- **Limited RAM**: 520 KB internal SRAM is insufficient for running full PC emulators or modern operating systems.
- **No Display Interface**: There is no dedicated LCD/MIPI interface; displays must be connected via SPI or I2C.

## Typical Applications
- IoT sensor nodes and smart home devices.
- Wi-Fi/BLE gateways and protocol bridges.
- Remote serial terminals and Telnet-to-UART bridges.
- Educational and hobbyist microcontroller projects.

## Compliance & Markings
- **ISM 2.4G**: Device operates in the license-free 2.4 GHz ISM band.
- **802.11 b/g/n**: Wi-Fi certification marking as supported by the SoC.
- **SoC Inside**: Indicates the radio and processing functions are integrated in a single chip.