# findings.md — the size-reduction analysis checked against the blobs

Everything below was measured on 2026-12-31 against `espressif/esp32-wifi-lib` @ master (target `esp32`),
`espressif/esp-phy-lib`, `espressif/esp-coex-lib`, and ESP-IDF master (`components/esp_wifi/Kconfig`,
`CMakeLists.txt`, `src/wifi_init.c`, `test_md5/test_md5.sh`, `docs/en/api-guides/performance/size.rst`).

---

## 1. Verdict on the report's claims

| # | Claim | Verdict | Evidence |
|---|---|---|---|
| 1 | Archive size is misleading; `libnet80211.a` is 1.9 MB but only ~201 KB is `.text` | **Correct** (201 KB is the esp32s3 figure; ESP32 is 275 KB) | measured: esp32 `.text` 282,125 B, `.rodata` 61,545 B, total alloc 336.8 KB |
| 2 | ESP-IDF links object-by-object with `--gc-sections`, so unused code is dropped | **Correct**, and it is per *function* | every function has its own section `.text.<fn>`; measured below |
| 3 | The size levers are (a) which objects get pulled, (b) the `.rodata_wlog_*` log strings, (c) the BT stack | (a) yes, (c) untested here, **(b) overstated** | wlog is 61.7 KB across all 7 esp32 archives (56.6 KB in net80211+pp); a connect-path link keeps 42.9 KB of it = 13% of the 341 KB of non-bss code kept. Not "enormous" |
| 4 | `CONFIG_LOG_DEFAULT_LEVEL_NONE` removes log strings from the blobs | **Wrong** | the blobs are precompiled with their log strings baked in; IDF filters the level at *runtime* in the adapter (`_log_writev`). The strings stay in flash |
| 5 | The blobs are ABI-frozen: version 9 + magic `0xDEADBEAF` + seven MD5 header checks | **Correct on the handshake, wrong on the count and the mechanism** | 9 md5 constants are checked by `test_md5.sh` (7 `*_md5_check` functions in net80211); they are **build-time tests** that hash the IDF headers, not runtime self-checks, and they do not hash the blob |
| 6 | "You can't patch out features inside the blob; you can only stop the linker from including it" | **Half right** | you cannot recompile it, but the blob deliberately exposes **39 weak symbols** (esp32 net80211) that IDF stubs override — that is how `CONFIG_ESP_WIFI_SOFTAP_SUPPORT=n` actually removes code |
| 7 | "No LTO, no -Os recompilation, no binary patching" | **Correct for recompilation**; patching is legal (Apache-2.0 object form) and nothing in the blob detects it | the md5 checks hash the headers, not the binaries |
| 8 | `libphy.a` and `libcoexist.a` both live in `esp-phy-lib` | **Wrong for coex** | `libphy.a`, `librtc.a`, `librftest.a` → `espressif/esp-phy-lib`; `libcoexist.a` → `espressif/esp-coex-lib` |
| 9 | "If you run WiFi or BLE only, make sure coexistence isn't linked" | **Already automatic** | `CONFIG_ESP_COEX_SW_COEXIST_ENABLE` depends on `(ESP_WIFI_ENABLED && BT_ENABLED)` etc.; a Wi-Fi-only build never sets it, so `libcoexist.a` is not linked |
| 10 | Classic ESP32 carries the smallest blob set; C5/S31 carry 802.11ax/TWT/NAN | **Correct** | measured `.text`: esp32 477 KB, esp32s3 464 KB, esp32c6 659 KB, esp32c5 751 KB, esp32s31 735 KB |

## 2. The sdkconfig flags: which exist, which do nothing

Checked against `components/esp_wifi/Kconfig` (1003 lines) and `esp_wifi.h`'s `WIFI_INIT_CONFIG_DEFAULT`.

