import os
import sys
import time
import unittest
from fractions import Fraction

# Ensure project root is in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import av
import numpy as np

from client.decoder import DecodedFrame, FramePipeline, H264Decoder
from client.mock import MockMirrorDroidServer
from client.stream import VideoPacket, VideoStreamReader
from client.ui.video_widget import VideoWidget

from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication


# Headless Qt application instance for widget tests
app = QApplication.instance()
if app is None:
    app = QApplication(sys.argv)


class TestFramePipeline(unittest.TestCase):
    """Tests the thread-safe newest-frame-wins FramePipeline."""

    def test_pipeline_push_and_get(self):
        pipeline = FramePipeline(maxsize=1)
        frame1 = DecodedFrame(
            pts=1000, width=100, height=200, data=b'\x00' * 60000,
            linesize=300, receive_time=1.0, decode_time=1.005, latency_ms=5.0
        )
        pipeline.push(frame1)
        got = pipeline.get(timeout=0.5)
        self.assertIsNotNone(got)
        self.assertEqual(got.pts, 1000)
        self.assertEqual(pipeline.dropped_frames, 0)

    def test_pipeline_drops_stale_frames(self):
        pipeline = FramePipeline(maxsize=1)
        frame1 = DecodedFrame(
            pts=1000, width=10, height=10, data=b'\x00' * 300,
            linesize=30, receive_time=1.0, decode_time=1.002, latency_ms=2.0
        )
        frame2 = DecodedFrame(
            pts=2000, width=10, height=10, data=b'\x00' * 300,
            linesize=30, receive_time=1.033, decode_time=1.035, latency_ms=2.0
        )
        frame3 = DecodedFrame(
            pts=3000, width=10, height=10, data=b'\x00' * 300,
            linesize=30, receive_time=1.066, decode_time=1.068, latency_ms=2.0
        )

        pipeline.push(frame1)
        pipeline.push(frame2)
        pipeline.push(frame3)

        self.assertEqual(pipeline.dropped_frames, 2)
        got = pipeline.get_nowait()
        self.assertIsNotNone(got)
        self.assertEqual(got.pts, 3000)  # Only newest frame survives
        self.assertIsNone(pipeline.get_nowait())


class TestH264Decoder(unittest.TestCase):
    """Tests decoding real H.264 packets into DecodedFrame objects."""

    def setUp(self):
        self.decoder = H264Decoder()
        self.decoder.initialize()

    def tearDown(self):
        self.decoder.close()

    def test_decode_h264_stream(self):
        # Generate a test H.264 packet using libx264
        enc = av.CodecContext.create('libx264', 'w')
        enc.width = 320
        enc.height = 240
        enc.pix_fmt = 'yuv420p'
        enc.time_base = Fraction(1, 30)
        enc.options = {'tune': 'zerolatency', 'preset': 'ultrafast'}
        enc.open()

        # Create dummy frame
        arr = np.zeros((240, 320, 3), dtype=np.uint8)
        arr[:, :, 0] = 128  # Red-ish
        av_frame = av.VideoFrame.from_ndarray(arr, format='rgb24')
        av_frame.pts = 0
        av_frame.time_base = Fraction(1, 30)

        packets = enc.encode(av_frame)
        self.assertGreater(len(packets), 0)

        # Feed to decoder
        decoded_any = False
        for pkt in packets:
            recv_time = time.perf_counter()
            frames = self.decoder.decode_packet(bytes(pkt), pts=0, receive_time=recv_time)
            for df in frames:
                decoded_any = True
                self.assertEqual(df.width, 320)
                self.assertEqual(df.height, 240)
                self.assertEqual(len(df.data), 320 * 240 * 3)
                self.assertGreater(df.latency_ms, 0.0)

        self.assertTrue(decoded_any)


class TestVideoWidgetMath(unittest.TestCase):
    """Tests coordinate mapping and aspect ratio preservation in VideoWidget."""

    def setUp(self):
        self.widget = VideoWidget()
        self.widget.resize(800, 600)
        self.widget.set_device_dimensions(1080, 1920)  # Portrait phone

    def test_pillarboxing_calculation(self):
        # 800x600 widget with 1080x1920 phone (aspect 9:16 = 0.5625)
        # Widget is much wider than 9:16 -> must be pillarboxed
        rect = self.widget.get_video_rect()
        self.assertEqual(rect.height(), 600)
        expected_width = int(600 * (1080 / 1920))
        self.assertEqual(rect.width(), expected_width)
        self.assertGreater(rect.left(), 0)

    def test_letterboxing_calculation(self):
        # Set widget to be tall and narrow (e.g. 300x1000)
        self.widget.resize(300, 1000)
        rect = self.widget.get_video_rect()
        # 300 wide * (1920 / 1080) = ~533 height
        self.assertEqual(rect.width(), 300)
        self.assertLess(rect.height(), 1000)
        self.assertGreater(rect.top(), 0)

    def test_widget_to_device_coords(self):
        self.widget.resize(1080, 1920)
        self.widget.set_device_dimensions(1080, 1920)
        coords = self.widget.widget_to_device_coords(540, 960)
        self.assertIsNotNone(coords)
        dx, dy = coords
        self.assertEqual(dx, 540)
        self.assertEqual(dy, 960)

    def test_outside_video_rect_returns_none(self):
        self.widget.resize(1000, 500)
        self.widget.set_device_dimensions(1080, 1920)
        # x = 10 is outside the pillarboxed video rect
        coords = self.widget.widget_to_device_coords(10, 250)
        self.assertIsNone(coords)


class TestMockServerEndToEnd(unittest.TestCase):
    """Tests live mock server connection, handshake, and packet streaming."""

    def test_mock_stream_reception(self):
        # Port 0 lets the OS pick free ports so the test can run while the
        # desktop app is using the default ADB-forwarded ports.
        server = MockMirrorDroidServer(
            host="127.0.0.1", video_port=0, control_port=0, audio_port=0,
            width=320, height=480, fps=30
        )
        server.start()

        try:
            reader = VideoStreamReader(host="127.0.0.1", port=server.video_port)
            reader.connect(timeout=3.0)

            # Test handshake
            handshake = reader.read_handshake()
            self.assertEqual(handshake.width, 320)
            self.assertEqual(handshake.height, 480)
            self.assertEqual(handshake.codec_id, 1)

            # Test receiving packets
            packets_received = 0
            decoder = H264Decoder()
            decoder.initialize()

            for _ in range(10):
                packet = reader.read_packet()
                self.assertIsNotNone(packet)
                if packet.data:
                    packets_received += 1
                    frames = decoder.decode_packet(
                        packet.data, packet.pts, time.perf_counter()
                    )
                    for f in frames:
                        self.assertEqual(f.width, 320)
                        self.assertEqual(f.height, 480)

            self.assertGreater(packets_received, 0)
            decoder.close()
            reader.close()

        finally:
            server.stop()


if __name__ == "__main__":
    unittest.main()
