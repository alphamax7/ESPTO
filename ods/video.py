"""
Windows PC -> ESP32 SH1106 OLED video streamer over Wi-Fi.

Install:
    py -m pip install opencv-python numpy pillow

Run:
    py pc_sender_video.py --ip 192.168.0.119 --video .\clip.mp4 --fps 10
    py pc_sender_video.py --ip 192.168.0.119 --video .\clip.mp4 --fps 15 --loop --dither

Playback stays in real time: if the ESP32/Wi-Fi can't keep up with --fps,
source frames are dropped instead of the video slowing down
(use --no-drop to send every frame at whatever speed the link allows).
"""

import argparse
import socket
import time
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

WIDTH = 128
HEIGHT = 64
MAGIC = b"IMG1"
ACK = b"ACK\n"
FRAME_SIZE = WIDTH * HEIGHT // 8

# Bit weights for MONO_VLSB packing: bit (y & 7) inside each byte
_BIT_WEIGHTS = (1 << np.arange(8, dtype=np.uint16)).reshape(1, 8, 1)


def frame_to_packet(bgr, threshold=128, dither=False, contain=False, invert=False):
    """Convert an OpenCV BGR frame into a 1024-byte MONO_VLSB buffer."""
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape
    target_ratio = WIDTH / HEIGHT

    if contain:
        # Letterbox: fit whole frame, pad with black
        scale = min(WIDTH / w, HEIGHT / h)
        nw, nh = max(1, int(w * scale)), max(1, int(h * scale))
        small = cv2.resize(gray, (nw, nh), interpolation=cv2.INTER_AREA)
        canvas = np.zeros((HEIGHT, WIDTH), dtype=np.uint8)
        y0, x0 = (HEIGHT - nh) // 2, (WIDTH - nw) // 2
        canvas[y0:y0 + nh, x0:x0 + nw] = small
        gray = canvas
    else:
        # Cover: center-crop to 2:1 then resize
        if w / h > target_ratio:
            new_w = int(h * target_ratio)
            x0 = (w - new_w) // 2
            gray = gray[:, x0:x0 + new_w]
        else:
            new_h = int(w / target_ratio)
            y0 = (h - new_h) // 2
            gray = gray[y0:y0 + new_h, :]
        gray = cv2.resize(gray, (WIDTH, HEIGHT), interpolation=cv2.INTER_AREA)

    if dither:
        img = Image.fromarray(gray).convert("1", dither=Image.Dither.FLOYDSTEINBERG)
        bits = np.array(img, dtype=bool)
    else:
        bits = gray >= threshold

    if invert:
        bits = ~bits

    # (64,128) -> (8 pages, 8 bits, 128 cols) -> pack bits into bytes per page/column
    pages = bits.reshape(HEIGHT // 8, 8, WIDTH).astype(np.uint16)
    packed = (pages * _BIT_WEIGHTS).sum(axis=1).astype(np.uint8)
    return MAGIC + packed.tobytes()


def recv_exact(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("Socket closed by ESP32")
        buf += chunk
    return buf


def connect(ip, port):
    sock = socket.create_connection((ip, port), timeout=5.0)
    sock.settimeout(5.0)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    return sock


def main():
    parser = argparse.ArgumentParser(description="Stream a video to ESP32 SH1106 OLED over Wi-Fi")
    parser.add_argument("--ip", required=True, help="ESP32 IP shown on OLED")
    parser.add_argument("--port", type=int, default=5000, help="ESP32 TCP port (default 5000)")
    parser.add_argument("--video", required=True, type=Path, help="Path to video file")
    parser.add_argument("--fps", type=float, default=10.0, help="Target output FPS (default 10)")
    parser.add_argument("--threshold", type=int, default=128, help="Monochrome threshold 0-255 (default 128)")
    parser.add_argument("--dither", action="store_true", help="Floyd-Steinberg dithering (better for photos/video)")
    parser.add_argument("--contain", action="store_true", help="Letterbox instead of center-crop")
    parser.add_argument("--invert", action="store_true", help="Invert black/white")
    parser.add_argument("--loop", action="store_true", help="Loop the video forever")
    parser.add_argument("--no-drop", action="store_true",
                        help="Send every frame at the given FPS; video slows down if link is slower")
    args = parser.parse_args()

    if not args.video.is_file():
        raise SystemExit(f"Video file not found: {args.video}")
    if args.fps <= 0:
        raise SystemExit("--fps must be greater than zero")
    if not 0 <= args.threshold <= 255:
        raise SystemExit("--threshold must be 0..255")

    cap = cv2.VideoCapture(str(args.video))
    if not cap.isOpened():
        raise SystemExit(f"Could not open video: {args.video}")

    src_fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    interval = 1.0 / args.fps
    drop = not args.no_drop

    print(f"Target ESP32 : {args.ip}:{args.port}")
    print(f"Video        : {args.video.resolve()}")
    print(f"Source       : {src_fps:.2f} FPS, {total} frames")
    print(f"Output       : {args.fps} FPS ({'drop frames to stay in sync' if drop else 'send every frame'})")
    print("Press Ctrl+C to stop.\n")

    sock = None
    src_pos = 0            # index of the next source frame cap.read() will return
    video_clock0 = 0.0     # perf_counter() value corresponding to video time 0
    next_send = 0.0
    sent = 0
    skipped = 0
    stat_start = time.perf_counter()
    stat_sent = 0

    try:
        while True:
            # 1. Ensure connection
            if sock is None:
                try:
                    print(f"Connecting to ESP32 at {args.ip}:{args.port}...")
                    sock = connect(args.ip, args.port)
                    print("Connected.\n")
                    now = time.perf_counter()
                    video_clock0 = now - src_pos / src_fps   # resume where we left off
                    next_send = now
                    stat_start, stat_sent = now, 0
                except OSError as exc:
                    print(f"Connection failed: {exc} - retrying in 2 seconds...")
                    time.sleep(2)
                    continue

            # 2. Pace output
            now = time.perf_counter()
            if now < next_send:
                time.sleep(next_send - now)
                now = time.perf_counter()
            next_send = max(next_send + interval, now)

            # 3. Pick the source frame
            if drop:
                desired = int((now - video_clock0) * src_fps)
                if desired < src_pos:
                    continue  # source slower than output FPS; wait for a new frame
                for _ in range(desired - src_pos):
                    if not cap.grab():
                        break
                    skipped += 1
                src_pos = desired
            ok, frame = cap.read()
            if not ok:
                if args.loop:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    src_pos = 0
                    video_clock0 = time.perf_counter()
                    next_send = video_clock0
                    continue
                print("\nEnd of video.")
                break
            src_pos += 1

            # 4. Convert + send
            packet = frame_to_packet(frame, args.threshold, args.dither, args.contain, args.invert)
            try:
                sock.sendall(packet)
                ack = recv_exact(sock, len(ACK))
                if ack != ACK:
                    raise ConnectionError(f"Invalid ACK received: {ack!r}")
            except (OSError, ConnectionError) as exc:
                print(f"\n[Warning] Connection lost: {exc}")
                try:
                    sock.close()
                except OSError:
                    pass
                sock = None
                time.sleep(2)
                continue

            sent += 1
            stat_sent += 1

            # 5. Stats once per second
            t = time.perf_counter()
            if t - stat_start >= 1.0:
                pos = f"{src_pos}/{total}" if total else str(src_pos)
                print(f"Frame {pos} | {stat_sent / (t - stat_start):.1f} FPS out | "
                      f"sent {sent} | dropped {skipped}", flush=True)
                stat_start, stat_sent = t, 0

    except KeyboardInterrupt:
        print("\nStopped by user.")
    finally:
        cap.release()
        if sock:
            try:
                sock.close()
            except OSError:
                pass


if __name__ == "__main__":
    main()
