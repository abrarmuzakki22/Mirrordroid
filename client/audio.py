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
    from PySide6.QtCore import QIODevice, QObject, QThread, Signal, Slot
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

    def Slot(*types, **kwargs):
        """No-op Qt slot decorator when PySide6 is unavailable."""
        return lambda fn: fn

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
                # Use a short read timeout so shutdown can unblock immediately
                sock.settimeout(0.3)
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

        if size > 524_288:
            logger.warning(f"Audio packet payload size too large ({size} bytes), aborting.")
            return None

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
        self.total_pcm_produced: int = 0
        self.decode_errors: int = 0

    def initialize(self):
        import av
        self._codec = av.CodecContext.create('opus', 'r')
        self._codec.sample_rate = self.sample_rate
        layout_str = 'stereo' if self.channels == 2 else 'mono'
        self._codec.layout = layout_str
        self._codec.open()
        self._resampler = av.AudioResampler(format='s16', layout=layout_str, rate=self.sample_rate)
        self._initialized = True
        logger.info(f"OpusAudioDecoder initialized ({self.sample_rate}Hz, {layout_str})")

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
            result = b''.join(pcm_chunks)
            self.total_pcm_produced += len(result)
            return result
        except Exception as e:
            self.decode_errors += 1
            if self.decode_errors <= 5 or self.decode_errors % 100 == 0:
                logger.warning(
                    f"Opus decode error on packet of {len(packet_data)}B "
                    f"(failure #{self.decode_errors}): {e}"
                )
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
    Supports volume control (0.0 to 1.0), format conversion (Int16 to Float32/Int32),
    output device selection, partial write buffering, and diagnostics.
    """

    def __init__(self, sample_rate: int = 48000, channels: int = 2, device=None, parent=None):
        if PYSIDE_AUDIO_AVAILABLE:
            super().__init__(parent)
        self.sample_rate = sample_rate
        self.channels = channels
        self._target_device = device

        self._sink: Optional[QAudioSink] = None
        self._io_device: Optional[QIODevice] = None
        self._volume: float = 1.0
        self._muted: bool = False
        self._closed = False
        self._conversion_mode: Optional[str] = None
        self._target_format: Optional[QAudioFormat] = None
        self._pending_buffer = bytearray()

        self.device_name: str = "None"
        self.total_pcm_received: int = 0
        self.total_pcm_written: int = 0
        self.last_write_status: Optional[int] = None
        self.last_sink_state = None
        self.last_sink_error = None
        self.error_message: Optional[str] = None
        self._consecutive_zeros: int = 0

        if PYSIDE_AUDIO_AVAILABLE:
            self._init_audio_sink()

    def _init_audio_sink(self, device=None):
        if device is not None:
            self._target_device = device

        if not PYSIDE_AUDIO_AVAILABLE:
            return

        if self._sink:
            try:
                self._sink.stop()
            except Exception:
                pass
            self._sink = None
            self._io_device = None
        self._pending_buffer.clear()
        self._consecutive_zeros = 0

        default_device = self._target_device or QMediaDevices.defaultAudioOutput()
        if default_device is None or default_device.isNull():
            self.device_name = "None (No audio output device found)"
            self.error_message = "No audio output device found on system."
            logger.error(self.error_message)
            return

        self.device_name = default_device.description()

        target_format = QAudioFormat()
        target_format.setSampleRate(self.sample_rate)
        target_format.setChannelCount(self.channels)
        target_format.setSampleFormat(QAudioFormat.SampleFormat.Int16)

        if not default_device.isFormatSupported(target_format):
            pref = default_device.preferredFormat()
            logger.info(
                f"Audio output '{self.device_name}' does not natively support Int16 {self.sample_rate}Hz {self.channels}ch. "
                f"Adapting to preferred format: {pref.sampleRate()}Hz {pref.channelCount()}ch {pref.sampleFormat()}"
            )
            target_format = pref
            if pref.sampleFormat() == QAudioFormat.SampleFormat.Float:
                self._conversion_mode = "float"
            elif pref.sampleFormat() == QAudioFormat.SampleFormat.Int32:
                self._conversion_mode = "int32"
            else:
                self._conversion_mode = None
        else:
            self._conversion_mode = None

        self._target_format = target_format
        self._sink = QAudioSink(default_device, target_format)

        bytes_per_sample = 4 if self._conversion_mode in ("float", "int32") else 2
        buffer_bytes = max(
            int((target_format.sampleRate() * target_format.channelCount() * bytes_per_sample) * 0.200),
            16384
        )
        self._sink.setBufferSize(buffer_bytes)
        self._sink.setVolume(0.0 if self._muted else self._volume)
        self._io_device = self._sink.start()

        has_error = False
        if not self._io_device:
            has_error = True
        elif self._sink:
            err = self._sink.error()
            if getattr(err, "value", 0) != 0 and getattr(err, "name", "NoError") != "NoError":
                has_error = True

        if has_error:
            self.error_message = f"Failed to start QAudioSink on '{self.device_name}': error={self._sink.error() if self._sink else 'none'}"
            logger.error(self.error_message)
        else:
            self.error_message = None
            try:
                self._sink.stateChanged.connect(self._on_sink_state_changed)
            except Exception:
                pass
            logger.info(
                f"QAudioSink active on '{self.device_name}': "
                f"{target_format.sampleRate()}Hz, {target_format.channelCount()}ch, "
                f"format={target_format.sampleFormat()}, conversion={self._conversion_mode}, "
                f"buffer={buffer_bytes}B, volume={self._volume:.2f}"
            )

    @Slot()
    def _on_sink_state_changed(self):
        """Monitors QAudioSink state changes and recovers automatically if device stalls or suspends."""
        if not PYSIDE_AUDIO_AVAILABLE or self._closed or not self._sink:
            return
        try:
            new_state = self._sink.state()
            state_name = getattr(new_state, 'name', str(new_state))
            if state_name == "SuspendedState":
                logger.info("AudioSink entered SuspendedState, resuming...")
                if self._sink and not self._closed:
                    self._sink.resume()
            elif state_name == "StoppedState":
                if self._sink and not self._closed:
                    err = self._sink.error()
                    err_val = getattr(err, 'value', 0)
                    if err_val != 0:
                        logger.warning(f"AudioSink stopped with error {err}, recovering sink...")
                        self._init_audio_sink()
        except Exception as e:
            logger.debug(f"Error handling sink state change: {e}")

    def set_output_device(self, device):
        """Switches playback to a different audio output device."""
        self._init_audio_sink(device=device)

    @Slot(bytes)
    def write_pcm(self, pcm_data: bytes):
        """Writes raw PCM data to the audio output device with format conversion and partial write buffering."""
        if self._closed or self._muted or not pcm_data:
            return

        if not self._io_device:
            return

        self.total_pcm_received += len(pcm_data)

        try:
            if self._conversion_mode == "float":
                import numpy as np
                audio_np = np.frombuffer(pcm_data, dtype=np.int16).astype(np.float32) / 32768.0
                converted = audio_np.tobytes()
            elif self._conversion_mode == "int32":
                import numpy as np
                audio_np = (np.frombuffer(pcm_data, dtype=np.int16).astype(np.int32) << 16)
                converted = audio_np.tobytes()
            else:
                converted = pcm_data

            self._pending_buffer.extend(converted)

            # Cap pending buffer to ~400ms (aligned to PCM frame boundary) to prevent channel/byte corruption
            if self._target_format:
                bytes_per_sample = 4 if self._conversion_mode in ("float", "int32") else 2
                frame_bytes = max(1, self._target_format.channelCount() * bytes_per_sample)
                bytes_per_sec = self._target_format.sampleRate() * frame_bytes
                max_pending = (int(bytes_per_sec * 0.4) // frame_bytes) * frame_bytes
                if len(self._pending_buffer) > max_pending:
                    drop = len(self._pending_buffer) - max_pending
                    drop = (drop // frame_bytes) * frame_bytes
                    if drop > 0:
                        del self._pending_buffer[:drop]

            while self._pending_buffer and not self._closed:
                to_write = bytes(self._pending_buffer)
                written = self._io_device.write(to_write)
                self.last_write_status = written
                if self._sink:
                    self.last_sink_state = self._sink.state()
                    self.last_sink_error = self._sink.error()

                if written > 0:
                    self.total_pcm_written += written
                    del self._pending_buffer[:written]
                    self._consecutive_zeros = 0
                elif written == 0:
                    self._consecutive_zeros += 1
                    # Ring-buffer full is normal while ActiveState with NoError;
                    # only recover when the sink is genuinely stopped/errored or suspended.
                    if self._sink and self._consecutive_zeros >= 30:
                        state_name = getattr(self._sink.state(), 'name', '')
                        err_val = getattr(self._sink.error(), 'value', 0)
                        if state_name == "SuspendedState":
                            try:
                                self._sink.resume()
                            except Exception:
                                pass
                            self._consecutive_zeros = 0
                        elif state_name == "StoppedState" or err_val != 0:
                            logger.warning(f"AudioSink stopped/errored (consecutive_zeros={self._consecutive_zeros}, state={state_name}, error={self._sink.error()}), recovering sink...")
                            self._consecutive_zeros = 0
                            self._init_audio_sink()
                            break
                        else:
                            # Healthy ActiveState with full buffer; wait for playback to drain.
                            self._consecutive_zeros = 0
                    break
                else:
                    err_val = getattr(self._sink.error(), 'value', 0) if self._sink else 0
                    if err_val != 0:
                        logger.warning(
                            f"QIODevice.write error {written}, sink error: "
                            f"{self._sink.error() if self._sink else 'none'}"
                        )
                        self._init_audio_sink()
                    break

        except Exception as e:
            logger.error(f"Error in AudioPlayer.write_pcm: {e}", exc_info=True)

    def set_volume(self, volume: float):
        """Sets playback volume between 0.0 and 1.0."""
        self._volume = max(0.0, min(1.0, volume))
        if self._sink and not self._muted:
            self._sink.setVolume(self._volume)

    def get_volume(self) -> float:
        return self._volume

    def set_muted(self, muted: bool):
        """Mutes or unmutes audio playback."""
        self._muted = muted
        if self._sink:
            self._sink.setVolume(0.0 if self._muted else self._volume)
            if not self._muted:
                self._consecutive_zeros = 0
                try:
                    if getattr(self._sink.state(), 'name', '') == "SuspendedState":
                        self._sink.resume()
                except Exception:
                    pass

    def is_muted(self) -> bool:
        return self._muted

    def close(self):
        if self._closed:
            return
        self._closed = True
        self._pending_buffer.clear()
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
    def __init__(self, target_delay_ms: float = 40.0, max_delay_ms: float = 100.0,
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
    stream_started = Signal()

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
        self._first_frame_emitted = False
        self._latest_audio_pts = 0
        self._pts_lock = threading.Lock()
        self.packet_count = 0
        self.total_bytes_received = 0
        self.total_pcm_decoded = 0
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
        last_log_time = time.time()
        try:
            if self.decoder:
                self.decoder.initialize()

            silent_heartbeats = 0
            while self._running:
                packet = self.reader.read_packet()
                if packet is None:
                    if self._running:
                        logger.info("Audio stream ended.")
                    break

                if not packet.data:
                    if self.packet_count == 0:
                        silent_heartbeats += 1
                        if silent_heartbeats >= 3:
                            logger.warning("Server is in silent mode (audio capture blocked on device).")
                            if self._running and PYSIDE_AUDIO_AVAILABLE:
                                self.audio_error.emit("Audio internal tidak tersedia/diblokir di HP")
                            break
                    continue

                self.packet_count += 1
                self.total_bytes_received += len(packet.data)

                with self._pts_lock:
                    self._latest_audio_pts = packet.pts

                # Decode audio
                if self.decoder:
                    pcm_data = self.decoder.decode(packet.data)
                else:
                    pcm_data = packet.data

                if pcm_data:
                    self.total_pcm_decoded += len(pcm_data)

                # Periodic telemetry
                now = time.time()
                if now - last_log_time >= 5.0:
                    last_log_time = now
                    logger.info(
                        f"[Audio Telemetry] Packets: {self.packet_count}, "
                        f"In: {self.total_bytes_received}B, Decoded: {self.total_pcm_decoded}B, "
                        f"Sink Written: {getattr(self.player, 'total_pcm_written', 0)}B"
                    )

                # Feed adaptive jitter buffer
                if pcm_data and self._running:
                    self.jitter_buffer.push(pcm_data)
                    ready_chunk = self.jitter_buffer.pop()
                    if ready_chunk and self._running:
                        if not self._first_frame_emitted:
                            self._first_frame_emitted = True
                            self.stream_started.emit()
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
            self.wait(1500)
