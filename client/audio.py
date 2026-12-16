# client/audio.py
# Real-time Android audio capture receiver, Opus/PCM decoder, and low-latency audio player.
# Integrates with PySide6 QtMultimedia (QAudioSink) and PyAV for audio playback and A/V sync.

import collections
import logging
import socket
import struct
import threading
import time
from dataclasses import dataclass
from typing import Optional, Tuple

try:
    from PySide6.QtCore import QIODevice, QObject, QThread, Signal
    from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices
    PYSIDE_AUDIO_AVAILABLE = True
except ImportError:
    PYSIDE_AUDIO_AVAILABLE = False

    class Signal:
        def __init__(self, *args, **kwargs):
            self._callbacks = []

        def connect(self, cb, *args, **kwargs):
            self._callbacks.append(cb)

        def emit(self, *args, **kwargs):
            for cb in self._callbacks:
                try:
                    cb(*args, **kwargs)
                except Exception:
                    pass

    class QThread(threading.Thread):
        def __init__(self, parent=None):
            super().__init__(daemon=True)
            self._is_running = False

        def start(self):
            self._is_running = True
            super().start()

        def isRunning(self):
            return self.is_alive()

        def wait(self, timeout_ms=3000):
            self.join(timeout=timeout_ms / 1000.0)
            return not self.is_alive()

    class QObject:
        def __init__(self, parent=None):
            pass

    class QIODevice:
        pass

logger = logging.getLogger("mirrordroid.audio")

CODEC_OPUS = 1
CODEC_PCM = 2
CODEC_AAC = 3


@dataclass
class AudioHandshake:
    sample_rate: int
    channels: int
    codec_id: int


@dataclass
class AudioPacket:
    pts: int      # Microseconds
    data: bytes   # Encoded Opus packet or raw PCM


class AudioStreamReader:
    """
    Connects to the MirrorDroid audio TCP socket, parses the 4-byte audio handshake,
    and yields AudioPacket objects.
    """

    def __init__(self, host: str = "127.0.0.1", port: int = 27185):
        self.host = host
        self.port = port
        self._socket: Optional[socket.socket] = None
        self._closed = False

    def connect(self, timeout: float = 5.0, retries: int = 20, retry_delay: float = 0.2):
        """Connects to the audio socket with retries."""
        last_error = None
        for attempt in range(retries):
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.settimeout(timeout)
                sock.connect((self.host, self.port))
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                # Use a short read timeout so shutdown doesn't block
                sock.settimeout(2.0)
                self._socket = sock
                self._closed = False
                logger.info(f"Connected to audio socket at {self.host}:{self.port}")
                return
            except (ConnectionRefusedError, OSError) as e:
                last_error = e
                if attempt < retries - 1:
                    time.sleep(retry_delay)

        raise ConnectionError(f"Could not connect to audio socket: {last_error}")

    def read_handshake(self) -> AudioHandshake:
        """Reads 4-byte audio handshake: sample_rate(u16) + channels(u8) + codec(u8)."""
        data = self._read_exact(4)
        if not data:
            raise ConnectionError("Connection closed before audio handshake")

        sample_rate, channels, codec_id = struct.unpack('>HBB', data)
        handshake = AudioHandshake(sample_rate=sample_rate, channels=channels, codec_id=codec_id)
        logger.info(f"Audio Handshake: {sample_rate}Hz, {channels}ch, codec={codec_id}")
        return handshake

    def connect_and_read_handshake(self, timeout: float = 8.0, retry_delay: float = 0.3) -> AudioHandshake:
        """
        Connects to the audio socket and waits for the 4-byte audio handshake.
        Retries until timeout if server abstract socket on device is not yet ready.
        """
        start_time = time.time()
        last_error = None
        while time.time() - start_time < timeout:
            try:
                self.close()
                self.connect(timeout=2.0, retries=1)
                handshake = self.read_handshake()
                if handshake:
                    return handshake
            except Exception as e:
                last_error = e
                self.close()
                time.sleep(retry_delay)

        raise ConnectionError(
            f"Could not establish audio handshake with MirrorDroid server on {self.host}:{self.port} "
            f"within {timeout}s: {last_error}"
        )

    def read_packet(self) -> Optional[AudioPacket]:
        """Reads one audio packet (u64 pts + u32 size + payload)."""
        if self._closed:
            return None
        header = self._read_exact(12)
        if not header:
            return None

        pts, size = struct.unpack('>QI', header)
        if size == 0:
            return AudioPacket(pts=pts, data=b'')

        data = self._read_exact(size)
        if not data:
            return None

        return AudioPacket(pts=pts, data=data)

    def _read_exact(self, n: int) -> Optional[bytes]:
        if self._closed or self._socket is None:
            return None
        buf = bytearray()
        while len(buf) < n:
            try:
                sock = self._socket
                if sock is None:
                    return None
                chunk = sock.recv(n - len(buf))
            except socket.timeout:
                if self._closed:
                    return None
                continue  # retry on timeout unless closed
            except (ConnectionError, OSError):
                return None
            if not chunk:
                return None
            buf.extend(chunk)
        return bytes(buf)

    def close(self):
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


