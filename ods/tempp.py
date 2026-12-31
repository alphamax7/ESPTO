r"""
Windows PC -> ESP32 SH1106 OLED video/image streamer over Wi-Fi
+ local preview on PC with audio in sync.

Install:
    py -m pip install pillow numpy opencv-python-headless pygame

Also need ffmpeg on PATH (for audio).

Examples:
    # Video with audio + OLED stream
    py pc_sender_wifi.py --ip 192.168.0.119 --video .\video.mp4 --fps 30

    # Still image (old behaviour)
    py pc_sender_wifi.py --ip 192.168.0.119 --image .\photo.jpg --repeat --fps 30
"""

import argparse
import ctypes
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import cv2
from PIL import Image, ImageOps

try:
    import numpy as np
    HAS_NUMPY = True
except ImportError:
    HAS_NUMPY = False

try:
    import pygame
    HAS_PYGAME = True
except ImportError:
    HAS_PYGAME = False

WIDTH = 128
HEIGHT = 64
MAGIC = b"IMG1"
PING = b"PING"
ACK = b"ACK\n"
PONG = b"PONG\n"
FRAME_SIZE = WIDTH * HEIGHT // 8

if HAS_NUMPY:
    _WEIGHTS = (1 << np.arange(8, dtype=np.uint8))[:, None]


