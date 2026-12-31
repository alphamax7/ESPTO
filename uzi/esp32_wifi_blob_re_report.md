# ESP-IDF Wi-Fi blobs: a static reverse-engineering pass

**Target** `espressif/esp32-wifi-lib` @ master (cloned 2026-12-31), target `esp32s3` (Xtensa LX7, little-endian).
**Method** static only: ELF/ar parsing in Python + `xtensa-esp-elf-objdump` (binutils 14.2.0 from Espressif's
crosstool-NG release). No decompiler, no hardware, no dynamic trace.
**Reference** the ESP-IDF header `components/esp_wifi/include/esp_private/wifi_os_adapter.h` was used as a type
description of the adapter struct (it is the open counterpart of what the blob consumes).

---

## 1. What the blobs actually are

Every `.a` is a plain GNU ar archive of **unstripped ELF32 Xtensa relocatable objects**. That is the single
most useful fact for a reverse-engineering pass: nothing is stripped, so the symbol table, section names
(`.text.<function>`, `.literal.<function>`, `.rodata_wlog_debug.N`, `.iram1.N`, `.wifirxiram.N`) and every
relocation are intact. The blob gives you its own function names, its string literals and a complete
call/reference graph without disassembling a single instruction.

| library (esp32s3) | size | functions | `.text` |
|---|---|---|---|
| `libnet80211.a` | 1.9 MB | 1327 | 201 KB |
| `libpp.a` | 723 KB | 892 | 73 KB |
| `libmesh.a` | 996 KB | 548 | 149 KB |
| `libsmartconfig.a` | 200 KB | 98 | 30 KB |
| `libespnow.a` | 67 KB | 43 | 7 KB |
| `libwapi.a` | 52 KB | 21 | 4 KB |
| `libcore.a` | 4.8 KB | 4 | 0.2 KB |

2933 named functions, 464 KB of `.text`, 1796 distinct undefined (imported) symbols for the S3.
Across targets: esp32 2699 funcs / 477 KB, esp32c3 3227 / 619 KB, esp32c6 3468 / 659 KB, esp32c5 3858 / 751 KB,
esp32s31 3807 / 735 KB — the newer parts carry the 802.11ax/TWT/NAN code, the classic ESP32 the smallest set.

Note what is **not** in this repo: `libphy.a`, `libcoexist.a`, `librtc.a` moved out to `espressif/esp-phy-lib`
(and the BT side to `esp32-bt-lib`); `wpa_supplicant` and the TCP/IP stack were never blobs.

## 2. The one door out of the blob: `g_osi_funcs_p`

The blobs import exactly **one** OS symbol: the global pointer `g_osi_funcs_p`. Every mutex, queue, timer,
malloc, task and log call goes through a function-pointer table reached from it. That table is the whole
seam between proprietary code and open ESP-IDF.

Recovered with a register-tracking pass over the disassembly (track the literal pool entry that relocates to
`g_osi_funcs_p` → the `l32i … , 0` that loads the struct pointer → every `l32i … , offset` after it), then
matched against the field order of `wifi_osi_funcs_t`:

| offset | field | call sites (all libs) |
|---|---|---|
| +332 | `_log_writev` | 877 |
| +340 | `_malloc_internal` | 876 |
| +176 | `_free` | 232 |
| +228 | `_timer_disarm` | 230 |
| +372 | `_wifi_create_queue` | 191 |
| +232 | `_timer_done` | 152 |
| +264 | `_esp_timer_get_time` | 145 |
| +88 | `_mutex_unlock` | 116 |
| +84 | `_mutex_lock` | 87 |
| +236 | `_timer_setfn` | 87 |
| +120 | `_queue_msg_waiting` | 69 |
| +224 | `_timer_arm` | 66 |
| +400 | `_coex_condition_set` | 54 |
| +360 | `_wifi_realloc` | 41 |

80 of the 119 fields are touched from `libnet80211`, 60 from `libpp`, 47 from `libmesh`. Counts are
heuristic (a few register-reuse false positives), but the offset→field mapping is exact — it lines up with the
header for all 119 entries, the last one (`_magic`) landing at +472, which is the 476-byte struct size.

### The handshake, disassembled

`wifi_osi_funcs_register(osi_funcs)` in `ieee80211_api.o` (net80211), annotated:

```
 1c: entry   a1, 32
 1f: l32r    a9, <g_osi_funcs_p>          ; &g_osi_funcs_p
 24: l32i.n  a10, a9, 0                   ; already registered?
 26: bne     a10, a8, 5e                  ;   -> return 0
 29: bne     a2, a8, 3a                   ; NULL argument?
 2c: l32r    a10, "OS adapter function is NULL"   ; puts(...)  -> 0x102
 3a: l32i.n  a12, a2, 0                   ; funcs->_version
 3c: movi    a11, 9                       ; ESP_WIFI_OS_ADAPTER_VERSION = 9
 3e: beq     a12, a11, 50
 41: ...     "OS adapter function version error! Version %d is expected, but it is %x\n"
 50: l32i    a12, a2, 0x1dc               ; funcs->_magic   (offset 476 = struct end)
 53: l32r    a11, 0xdeadbeaf              ; ESP_WIFI_OS_ADAPTER_MAGIC
 59: bne     a12, a11, 44                 ; "OS adapter function magic error! ..."
 5c: s32i.n  a2, a9, 0                    ; g_osi_funcs_p = funcs
```

So the blob hard-fails with `0x102` (`ESP_ERR_INVALID_ARG`) unless the adapter struct carries version 9 and
magic `0xDEADBEAF` at exactly offset 476 — i.e. the struct layout is ABI-frozen, not a suggestion.

