# tests/test_phase4.py
# Unit and integration tests for Phase 4: Audio Mirroring & A/V Sync.
# Tests audio handshake, packet framing, Opus audio decoding via PyAV,
# AudioPlayer volume/mute controls, A/V sync skew telemetry, and live mock streaming.

import os
import socket
import struct
import sys
import threading
import time
import unittest

# Ensure project root is in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from PySide6.QtWidgets import QApplication

from client.audio import (
    AudioHandshake,
    AudioPacket,
    AudioPlayer,
    AudioStreamReader,
    AudioThread,
    CODEC_OPUS,
    CODEC_PCM,
    OpusAudioDecoder,
    PYSIDE_AUDIO_AVAILABLE,
)
from client.mock import MockMirrorDroidServer

app = QApplication.instance()
if app is None:
    app = QApplication(sys.argv)


class TestAudioProtocol(unittest.TestCase):
    """Tests AudioHandshake and AudioPacket framing serialization and deserialization."""

    def test_audio_handshake_dataclass(self):
        hs = AudioHandshake(sample_rate=48000, channels=2, codec_id=CODEC_OPUS)
        self.assertEqual(hs.sample_rate, 48000)
        self.assertEqual(hs.channels, 2)
        self.assertEqual(hs.codec_id, CODEC_OPUS)

    def test_audio_handshake_socket_parsing(self):
        # Create a socket pair
        server_sock, client_sock = socket.socketpair()
        try:
            # Server sends 4-byte handshake
            handshake_bytes = struct.pack('>HBB', 48000, 2, CODEC_OPUS)
            server_sock.sendall(handshake_bytes)

            reader = AudioStreamReader()
            reader._socket = client_sock
            hs = reader.read_handshake()

            self.assertEqual(hs.sample_rate, 48000)
            self.assertEqual(hs.channels, 2)
            self.assertEqual(hs.codec_id, CODEC_OPUS)
        finally:
            server_sock.close()
            client_sock.close()

    def test_audio_packet_framing(self):
        server_sock, client_sock = socket.socketpair()
        try:
            pts = 123456789
            payload = b"test_opus_frame_payload_data_bytes"
            header = struct.pack('>QI', pts, len(payload))
            server_sock.sendall(header + payload)

            reader = AudioStreamReader()
            reader._socket = client_sock
            pkt = reader.read_packet()

            self.assertIsNotNone(pkt)
            self.assertEqual(pkt.pts, pts)
            self.assertEqual(pkt.data, payload)
        finally:
            server_sock.close()
            client_sock.close()

    def test_empty_audio_packet(self):
        server_sock, client_sock = socket.socketpair()
        try:
            pts = 99999
            header = struct.pack('>QI', pts, 0)
            server_sock.sendall(header)

            reader = AudioStreamReader()
            reader._socket = client_sock
            pkt = reader.read_packet()

            self.assertIsNotNone(pkt)
            self.assertEqual(pkt.pts, pts)
            self.assertEqual(pkt.data, b'')
        finally:
            server_sock.close()
            client_sock.close()


class TestOpusAudioDecoder(unittest.TestCase):
    """Tests OpusAudioDecoder using PyAV to decode valid Opus packets."""

    def test_opus_decode_synthetic_frame(self):
        import av
        import numpy as np

        # Encode a valid 20ms Opus frame of 48000Hz stereo sine wave
        encoder = av.CodecContext.create('libopus', 'w')
        encoder.sample_rate = 48000
        encoder.layout = 'stereo'
        encoder.format = 's16'
        encoder.open()

        frame_samples = 960  # 20ms at 48kHz
        t = np.arange(0, frame_samples) / 48000.0
        sine = (np.sin(2 * np.pi * 440 * t) * 16384).astype(np.int16)
        stereo = np.column_stack((sine, sine)).flatten()

        frame = av.AudioFrame(format='s16', layout='stereo', samples=frame_samples)
        frame.planes[0].update(stereo.tobytes())
        frame.sample_rate = 48000
        packets = encoder.encode(frame)
        self.assertTrue(len(packets) > 0)
        encoded_data = bytes(packets[0])

        # Now decode it using OpusAudioDecoder
        decoder = OpusAudioDecoder(sample_rate=48000, channels=2)
        decoder.initialize()
        pcm_out = decoder.decode(encoded_data)
        decoder.close()

        self.assertGreater(len(pcm_out), 0)
        # 960 samples * 2 channels * 2 bytes/sample = 3840 bytes
        self.assertEqual(len(pcm_out), 3840)

    def test_opus_decode_empty(self):
        decoder = OpusAudioDecoder()
        self.assertEqual(decoder.decode(b''), b'')
        decoder.close()


