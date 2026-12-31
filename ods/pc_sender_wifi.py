r"""
Windows PC -> ESP32 SH1106 OLED image streamer over Wi-Fi (Optimized for 30 FPS).

Install:
    py -m pip install pillow numpy

Run:
    py pc_sender_wifi.py --ip 192.168.0.119 --image .\photo.jpg
    py pc_sender_wifi.py --ip 192.168.0.119 --image .\photo.jpg --repeat --fps 30
"""

import argparse
import ctypes
import os
import socket
import sys
import time
from pathlib import Path

from PIL import Image, ImageOps

try:
    import numpy as np
    HAS_NUMPY = True
except ImportError:
    HAS_NUMPY = False

WIDTH = 128
HEIGHT = 64
MAGIC = b"IMG1"
PING = b"PING"
ACK = b"ACK\n"
PONG = b"PONG\n"
FRAME_SIZE = WIDTH * HEIGHT // 8

# Pre-computed bit weights for vectorized MONO_VLSB packing (8 vertical bits per byte)
if HAS_NUMPY:
    _WEIGHTS = (1 << np.arange(8, dtype=np.uint8))[:, None]


def image_to_frame(path, threshold=128):
    """
    Ultra-fast image loader & converter to MicroPython MONO_VLSB layout.
    Vectorized with NumPy (<0.5ms on Windows PC) with pure-Python fallback.
    """
    image = Image.open(path).convert("L")
    image = ImageOps.fit(
        image,
        (WIDTH, HEIGHT),
        method=Image.Resampling.BILINEAR,
        centering=(0.5, 0.5)
    )

    if HAS_NUMPY:
        arr = (np.asarray(image) >= threshold).reshape(8, 8, WIDTH)
        return (arr * _WEIGHTS).sum(axis=1, dtype=np.uint8).tobytes()

    # Pure Python fallback
    pixels = image.load()
    frame = bytearray(FRAME_SIZE)
    for y in range(HEIGHT):
        for x in range(WIDTH):
            if pixels[x, y] >= threshold:
                index = (y // 8) * WIDTH + x
                frame[index] |= 1 << (y & 7)
    return bytes(frame)


def main():
    parser = argparse.ArgumentParser(description="Stream images to ESP32 SH1106 OLED over Wi-Fi (30 FPS)")
    parser.add_argument("--ip", required=True, help="ESP32 IP shown on OLED")
    parser.add_argument("--port", type=int, default=5000, help="ESP32 TCP port (default 5000)")
    parser.add_argument("--image", required=True, type=Path, help="Path to image file")
    parser.add_argument("--fps", type=float, default=30.0, help="Target FPS (default 30.0)")
    parser.add_argument("--threshold", type=int, default=128, help="Monochrome threshold 0-255 (default 128)")
    parser.add_argument("--repeat", action="store_true", help="Continuously send frames at target FPS")
    args = parser.parse_args()

    if not args.image.is_file():
        raise SystemExit(f"Image file not found: {args.image}")
    if args.fps <= 0:
        raise SystemExit("--fps must be greater than zero")
    if not 0 <= args.threshold <= 255:
        raise SystemExit("--threshold must be 0..255")

    # Request 1ms timer resolution on Windows for accurate 30 FPS pacing
    is_windows = (os.name == "nt")
    if is_windows:
        try:
            ctypes.windll.winmm.timeBeginPeriod(1)
        except Exception:
            pass

    target_interval = 1.0 / args.fps
    cached_signature = None
    cached_frame = None
    cached_packet = None

    sock = None
    last_send_time = time.perf_counter()
    frame_count = 0
    fps_start_time = time.perf_counter()
    last_report_time = time.perf_counter()
    last_report_frame = 0

    print(f"Target ESP32   : {args.ip}:{args.port}")
    print(f"Source Image   : {args.image.resolve()}")
    print(f"Streaming mode : {'continuous repeat @ ' + str(args.fps) + ' FPS' if args.repeat else 'watch for file modifications'}")
    print(f"Conversion engine: {'NumPy Vectorized (High Performance)' if HAS_NUMPY else 'Standard PIL'}")
    print("Press Ctrl+C to stop.\n")

    try:
        while True:
            # 1. Maintain TCP connection
            if sock is None:
                try:
                    print(f"Connecting to ESP32 at {args.ip}:{args.port}...")
                    sock = socket.create_connection((args.ip, args.port), timeout=5.0)
                    sock.settimeout(5.0)
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    cached_signature = None
                    last_send_time = time.perf_counter()
                    frame_count = 0
                    fps_start_time = time.perf_counter()
                    last_report_time = time.perf_counter()
                    last_report_frame = 0
                    next_frame_time = time.perf_counter()
                    print(f"Successfully connected to ESP32 ({args.ip}:{args.port})!\n")
                except OSError as exc:
                    print(f"Connection failed: {exc} - retrying in 2 seconds...")
                    time.sleep(2)
                    continue

            # 2. Check File & Transmit
            try:
                stat = args.image.stat()
                signature = (stat.st_mtime_ns, stat.st_size)
                is_file_changed = (signature != cached_signature)
                should_send = is_file_changed or args.repeat
                now = time.perf_counter()

                if should_send:
                    # Update cache if file changed
                    if is_file_changed or cached_packet is None:
                        cached_frame = image_to_frame(args.image, args.threshold)
                        cached_packet = MAGIC + cached_frame
                        cached_signature = signature

                    t_start = time.perf_counter()

                    # Send pre-assembled frame packet (1028 bytes)
                    sock.sendall(cached_packet)

                    # Wait for ACK from ESP32 (synchronous confirmation)
                    ack = sock.recv(len(ACK))
                    if ack != ACK:
                        raise ConnectionError(f"Invalid ACK received: {ack!r}")

                    t_roundtrip = (time.perf_counter() - t_start) * 1000.0  # ms
                    last_send_time = now
                    frame_count += 1

                    # Log every 30 frames (or ~1 sec) so print I/O does not bottleneck 30 FPS
                    if frame_count - last_report_frame >= int(args.fps) or (now - last_report_time) >= 1.0:
                        window_frames = frame_count - last_report_frame
                        window_time = now - last_report_time
                        window_fps = window_frames / window_time if window_time > 0 else 0.0
                        total_elapsed = now - fps_start_time
                        avg_fps = frame_count / total_elapsed if total_elapsed > 0 else 0.0
                        print(f"[{frame_count:05d}] {args.image.name} ({len(cached_frame)} bytes) | Last ACK: {t_roundtrip:4.1f}ms | Rate: {window_fps:4.1f} FPS (Avg {avg_fps:4.1f})", flush=True)
                        last_report_frame = frame_count
                        last_report_time = now

                    # Sub-millisecond accurate pacing to achieve target FPS
                    next_frame_time += target_interval
                    t_remaining = next_frame_time - time.perf_counter()
                    if t_remaining > 0.002:
                        time.sleep(t_remaining - 0.001)
                    # Busy-wait remainder for microsecond precision
                    while time.perf_counter() < next_frame_time:
                        pass
                    # If network jitter caused backlog > 2 frames, gently catch up
                    if time.perf_counter() - next_frame_time > (2 * target_interval):
                        next_frame_time = time.perf_counter()

                else:
                    # Idle: send a keepalive ping every 3 seconds to keep connection alive
                    if now - last_send_time >= 3.0:
                        sock.sendall(PING)
                        pong = sock.recv(len(PONG))
                        if pong != PONG:
                            raise ConnectionError(f"Keepalive failed, got {pong!r}")
                        last_send_time = now
                    time.sleep(0.01)

            except (OSError, ConnectionError) as exc:
                print(f"\n[Warning] Connection lost: {exc}")
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                try:
                    sock.close()
                except OSError:
                    pass
                sock = None
                cached_signature = None
                time.sleep(2)

    except KeyboardInterrupt:
        print("\nStopped by user.")
    finally:
        if sock:
            try:
                sock.close()
            except OSError:
                pass
        if is_windows:
            try:
                ctypes.windll.winmm.timeEndPeriod(1)
            except Exception:
                pass


if __name__ == "__main__":
    main()
