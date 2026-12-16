# client/mock.py
# Mock MirrorDroid server generating live H.264 video stream over TCP socket.
# Used for unit/integration testing and standalone demo mode when no physical device is connected.

import logging
import socket
import struct
import threading
import time
from fractions import Fraction
from typing import Optional

try:
    import av
    import numpy as np
    MOCK_AVAILABLE = True
except ImportError:
    MOCK_AVAILABLE = False

logger = logging.getLogger("mirrordroid.mock")

HANDSHAKE_SIZE = 69
PTS_FLAG_KEYFRAME = 1 << 62
PTS_FLAG_CONFIG = 1 << 63


class MockMirrorDroidServer:
    """
    Mock TCP server implementing the MirrorDroid video and control protocol.
    Encodes synthetic animated test frames (gradient with bouncing ball & timestamp)
    into real H.264 Annex-B packets using PyAV.
    """

    def __init__(self, host: str = "127.0.0.1", video_port: int = 27183,
                 control_port: int = 27184, audio_port: int = 27185,
                 width: int = 720, height: int = 1280,
                 fps: int = 60, device_name: str = "Mock Pixel 8 (MirrorDroid)",
                 audio_enabled: bool = True):
        self.host = host
        self.video_port = video_port
        self.control_port = control_port
        self.audio_port = audio_port
        self.width = width
        self.height = height
        self.fps = fps
        self.device_name = device_name
        self.audio_enabled = audio_enabled

        self._running = False
        self._video_sock: Optional[socket.socket] = None
        self._control_sock: Optional[socket.socket] = None
        self._control_client: Optional[socket.socket] = None
        self._audio_sock: Optional[socket.socket] = None
        self._thread: Optional[threading.Thread] = None
        self._ctrl_thread: Optional[threading.Thread] = None
        self._audio_thread: Optional[threading.Thread] = None
        self.received_events = []
        self._events_lock = threading.Lock()

    def start(self):
        """Starts mock video, control, and audio servers in background daemon threads."""
        if not MOCK_AVAILABLE:
            raise RuntimeError("PyAV and numpy are required to run MockMirrorDroidServer")

        self._running = True

        # Video socket
        self._video_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._video_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._video_sock.bind((self.host, self.video_port))
        self._video_sock.listen(1)
        if self.video_port == 0:
            self.video_port = self._video_sock.getsockname()[1]

        # Control socket
        self._control_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._control_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._control_sock.bind((self.host, self.control_port))
        self._control_sock.listen(1)
        if self.control_port == 0:
            self.control_port = self._control_sock.getsockname()[1]

        # Audio socket
        if self.audio_enabled:
            self._audio_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self._audio_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self._audio_sock.bind((self.host, self.audio_port))
            self._audio_sock.listen(1)
            if self.audio_port == 0:
                self.audio_port = self._audio_sock.getsockname()[1]
            self._audio_thread = threading.Thread(target=self._run_audio_server, daemon=True, name="mock-audio-server")
            self._audio_thread.start()

        self._thread = threading.Thread(target=self._run_server, daemon=True, name="mock-server")
        self._thread.start()

        self._ctrl_thread = threading.Thread(target=self._run_control_server, daemon=True, name="mock-ctrl-server")
        self._ctrl_thread.start()

        logger.info(f"MockMirrorDroidServer listening on {self.host} (video:{self.video_port}, ctrl:{self.control_port}, audio:{self.audio_port})")

    def _run_server(self):
        """Waits for client connection and streams synthetic H.264 packets."""
        try:
            self._video_sock.settimeout(1.0)
            conn = None
            while self._running and conn is None:
                try:
                    conn, addr = self._video_sock.accept()
                except socket.timeout:
                    continue

            if not self._running or conn is None:
                return

            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            logger.info("Mock video client connected. Sending handshake...")

            # 1. Send Handshake
            name_bytes = self.device_name.encode('utf-8')[:64]
            name_padded = name_bytes.ljust(64, b'\x00')
            handshake_bytes = bytearray(name_padded)
            handshake_bytes.extend(struct.pack('>H', self.width))
            handshake_bytes.extend(struct.pack('>H', self.height))
            handshake_bytes.append(1)  # codec_id = 1 (H.264)
            conn.sendall(handshake_bytes)

            # 2. Setup H.264 encoder
            codec = av.CodecContext.create('libx264', 'w')
            codec.width = self.width
            codec.height = self.height
            codec.pix_fmt = 'yuv420p'
            codec.time_base = Fraction(1, self.fps)
            codec.bit_rate = 4_000_000
            codec.options = {
                'tune': 'zerolatency',
                'preset': 'ultrafast',
                'repeat-headers': '1',
            }
            codec.open()

            frame_interval = 1.0 / self.fps
            frame_idx = 0
            ball_x = self.width // 2
            ball_y = self.height // 2
            vx, vy = 8, 12
            radius = 36

            # Pre-create background gradient
            y_coords = np.linspace(20, 60, self.height, dtype=np.uint8)[:, None]
            x_coords = np.linspace(30, 90, self.width, dtype=np.uint8)[None, :]
            bg_base = np.zeros((self.height, self.width, 3), dtype=np.uint8)
            bg_base[:, :, 0] = y_coords
            bg_base[:, :, 1] = (y_coords // 2) + (x_coords // 3)
            bg_base[:, :, 2] = x_coords

            start_perf = time.perf_counter()

            while self._running:
                loop_start = time.perf_counter()

                # Animate bouncing ball
                ball_x += vx
                ball_y += vy
                if ball_x - radius <= 0 or ball_x + radius >= self.width:
                    vx = -vx
                if ball_y - radius <= 0 or ball_y + radius >= self.height:
                    vy = -vy

                # Build frame array
                rgb_array = bg_base.copy()
                # Draw circular ball with vibrant neon gradient
                y_min = max(0, ball_y - radius)
                y_max = min(self.height, ball_y + radius)
                x_min = max(0, ball_x - radius)
                x_max = min(self.width, ball_x + radius)

                yy, xx = np.ogrid[y_min - ball_y:y_max - ball_y, x_min - ball_x:x_max - ball_x]
                mask = (xx * xx + yy * yy) <= (radius * radius)
                rgb_array[y_min:y_max, x_min:x_max][mask] = [99, 102, 241]  # Indigo neon

                # Encode frame
                av_frame = av.VideoFrame.from_ndarray(rgb_array, format='rgb24')
                av_frame.pts = frame_idx
                av_frame.time_base = Fraction(1, self.fps)

                packets = codec.encode(av_frame)
                for pkt in packets:
                    pkt_bytes = bytes(pkt)
                    pts_us = int((time.perf_counter() - start_perf) * 1_000_000)
                    pts_flags = pts_us
                    if pkt.is_keyframe:
                        pts_flags |= PTS_FLAG_KEYFRAME

                    header = struct.pack('>QI', pts_flags, len(pkt_bytes))
                    conn.sendall(header + pkt_bytes)

                frame_idx += 1

                # Pace to target FPS
                elapsed = time.perf_counter() - loop_start
                sleep_time = frame_interval - elapsed
                if sleep_time > 0:
                    time.sleep(sleep_time)

        except (ConnectionError, BrokenPipeError, OSError):
            logger.info("Mock video client disconnected.")
        finally:
            if conn:
                try:
                    conn.close()
                except OSError:
                    pass

    def _run_control_server(self):
        """Accepts control connection and reads incoming control messages."""
        try:
            self._control_sock.settimeout(0.05)
            conn = None
            while self._running and conn is None:
                try:
                    conn, addr = self._control_sock.accept()
                except socket.timeout:
                    continue

            if not self._running or conn is None:
                return

            self._control_client = conn
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            logger.info("Mock control client connected.")

            while self._running:
                # Read 1 byte type
                type_data = conn.recv(1)
                if not type_data:
                    break
                msg_type = type_data[0]

                if msg_type == 0:  # INJECT_KEYCODE: action(1) + keycode(4) + repeat(4) + metastate(4) = 13 bytes
                    payload = self._read_exact(conn, 13)
                    if payload:
                        action, keycode, repeat, meta = struct.unpack('>BiII', payload)
                        with self._events_lock:
                            self.received_events.append(('keycode', action, keycode, meta))

                elif msg_type == 1:  # INJECT_TEXT: length(4) + utf-8 bytes
                    len_bytes = self._read_exact(conn, 4)
                    if len_bytes:
                        length = struct.unpack('>I', len_bytes)[0]
                        text_bytes = self._read_exact(conn, length)
                        text = text_bytes.decode('utf-8', errors='replace') if text_bytes else ""
                        with self._events_lock:
                            self.received_events.append(('text', text))

                elif msg_type == 2:  # INJECT_TOUCH: action(1)+id(8)+x(4)+y(4)+w(2)+h(2)+pressure(2)+buttons(4) = 27 bytes
                    payload = self._read_exact(conn, 27)
                    if payload:
                        action, pid, x, y, sw, sh, pressure, buttons = struct.unpack('>BQiiHHHI', payload)
                        with self._events_lock:
                            self.received_events.append(('touch', action, pid, x, y, buttons))

                elif msg_type == 3:  # INJECT_SCROLL: x(4)+y(4)+w(2)+h(2)+h_fixed(4)+v_fixed(4)+buttons(4) = 24 bytes
                    payload = self._read_exact(conn, 24)
                    if payload:
                        x, y, sw, sh, h_f, v_f, buttons = struct.unpack('>iiHHiiI', payload)
                        h_scroll = h_f / 65536.0
                        v_scroll = v_f / 65536.0
                        with self._events_lock:
                            self.received_events.append(('scroll', x, y, h_scroll, v_scroll))

                elif msg_type == 4:  # BACK_OR_SCREEN_ON: action(1)
                    payload = self._read_exact(conn, 1)
                    with self._events_lock:
                        self.received_events.append(('back_or_screen_on', payload[0] if payload else 0))

                elif msg_type == 7:  # SET_CLIPBOARD: paste(1) + len(4) + bytes
                    header = self._read_exact(conn, 5)
                    if header:
                        paste = bool(header[0])
                        length = struct.unpack('>I', header[1:5])[0]
                        text_bytes = self._read_exact(conn, length)
                        text = text_bytes.decode('utf-8', errors='replace') if text_bytes else ""
                        with self._events_lock:
                            self.received_events.append(('clipboard', paste, text))

                elif msg_type == 9:  # ROTATE_DEVICE
                    with self._events_lock:
                        self.received_events.append(('rotate',))

        except (ConnectionError, BrokenPipeError, OSError):
            logger.info("Mock control client disconnected.")
        finally:
            if conn:
                try:
                    conn.close()
                except OSError:
                    pass
            self._control_client = None

    def _read_exact(self, conn: socket.socket, n: int) -> Optional[bytes]:
        buf = bytearray()
        while len(buf) < n and self._running:
            chunk = conn.recv(n - len(buf))
            if not chunk:
                return None
            buf.extend(chunk)
        return bytes(buf)

    def send_device_rotated(self, width: int, height: int):
        """Sends a DEVICE_ROTATED reverse message to connected client."""
        if self._control_client:
            msg = struct.pack('>BHH', 1, width, height)
            self._control_client.sendall(msg)

    def send_clipboard(self, text: str):
        """Sends a CLIPBOARD reverse message to connected client."""
        if self._control_client:
            encoded = text.encode('utf-8')
            msg = struct.pack('>BI', 0, len(encoded)) + encoded
            self._control_client.sendall(msg)

    def _run_audio_server(self):
        """Streams synthetic 48kHz stereo sine wave audio packets."""
        try:
            self._audio_sock.settimeout(0.1)
            conn = None
            while self._running and conn is None:
                try:
                    conn, addr = self._audio_sock.accept()
                except socket.timeout:
                    continue

            if not self._running or conn is None:
                return

            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            logger.info("Mock audio client connected. Sending handshake...")

            # 1. Send 4-byte audio handshake: sample_rate(48000), channels(2), codec(1=Opus)
            handshake = struct.pack('>HBB', 48000, 2, 1)
            conn.sendall(handshake)

            # 2. Setup Opus encoder via PyAV
            codec = av.CodecContext.create('libopus', 'w')
            codec.sample_rate = 48000
            codec.layout = 'stereo'
            codec.format = 's16'
            codec.bit_rate = 128_000
            codec.open()

            sample_rate = 48000
            freq = 440.0  # Concert A
            frame_samples = 960  # 20ms at 48000Hz
            time_step = 1.0 / sample_rate

            start_perf = time.perf_counter()
            sample_idx = 0

            while self._running:
                loop_start = time.perf_counter()

                # Generate 20ms stereo sine wave
                t = np.arange(sample_idx, sample_idx + frame_samples) * time_step
                sine = (np.sin(2 * np.pi * freq * t) * 16384).astype(np.int16)
                stereo = np.column_stack((sine, sine)).flatten()

                # Create AudioFrame
                frame = av.AudioFrame(format='s16', layout='stereo', samples=frame_samples)
                frame.planes[0].update(stereo.tobytes())
                frame.sample_rate = sample_rate
                frame.pts = sample_idx

                packets = codec.encode(frame)
                for pkt in packets:
                    pts_us = int((time.perf_counter() - start_perf) * 1_000_000)
                    pkt_bytes = bytes(pkt)
                    header = struct.pack('>QI', pts_us, len(pkt_bytes))
                    conn.sendall(header + pkt_bytes)

                sample_idx += frame_samples

                # Pace 20ms frame
                elapsed = time.perf_counter() - loop_start
                sleep_time = 0.020 - elapsed
                if sleep_time > 0:
                    time.sleep(sleep_time)

        except (ConnectionError, BrokenPipeError, OSError):
            logger.info("Mock audio client disconnected.")
        finally:
            if conn:
                try:
                    conn.close()
                except OSError:
                    pass

    def stop(self):
        """Stops the mock video, control, and audio servers."""
        self._running = False
        if self._video_sock:
            try:
                self._video_sock.close()
            except OSError:
                pass
        if self._control_sock:
            try:
                self._control_sock.close()
            except OSError:
                pass
        if self._control_client:
            try:
                self._control_client.close()
            except OSError:
                pass
        if self._audio_sock:
            try:
                self._audio_sock.close()
            except OSError:
                pass
        if self._thread:
            self._thread.join(timeout=1.0)
        if self._ctrl_thread:
            self._ctrl_thread.join(timeout=1.0)
        if self._audio_thread:
            self._audio_thread.join(timeout=1.0)
