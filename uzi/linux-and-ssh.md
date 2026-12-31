# uzi-linux: a Linux-like edition with SSH

**Status:** requirement added 2026-12-31 — "the OS should be Linux-like, support SSH".
This note works out what that costs and what it forces. It is a design note, not a promise:
the core uzi tiers (T0–T4) in `project.md` are unchanged and stay the smallest thing that
boots; everything here belongs to a second edition, `uzi-linux`.

---

## 1. The conflict to state first

`project.md` §5 says: *no POSIX, no shell, no filesystem, no networking*. SSH needs all four,
and it needs them **on top of the Wi-Fi blobs** (530 KB of vendor flash, measured in
`findings.md`) — because the radio is the only path to a network on this board.

So the requirement does not shrink the core; it adds a second build:

| Edition | What it is | Own code | Vendor flash |
|---|---|---|---|
| `uzi` (core) | T0–T4, the smallest OS: boot, console, heap, tick, scheduler, panic | 1–16 KB | none |
| `uzi-full` | core + every hardware module + self-test | +5–10 KB | none |
| **`uzi-linux`** | Linux-like: POSIX layer, shell, VFS, TCP, SSH server | ~25–35 KB | **530 KB** (Wi-Fi blobs) |

The "smallest theoretically possible" claim survives only for the core. `uzi-linux` is a
normal embedded OS that happens to share the core's boot path and scheduler.

## 2. What "Linux-like" means here, in bytes

The ESP32 has no user/kernel MMU (its MMU is a flash-cache unit), so "Linux-like" cannot mean
protection, paging or privilege rings. It means the *interfaces*:

| Piece | Design | Budget (own code) |
|---|---|---|
| Syscall entry | a table: `read write open close lseek stat ioctl pipe dup2 fork exec waitpid exit kill time nanosleep sbrk` | ~0.5 KB |
| fd table | per-process array of 16 slots pointing at VFS nodes | ~0.3 KB |
| VFS | `/dev` (uart, gpio, null), `/proc` (generated, read-only), `/tmp` (RAM), `/flash` (block FS) | ~1.5 KB |
| Block FS | our own minimal FS (superblock + inode table + dirents) — cheaper than porting LittleFS (~20–40 KB) | ~2–3 KB |
| Process | no COW: `fork` copies the whole image. Viable *only* because uzi images are a few KB; `exec` loads from flash by XIP | ~1–2 KB |
| ELF loader | ET_EXEC only, 1–2 PT_LOAD segments, no relocations, no dynamic linking | ~1 KB |
| Shell | builtins (`cd ls cat echo ps kill reboot`) + external binaries from `/flash` | ~1.5–2 KB |
| libc-ish | our own: `printf`, `malloc`, string ops (we already have a heap in T2) | ~1–2 KB |
| **Total** | | **~9–12 KB** |

Rules kept from the core: freestanding C, no IDF, no FreeRTOS, no newlib, one binary per tier.

## 3. SSH: the cheapest server that a real `ssh` client accepts

Existing servers, for comparison (all assume a POSIX libc and a working TCP stack):

| Server | Size | Notes |
|---|---|---|
| OpenSSH | ~1.2 MB | no |
| libssh (ESP-IDF port) | ~190 KB flash, ~10 KB RAM | ESP32-verified, needs lwIP + mbedTLS |
| Dropbear | ~110 KB static, minimal options | POSIX, forks per connection |
| TinySSH | ~80–130 KB, 63,899 words of code | static memory, no dynamic allocation, pubkey only, needs inetd |
| wolfSSH | 33 KB library minimum | plus wolfCrypt |

For uzi the cheapest is **our own server with one algorithm suite** — the same code the
protocol requires, nothing else:

| Layer | What we implement | Budget |
|---|---|---|
| Transport | version exchange, binary packet protocol, KEXINIT/NEWKEYS, rekey not needed | ~2 KB |
| KEX | `curve25519-sha256` — X25519 (TweetNaCl-style, ~100 lines) + SHA-256 | ~2 KB |
| Host key | `ssh-ed25519` — Ed25519 sign (same field arithmetic as X25519) | ~2.5 KB |
| Cipher | `chacha20-poly1305@openssh.com` — AEAD, one code path for both directions | ~1.5 KB |
| Auth | `publickey` only, one authorized key stored in flash | ~1 KB |
| Channel | one `session` channel, `shell` request, `window-change` ignored | ~1 KB |
| Session I/O | SSH channel ⇄ uzi shell stdin/stdout | ~0.5 KB |
| **Total** | | **~10–12 KB** |