class OpusAudioDecoder:
    """
    Decodes Opus packets to raw 16-bit PCM (S16LE) stereo at 48000Hz using PyAV.
    """

    def __init__(self, sample_rate: int = 48000, channels: int = 2):
        self.sample_rate = sample_rate
        self.channels = channels
        self._codec = None
        self._resampler = None
        self._initialized = False

    def initialize(self):
        import av
        self._codec = av.CodecContext.create('opus', 'r')
        self._codec.sample_rate = self.sample_rate
        layout_str = 'stereo' if self.channels == 2 else 'mono'
        self._codec.layout = layout_str
        self._codec.open()
        self._resampler = av.AudioResampler(format='s16', layout=layout_str)
        self._initialized = True

    def decode(self, packet_data: bytes) -> bytes:
        """Decodes an Opus packet and returns packed S16LE PCM bytes."""
        if not self._initialized:
            self.initialize()

        if not packet_data:
            return b''

        import av
        try:
            av_pkt = av.Packet(packet_data)
            frames = self._codec.decode(av_pkt)
            pcm_chunks = []
            for frame in frames:
                if self._resampler:
                    resampled = self._resampler.resample(frame)
                    for rf in resampled:
                        pcm_chunks.append(rf.to_ndarray().tobytes())
                else:
                    pcm_chunks.append(frame.to_ndarray().tobytes())
            return b''.join(pcm_chunks)
        except Exception as e:
            logger.debug(f"Audio decode error: {e}")
            return b''

    def close(self):
        if self._codec:
            try:
                self._codec.close()
            except Exception:
                pass
            self._codec = None
        self._resampler = None
        self._initialized = False


class AudioPlayer(QObject if PYSIDE_AUDIO_AVAILABLE else object):
    """
    Low-latency audio sink writing PCM chunks to PySide6 QAudioSink.
    Supports volume control (0.0 to 1.0) and muting.
    """

    def __init__(self, sample_rate: int = 48000, channels: int = 2, parent=None):
        if PYSIDE_AUDIO_AVAILABLE:
            super().__init__(parent)
        self.sample_rate = sample_rate
        self.channels = channels

        self._sink: Optional[QAudioSink] = None
        self._io_device: Optional[QIODevice] = None
        self._volume: float = 1.0
        self._muted: bool = False
        self._closed = False

        if PYSIDE_AUDIO_AVAILABLE:
            self._init_audio_sink()

    def _init_audio_sink(self):
        format = QAudioFormat()
        format.setSampleRate(self.sample_rate)
        format.setChannelCount(self.channels)
        format.setSampleFormat(QAudioFormat.SampleFormat.Int16)

        default_device = QMediaDevices.defaultAudioOutput()
        if not default_device.isFormatSupported(format):
            format = default_device.preferredFormat()

        self._sink = QAudioSink(default_device, format)
        # Set low buffer size for minimal latency (40ms buffer)
        buffer_bytes = int((self.sample_rate * self.channels * 2) * 0.040)
        self._sink.setBufferSize(buffer_bytes)
        self._sink.setVolume(self._volume)
        self._io_device = self._sink.start()

    def write_pcm(self, pcm_data: bytes):
        """Writes raw PCM data to the audio output device."""
        if self._closed or not self._io_device or self._muted or not pcm_data:
            return
        try:
            self._io_device.write(pcm_data)
        except Exception as e:
            logger.debug(f"Error writing to audio sink: {e}")

    def set_volume(self, volume: float):
        """Sets playback volume between 0.0 and 1.0."""
        self._volume = max(0.0, min(1.0, volume))
        if self._sink and not self._muted:
            self._sink.setVolume(self._volume)

    def set_muted(self, muted: bool):
        """Mutes or unmutes audio playback."""
        self._muted = muted
        if self._sink:
            self._sink.setVolume(0.0 if self._muted else self._volume)

    def is_muted(self) -> bool:
        return self._muted

    def close(self):
        if self._closed:
            return
        self._closed = True
        if self._sink:
            try:
                self._sink.stop()
            except Exception:
                pass
            self._sink = None
        self._io_device = None


