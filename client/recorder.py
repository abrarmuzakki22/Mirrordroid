# client/recorder.py
# High-performance screen & audio MP4 recorder for MirrorDroid.
# Records decoded video frames and audio PCM directly into Videos/MirrorDroid/
# utilizing PyAV (FFmpeg) with asynchronous queueing and zero GUI blocking.

import logging
import os
import queue
import threading
import time
from datetime import datetime
from typing import Optional, Tuple

import numpy as np

try:
    import av
    PYAV_AVAILABLE = True
except ImportError:
    PYAV_AVAILABLE = False

try:
    from PIL import Image
    PIL_AVAILABLE = True
except ImportError:
    PIL_AVAILABLE = False

logger = logging.getLogger("mirrordroid.recorder")


def get_default_record_dir() -> str:
    """Returns the default recording directory: ~/Videos/MirrorDroid."""
    record_dir = os.path.join(os.path.expanduser("~"), "Videos", "MirrorDroid")
    try:
        os.makedirs(record_dir, exist_ok=True)
    except Exception as e:
        logger.warning(f"Could not create default Videos directory ({e}), falling back to local Videos/MirrorDroid")
        record_dir = os.path.join(".", "Videos", "MirrorDroid")
        os.makedirs(record_dir, exist_ok=True)
    return record_dir


