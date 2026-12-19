# client/stream.py
# Video socket reader, packet parser, and H.264 decoder.
# Connects to the ADB-forwarded video socket, reads the handshake and
# protocol-formatted H.264 packets, decodes them, and yields frames.

import logging
import socket
import struct
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

logger = logging.getLogger("mirrordroid.stream")

# Protocol constants
HANDSHAKE_SIZE = 69
MAX_PACKET_SIZE = 4 * 1024 * 1024  # 4 MiB
PTS_FLAG_CONFIG = 1 << 63
PTS_FLAG_KEYFRAME = 1 << 62
PTS_MASK = (1 << 62) - 1

# Generous stall timeout so heavy app launches, Wi-Fi jitter, and window transitions
# on the phone do not trigger premature disconnects (heartbeats are sent every 1.0s).
STALL_TIMEOUT = 30.0
RECV_TIMEOUT = 1.0

# 128 KiB TCP receive buffer absorbs I-frame bursts while preventing multi-frame Wi-Fi queue buildup
RECV_BUFFER_BYTES = 128 * 1024

CODEC_H264 = 1
CODEC_H265 = 2
CODEC_AV1 = 3


@dataclass
class VideoHandshake:
    """Parsed video socket handshake."""
    device_name: str
    width: int
    height: int
    codec_id: int


@dataclass
class VideoPacket:
    """A parsed video packet from the stream."""
    pts: int          # Presentation timestamp in microseconds
    is_config: bool   # True if this is SPS/PPS data
    is_keyframe: bool # True if this is an IDR frame
    data: bytes       # Raw H.264 Annex-B NAL data