Algorithm choice is not a preference: those three are the modern defaults every current
OpenSSH client offers first, and they share one field implementation (`25519`), so X25519 and
Ed25519 cost one code base between them. No RSA, no DH groups, no HMAC (Poly1305 covers it),
no compression, no agent/X11 forwarding, no SFTP — a `scp` would need a second channel type
and is out of scope.

Speed: on the ESP32's hardware RNG the host key is generated once at first boot and stored in
flash. A 25519 scalar multiply is single-digit milliseconds at 240 MHz, so the handshake is
dominated by the network, not by us.

## 4. TCP: write it, don't port it

lwIP is ~50–100 KB and assumes an OS with its own task model. SSH needs **one** TCP
connection: a listener on 22, sequence/ack bookkeeping, one retransmit timer, window fixed to
a few KB, no congestion control beyond a fixed window.

| Piece | Budget |
|---|---|
| IPv4 + ARP + ICMP (echo only) | ~1.5 KB |
| TCP: handshake, send/recv, retransmit, close | ~2.5 KB |
| **Total** | **~4 KB** |

If a general socket API is later wanted, that is the point to reconsider lwIP.

## 5. The full stack, bottom-up

| Layer | Own code | Vendor flash |
|---|---|---|
| uzi core (boot, console, heap, tick, preemptive scheduler) | 8–16 KB | — |
| Wi-Fi: blob set (`libnet80211`, `libpp`, `libphy`, `librtc`, `libcore`) | ~1–2 KB adapter | 530 KB |
| IPv4/TCP (above) | ~4 KB | — |
| Crypto: X25519, Ed25519, ChaCha20-Poly1305, SHA-256 | ~6 KB | — |
| SSH server | ~10–12 KB | — |
| Linux-like layer (syscalls, VFS, processes, shell, FS) | ~9–12 KB | — |
| **`uzi-linux` total** | **~40–50 KB** | **530 KB** |

RAM: the Wi-Fi blob wants a heap of roughly 50 KB for its buffers (ESP-IDF's own default
configuration); one SSH session is a few KB of state plus its buffers; the shell and VFS are
negligible. Against 520 KB of SRAM that is comfortable, but it is the first uzi build where
RAM, not flash, is the binding constraint.

## 6. What the core has to add first

The Wi-Fi blob's adapter (`g_osi_funcs_p`, 119 fields, version 9, magic `0xDEADBEAF` at
offset 476 — see `esp32_wifi_blob_re_report.md`) needs from the OS: a preemptive scheduler
(T4), a tick, a mutex, a queue, timers, and a heap. In other words: **T4 is a prerequisite for
`uzi-linux`**, and the blob spawns its own tasks, so preemption is mandatory.

Order of work:

- **L0** — T4 lands (preemptive scheduler); record its size.
- **L1** — the syscall/VFS/process layer and a shell, no network. Prove `fork`, `exec`, `pipe`
      and a `/flash` file system with a host-side test image.
- **L2** — the Wi-Fi adapter: implement the ~30 adapter fields the blob actually calls on the
      connect path, bring up an open network, then WPA2 (needs the open-source supplicant —
      a separate, larger block).
- **L3** — IPv4/TCP, `ping` from the shell.
- **L4** — crypto primitives with test vectors; then the SSH transport and handshake; connect
      with `ssh -p 22 user@<ip>`.
- **L5** — auth (authorized key in flash), session channel, shell over SSH; measure the whole
      edition and write the table into `SIZE.md`.

## 7. Risks and open decisions

1. **No memory protection.** One process can corrupt another; "root" is the only user. That is
   a property of the chip, not a choice — state it in the README so nobody thinks it is a
   secure shell.
2. **The blob dependency.** `uzi-linux` cannot be blob-free (see `findings.md`): the PHY
   calibration has no open implementation. The alternative is the esp32-open-mac route, which
   costs our own code instead of 530 KB of flash.
3. **WPA2.** An open network needs no supplicant; WPA2 needs the handshake implementation
   (another few KB of our code, or the open-source `wpa_supplicant` port at ~100 KB+).
4. **Host key storage.** Generated once from the hardware RNG, stored in a flash sector; a
   factory-reset path must regenerate it (and clients will warn about the changed key).
5. **Whether the shell is POSIX-shaped at all** — the alternative is a busybox-like single
   binary with applets; it saves the ELF loader but is less "Linux-like".

---

## 8. Measured reductions (link tests, 2026-12-31)

All figures from `ld --gc-sections` on the ESP32 archives with a stub `main` calling the
connect path (`esp_wifi_init_internal`, `set_mode`, `start`, `set_config`, `connect_internal`).
`xtensa-esp-elf-size` text + data, `libphy.a` included.