| Flag proposed | Exists? | What it actually does |
|---|---|---|
| `CONFIG_ESP_WIFI_ENABLE_MESH` | **No such symbol** | mesh is gated by `CONFIG_SOC_WIFI_MESH_SUPPORT` (a SoC capability) in `components/esp_wifi/CMakeLists.txt`, so `libmesh.a` is always *linked* on ESP32; it is dropped only by gc when nothing references `esp_mesh_*` |
| `CONFIG_ESP_WIFI_NAN_ENABLED` | **No such symbol** | real ones: `ESP_WIFI_NAN_SYNC_ENABLE`, `ESP_WIFI_NAN_SECURITY`, `ESP_WIFI_NAN_USD_ENABLE`, `ESP_WIFI_NAN_PAIRING` |
| `CONFIG_ESP_WIFI_ENABLE_WPA3` | **No such symbol** | real: `ESP_WIFI_ENABLE_WPA3_SAE` (+ `_SAE_H2E`, `_SAE_PK`, `_OWE_STA`) |
| `CONFIG_ESP_WIFI_SOFTAP_SUPPORT` | yes | **does shrink**: `wifi_init.c` defines weak-overriding stubs (`net80211_softap_funcs_init`, `ieee80211_pwrsave`, `cnx_node_remove`, `ieee80211_set_tim`, …) so the blob versions are dropped |
| `CONFIG_ESP_WIFI_ENABLE_WPS` | **No such symbol** | real: `ESP_WIFI_WPS_SOFTAP_REGISTRAR`, `ESP_WIFI_WPS_STRICT`, `ESP_WIFI_WPS_PASSPHRASE`, `ESP_WIFI_WPS_RECONNECT_ON_FAIL` |
| `CONFIG_ESP_WIFI_AMPDU_TX` / `_RX` | names are `ESP_WIFI_AMPDU_TX_ENABLED` / `_RX_ENABLED` | **runtime config only**: they fill `wifi_init_config_t.ampdu_tx_enable` in `WIFI_INIT_CONFIG_DEFAULT`. No blob code is removed |
| `CONFIG_ESP_WIFI_IRAM_OPTIMIZATION` | name is `ESP_WIFI_IRAM_OPT` | a **placement** option (`linker.lf` moves functions into IRAM); trades RAM, removes no flash |
| `CONFIG_LOG_DEFAULT_LEVEL_NONE` | yes | filters IDF-side logs at runtime; **does not** remove the blob's `.rodata_wlog_*` strings |
| BT: `BT_CLASSIC_ENABLED=n`, `BT_NIMBLE_ENABLED=y`, `BT_NIMBLE_MAX_CONNECTIONS`, `BT_NIMBLE_ROLE_*`, `BT_MESH_ENABLED` | exist | not verified here — the BT libs (`esp32-bt-lib`) were not part of the pass |

**The authoritative list** is ESP-IDF's own size guide (`docs/en/api-guides/performance/size.rst`), which names
exactly four Wi-Fi options that "save some Wi-Fi binary size": `ESP_WIFI_ENABLE_WPA3_SAE`,
`ESP_WIFI_SOFTAP_SUPPORT`, `ESP_WIFI_ENTERPRISE_SUPPORT`, `ESP_WIFI_ENABLE_SAE_H2E`.

## 3. New measurements: what a link actually keeps

Experiment (scripts below): extract the ESP32 objects, stub the 75 external symbols that net80211+pp+core
need, then `ld --gc-sections` with different entry points. Sizes are `xtensa-esp-elf-size` `.text`+`.data`.

| Entry point referenced | kept `.text` | kept `.data` | kept `.bss` |
|---|---|---|---|
| nothing (`main` empty) | 5 B | 0 | 0 |
| `esp_wifi_init_internal` only | 233,934 B | 3,502 | 12,016 |
| init + `esp_wifi_start` + `esp_wifi_scan_start` | 303,071 B | 3,795 | 13,968 |
| init + `set_mode` + `start` + `set_config` + `connect_internal` | 310,736 B | 3,795 | 13,988 |
| the above + scan + disconnect | 314,954 B | 3,795 | 13,996 |

The three core libraries hold 440 KB of alloc sections (net80211 336.8 + pp 92.6 + core 0.4); the
connect-path link keeps 341 KB of non-bss and drops 100 KB (1295 of 6487 sections discarded by gc).
Breakdown of what it keeps: `.text` 243.0 KB, **wlog 42.9 KB**, `.rodata` 9.1 KB, other (literals, dram) 45.0 KB,
`.bss` 13.9 KB.

**External ABI surface is tiny for the core:** net80211 + pp + core need only **75** symbols from outside
(`ets_*`, the `__adddf3`/`__divdi3` soft-float helpers, libc, and the adapter). The 1,796-symbol figure from the
first report was for the full 7-library esp32s3 set (mesh, smartconfig, espnow, wapi included).

**`CONFIG_APP_NO_BLOBS` exists** in the root Kconfig: "disables the linking of binary libraries … Wi-Fi/Bluetooth
will not work". It is an off switch, not a size lever.