class AudioJitterBuffer:
    """
    Adaptive circular jitter buffer that smooths Wi-Fi packet arrival variations.
    Holds ~50-80ms of audio before starting playback. If Wi-Fi lag causes packets
    to buffer past 120ms, drops oldest packets to maintain low latency and A/V sync.
    """
    def __init__(self, target_delay_ms: float = 60.0, max_delay_ms: float = 120.0,
                 sample_rate: int = 48000, channels: int = 2):
        self.bytes_per_ms = (sample_rate * channels * 2) // 1000
        self.target_bytes = int(target_delay_ms * self.bytes_per_ms)
        self.max_bytes = int(max_delay_ms * self.bytes_per_ms)
        self._queue = collections.deque()
        self._buffered_bytes = 0
        self._primed = False

    def push(self, chunk: bytes):
        if not chunk:
            return
        self._queue.append(chunk)
        self._buffered_bytes += len(chunk)
        # Drop oldest chunks if accumulated delay exceeds max threshold
        while self._buffered_bytes > self.max_bytes and len(self._queue) > 1:
            dropped = self._queue.popleft()
            self._buffered_bytes -= len(dropped)

    def pop(self) -> Optional[bytes]:
        if not self._primed:
            if self._buffered_bytes >= self.target_bytes:
                self._primed = True
            else:
                return None
        if self._queue:
            chunk = self._queue.popleft()
            self._buffered_bytes -= len(chunk)
            if self._buffered_bytes == 0:
                self._primed = False  # re-prime on starvation
            return chunk
        return None


class AudioThread(QThread):
    """
    Background worker thread reading audio packets, decoding, and writing to AudioPlayer.
    Tracks audio PTS for A/V synchronization with adaptive jitter buffer.
    """
    audio_error = Signal(str)
    pcm_ready = Signal(bytes)

    def __init__(self, reader: AudioStreamReader, handshake: AudioHandshake,
                 player: AudioPlayer, parent=None):
        super().__init__(parent)
        self.reader = reader
        self.handshake = handshake
        self.player = player
        self.decoder = OpusAudioDecoder(
            sample_rate=handshake.sample_rate,
            channels=handshake.channels
        ) if handshake.codec_id == CODEC_OPUS else None

        self._running = True
        self._latest_audio_pts = 0
        self._pts_lock = threading.Lock()
        self.jitter_buffer = AudioJitterBuffer(
            target_delay_ms=50.0,
            max_delay_ms=100.0,
            sample_rate=handshake.sample_rate,
            channels=handshake.channels
        )

        # Connect PCM signal to player on the player's owner thread (main thread)
        # This ensures QIODevice.write() is called from the correct thread.
        if PYSIDE_AUDIO_AVAILABLE:
            from PySide6.QtCore import Qt
            self.pcm_ready.connect(
                self.player.write_pcm,
                Qt.ConnectionType.QueuedConnection
            )

    def run(self):
        logger.info("AudioThread started with adaptive jitter buffer.")
        try:
            if self.decoder:
                self.decoder.initialize()

            while self._running:
                packet = self.reader.read_packet()
                if packet is None:
                    if self._running:
                        logger.info("Audio stream ended.")
                    break

                if not packet.data:
                    continue

                with self._pts_lock:
                    self._latest_audio_pts = packet.pts

                # Decode audio
                if self.decoder:
                    pcm_data = self.decoder.decode(packet.data)
                else:
                    pcm_data = packet.data

                # Feed adaptive jitter buffer
                if pcm_data and self._running:
                    self.jitter_buffer.push(pcm_data)
                    ready_chunk = self.jitter_buffer.pop()
                    if ready_chunk and self._running:
                        self.pcm_ready.emit(ready_chunk)

            # Flush any remaining chunks in buffer
            while self._running:
                chunk = self.jitter_buffer.pop()
                if not chunk:
                    break
                self.pcm_ready.emit(chunk)

        except Exception as e:
            logger.warning(f"AudioThread stopped with exception: {e}")
            if self._running and PYSIDE_AUDIO_AVAILABLE:
                self.audio_error.emit(str(e))
        finally:
            if self.decoder:
                self.decoder.close()
            logger.info("AudioThread finished.")

    def get_latest_pts(self) -> int:
        """Returns the most recent audio PTS in microseconds for A/V sync."""
        with self._pts_lock:
            return self._latest_audio_pts

    def set_volume(self, volume: float):
        if self.player:
            self.player.set_volume(volume)

    def set_muted(self, muted: bool):
        if self.player:
            self.player.set_muted(muted)

    def stop(self):
        self._running = False
        # Close the reader socket to unblock recv()
        if hasattr(self.reader, 'close'):
            try:
                self.reader.close()
            except Exception:
                pass
        if PYSIDE_AUDIO_AVAILABLE and hasattr(self, 'wait'):
            if not self.wait(3000):
                logger.warning("AudioThread did not stop within 3s, terminating")
                self.terminate()
                self.wait(1000)
