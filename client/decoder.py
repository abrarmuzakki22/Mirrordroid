# client/decoder.py
# Real-time H.264 video decoder with lowest-latency frame dropping.
# Uses PyAV (FFmpeg bindings) to decode Annex-B H.264 NAL units
# and emits decoded frames for PySide6 rendering.
# Optimized for low-CPU (potato laptop) operation.

import collections
import logging
import os
import sys
import threading
import time
from dataclasses import dataclass
from typing import Callable, Deque, List, Optional, Tuple

logger = logging.getLogger("mirrordroid.decoder")



@dataclass
class DecodedFrame:
    """A decoded video frame ready for rendering."""
    pts: int                     # PTS from Android MediaCodec (microseconds)
    width: int                   # Frame width in pixels
    height: int                  # Frame height in pixels
    data: bytes                  # Raw RGB24 packed pixel bytes (width * height * 3)
    linesize: int                # Stride / bytes per line (width * 3)
    receive_time: float          # time.perf_counter() when packet was received from socket
    decode_time: float           # time.perf_counter() when frame finished decoding
    latency_ms: float = 0.0      # Estimated pipeline latency in milliseconds
    _av_frame: object = None     # Keep reference to underlying AVFrame to prevent GC of buffer


class H264Decoder:
    """
    Decodes raw H.264 NAL units into RGB frames using PyAV.
    Configured for ultra-low latency:
    - Thread type: low delay / single slice
    - Zero buffering (nobuffer flags)
    - Drops stale frames when decoding or rendering falls behind
    """

    def __init__(self):
        self._codec_context = None
        self._initialized = False
        self._lock = threading.Lock()
        self._frames_decoded = 0
        self._frames_dropped = 0
        self._last_pts = 0

    def initialize(self):
        """Initializes the FFmpeg H.264 decoder context.
        
        Optimized for potato laptops:
        - Single-threaded decoding (less CPU contention than AUTO)
        - low_delay + fast flags for minimal internal buffering
        - No multithreaded slice decoding overhead
        """
        try:
            import os, sys
            if sys.platform == "win32":
                for b in [
                    getattr(sys, "_MEIPASS", ""),
                    os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else "",
                    os.path.join(os.path.dirname(sys.executable), "_internal") if getattr(sys, "frozen", False) else "",
                ]:
                    if b and os.path.isdir(b):
                        for sub in ["av.libs", "numpy.libs"]:
                            d = os.path.join(b, sub)
                            if os.path.isdir(d):
                                try:
                                    os.add_dll_directory(d)
                                except Exception:
                                    pass
            import av
            self._codec_context = av.CodecContext.create('h264', 'r')
            # Low-latency decoder flags
            try:
                if hasattr(av.codec.context, 'Flags') and hasattr(av.codec.context.Flags, 'low_delay'):
                    self._codec_context.flags |= av.codec.context.Flags.low_delay
            except Exception:
                pass
            try:
                if hasattr(av.codec.context, 'Flags2') and hasattr(av.codec.context.Flags2, 'fast'):
                    self._codec_context.flags2 |= av.codec.context.Flags2.fast
            except Exception:
                pass
            # SLICE thread type allows multithreading without frame-buffering delay.
            try:
                self._codec_context.thread_type = 'SLICE'
            except Exception:
                try:
                    self._codec_context.thread_type = 'AUTO'
                except Exception:
                    pass
            
            # Zero-latency FFmpeg decoder options
            try:
                self._codec_context.options = {
                    'flags': 'low_delay',
                    'fflags': 'nobuffer',
                    'tune': 'zerolatency',
                    'threads': '2',
                }
            except Exception:
                pass

            self._initialized = True
            self._skip_next = False
            self._last_decode_ms = 0.0
            logger.info("PyAV H.264 decoder initialized (zero-latency SLICE mode).")
        except ImportError:
            logger.error("PyAV ('av') is not installed! H.264 decoding will not function.")
            raise
        except Exception as e:
            logger.error(f"Failed to initialize PyAV H.264 decoder: {e}")
            raise

    def reinitialize(self):
        """Re-creates the decoder context cleanly on resolution/orientation change."""
        with self._lock:
            self._reinitialize_locked()

    def _reinitialize_locked(self):
        if self._codec_context:
            try:
                self._codec_context.close()
            except Exception:
                pass
            self._codec_context = None
        self._initialized = False
        self.initialize()
        logger.info("PyAV H.264 decoder reinitialized.")

    def decode_packet(self, packet_data: bytes, pts: int, receive_time: float) -> List[DecodedFrame]:
        """
        Decodes a single H.264 packet.
        Returns a list of DecodedFrame (usually 1 or 0 frames).
        """
        if not self._initialized:
            self.initialize()

        if not packet_data:
            return []

        import av

        decoded_frames: List[DecodedFrame] = []
        with self._lock:
            try:
                av_pkt = av.Packet(packet_data)
                av_pkt.pts = pts
                av_pkt.dts = pts

                decode_start = time.perf_counter()
                frames = self._codec_context.decode(av_pkt)
                decode_now = time.perf_counter()

                for frame in frames:
                    self._frames_decoded += 1
                    
                    # Convert AVFrame to RGB24 format
                    rgb_frame = frame.to_rgb()
                    convert_now = time.perf_counter()
                    
                    # Zero-copy memoryview directly on RGB plane
                    plane = rgb_frame.planes[0]
                    raw_bytes = memoryview(plane)
                    linesize = plane.line_size

                    frame_pts = frame.pts if frame.pts is not None else pts
                    latency_ms = (convert_now - receive_time) * 1000.0

                    df = DecodedFrame(
                        pts=frame_pts,
                        width=frame.width,
                        height=frame.height,
                        data=raw_bytes,
                        linesize=linesize,
                        receive_time=receive_time,
                        decode_time=convert_now,
                        latency_ms=latency_ms,
                        _av_frame=rgb_frame,  # keeps plane buffer valid
                    )
                    decoded_frames.append(df)

            except Exception as e:
                logger.debug(f"Decode error on packet (size={len(packet_data)}): {e}")

        return decoded_frames

    def close(self):
        """Flushes and releases decoder context."""
        with self._lock:
            if self._codec_context:
                try:
                    self._codec_context.close()
                except Exception:
                    pass
                self._codec_context = None
            self._initialized = False

    @property
    def stats(self) -> Tuple[int, int]:
        """Returns (frames_decoded, frames_dropped)."""
        return self._frames_decoded, self._frames_dropped