def image_to_frame(img_or_path, threshold=128):
    """Convert PIL Image or path → MONO_VLSB bytes."""
    if isinstance(img_or_path, (str, Path)):
        image = Image.open(img_or_path).convert("L")
    else:
        image = img_or_path.convert("L")

    image = ImageOps.fit(
        image,
        (WIDTH, HEIGHT),
        method=Image.Resampling.BILINEAR,
        centering=(0.5, 0.5)
    )

    if HAS_NUMPY:
        arr = (np.asarray(image) >= threshold).reshape(8, 8, WIDTH)
        return (arr * _WEIGHTS).sum(axis=1, dtype=np.uint8).tobytes()

    pixels = image.load()
    frame = bytearray(FRAME_SIZE)
    for y in range(HEIGHT):
        for x in range(WIDTH):
            if pixels[x, y] >= threshold:
                index = (y // 8) * WIDTH + x
                frame[index] |= 1 << (y & 7)
    return bytes(frame)


def extract_audio(video_path: Path) -> Path | None:
    """Extract audio track to a temporary WAV file using ffmpeg."""
    if not HAS_PYGAME:
        print("[Audio] pygame not installed → no sound")
        return None

    tmp = Path(tempfile.gettempdir()) / f"esp32_audio_{os.getpid()}.wav"
    cmd = [
        "ffmpeg", "-y", "-i", str(video_path),
        "-vn", "-acodec", "pcm_s16le", "-ar", "44100", "-ac", "2",
        str(tmp)
    ]
    try:
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return tmp
    except (subprocess.CalledProcessError, FileNotFoundError):
        print("[Audio] ffmpeg failed or not found → no sound")
        return None


def play_audio(wav_path: Path, start_event: threading.Event):
    """Play WAV in a background thread, waiting for the start signal."""
    try:
        pygame.mixer.init(frequency=44100, size=-16, channels=2, buffer=1024)
        pygame.mixer.music.load(str(wav_path))
        start_event.wait()                     # wait until video starts
        pygame.mixer.music.play()
        while pygame.mixer.music.get_busy():
            time.sleep(0.05)
    except Exception as e:
        print(f"[Audio] playback error: {e}")


def main():
    parser = argparse.ArgumentParser(description="Stream video/image to ESP32 + local preview with audio")
    parser.add_argument("--ip", required=True, help="ESP32 IP")
    parser.add_argument("--port", type=int, default=5000)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--video", type=Path, help="Video file (mp4/avi/mkv…)")
    group.add_argument("--image", type=Path, help="Still image (old mode)")
    parser.add_argument("--fps", type=float, default=0.0,
                        help="Target FPS (0 = use video FPS / 30 for image)")
    parser.add_argument("--threshold", type=int, default=128)
    parser.add_argument("--repeat", action="store_true",
                        help="Loop still image (ignored for video)")
    parser.add_argument("--no-preview", action="store_true",
                        help="Disable local OpenCV window")
    parser.add_argument("--no-audio", action="store_true",
                        help="Disable audio playback")
    args = parser.parse_args()

    is_windows = (os.name == "nt")
    if is_windows:
        try:
            ctypes.windll.winmm.timeBeginPeriod(1)
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Video mode
    # ------------------------------------------------------------------
    if args.video:
        if not args.video.is_file():
            raise SystemExit(f"Video not found: {args.video}")

        cap = cv2.VideoCapture(str(args.video))
        if not cap.isOpened():
            raise SystemExit("Cannot open video")

        native_fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        target_fps = args.fps if args.fps > 0 else native_fps
        target_interval = 1.0 / target_fps

        print(f"Video          : {args.video.resolve()}")
        print(f"Native FPS     : {native_fps:.2f}")
        print(f"Streaming FPS  : {target_fps:.2f}")
        print(f"Local preview  : {'OFF' if args.no_preview else 'ON'}")
        print(f"Audio          : {'OFF' if args.no_audio else 'ON'}")

        # Extract audio once
        audio_path = None
        audio_thread = None
        start_event = threading.Event()
        if not args.no_audio:
            audio_path = extract_audio(args.video)
            if audio_path:
                audio_thread = threading.Thread(
                    target=play_audio, args=(audio_path, start_event), daemon=True
                )
                audio_thread.start()

        sock = None
        frame_count = 0
        fps_start = time.perf_counter()
        last_report = fps_start
        last_report_frame = 0
        next_frame_time = time.perf_counter()

        try:
            while True:
                # ---- TCP connection ----
                if sock is None:
                    try:
                        print(f"Connecting to {args.ip}:{args.port} …")
                        sock = socket.create_connection((args.ip, args.port), timeout=5)
                        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
                        print("Connected!\n")
                        next_frame_time = time.perf_counter()
                        start_event.set()          # start audio now
                    except OSError as e:
                        print(f"Connect failed: {e} – retry in 2 s")
                        time.sleep(2)
                        continue

                # ---- Read frame ----
                ret, frame_bgr = cap.read()
                if not ret:
                    # end of video → loop
                    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    if audio_path and not args.no_audio:
                        # restart audio on loop
                        start_event.clear()
                        pygame.mixer.music.stop()
                        audio_thread = threading.Thread(
                            target=play_audio, args=(audio_path, start_event), daemon=True
                        )
                        audio_thread.start()
                        start_event.set()
                    continue

                # ---- Local preview ----
                if not args.no_preview:
                    preview = cv2.resize(frame_bgr, (640, 360))
                    cv2.imshow("PC Preview (press Q to quit)", preview)
                    if cv2.waitKey(1) & 0xFF == ord("q"):
                        break

                # ---- Convert to OLED frame ----
                frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
                pil_img = Image.fromarray(frame_rgb)
                oled_bytes = image_to_frame(pil_img, args.threshold)
                packet = MAGIC + oled_bytes

                # ---- Send ----
                try:
                    t0 = time.perf_counter()
                    sock.sendall(packet)
                    ack = sock.recv(len(ACK))
                    if ack != ACK:
                        raise ConnectionError(f"Bad ACK: {ack!r}")
                    t_rtt = (time.perf_counter() - t0) * 1000

                    frame_count += 1
                    now = time.perf_counter()

                    if frame_count - last_report_frame >= int(target_fps) or (now - last_report) >= 1.0:
                        window = frame_count - last_report_frame
                        wtime = now - last_report
                        print(f"[{frame_count:05d}] RTT {t_rtt:4.1f} ms | "
                              f"{window / wtime:5.1f} FPS  "
                              f"(avg {frame_count / (now - fps_start):5.1f})",
                              flush=True)
                        last_report_frame = frame_count
                        last_report = now

                    # pacing
                    next_frame_time += target_interval
                    remain = next_frame_time - time.perf_counter()
                    if remain > 0.002:
                        time.sleep(remain - 0.001)
                    while time.perf_counter() < next_frame_time:
                        pass
                    if time.perf_counter() - next_frame_time > 2 * target_interval:
                        next_frame_time = time.perf_counter()

                except (OSError, ConnectionError) as e:
                    print(f"\nConnection lost: {e}")
                    try:
                        sock.close()
                    except OSError:
                        pass
                    sock = None
                    time.sleep(1)

        except KeyboardInterrupt:
            print("\nStopped by user")
        finally:
            cap.release()
            if not args.no_preview:
                cv2.destroyAllWindows()
            if sock:
                sock.close()
            if audio_path and audio_path.exists():
                try:
                    audio_path.unlink()
                except OSError:
                    pass
            if is_windows:
                try:
                    ctypes.windll.winmm.timeEndPeriod(1)
                except Exception:
                    pass

    # ------------------------------------------------------------------
    # Still-image mode (original behaviour)
    # ------------------------------------------------------------------
    else:
        if not args.image.is_file():
            raise SystemExit(f"Image not found: {args.image}")

        target_fps = args.fps if args.fps > 0 else 30.0
        target_interval = 1.0 / target_fps

        print(f"Image          : {args.image.resolve()}")
        print(f"Streaming FPS  : {target_fps:.1f}")
        print(f"Mode           : {'continuous' if args.repeat else 'watch file'}")

        cached_sig = None
        cached_packet = None
        sock = None
        last_send = time.perf_counter()
        frame_count = 0
        fps_start = time.perf_counter()
        last_report = fps_start
        last_report_frame = 0
        next_frame_time = time.perf_counter()

        try:
            while True:
                if sock is None:
                    try:
                        print(f"Connecting to {args.ip}:{args.port} …")
                        sock = socket.create_connection((args.ip, args.port), timeout=5)
                        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                        print("Connected!\n")
                        next_frame_time = time.perf_counter()
                    except OSError as e:
                        print(f"Connect failed: {e} – retry in 2 s")
                        time.sleep(2)
                        continue

                try:
                    st = args.image.stat()
                    sig = (st.st_mtime_ns, st.st_size)
                    changed = sig != cached_sig
                    should = changed or args.repeat
                    now = time.perf_counter()

                    if should:
                        if changed or cached_packet is None:
                            cached_packet = MAGIC + image_to_frame(args.image, args.threshold)
                            cached_sig = sig

                        t0 = time.perf_counter()
                        sock.sendall(cached_packet)
                        ack = sock.recv(len(ACK))
                        if ack != ACK:
                            raise ConnectionError(f"Bad ACK: {ack!r}")
                        t_rtt = (time.perf_counter() - t0) * 1000

                        frame_count += 1
                        if frame_count - last_report_frame >= int(target_fps) or (now - last_report) >= 1.0:
                            w = frame_count - last_report_frame
                            wt = now - last_report
                            print(f"[{frame_count:05d}] RTT {t_rtt:4.1f} ms | "
                                  f"{w / wt:5.1f} FPS", flush=True)
                            last_report_frame = frame_count
                            last_report = now

                        next_frame_time += target_interval
                        remain = next_frame_time - time.perf_counter()
                        if remain > 0.002:
                            time.sleep(remain - 0.001)
                        while time.perf_counter() < next_frame_time:
                            pass
                        if time.perf_counter() - next_frame_time > 2 * target_interval:
                            next_frame_time = time.perf_counter()
                    else:
                        if now - last_send >= 3.0:
                            sock.sendall(PING)
                            pong = sock.recv(len(PONG))
                            if pong != PONG:
                                raise ConnectionError("Keepalive failed")
                            last_send = now
                        time.sleep(0.01)

                except (OSError, ConnectionError) as e:
                    print(f"\nConnection lost: {e}")
                    try:
                        sock.close()
                    except OSError:
                        pass
                    sock = None
                    time.sleep(1)

        except KeyboardInterrupt:
            print("\nStopped")
        finally:
            if sock:
                sock.close()
            if is_windows:
                try:
                    ctypes.windll.winmm.timeEndPeriod(1)
                except Exception:
                    pass


if __name__ == "__main__":
    main()