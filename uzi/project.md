# uzi — the smallest theoretically possible OS for this ESP32

**Target:** an operating system that runs on the board described in [`../HARDWARE.md`](../HARDWARE.md) and is as small as it can theoretically be.

This is a separate project from the ESPTO firmware; it shares only the board.

---

## 1. Hardware we must fit in

| Item | Value (from `HARDWARE.md`) |
| --- | --- |
| SoC | ESP32-D0WD-V3, rev v3.1 (ECO V3) |
| CPU | 2 × Xtensa LX6, 32-bit, 80 / 160 / 240 MHz |
| Internal SRAM | 520 KB |
| ROM | 448 KB (Espressif's, fixed, not ours) |
| Flash | typically 4 MB SPI (varies) |
| PSRAM | none on WROOM-32D/E (optional on WROVER) |
| USB | UART bridge only — no native USB host/OTG |
| Console | UART0 (the 3 UARTs, GPIO matrix) |
| Other | 34 GPIO, 18-ch ADC, 2 DAC, 4 SPI, 2 I2C, 2 I2S, CAN, 16-ch PWM, 4 × 64-bit timers, 10 touch |

The fixed cost we cannot touch is the 448 KB mask ROM: the chip always boots from it, and it decides the image format. Everything else is ours to shrink.

---

## 2. What "smallest possible" means here

Small = **bytes of our code and data that must be in flash for the system to boot and do its job**, measured with `xtensa-esp32-elf-size` and the binary size of the image.

"Theoretically possible" = the **lower bound** for a system that still deserves the name *operating system*, not the smallest thing that runs at all. So the first job of this project is to fix what counts as an OS, and only then to approach that bound.

### The minimum set a system must have to be called an OS

1. **Boot path** — get from the ROM reset vector to our code (image header, entry point).
2. **Console** — at least one byte out, ideally a line in and out, on UART0.
3. **Memory** — a heap (or an allocator) and a defined stack.
4. **Time** — a tick from a hardware timer.
5. **Scheduling** — at least a context switch between two tasks.
6. **Failure** — a panic path that says something and resets.

Anything beyond these six is a feature and must justify its bytes. If a feature can be removed and the system still meets the six, it is removed.

### What does not count

- The mask ROM (448 KB, fixed).
- The SPI flash's own bootloader protocol bytes we do not write.
- Flash erase-block padding (we report the code size, not the 4 KB sector it lands in).

---

## 3. The floor: what cannot be removed

- **The image header.** The ROM bootloader expects the ESP32 image format at flash offset `0x1000`: a 24-byte header (magic `0xE9`, segment count, SPI mode/size, entry address, chip id, …), then the segments, then a 1-byte checksum, padded to 16 bytes. This is a hard floor on any image — a 24-byte header plus one segment is the smallest thing the ROM will boot. (Verify every field against the ESP32 Technical Reference Manual and the ROM bootloader chapter before trusting this number.)
- **A reset entry** — at least one instruction at the entry address.
- **A clock.** The CPU leaves reset at a slow clock; a minimal image that wants 240 MHz has to set the PLL itself, which costs a handful of register writes. (Open question: does the ROM already set it, and do we accept 80 MHz to save those bytes?)
- **A UART init** — baud divider, 8N1, TX pin via the GPIO matrix. A few register writes, no library.

Everything above this floor is a design choice, and each choice gets a byte count in `SIZE.md`.

---

## 4. Size tiers (targets, to be measured)

Each tier is a complete, bootable system. The project stops at the lowest tier that still qualifies as an OS.

| Tier | What runs | Code target | RAM target |
| --- | --- | --- | --- |
| T0 | Boots, writes one character to UART0, loops | < 200 B | — |
| T1 | Console: line in, line out, `help`, memory peek/poke | < 1 KB | < 256 B |
| T2 | + heap allocator + panic with a message | ~2–4 KB | ~4 KB |
| T3 | + tick timer + cooperative scheduler (2 tasks) | ~4–8 KB | ~8 KB |
| T4 | + preemptive scheduler (Xtensa context switch) | ~8–16 KB | ~16 KB |

T0–T1 are not an OS; they are the floor measurement that the tiers build on. T4 is the first tier that meets all six requirements above.

---

## 5. Non-goals

These apply to the **core** build. Every hardware block that can be driven by our own code gets an optional **module** — see [`capabilities.md`](capabilities.md) for the full ledger of what each block is used for and what it costs.

- No Wi-Fi, Bluetooth, networking, or the ESPTO Telnet bridge (they need Espressif's closed binary blobs; `uzi-full` only).
- No filesystem, no flash writes in the core (module `flash`).
- No libc, no `newlib`, no Arduino, no ESP-IDF, no FreeRTOS.
- No POSIX, no shell beyond the minimum console.
- No memory protection: the ESP32 MMU is a flash-cache MMU, not a user/kernel separation unit.
- No security features (Secure Boot, flash encryption).
- No portability: this is for this chip only.

---

## 6. Approach

- **One module per hardware block** — see [`capabilities.md`](capabilities.md); the core links only the modules it needs, the rest are dropped by `--gc-sections`.

- **Freestanding C and assembly**, built with `xtensa-esp32-elf-gcc -nostdlib -ffreestanding`, our own linker script, our own `_start`. No IDF component is linked.
- **Direct register access** per the ESP32 Technical Reference Manual; call the ROM only where a ROM routine is smaller than the code it replaces.
- **One binary per tier**, each producing a bootable image, so the size table is a real measurement, not an estimate.
- **Measure after every change**: `xtensa-esp32-elf-size -A` per section, `objcopy -O binary` for the image, and the byte count recorded in `SIZE.md` with the commit.
- **Delete-first rule**: before adding a feature, check whether the tier below already does the job.

---

## 7. Milestones

- **M0** — Toolchain works; the smallest image that boots and prints a character on UART0; record the byte count.
- **M1** — Console (read a line, write a line, hex dump, peek/poke).
- **M2** — Heap allocator, panic handler, reset path.
- **M3** — Hardware tick, cooperative scheduler with two tasks.
- **M4** — Preemptive context switch on the Xtensa windowed ABI; measure the cost of the switch.
- **M5** — Lower-bound write-up: every remaining byte classified as *required by the ROM*, *required by the six*, or *cut*.

---

## 8. Open questions (decide before M4)

1. Does an OS need preemption? If yes the floor is T4; if no, T3 is the target and the answer is a few KB smaller.
2. Is a second-stage bootloader part of the OS and counted in its size, or is the image loaded directly by the ROM?
3. Is the image header counted? (It is 24 bytes we do not choose.)
4. Do we run at 240 MHz and pay the PLL setup, or accept the reset clock?
5. Does a system that only prints a character count as an OS? (Working answer: no — see §2.)
6. Do we count the `.rodata` strings, or accept a smaller console that prints hex instead of text?

---

## 9. Deliverables

- `uzi/` — source for each tier, one directory per tier.
- `uzi/capabilities.md` — the hardware capability ledger: every block, its module, its byte budget.
- `uzi/SIZE.md` — measured byte counts per tier, per section, with the commit that produced them.
- `uzi/build.sh` — one command that builds every tier and prints the table.
- **`uzi-full`** — a second build target that links every module and runs a per-block self-test at boot: the build that uses all of the hardware.

## 10. References

- ESP32 Technical Reference Manual (registers, UART, timers, MMU, reset).
- ESP32 Series Datasheet (memory map, boot modes).
- ESP-IDF bootloader documentation (the image format the ROM expects).
- `HARDWARE.md` in this repository (this board).