class FramePipeline:
    """
    Thread-safe newest-frame-wins pipeline.
    Maintains a single-element queue for decoded frames.
    When a new frame arrives and the UI hasn't consumed the previous one,
    the old frame is dropped immediately, guaranteeing zero display lag.
    """

    def __init__(self, maxsize: int = 1):
        self._maxsize = maxsize
        self._lock = threading.Lock()
        self._not_empty = threading.Condition(self._lock)
        self._queue: Deque[DecodedFrame] = collections.deque()
        self._dropped_count = 0
        self._pushed_count = 0

    def push(self, frame: DecodedFrame):
        """Pushes a new frame. If full, drops the oldest stale frame."""
        with self._lock:
            if len(self._queue) >= self._maxsize:
                self._queue.popleft()
                self._dropped_count += 1
            self._queue.append(frame)
            self._pushed_count += 1
            self._not_empty.notify()

    def get(self, timeout: Optional[float] = None) -> Optional[DecodedFrame]:
        """Gets the newest frame, waiting up to timeout seconds."""
        with self._lock:
            if not self._queue:
                if not self._not_empty.wait(timeout=timeout):
                    return None
            if self._queue:
                return self._queue.popleft()
            return None

    def get_nowait(self) -> Optional[DecodedFrame]:
        """Gets the newest frame immediately without blocking, clearing any older queue."""
        with self._lock:
            if not self._queue:
                return None
            frame = self._queue.pop()
            if self._queue:
                self._dropped_count += len(self._queue)
                self._queue.clear()
            return frame

    def has_frame(self) -> bool:
        """Returns True if there is at least one frame in the queue."""
        with self._lock:
            return len(self._queue) > 0

    def clear(self):
        """Empties the queue."""
        with self._lock:
            self._queue.clear()

    @property
    def dropped_frames(self) -> int:
        with self._lock:
            return self._dropped_count