`wifi_osi_ready()` is the trivial companion: `return g_osi_funcs_p != NULL;`.

### The header is fingerprinted too

`esp_wifi_internal_osi_funcs_md5_check(expected)` does `strncmp(expected, g_wifi_osi_funcs_md5, strlen(...))`
and logs `"Invalid OSI esp_wifi_os_adapter.h md5, internal: %s, idf: %s\n"` on mismatch, returning `0x102`.
The string pointer `g_wifi_osi_funcs_md5` is a data symbol the blob defines and ESP-IDF fills in at link time,
so the check pins the exact revision of `wifi_os_adapter.h` that a given blob build accepts. The same pattern
exists for `g_wifi_type_md5`, `g_wifi_crypto_funcs_md5`, `g_esp_wifi_md5`, `g_wifi_he_type_md5`, … (seven
`*_md5_check` entry points in `ieee80211_api.o`).

## 3. Recovered: the 802.11 STA state enum

`ieee80211_sta_new_state(vap, nstate, …)` (3221 bytes, `ieee80211_sta.o`) indexes a string table
`.rodata.state_desc$0` — an 8-pointer array whose addends resolve into `.rodata.str1.1`:

| state | name | | state | name |
|---|---|---|---|---|
| 0 | *(empty, init)* | | 4 | `cac` |
| 1 | `scan` | | 5 | `run` |
| 2 | `auth` | | 6 | `csa` |
| 3 | `assoc` | | 7 | `sleep` |

That is the FreeBSD-derived net80211 state machine (`INIT, SCAN, AUTH, ASSOC, CAC, RUN, CSA, SLEEP`) and it
matches the guard in the code:

```
 29e: bgeui a6, 8, 2ac        ; old state < 8 ?
 2a1: l32r  a5, <state_desc>
 2a4: addx4 a5, a6, a5        ; &state_desc[old]
 2a7: l32i.n a5, a5, 0        ; old state name
 ...
 2d7: s32i  a3, a8, 152       ; vap->iv_state = nstate   (offset 152 in the vap struct)
```

So `iv_state` sits at **offset 152** of the `ieee80211vap`/`ic` structure, and states are 0–7.

## 4. What the blob needs from the open side

1796 undefined symbols for the S3. Grouped by prefix (top): `ieee80211*` 191, `esp_*` 181, `wifi_*` 170,
`pm_*` 126, `g_*` 102, `ic_*` 98, `nan_*` 98, `hal_*` 97, `mesh_*` 58, `cnx_*` 44, `scan_*` 28, `sc_*` 27,
`pp_*` 25, `wDev*` 22. Most of them are cross-library calls (net80211 ↔ pp ↔ mesh); the genuinely external
ones are the `hal_*`/`*_hal_*` register-level HAL, the `ets_delay_us`/`ets_printf` ROM calls, the soft-float
helpers (`__adddf3`, `__divdi3`, `__udivdi3`…), and the NVS wrappers. `libcore.a` is tiny and exists only to
export the NVS glue (`misc_nvs_init/load/restore/deinit`) and the `libcore_reversion_git` version slot.

## 5. API surface leaked by the symbol table

The exported (global) symbols are the internal API the IDF wrapper links against — e.g. `esp_now_init`,
`esp_now_add_peer`, `esp_smartconfig_internal_start`, `esp_wifi_internal_wapi_init`, `esp_wifi_internal_get_mib`,
`esp_wifi_internal_set_retry_counter`, `esp_mesh_*` (491 globals in libmesh alone), `ppAssembleAMPDU`,
`ppAssembleMicHdr`, `ieee80211_*` (851 globals in net80211). Log format strings and tags are readable too
(`.rodata_wlog_debug.N`, `.rodata_wlog_error.N`, `mesh_printf`, `pp_printf`, `net80211_printf`), which makes
the behaviour largely documentable from the binary alone.

## 6. How to reproduce

```bash
git clone --depth 1 https://github.com/espressif/esp32-wifi-lib.git
# xtensa binutils: espressif/crosstool-NG release esp-14.2.0_20241119 (xtensa-esp-elf)
python3 wifi_blob_re.py esp32-wifi-lib <path>/xtensa-esp-elf/bin esp32s3
```

The script (`wifi_blob_re.py`, in this folder) contains the ar/ELF reader and the adapter-offset scanner;
`elfar.py` is the same reader split out for ad-hoc work.

Useful one-liners:

```bash
xtensa-esp-elf-objdump -dr libnet80211.a | grep -B2 -A6 g_osi_funcs_p     # the seam
xtensa-esp-elf-objdump -s -j '.rodata.state_desc$0' ieee80211_sta.o        # state table
xtensa-esp-elf-nm --defined-only libnet80211.a | sort -k3                  # the API surface
```

## 7. Limits of this pass

* No decompiler was used (no Ghidra/IDA in this sandbox, and capstone 5.0.7 has no Xtensa backend), so the
  recovered structure is at the level of symbols, relocations, constants and call sites, not C.
* The adapter-offset counts come from a heuristic register tracker; treat the counts as approximate, the
  offsets as exact.
* `libphy.a` (radio calibration) and `libcoexist.a` are in `espressif/esp-phy-lib` and were not analysed here;
  that is where the 53,286-access PHY init sequence the open-MAC project logged lives.
* The licence is Apache-2.0 "Object" form: reverse engineering is permitted, redistribution of the binaries is
  permitted with the notice, and there is no source to obtain.