## 4. The mechanism the report missed: weak symbols

`xtensa-esp-elf-nm --defined-only libnet80211.a` shows **39 weak (`W`) symbols** on esp32, e.g.
`net80211_softap_funcs_init`, `ieee80211_pwrsave`, `ieee80211_set_tim`, `cnx_node_remove`, `add_mic_ie_bip`,
`ieee80211_alloc_proberesp`, `ieee80211_beacon_construct`, `hostap_add_in_mac_list`, `wifi_create_nan`.
`wifi_init.c` defines strong stubs with the same names under `#ifndef CONFIG_ESP_WIFI_SOFTAP_SUPPORT`, so the
linker takes IDF's stub and gc-sections then throws the blob's function away. That is the only mechanism by
which a Kconfig flag removes code *from inside* a blob — and it is why the four Wi-Fi flags above work.

## 5. What the md5 checks really are

`components/esp_wifi/test_md5/test_md5.sh` links the archives with `-u g_esp_wifi_md5 -u g_wifi_osi_funcs_md5 …`
and reads each string with gdb, comparing it to `md5sum <header> | cut -c 1-7` — **the first 7 hex characters**
of the md5 of the IDF header. Nine headers are checked: `esp_wifi.h`, `esp_wifi_he.h`, `wifi_os_adapter.h`,
`esp_wifi_crypto_types.h`, `esp_wifi_types.h`, `esp_wifi_types_generic.h`, `esp_wifi_types_native.h`,
`esp_wifi_he_types.h`, `esp_wifi_driver.h`.

So: a build-time consistency test between the headers and the blob, run in CI, not a runtime check, and it
hashes the header text — not the blob. Patching the blob does not trip it.

## 6. Corrections to the "realistic expectation"

The 300–500 KB figure was an estimate. Measured anchors from the esp32 archives (alloc sizes, before gc):

| library | flash | dropped by gc if unused |
|---|---|---|
| `libmesh.a` | 223.7 KB | yes — nothing references `esp_mesh_*` in a plain STA app |
| `libsmartconfig.a` | 45.8 KB | yes |
| `libespnow.a` | 12.2 KB | yes |
| `libwapi.a` | 11.0 KB | yes |
| `libnet80211.a` | 336.8 KB | no — the core of any Wi-Fi app |
| `libpp.a` | 92.6 KB | no |
| `libphy.a` | 64.5 KB | no |
| `librtc.a` | 22.8 KB | no |
| `libcoexist.a` | 13.1 KB | not linked in a Wi-Fi-only build anyway |
| `libcore.a` | 0.4 KB | no |

The largest Wi-Fi-side saving therefore comes from **not calling** mesh/smartconfig/espnow/wapi (≈ 290 KB
droppable), not from any Kconfig flag; the four Wi-Fi flags are worth "some" size each (IDF's wording).
The BT side (Bluedroid → NimBLE, dropping BT Classic) is where the big numbers live, and it was not measured
in this pass.

## 7. How to reproduce

```bash
# 1. footprint per library (alloc sections)
python3 wifi_blob_re.py esp32-wifi-lib <path>/xtensa-esp-elf/bin esp32

# 2. gc-sections link test
xtensa-esp-elf-ar x esp32-wifi-lib/esp32/libnet80211.a   # same for pp, core
xtensa-esp-elf-nm --defined-only *.o | awk 'NF==3{print $3}' | sort -u > def.txt
xtensa-esp-elf-nm --undefined-only *.o | awk '{print $2}' | sort -u > und.txt
comm -23 und.txt def.txt > need.txt        # 75 symbols -> stub.c: "void NAME(void){}"
export XTENSA_GNU_CONFIG=<toolchain>/lib/xtensa_esp32.so   # little-endian dynamic config
xtensa-esp-elf-gcc -c -Os -mtext-section-literals -ffunction-sections -fdata-sections stub.c -o stub.o
xtensa-esp-elf-ld -EL --gc-sections -e main_entry --unresolved-symbols=ignore-all -o t.elf *.o stub.o v.o
xtensa-esp-elf-size t.elf

# 3. weak symbols
xtensa-esp-elf-nm --defined-only esp32-wifi-lib/esp32/libnet80211.a | grep ' W '

# 4. the authoritative size guide
#    docs/en/api-guides/performance/size.rst (esp-idf)
```
