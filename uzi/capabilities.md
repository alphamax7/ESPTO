# uzi — hardware capability ledger

Every capability listed in [`../HARDWARE.md`](../HARDWARE.md), what the OS does with it, and what it costs.
This is the answer to "utilize all of the hardware" without giving up the size target in [`project.md`](project.md).

---

## 1. The rule

- **Core** — always built. Only the six required parts of `project.md` §2 (boot, console, memory, time, scheduling, panic) plus the blocks they need. The smallest-OS measurement is the core alone.
- **Module** — opt-in, one per hardware block. A module is in when it drives a block that would otherwise sit idle, fits a byte budget, and needs no vendor binary.
- **Out** — cannot be used without a closed Espressif blob (Wi-Fi, Bluetooth). Putting it in makes the "smallest" target meaningless.
- **"Utilize all"** therefore means: *every block has a module, and the full build (`uzi-full`) exercises each one.* It does not mean every build carries every module.
- Size numbers below are **targets**, not measurements — they get replaced by `xtensa-esp32-elf-size` output in `SIZE.md` as each tier lands.

---

## 2. The ledger

### Compute

| Capability | Use in uzi | Where | Code target |
| --- | --- | --- | --- |
| Dual-core LX6 (PRO_CPU, APP_CPU) | PRO_CPU runs the scheduler; APP_CPU is started on demand (`ets_set_appcpu_boot_addr`), one task pinned per core | module `smp` | ~300 B |
| Clock 80 / 160 / 240 MHz | Core sets the PLL to 240 MHz at boot; optional down-scaling while idle | core + module `pm` | ~100 B |
| FPU (single precision, per core) | Tasks may use `float`; the context switch saves FP registers only when a task used them (lazy) | core | ~100 B |
| 32-bit hardware multiply / divide | Used directly by the compiler — no cost | — | 0 |
| DSP / SIMD 16×16 MAC | Inline-asm helpers exposed as a callable table | module `dsp` | ~150 B |
| 448 KB ROM | Call ROM routines (`memcpy`, `memset`, `ets_printf`) through a small table instead of linking our own — saves flash bytes | core (`romcall`) | ~50 B |

### Crypto and randomness

| Capability | Use in uzi | Where | Code target |
| --- | --- | --- | --- |
| TRNG | Boot entropy: stack canary, panic nonce, `rng_read()` | core (seed) + module `rng` | ~100 B |
| AES-128/192/256 engine | `aes_ecb/cbc` on the hardware block | module `aes` | ~300 B |
| SHA-1/256/384/512 engine | `sha()` on the hardware block | module `sha` | ~300 B |
| RSA up to 4096 | Needs a bignum core; the accelerator only does the modular exponentiation | module `rsa` | ~1–2 KB (est.) |

### Power and low-power

| Capability | Use in uzi | Where | Code target |
| --- | --- | --- | --- |
| Deep sleep (~10 µA) | `sleep(ms)`: light sleep with a timer wake; deep sleep with RTC-memory hand-off | module `sleep` | ~300 B |
| ULP co-processor | Runs a tiny FSM program during deep sleep to watch a pin / ADC channel and wake the main core | module `ulp` | ~200 B + a ULP program |
| 3.3 V / 5 V input, ~80 mA active | Nothing to drive; only a note that Wi-Fi is what makes it 240 mA | — | 0 |

### Memory and storage

| Capability | Use in uzi | Where | Code target |
| --- | --- | --- | --- |
| 520 KB internal SRAM | Heap from a linker-defined region, a fixed stack per task; the boot banner prints the map | core | — |
| 4 MB SPI flash | Code and `.rodata` run straight from the MMU-mapped flash cache — free; erase/write needs a driver | core (read) + module `flash` (write) | ~400 B |
| PSRAM (optional, WROVER only) | **Absent on this board** (WROOM-32D/E). A module exists only if a WROVER is used | module `psram`, not built | — |

### Peripherals