class TestAudioPlayer(unittest.TestCase):
    """Tests AudioPlayer volume, mute, and playback buffer handling."""

    def setUp(self):
        if not PYSIDE_AUDIO_AVAILABLE:
            self.skipTest("PySide6.QtMultimedia not available")

    def test_player_volume_and_mute(self):
        player = AudioPlayer(sample_rate=48000, channels=2)

        # Default volume
        self.assertEqual(player._volume, 1.0)
        self.assertFalse(player.is_muted())

        # Volume setting and clamping
        player.set_volume(0.65)
        self.assertAlmostEqual(player._volume, 0.65, places=2)

        player.set_volume(1.5)  # Should clamp to 1.0
        self.assertEqual(player._volume, 1.0)

        player.set_volume(-0.5)  # Should clamp to 0.0
        self.assertEqual(player._volume, 0.0)

        # Mute
        player.set_volume(0.8)
        player.set_muted(True)
        self.assertTrue(player.is_muted())
        player.set_muted(False)
        self.assertFalse(player.is_muted())

        # Writing dummy PCM data shouldn't raise errors
        dummy_pcm = b'\x00' * 1920
        player.write_pcm(dummy_pcm)
        player.close()


class TestAVSync(unittest.TestCase):
    """Tests A/V synchronization skew calculation."""

    def test_skew_calculation(self):
        # Skew = (v_pts - a_pts) / 1000.0 (in milliseconds)
        v_pts = 10_500_000  # 10.5 seconds in microseconds
        a_pts = 10_480_000  # 10.48 seconds in microseconds
        skew_ms = (v_pts - a_pts) / 1000.0
        self.assertAlmostEqual(skew_ms, 20.0, places=1)

        # Audio ahead of video (negative skew)
        a_pts_ahead = 10_525_000
        skew_ahead_ms = (v_pts - a_pts_ahead) / 1000.0
        self.assertAlmostEqual(skew_ahead_ms, -25.0, places=1)

        # In-sync (skew = 0)
        skew_zero_ms = (v_pts - v_pts) / 1000.0
        self.assertEqual(skew_zero_ms, 0.0)


class TestMockAudioStreaming(unittest.TestCase):
    """Tests end-to-end audio streaming from MockMirrorDroidServer over TCP."""

    def test_mock_audio_stream(self):
        mock_server = MockMirrorDroidServer(
            host="127.0.0.1",
            video_port=27383,
            control_port=27384,
            audio_port=27385,
            width=360,
            height=640,
            fps=30,
        )
        mock_server.start()
        try:
            # Connect audio reader
            audio_reader = AudioStreamReader(host="127.0.0.1", port=27385)
            audio_reader.connect(timeout=3.0)

            # Read handshake
            handshake = audio_reader.read_handshake()
            self.assertEqual(handshake.sample_rate, 48000)
            self.assertEqual(handshake.channels, 2)
            self.assertEqual(handshake.codec_id, CODEC_OPUS)

            # Read audio packets
            decoder = OpusAudioDecoder(sample_rate=handshake.sample_rate, channels=handshake.channels)
            decoder.initialize()

            packets_received = 0
            prev_pts = -1

            for _ in range(5):
                pkt = audio_reader.read_packet()
                self.assertIsNotNone(pkt)
                self.assertGreater(pkt.pts, prev_pts)
                prev_pts = pkt.pts

                # Decode Opus packet to PCM
                pcm = decoder.decode(pkt.data)
                self.assertGreater(len(pcm), 0)
                packets_received += 1

            self.assertEqual(packets_received, 5)
            decoder.close()
            audio_reader.close()
        finally:
            mock_server.stop()


if __name__ == "__main__":
    unittest.main()