class VideoStreamReader:
    """
    Reads and parses the MirrorDroid video protocol from a TCP socket.
    
    Usage:
        reader = VideoStreamReader(host="127.0.0.1", port=27183)
        reader.connect()
        handshake = reader.read_handshake()
        while True:
            packet = reader.read_packet()
            if packet is None:
                break
            process(packet)
    """

    STALL_TIMEOUT = STALL_TIMEOUT
    RECV_TIMEOUT = RECV_TIMEOUT
    RECV_BUFFER_BYTES = RECV_BUFFER_BYTES

    def __init__(self, host: str = "127.0.0.1", port: int = 27183):
        self.host = host
        self.port = port
        self._socket: Optional[socket.socket] = None
        self._buffer = bytearray()
        self._closed = False
        self._last_data_time = 0.0
        self.last_error: Optional[str] = None

    def connect(self, timeout: float = 10.0, retries: int = 30,
                retry_delay: float = 0.3):
        """
        Connects to the video socket with retries.
        The server may not be listening yet when we first try to connect.
        """
        last_error = None
        for attempt in range(retries):
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.settimeout(timeout)
                sock.connect((self.host, self.port))
                # Disable Nagle's algorithm for lower latency
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                # Ask TCP to notice a dead peer itself. On Windows the default
                # keepalive idle time is 2 hours, which is useless for spotting
                # a wedged USB tunnel; 5s idle / 1s probes turns a silent dead
                # peer into a normal socket error instead of a stall timeout.
                try:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
                    if hasattr(socket, "SIO_KEEPALIVE_VALS"):
                        # 30s idle time / 2s probe interval to prevent false disconnects during heavy app loads
                        sock.ioctl(socket.SIO_KEEPALIVE_VALS, (1, 30000, 2000))
                except OSError:
                    pass
                # Cap socket receive & send buffers to absorb video bursts over USB ADB forward
                try:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, self.RECV_BUFFER_BYTES)
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, self.RECV_BUFFER_BYTES)
                except Exception:
                    pass
                # Short recv timeout so a stalled tunnel is detected promptly;
                # silence beyond STALL_TIMEOUT still tolerates motion spikes.
                sock.settimeout(self.RECV_TIMEOUT)
                self._socket = sock
                self._closed = False
                self._last_data_time = time.monotonic()
                self.last_error = None
                logger.info(f"Connected to video socket at {self.host}:{self.port}")
                return
            except (ConnectionRefusedError, OSError) as e:
                last_error = e
                if attempt < retries - 1:
                    time.sleep(retry_delay)

        raise ConnectionError(
            f"Could not connect to video socket at {self.host}:{self.port} "
            f"after {retries} attempts: {last_error}"
        )

    @classmethod
    def from_connected_socket(cls, sock: socket.socket, host: str = "apk", port: int = 27190) -> "VideoStreamReader":
        """Wraps an already-accepted TCP socket from MirrorDroid Mobile APK."""
        reader = cls(host=host, port=port)
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, cls.RECV_BUFFER_BYTES)
        except Exception:
            pass
        sock.settimeout(cls.RECV_TIMEOUT)
        reader._socket = sock
        reader._closed = False
        reader._last_data_time = time.monotonic()
        reader.last_error = None
        return reader

    def _parse_handshake(self, data: bytes) -> VideoHandshake:
        """Parses the 69-byte video handshake payload."""
        # Device name: 64 bytes UTF-8, null-padded
        name_bytes = data[:64]
        device_name = name_bytes.split(b'\x00', 1)[0].decode('utf-8', errors='replace')
        width = struct.unpack('>H', data[64:66])[0]
        height = struct.unpack('>H', data[66:68])[0]
        codec_id = data[68]
        handshake = VideoHandshake(
            device_name=device_name,
            width=width,
            height=height,
            codec_id=codec_id,
        )
        logger.info(f"Handshake: {device_name} {width}x{height} codec={codec_id}")
        return handshake

    def read_handshake(self, timeout_sec: Optional[float] = None) -> VideoHandshake:
        """Reads and parses the 69-byte video handshake."""
        data = self._read_exact(HANDSHAKE_SIZE, timeout_sec=timeout_sec)
        if not data or len(data) < HANDSHAKE_SIZE:
            raise ConnectionError(f"Incomplete video handshake received ({len(data) if data else 0}/{HANDSHAKE_SIZE} bytes)")
        return self._parse_handshake(data)

    def connect_and_read_handshake(self, timeout: float = 12.0, retry_delay: float = 0.4) -> VideoHandshake:
        """
        Connects to the video socket and waits for the server handshake.
        Since ADB forward accepts TCP connections locally before the remote
        abstract socket is actually open on the device, connection success
        alone does not mean the server is ready. If reading the handshake fails,
        this method retries until timeout.
        """
        start_time = time.time()
        last_error = None
        per_try_timeout = min(timeout, 3.0)
        while time.time() - start_time < timeout:
            try:
                self.close()
                self.connect(timeout=per_try_timeout, retries=1)
                handshake = self.read_handshake(timeout_sec=per_try_timeout)
                if handshake:
                    return handshake
            except Exception as e:
                last_error = e
                self.close()
                time.sleep(retry_delay)

        raise ConnectionError(
            f"Could not establish video handshake with MirrorDroid server on {self.host}:{self.port} "
            f"within {timeout}s: {last_error}"
        )

    def read_packet(self) -> Optional[VideoPacket]:
        """
        Reads and parses one video packet.
        Returns None if the connection is closed.
        """
        try:
            if self._closed or self._socket is None:
                return None
            # Read header: u64 pts_and_flags + u32 size = 12 bytes
            header = self._read_exact(12)
            if header is None:
                self.last_error = "Video stream ended by server."
                return None

            pts_and_flags = struct.unpack('>Q', header[:8])[0]
            size = struct.unpack('>I', header[8:12])[0]

            # Parse flags
            is_config = bool(pts_and_flags & PTS_FLAG_CONFIG)
            is_keyframe = bool(pts_and_flags & PTS_FLAG_KEYFRAME)
            pts = pts_and_flags & PTS_MASK

            # Heartbeat (size == 0)
            if size == 0:
                return VideoPacket(pts=pts, is_config=False,
                                  is_keyframe=False, data=b'')

            # Sanity check
            if size > MAX_PACKET_SIZE:
                logger.warning(f"Packet too large ({size} bytes), dropping")
                # Try to skip the data
                self._skip(size)
                return VideoPacket(pts=pts, is_config=False,
                                  is_keyframe=False, data=b'')

            # Read payload
            data = self._read_exact(size)
            if data is None:
                self.last_error = "Video stream ended by server."
                return None

            return VideoPacket(
                pts=pts,
                is_config=is_config,
                is_keyframe=is_keyframe,
                data=bytes(data),
            )

        except (ConnectionError, OSError) as e:
            logger.info(f"Video stream ended: {e}")
            self.last_error = f"Video stream lost: {e}"
            return None

    def close(self):
        """Closes the socket connection."""
        if self._closed:
            return
        self._closed = True
        sock = self._socket
        self._socket = None
        if sock:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass
            logger.info("Video socket closed.")

    def _read_exact(self, n: int, timeout_sec: Optional[float] = None) -> Optional[bytes]:
        """
        Reads exactly n bytes from the socket.
        Handles TCP fragmentation (partial reads).
        Raises ConnectionError if the stream goes silent for timeout_sec (or STALL_TIMEOUT).
        Returns None if the connection is closed.
        """
        if self._closed or self._socket is None:
            return None
        data = bytearray()
        remaining = n
        limit = timeout_sec if timeout_sec is not None else self.STALL_TIMEOUT

        while remaining > 0:
            try:
                sock = self._socket
                if sock is None:
                    return None
                chunk = sock.recv(min(remaining, 65536))
            except socket.timeout:
                if self._closed:
                    return None
                if time.monotonic() - self._last_data_time >= limit:
                    raise ConnectionError(
                        f"no data received for {limit:.0f}s "
                        "(ADB tunnel or device encoder stalled)"
                    )
                continue
            except (BlockingIOError, InterruptedError):
                if not self._closed and (time.monotonic() - self._last_data_time) < limit:
                    time.sleep(0.015)
                    continue
                return None
            except (ConnectionError, OSError):
                return None

            if not chunk:
                # Connection closed
                return None

            self._last_data_time = time.monotonic()
            data.extend(chunk)
            remaining -= len(chunk)

        return bytes(data)

    def _skip(self, n: int):
        """Reads and discards n bytes."""
        remaining = n
        while remaining > 0:
            chunk = self._socket.recv(min(remaining, 65536))
            if not chunk:
                break
            remaining -= len(chunk)