| Capability | Use in uzi | Where | Code target |
| --- | --- | --- | --- |
| UART ×3 | UART0 is the console (115200, 8N1, via the USB bridge); UART1/2 as routed by the GPIO matrix | core (UART0) + module `uart` | ~150 B each |
| GPIO (up to 34, pins 34–39 input-only) | `gpio_mode/read/write`, pull-ups, the status LED on GPIO 2 | module `gpio` | ~200 B |
| ADC, 18 ch, 12-bit SAR | `adc_read(ch)` with attenuation setting | module `adc` | ~250 B |
| DAC, 2 × 8-bit | `dac_write(ch, v)` | module `dac` | ~80 B |
| SPI ×4 | `spi_xfer()` for external devices (the flash uses the same block) | module `spi` | ~250 B |
| I2C ×2 | `i2c_write/read` — drives the SH1106 OLED from `../ods/` | module `i2c` | ~250 B |
| I2S ×2 | `i2s_write()` for audio frames | module `i2s` | ~300 B |
| CAN 2.0 | `can_send/recv` on the TWAI controller | module `can` | ~400 B |
| LED PWM, 16 ch | `pwm_set(ch, duty)` | module `pwm` | ~200 B |
| Timers, 4 × 64-bit | One timer is the system tick (core); the rest plus the watchdog | core (tick) + module `timer` | ~150 B |
| Touch, 10 ch | `touch_read(pad)` thresholded | module `touch` | ~200 B |
| No native USB host | Nothing to use. USB is only the UART bridge → the console is UART0 | — | 0 |

### Radios — out of the core

| Capability | Use in uzi | Where | Cost |
| --- | --- | --- | --- |
| Wi-Fi 802.11 b/g/n (2.4 GHz, up to 150 Mbps) | Only possible with Espressif's closed binary libraries (`libnet80211`, `libpp`, `libphy`) — a minimal ESP-IDF Wi-Fi build is roughly 0.7–1 MB | module `net`, `uzi-full` only | hundreds of KB |
| Bluetooth Classic BR/EDR + BLE | Same: closed blob, larger than the Wi-Fi part | module `bt`, `uzi-full` only | hundreds of KB |

These two are the only blocks that cannot be used "in the OS" as we mean it: they are not code we write, they are a vendor blob we would link. They stay in the ledger so the comparison is complete, and they are the reason `uzi-full` is a separate build.

### On the chip but not in `HARDWARE.md`

| Capability | Use in uzi | Where | Code target |
| --- | --- | --- | --- |
| Watchdog timers (MWDT / RWDT) | A hardware watchdog resets a hung scheduler; the panic path prints before it fires | module `wdt` | ~100 B |
| RTC slow memory | Survives deep sleep — the hand-off area for `sleep` | module `sleep` | ~50 B |
| Internal temperature sensor | `temp_read()` in degrees | module `temp` | ~100 B |

---

## 3. Coverage

| Group | Blocks in the ledger | Has a core part | Has a module | Out (blob) | Absent on this board |
| --- | --- | --- | --- | --- | --- |
| Compute | 6 | 4 | 2 | 0 | 0 |
| Crypto / RNG | 4 | 1 | 3 | 0 | 0 |
| Power | 3 | 0 | 2 | 0 | 0 |
| Memory / storage | 3 | 2 | 1 | 0 | 1 (PSRAM) |
| Peripherals | 12 | 2 | 11 | 0 | 0 |
| Radios | 2 | 0 | 0 | 2 | 0 |
| Not in `HARDWARE.md` | 3 | 0 | 3 | 0 | 0 |

A block can appear in both the core and the module column (UART0 is the console while UART1/2 is a module; one timer is the tick while the others are a module), and a block can be in neither (no USB host, the 3.3 V supply). Every block that can be driven by our own code gets a module. Two blocks (Wi-Fi, Bluetooth) are vendor blobs and stay out of the core. One (PSRAM) does not exist on this module.

## 4. What "all of it" costs

- **Core:** ~1–2 KB of code, a few KB of RAM.
- **All modules except the radios:** roughly 5–10 KB of code total (sum of the per-block targets above, estimated), a few KB of RAM for the extra drivers.
- **With the radios:** the two closed blobs dominate — hundreds of KB, far more than everything else combined.

So "utilize all the hardware" is cheap in bytes as long as the radios are left out: the whole set of drivers still fits in a fraction of one flash sector (4 KB is one erase block; the full non-radio build may cross a few). The real limits are RAM per task and the effort of writing each driver, not flash.

---

## 5. Consequences for the plan in `project.md`

- The tier table stays as it is — the core is still the thing being minimized.
- Add a second build target, **`uzi-full`**, that links every module and runs a self-test over each block at boot (a line per block: `gpio ok`, `adc ok`, …). That is the build that "uses all the hardware".
- Each module is its own file with a fixed entry point, so the linker drops unused ones (`--gc-sections`) and the core stays at its measured size.
- The lower-bound write-up (M5) reports the core only; `uzi-full` is reported separately.