| Link | kept text | Δ |
|---|---|---|
| net80211 + pp + core + phy, as shipped | 326,150 B | — |
| + IDF's softap stubs (the `CONFIG_ESP_WIFI_SOFTAP_SUPPORT=n` path) | 288,686 B | −37.5 KB |
| + all 44 weak symbols stubbed (NAN, beacon-offset, `wifi_assert`, …) | 228,214 B | −60.5 KB |
| `librtc.a` | not linked | −22.8 KB |

Notes:

- The weak-symbol override is the only lever that removes code from inside a blob: 44 weak
  symbols in net80211+pp+phy, and IDF's own softap stubs are exactly that trick. Stubbing the
  NAN, beacon-offset and `wifi_assert` families is what the extra 60.5 KB buys; the few hooks
  that must stay real (`wifi_pm_sleep_lock_acquire/release`, `adc2_wifi_acquire/release`,
  `set_xpd_sar`) come back as ~1 KB of our own code.
- `librtc.a` is Bluetooth/coex code (only `coex_bt_high_prio` is referenced by the Wi-Fi side,
  and it can be stubbed), so a Wi-Fi-only `uzi-linux` drops it entirely.
- `libphy.a` is 64.5 KB on disk but gc keeps only ~15 KB of it on the connect path.
- Own code: `-Os -flto` on the freestanding build is worth ~10–20 % (5–9 KB of the 45 KB);
  dropping the ELF loader for a busybox-style single binary saves ~1 KB; a RAM-only `/tmp`
  (no block FS) saves ~2–3 KB.

**Revised total:** ~228 KB of blob + ~40 KB of our code ≈ **~270 KB of flash** (from ~450 KB),
~25 KB of RAM for the blob's own state plus its heap. The remaining big step is the one in
§7: replace net80211+pp with an own 802.11 MAC (esp32-open-mac), which removes ~213 KB of blob
at the cost of ~5–10 KB of our code and most of the feature set.

---

## 9. If SSH is too large: an own control protocol

The requirement is "a method to control it from anywhere", not "SSH". SSH's cost is not the
transport — it is interop with every client: key exchange, host keys, algorithm negotiation,
channel multiplexing. A pre-shared-key stream protocol does the same job for a fraction.

| Option | Crypto | Own code | What you get |
|---|---|---|---|
| Telnet (the ESPTO bridge idea) | none | ~0.3 KB | plaintext on the wire — LAN only, no auth |
| **PSK stream** (ChaCha20-Poly1305 + SHA-256) | ~2 KB | ~2.5 KB | encrypted, authenticated, replay-proof; no forward secrecy |
| PSK + X25519 ephemeral | ~4 KB | ~4.5 KB | adds forward secrecy |
| SSH subset (§3) | ~6.5 KB | ~12 KB | OpenSSH interop |

### The protocol (uzic — uzi control)

- **Key**: a 128-bit PSK in flash, set at build time or through the console.
- **Handshake**: C→D 16-byte nonce; D→C 16-byte nonce + a Poly1305 tag under the PSK.
  Session keys `k_c2d = SHA256(PSK ‖ nc ‖ nd ‖ 1)`, `k_d2c = SHA256(PSK ‖ nc ‖ nd ‖ 2)`.
  A bad tag is dropped; one attempt per second per peer.
- **Frames**: `[u16 len][ciphertext][16-byte tag]`, nonce = 4-byte counter ‖ 8 zero bytes,
  a separate counter per direction — no nonce reuse, no replay.
- **Payload**: the console byte stream, plus three control escapes: resize (w, h), signal
  (Ctrl-C), exit. That is the whole "shell session" — no channels, no window management.
- **Auth**: the PSK is the auth. No user names, no keys, no password.

### "From anywhere" without a public IP

The device sits behind a home NAT, so "anywhere" needs one of:

1. **LAN only** — connect to the device's IP, port 2323 (needs DHCP or a static address).
2. **Relay** — the device dials out to a TCP endpoint we run (a small server, not on the
   device); the relay joins the two streams. Device side: a TCP client + reconnect loop, ~0.5 KB.
   The stream is already encrypted, so the relay never sees plaintext.
3. **Port forward** on the router to the device's address — no device code at all.

No extra crypto is needed for 2 or 3: the PSK stream is end-to-end.

### What it saves

Own code drops from ~45 KB to ~30 KB (SSH's 12 KB, X25519 2 KB and Ed25519 2.5 KB out; the
2.5 KB protocol in), so `uzi-linux` lands at **~262 KB of flash** (232 KB blob + ~30 KB ours).
The cost is the loss of OpenSSH interop: the client is our own, on the other end.