class H264FileDumper:
    """
    Phase 1 helper: dumps raw H.264 data to a file for verification.
    
    Usage:
        dumper = H264FileDumper("output.h264")
        reader = VideoStreamReader(...)
        reader.connect()
        handshake = reader.read_handshake()
        
        while True:
            packet = reader.read_packet()
            if packet is None:
                break
            dumper.write_packet(packet)
        
        dumper.close()
        # Verify: ffplay output.h264
    """

    def __init__(self, output_path: str):
        self.output_path = output_path
        self._file = open(output_path, 'wb')
        self._packet_count = 0
        self._total_bytes = 0
        self._start_time = time.time()

    def write_packet(self, packet: VideoPacket):
        """Writes the raw H.264 data from a packet to the output file."""
        if not packet.data:
            return

        self._file.write(packet.data)
        self._packet_count += 1
        self._total_bytes += len(packet.data)

        if self._packet_count % 100 == 0:
            elapsed = time.time() - self._start_time
            rate = self._total_bytes / elapsed / 1024 if elapsed > 0 else 0
            logger.info(
                f"Dumped {self._packet_count} packets, "
                f"{self._total_bytes / 1024:.0f} KiB, "
                f"{rate:.0f} KiB/s"
            )

    def close(self):
        """Closes the output file and prints stats."""
        self._file.close()
        elapsed = time.time() - self._start_time
        logger.info(
            f"H.264 dump complete: {self.output_path}\n"
            f"  Packets: {self._packet_count}\n"
            f"  Size: {self._total_bytes / 1024:.0f} KiB\n"
            f"  Duration: {elapsed:.1f}s\n"
            f"  Verify with: ffplay {self.output_path}"
        )