class ScreenRecorder:
    """
    Asynchronous MP4 screen and audio recorder.
    Runs encoding on a dedicated background worker thread so live video streaming
    and GUI rendering remain smooth (60 FPS) with low CPU usage.
    """

    def __init__(
        self,
        width: int,
        height: int,
        fps: int = 30,
        output_path: Optional[str] = None,
        sample_rate: int = 48000,
        channels: int = 2,
        include_audio: bool = True
    ):
        if not PYAV_AVAILABLE:
            raise RuntimeError("PyAV is required for ScreenRecorder.")

        self.width = int(width)
        self.height = int(height)
        self.fps = max(15, min(60, int(fps)))
        self.sample_rate = int(sample_rate)
        self.channels = int(channels)
        self.include_audio = include_audio

        if output_path is None:
            folder = get_default_record_dir()
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            self.filepath = os.path.join(folder, f"MirrorDroid_{timestamp}.mp4")
        else:
            self.filepath = output_path
            os.makedirs(os.path.dirname(os.path.abspath(self.filepath)), exist_ok=True)

        self._video_queue = queue.Queue(maxsize=180)
        self._audio_queue = queue.Queue(maxsize=400)
        self._running = False
        self._thread: Optional[threading.Thread] = None

        self.frames_recorded = 0
        self.audio_samples_recorded = 0
        self.start_time: float = 0.0
        self.duration: float = 0.0
        self.file_size: int = 0
        self.error_message: Optional[str] = None

    def start(self):
        """Starts the background recording thread."""
        if self._running:
            return
        self._running = True
        self.start_time = time.time()
        self._thread = threading.Thread(target=self._record_worker, name="ScreenRecorderWorker", daemon=True)
        self._thread.start()
        logger.info(f"Screen recording started -> {self.filepath} ({self.width}x{self.height} @ {self.fps}fps)")

    def write_video_frame(self, frame_or_bytes, width: Optional[int] = None, height: Optional[int] = None):
        """
        Pushes a decoded video frame into the recording queue.
        Accepts DecodedFrame object or raw RGB24 bytes.
        """
        if not self._running:
            return
        try:
            # Handle DecodedFrame dataclass or raw tuple
            if hasattr(frame_or_bytes, "data") and hasattr(frame_or_bytes, "width") and hasattr(frame_or_bytes, "height"):
                item = (frame_or_bytes.data, frame_or_bytes.width, frame_or_bytes.height)
            elif isinstance(frame_or_bytes, bytes):
                item = (frame_or_bytes, width or self.width, height or self.height)
            else:
                return

            self._video_queue.put_nowait(item)
        except queue.Full:
            # Drop frame if worker is momentarily overloaded to avoid memory blowup
            pass

    def write_audio_pcm(self, pcm_bytes: bytes):
        """Pushes raw S16LE stereo PCM bytes into the audio recording queue."""
        if not self._running or not self.include_audio or not pcm_bytes:
            return
        try:
            self._audio_queue.put_nowait(pcm_bytes)
        except queue.Full:
            pass

    def stop(self) -> str:
        """
        Stops recording, flushes all pending frames/audio, closes MP4 container,
        and returns the finalized file path.
        """
        if not self._running and not self._thread:
            return self.filepath

        self._running = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=5.0)
            self._thread = None

        self.duration = max(0.0, time.time() - self.start_time)
        if os.path.isfile(self.filepath):
            self.file_size = os.path.getsize(self.filepath)
        logger.info(f"Screen recording finished: {self.filepath} ({self.frames_recorded} frames, {self.file_size} bytes)")
        return self.filepath

    def _record_worker(self):
        """Background worker: encodes video and audio into MP4."""
        container = None
        v_stream = None
        a_stream = None
        audio_pts = 0
        video_pts = 0

        try:
            container = av.open(self.filepath, mode="w", format="mp4")

            # 1. Video stream setup (H.264 ultrafast preset)
            v_stream = container.add_stream("h264", rate=self.fps)
            v_stream.width = self.width
            v_stream.height = self.height
            v_stream.pix_fmt = "yuv420p"
            v_stream.options = {
                "preset": "ultrafast",
                "tune": "zerolatency",
                "crf": "23",
            }

            # 2. Audio stream setup (AAC stereo)
            if self.include_audio:
                try:
                    layout_str = "stereo" if self.channels == 2 else "mono"
                    a_stream = container.add_stream("aac", rate=self.sample_rate, layout=layout_str)
                    a_stream.format = "fltp"
                except Exception as e:
                    logger.warning(f"Could not initialize AAC audio stream ({e}), recording video only.")
                    a_stream = None

            # Buffer for assembling 1024-sample AAC frames
            audio_buffer = bytearray()
            bytes_per_sample = self.channels * 2  # 16-bit PCM = 2 bytes per channel
            frame_sample_count = 1024
            frame_bytes_needed = frame_sample_count * bytes_per_sample

            while self._running or not self._video_queue.empty() or not self._audio_queue.empty():
                processed_anything = False

                # A. Process Video Frame
                try:
                    raw_data, fw, fh = self._video_queue.get_nowait()
                    processed_anything = True

                    # Dimension check (e.g. rotation during recording)
                    if fw != self.width or fh != self.height:
                        if PIL_AVAILABLE:
                            img = Image.frombytes("RGB", (fw, fh), raw_data)
                            img = img.resize((self.width, self.height), Image.Resampling.BILINEAR)
                            arr = np.asarray(img, dtype=np.uint8)
                        else:
                            arr = np.zeros((self.height, self.width, 3), dtype=np.uint8)
                    else:
                        arr = np.frombuffer(raw_data, dtype=np.uint8).reshape((self.height, self.width, 3))

                    v_frame = av.VideoFrame.from_ndarray(arr, format="rgb24")
                    v_frame.pts = video_pts
                    video_pts += 1

                    for pkt in v_stream.encode(v_frame):
                        container.mux(pkt)

                    self.frames_recorded += 1
                except queue.Empty:
                    pass
                except Exception as e:
                    logger.debug(f"Video frame encode error: {e}")

                # B. Process Audio Chunks
                if a_stream:
                    try:
                        pcm_chunk = self._audio_queue.get_nowait()
                        processed_anything = True
                        audio_buffer.extend(pcm_chunk)

                        while len(audio_buffer) >= frame_bytes_needed:
                            chunk = bytes(audio_buffer[:frame_bytes_needed])
                            del audio_buffer[:frame_bytes_needed]

                            # Convert S16LE to float32 planar [-1.0, 1.0]
                            int_samples = np.frombuffer(chunk, dtype=np.int16)
                            if self.channels == 2:
                                stereo = int_samples.reshape((-1, 2)).T
                                fltp = stereo.astype(np.float32) / 32768.0
                            else:
                                fltp = int_samples.reshape((1, -1)).astype(np.float32) / 32768.0

                            a_frame = av.AudioFrame.from_ndarray(fltp, format="fltp", layout="stereo" if self.channels == 2 else "mono")
                            a_frame.rate = self.sample_rate
                            a_frame.pts = audio_pts
                            audio_pts += frame_sample_count

                            for pkt in a_stream.encode(a_frame):
                                container.mux(pkt)

                            self.audio_samples_recorded += frame_sample_count
                    except queue.Empty:
                        pass
                    except Exception as e:
                        logger.debug(f"Audio chunk encode error: {e}")

                if not processed_anything:
                    time.sleep(0.005)

            # Flush remaining audio buffer if any
            if a_stream and len(audio_buffer) >= bytes_per_sample * 64:
                try:
                    num_samples = len(audio_buffer) // bytes_per_sample
                    int_samples = np.frombuffer(bytes(audio_buffer[:num_samples * bytes_per_sample]), dtype=np.int16)
                    if self.channels == 2:
                        stereo = int_samples.reshape((-1, 2)).T
                        fltp = stereo.astype(np.float32) / 32768.0
                    else:
                        fltp = int_samples.reshape((1, -1)).astype(np.float32) / 32768.0
                    a_frame = av.AudioFrame.from_ndarray(fltp, format="fltp", layout="stereo" if self.channels == 2 else "mono")
                    a_frame.rate = self.sample_rate
                    a_frame.pts = audio_pts
                    for pkt in a_stream.encode(a_frame):
                        container.mux(pkt)
                except Exception:
                    pass

            # Flush encoders
            if v_stream:
                for pkt in v_stream.encode():
                    container.mux(pkt)
            if a_stream:
                for pkt in a_stream.encode():
                    container.mux(pkt)

        except Exception as e:
            logger.error(f"Recording error: {e}")
            self.error_message = str(e)
        finally:
            if container:
                try:
                    container.close()
                except Exception:
                    pass

