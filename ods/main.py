"""
ESP32 Wi-Fi image receiver for SH1106 128x64 OLED.
Board: classic ESP32, MicroPython v1.29.0
OLED: SDA=GPIO21, SCL=GPIO22, I2C=0x3C

Upload wifi_config.py, sh1106.py and this file as main.py.
USB remains available for mpremote/REPL. No UART is used for image data.
"""

import errno
import gc
import machine
import network
import socket
import time

import sh1106
import wifi_config

WIDTH = 128
HEIGHT = 64
FRAME_SIZE = WIDTH * HEIGHT // 8  # 1024 bytes
MAGIC_IMG = b"IMG1"
MAGIC_PING = b"PING"
ACK = b"ACK\n"
PONG = b"PONG\n"
PORT = 5000

# Timeout error codes across MicroPython ports
TIMEOUT_ERRNOS = (errno.ETIMEDOUT, errno.EAGAIN, 110, 116, "timed out")

# 1. Initialize OLED on I2C (1MHz Fast-mode Plus for ~14.4ms refresh)
i2c = machine.I2C(0, scl=machine.Pin(22), sda=machine.Pin(21), freq=1000000)
oled = sh1106.SH1106_I2C(WIDTH, HEIGHT, i2c, addr=0x3C)
oled.sleep(False)
oled.fill(0)
oled.text("WIFI IMAGE RX", 0, 0)
oled.text("Starting...", 0, 18)
oled.show(True)

# 2. Wi-Fi Management
wlan = network.WLAN(network.STA_IF)


def show_status(line1, line2="", line3="", line4=""):
    oled.fill(0)
    if line1:
        oled.text(str(line1)[:16], 0, 0)
    if line2:
        oled.text(str(line2)[:16], 0, 18)
    if line3:
        oled.text(str(line3)[:16], 0, 36)
    if line4:
        oled.text(str(line4)[:16], 0, 52)
    oled.show(True)


def ensure_wifi():
    """Ensure Wi-Fi is connected; attempt reconnection if lost."""
    if not wlan.active():
        wlan.active(True)
    if wlan.isconnected():
        return True

    print("[Wi-Fi] Connecting to", wifi_config.SSID, "...")
    show_status("WIFI CONNECTING", wifi_config.SSID)
    wlan.connect(wifi_config.SSID, wifi_config.PASSWORD)

    start = time.ticks_ms()
    while not wlan.isconnected():
        if time.ticks_diff(time.ticks_ms(), start) > 20000:
            print("[Wi-Fi] Connection timed out!")
            show_status("WIFI FAILED", "Check config", "Retrying...")
            return False
        time.sleep_ms(250)

    ip = wlan.ifconfig()[0]
    print("[Wi-Fi] Connected! IP:", ip)
    show_status("WIFI CONNECTED", ip, "Port: 5000", "Ready")
    return True


# Initial Wi-Fi connection
while not ensure_wifi():
    time.sleep(2)

ip = wlan.ifconfig()[0]
print("ESP32 IP:", ip)


def read_exact_into(conn, buf, offset, count, idle_allowed=False):
    """
    Read count bytes into buf[offset:offset+count].
    - If idle_allowed=True and 0 bytes have arrived yet: returns None on socket timeout.
    - Returns True if count bytes were received successfully.
    - Returns False on EOF (peer closed connection).
    - Raises OSError on socket error or timeout mid-frame.
    """
    mv = memoryview(buf)
    read_total = 0
    while read_total < count:
        try:
            n = conn.readinto(mv[offset + read_total : offset + count])
        except OSError as e:
            if e.args[0] in TIMEOUT_ERRNOS:
                if idle_allowed and read_total == 0:
                    return None  # Normal idle timeout waiting for new data
            raise
        if n == 0 or n is None:
            return False  # Peer closed connection
        read_total += n
    return True


def create_server_socket():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    except Exception:
        pass
    srv.bind(("0.0.0.0", PORT))
    srv.listen(1)
    srv.settimeout(1.5)  # Periodic timeout so accept() yields for Wi-Fi check
    return srv


# Pre-allocated buffers to prevent heap churn & GC pauses during streaming
header_buf = bytearray(4)
# Direct access to the display buffer for zero-copy reception
display_buf = oled.renderbuf

server = None

while True:
    try:
        # Check Wi-Fi state periodically
        if not wlan.isconnected():
            if server:
                try:
                    server.close()
                except Exception:
                    pass
                server = None
            ensure_wifi()
            continue

        if server is None:
            server = create_server_socket()
            ip = wlan.ifconfig()[0]
            print("[Server] Listening on {}:{}".format(ip, PORT))
            show_status("WAITING FOR PC", ip, "Port: 5000")

        conn = None
        addr = None
        try:
            conn, addr = server.accept()
        except OSError as e:
            if e.args[0] in TIMEOUT_ERRNOS:
                continue
            print("[Server] Accept error:", e)
            time.sleep_ms(200)
            continue

        # Client connected!
        print("[Server] PC connected from:", addr)
        conn.settimeout(2.0)  # 2.0s timeout per read chunk
        try:
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except Exception:
            pass
        show_status("PC CONNECTED", addr[0], "Receiving...")
        frame_count = 0

        try:
            while True:
                # 1. Read 4-byte header (idle_allowed=True while waiting between frames)
                try:
                    status = read_exact_into(conn, header_buf, 0, 4, idle_allowed=True)
                except OSError as e:
                    print("[Server] Socket error waiting for header:", e)
                    break

                if status is None:
                    # Idle timeout: verify Wi-Fi is still intact and keep waiting
                    if not wlan.isconnected():
                        print("[Server] Wi-Fi lost while idle")
                        break
                    continue

                if status is False:
                    print("[Server] Client closed connection (EOF)")
                    break

                # 2. Process Header
                if header_buf == MAGIC_IMG:
                    # Read 1024-byte image frame directly into OLED buffer (zero copy)
                    try:
                        ok = read_exact_into(conn, display_buf, 0, FRAME_SIZE, idle_allowed=False)
                    except OSError as e:
                        print("[Server] Timeout or error reading frame payload:", e)
                        break

                    if not ok:
                        print("[Server] Connection severed mid-frame")
                        break

                    # Overlap: Send ACK immediately so network transit runs in parallel with I2C refresh
                    try:
                        conn.write(ACK)
                    except OSError as e:
                        print("[Server] Failed to send ACK:", e)
                        break

                    # Fast hardware I2C push (~16.8ms at 800kHz)
                    oled.show_fast()
                    frame_count += 1

                    # Trigger quick GC every 120 frames (~4s at 30 FPS)
                    if frame_count % 120 == 0:
                        gc.collect()

                elif header_buf == MAGIC_PING:
                    # Keepalive ping from PC
                    try:
                        conn.write(PONG)
                    except OSError as e:
                        print("[Server] Failed to send PONG:", e)
                        break

                else:
                    print("[Server] Unknown header received:", bytes(header_buf))
                    break

        except Exception as e:
            print("[Server] Client session error:", e)
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
            print("[Server] Client disconnected. Total frames received:", frame_count)
            gc.collect()
            show_status("WAITING FOR PC", ip, "Frames: " + str(frame_count))

    except Exception as e:
        print("[Server] Unexpected error in main loop:", e)
        time.sleep(1)
        if server:
            try:
                server.close()
            except Exception:
                pass
            server = None