class ControlSocketReader:
    """
    Reads reverse-channel messages from the control socket (server → client).
    Handles CLIPBOARD and DEVICE_ROTATED messages.
    """

    # Reverse channel message types
    TYPE_CLIPBOARD = 0
    TYPE_DEVICE_ROTATED = 1
    TYPE_SCREEN_POWER_STATE = 2

    MAX_CLIPBOARD_SIZE = 262_144  # 256 KiB

    def __init__(self, host: str = "127.0.0.1", port: int = 27184):
        self.host = host
        self.port = port
        self._socket: Optional[socket.socket] = None
        self._running = False
        self._closed = False
        self._last_data_time = time.monotonic()
        self._thread: Optional[threading.Thread] = None
        self.on_clipboard: Optional[Callable[[str], None]] = None
        self.on_device_rotated: Optional[Callable[[int, int], None]] = None
        self.on_screen_power_state: Optional[Callable[[int], None]] = None

    def connect(self, timeout: float = 10.0, retries: int = 30,
                retry_delay: float = 0.3):
        """Connects to the control socket."""
        last_error = None
        for attempt in range(retries):
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.settimeout(timeout)
                sock.connect((self.host, self.port))
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                sock.settimeout(2.0)
                self._socket = sock
                self._closed = False
                logger.info(f"Connected to control socket at {self.host}:{self.port}")
                return
            except (ConnectionRefusedError, OSError) as e:
                last_error = e
                if attempt < retries - 1:
                    time.sleep(retry_delay)

        raise ConnectionError(
            f"Could not connect to control socket: {last_error}"
        )

    def start_reading(self):
        """Starts a background thread to read reverse-channel messages."""
        self._running = True
        self._thread = threading.Thread(
            target=self._read_loop, name="control-reader", daemon=True
        )
        self._thread.start()

    def _read_loop(self):
        """Main read loop for reverse-channel messages."""
        while self._running:
            try:
                # Read message type (1 byte)
                type_byte = self._read_exact(1)
                if type_byte is None:
                    if not self._running:
                        break
                    continue

                msg_type = type_byte[0]

                if msg_type == self.TYPE_CLIPBOARD:
                    self._handle_clipboard()
                elif msg_type == self.TYPE_DEVICE_ROTATED:
                    self._handle_device_rotated()
                elif msg_type == self.TYPE_SCREEN_POWER_STATE:
                    self._handle_screen_power_state()
                else:
                    logger.warning(f"Unknown reverse message type: {msg_type}")
                    break  # Can't recover — unknown message length

            except (ConnectionError, OSError) as e:
                logger.info(f"Control read loop ended: {e}")
                break

    def _handle_clipboard(self):
        """Handles a CLIPBOARD reverse message."""
        length_data = self._read_exact(4)
        if length_data is None:
            return

        length = struct.unpack('>I', length_data)[0]
        if length > self.MAX_CLIPBOARD_SIZE:
            logger.warning(f"Clipboard too large ({length}), skipping")
            return

        if length > 0:
            text_data = self._read_exact(length)
            if text_data and self.on_clipboard:
                text = text_data.decode('utf-8', errors='replace')
                self.on_clipboard(text)

    def _handle_device_rotated(self):
        """Handles a DEVICE_ROTATED reverse message."""
        data = self._read_exact(4)
        if data is None:
            return

        width = struct.unpack('>H', data[:2])[0]
        height = struct.unpack('>H', data[2:4])[0]

        logger.info(f"Device rotated: {width}x{height}")
        if self.on_device_rotated:
            self.on_device_rotated(width, height)

    def _handle_screen_power_state(self):
        """Handles a SCREEN_POWER_STATE reverse message (1 byte: mode)."""
        data = self._read_exact(1)
        if data is None:
            return
        mode = data[0]
        logger.info(f"Device screen power state updated: {mode}")
        if self.on_screen_power_state:
            self.on_screen_power_state(mode)

    def _read_exact(self, n: int) -> Optional[bytes]:
        """Reads exactly n bytes."""
        if self._closed or self._socket is None:
            return None
        data = bytearray()
        remaining = n
        while remaining > 0 and self._running:
            try:
                sock = self._socket
                if sock is None:
                    return None
                chunk = sock.recv(min(remaining, 65536))
            except socket.timeout:
                if self._closed or not self._running:
                    return None
                continue
            except (BlockingIOError, InterruptedError):
                if self._closed or not self._running:
                    return None
                time.sleep(0.015)
                continue
            except (ConnectionError, OSError):
                return None
            if not chunk:
                return None
            self._last_data_time = time.monotonic()
            data.extend(chunk)
            remaining -= len(chunk)

        if not self._running:
            return None
        return bytes(data)

    def get_socket(self) -> Optional[socket.socket]:
        """Returns the raw socket for sending control messages."""
        return self._socket

    def close(self):
        """Stops reading and closes the socket."""
        if self._closed:
            return
        self._closed = True
        self._running = False
        sock = self._socket
        self._socket = None
        if sock:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass
