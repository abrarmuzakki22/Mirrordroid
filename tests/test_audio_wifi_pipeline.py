# tests/test_audio_wifi_pipeline.py
# Comprehensive tests for MirrorDroid Live Audio over Wi-Fi:
# - Protocol framing (4-byte handshake, 12-byte header, Opus/PCM packets)
# - Adaptive jitter buffer latency bounds & packet drop on Wi-Fi jitter
# - Wi-Fi multi-candidate connection fallback & worker cancellation
# - Audio player volume & mute controls
# - Disconnect, reconnect, and cleanup safety

import collections
import os
import socket
import struct
import sys
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from client.audio import (
    CODEC_OPUS,
    CODEC_PCM,
    AudioHandshake,
    AudioJitterBuffer,
    AudioPacket,
    AudioPlayer,
    AudioStreamReader,
    AudioThread,
    OpusAudioDecoder,
)
from client.ui.main_window import AudioConnectWorker


class TestAudioProtocolFraming(unittest.TestCase):
    """Tests framing, parsing, and error guards in AudioStreamReader."""

    def test_audio_handshake_parsing(self):
        # 4 bytes: sample_rate (u16) + channels (u8) + codec_id (u8)
        raw_handshake = struct.pack(">HBB", 48000, 2, CODEC_OPUS)
        self.assertEqual(len(raw_handshake), 4)

        reader = AudioStreamReader(host="127.0.0.1", port=27185)
        reader._read_exact = MagicMock(return_value=raw_handshake)

        hs = reader.read_handshake()
        self.assertEqual(hs.sample_rate, 48000)
        self.assertEqual(hs.channels, 2)
        self.assertEqual(hs.codec_id, CODEC_OPUS)

    def test_audio_packet_parsing(self):
        # 12 bytes header: pts (u64) + size (u32) + payload
        pts_in = 123456789
        payload = b"\x01\x02\x03\x04\x05\x06"
        header = struct.pack(">QI", pts_in, len(payload))

        reader = AudioStreamReader(host="127.0.0.1", port=27185)
        reader._read_exact = MagicMock(side_effect=[header, payload])

        pkt = reader.read_packet()
        self.assertIsNotNone(pkt)
        self.assertEqual(pkt.pts, pts_in)
        self.assertEqual(pkt.data, payload)

    def test_audio_packet_heartbeat_zero_size(self):
        # Heartbeat packet with size = 0
        header = struct.pack(">QI", 999999, 0)
        reader = AudioStreamReader(host="127.0.0.1", port=27185)
        reader._read_exact = MagicMock(return_value=header)

        pkt = reader.read_packet()
        self.assertIsNotNone(pkt)
        self.assertEqual(pkt.pts, 999999)
        self.assertEqual(pkt.data, b"")

    def test_audio_packet_oversized_payload_rejected(self):
        # Corrupted packet claiming 10 MB payload (> 512 KiB sanity limit)
        header = struct.pack(">QI", 1000, 10 * 1024 * 1024)
        reader = AudioStreamReader(host="127.0.0.1", port=27185)
        reader._read_exact = MagicMock(return_value=header)

        pkt = reader.read_packet()
        self.assertIsNone(pkt)

    def test_audio_stream_reader_clean_close(self):
        reader = AudioStreamReader(host="127.0.0.1", port=27185)
        mock_sock = MagicMock()
        reader._socket = mock_sock
        reader._closed = False

        reader.close()
        self.assertTrue(reader._closed)
        self.assertIsNone(reader._socket)
        mock_sock.close.assert_called_once()


class TestAudioJitterBuffer(unittest.TestCase):
    """Tests adaptive jitter buffer behavior, priming, and Wi-Fi latency capping."""

    def test_jitter_buffer_priming_and_delay(self):
        # 48000Hz * 2 channels * 2 bytes = 192 bytes/ms
        # target_delay_ms = 50.0 -> target_bytes = 9600 bytes
        # max_delay_ms = 100.0 -> max_bytes = 19200 bytes
        jb = AudioJitterBuffer(
            target_delay_ms=50.0,
            max_delay_ms=100.0,
            sample_rate=48000,
            channels=2
        )
        self.assertEqual(jb.bytes_per_ms, 192)
        self.assertEqual(jb.target_bytes, 9600)
        self.assertEqual(jb.max_bytes, 19200)

        # Before reaching target_bytes, pop() returns None (priming phase)
        small_chunk = b"\x00" * 4000
        jb.push(small_chunk)
        self.assertIsNone(jb.pop())

        # Push another chunk to reach 10000 bytes (>= 9600 bytes) -> primed!
        more_chunk = b"\x01" * 6000
        jb.push(more_chunk)
        popped = jb.pop()
        self.assertIsNotNone(popped)
        self.assertEqual(len(popped), 4000)

    def test_jitter_buffer_drops_oldest_on_wifi_burst(self):
        # If Wi-Fi lag dumps 300ms of audio, oldest chunks must be dropped to prevent delay
        jb = AudioJitterBuffer(
            target_delay_ms=50.0,
            max_delay_ms=100.0,
            sample_rate=48000,
            channels=2
        )
        # Push 5 chunks of 5000 bytes = 25000 bytes (> max_bytes 19200)
        for i in range(5):
            jb.push(bytes([i]) * 5000)

        # Buffered bytes should never exceed max_bytes + single chunk
        self.assertLessEqual(jb._buffered_bytes, jb.max_bytes + 5000)
        # Oldest chunk (chunk 0) should have been dropped
        first_popped = jb.pop()
        self.assertNotEqual(first_popped[0], 0)


class TestAudioConnectWorkerFallback(unittest.TestCase):
    """Tests connection to candidate hosts with Wi-Fi priority and ADB fallback."""

    def test_worker_falls_back_to_second_host(self):
        hosts = ["192.168.1.99", "127.0.0.1"]
        worker = AudioConnectWorker(hosts=hosts, port=27185, timeout=1.0)

        connected_called = []
        failed_called = []

        def on_connected(reader, handshake):
            connected_called.append((reader, handshake))

        def on_failed(err):
            failed_called.append(err)

        worker.connected.connect(on_connected)
        worker.failed.connect(on_failed)

        fake_handshake = AudioHandshake(48000, 2, CODEC_OPUS)

        def mock_reader_factory(host, port):
            mock = MagicMock(spec=AudioStreamReader)
            if host == "192.168.1.99":
                mock.connect_and_read_handshake.side_effect = ConnectionRefusedError("Wi-Fi timeout")
            else:
                mock.connect_and_read_handshake.return_value = fake_handshake
            return mock

        with patch("client.audio.AudioStreamReader", side_effect=mock_reader_factory):
            worker.run()

        self.assertEqual(len(connected_called), 1)
        self.assertEqual(len(failed_called), 0)
        reader, handshake = connected_called[0]
        self.assertEqual(handshake.sample_rate, 48000)

    def test_worker_emits_failed_when_all_hosts_fail(self):
        hosts = ["192.168.1.99", "127.0.0.1"]
        worker = AudioConnectWorker(hosts=hosts, port=27185, timeout=1.0)

        failed_called = []
        worker.failed.connect(lambda err: failed_called.append(err))

        with patch("client.audio.AudioStreamReader") as mock_cls:
            instance = mock_cls.return_value
            instance.connect_and_read_handshake.side_effect = ConnectionRefusedError("Offline")
            worker.run()

        self.assertEqual(len(failed_called), 1)
        self.assertIn("Offline", failed_called[0])

    def test_worker_stop_cancels_cleanly(self):
        worker = AudioConnectWorker(hosts=["192.168.1.1", "127.0.0.1"], port=27185)
        worker.stop()
        self.assertTrue(worker._stopped)


class TestAudioPlayerControls(unittest.TestCase):
    """Tests volume clamping, muting, and cleanup in AudioPlayer."""

    def test_volume_clamping(self):
        player = AudioPlayer(sample_rate=48000, channels=2)
        player.set_volume(1.5)
        self.assertEqual(player._volume, 1.0)

        player.set_volume(-0.5)
        self.assertEqual(player._volume, 0.0)

        player.set_volume(0.65)
        self.assertAlmostEqual(player._volume, 0.65)
        player.close()

    def test_mute_and_unmute(self):
        player = AudioPlayer(sample_rate=48000, channels=2)
        player.set_volume(0.8)
        self.assertFalse(player.is_muted())

        player.set_muted(True)
        self.assertTrue(player.is_muted())

        player.set_muted(False)
        self.assertFalse(player.is_muted())
        player.close()

    def test_close_releases_sink(self):
        player = AudioPlayer(sample_rate=48000, channels=2)
        player.close()
        self.assertTrue(player._closed)
        self.assertIsNone(player._sink)
        self.assertIsNone(player._io_device)

    def test_write_pcm_conversion_float(self):
        import numpy as np
        player = AudioPlayer(sample_rate=48000, channels=2)
        mock_io = MagicMock()
        mock_io.write = MagicMock(return_value=8)
        player._io_device = mock_io
        player._conversion_mode = "float"

        # 2 samples of Int16: [0, 16384] -> 4 bytes
        int16_bytes = struct.pack("<hh", 0, 16384)
        player.write_pcm(int16_bytes)

        self.assertEqual(mock_io.write.call_count, 1)
        written_bytes = mock_io.write.call_args[0][0]
        # Should be converted to 2 samples of Float32: [0.0, 0.5] -> 8 bytes
        self.assertEqual(len(written_bytes), 8)
        floats = np.frombuffer(written_bytes, dtype=np.float32)
        self.assertAlmostEqual(floats[0], 0.0)
        self.assertAlmostEqual(floats[1], 0.5, places=4)
        player.close()

    def test_write_pcm_conversion_int32(self):
        import numpy as np
        player = AudioPlayer(sample_rate=48000, channels=2)
        mock_io = MagicMock()
        mock_io.write = MagicMock(return_value=8)
        player._io_device = mock_io
        player._conversion_mode = "int32"

        # 2 samples of Int16: [100, -200]
        int16_bytes = struct.pack("<hh", 100, -200)
        player.write_pcm(int16_bytes)

        self.assertEqual(mock_io.write.call_count, 1)
        written_bytes = mock_io.write.call_args[0][0]
        self.assertEqual(len(written_bytes), 8)
        ints = np.frombuffer(written_bytes, dtype=np.int32)
        self.assertEqual(ints[0], 100 << 16)
        self.assertEqual(ints[1], -200 << 16)
        player.close()

    def test_partial_write_buffering_drains_cleanly(self):
        player = AudioPlayer(sample_rate=48000, channels=2)
        mock_io = MagicMock()
        # First call writes 100 of 200 bytes; second call in loop returns 0 (full)
        mock_io.write = MagicMock(side_effect=[100, 0])
        player._io_device = mock_io

        player.write_pcm(b"\xaa" * 200)
        self.assertEqual(player.total_pcm_written, 100)
        self.assertEqual(len(player._pending_buffer), 100)

        # On next write of 50 bytes, buffer drains the pending 100 + new 50 = 150 bytes
        mock_io.write = MagicMock(return_value=150)
        player.write_pcm(b"\xbb" * 50)
        self.assertEqual(player.total_pcm_written, 250)
        self.assertEqual(len(player._pending_buffer), 0)
        player.close()

    def test_write_pcm_when_io_device_none(self):
        player = AudioPlayer(sample_rate=48000, channels=2)
        player._io_device = None
        # Must not raise exception
        player.write_pcm(b"\x00" * 100)
        self.assertEqual(player.total_pcm_written, 0)
        player.close()

    def test_write_pcm_when_muted_skips_write(self):
        player = AudioPlayer(sample_rate=48000, channels=2)
        mock_io = MagicMock()
        player._io_device = mock_io
        player.set_muted(True)
        player.write_pcm(b"\x00" * 100)
        mock_io.write.assert_not_called()
        self.assertEqual(player.total_pcm_written, 0)
        player.close()


class TestAudioThreadLifecycle(unittest.TestCase):
    """Tests AudioThread lifecycle, telemetry, and clean shutdown without deadlock."""

    def test_audio_thread_telemetry_tracking(self):
        reader = AudioStreamReader(host="127.0.0.1", port=27185)
        hs = AudioHandshake(sample_rate=48000, channels=2, codec_id=CODEC_PCM)
        player = AudioPlayer(sample_rate=48000, channels=2)
        player._io_device = MagicMock()
        thread = AudioThread(reader, hs, player)

        self.assertEqual(thread.packet_count, 0)
        self.assertEqual(thread.total_bytes_received, 0)
        self.assertEqual(thread.total_pcm_decoded, 0)
        player.close()

    def test_audio_thread_stop_closes_socket_without_terminate(self):
        reader = AudioStreamReader(host="127.0.0.1", port=27185)
        mock_sock = MagicMock()
        reader._socket = mock_sock
        hs = AudioHandshake(sample_rate=48000, channels=2, codec_id=CODEC_PCM)
        player = AudioPlayer(sample_rate=48000, channels=2)

        thread = AudioThread(reader, hs, player)
        # Mock wait to simulate thread exiting immediately
        thread.wait = MagicMock(return_value=True)

        thread.stop()
        self.assertFalse(thread._running)
        mock_sock.close.assert_called_once()
        player.close()

    def test_opus_decoder_corrupt_packet_handling(self):
        decoder = OpusAudioDecoder(sample_rate=48000, channels=2)
        decoder.initialize()
        # Feed corrupt / invalid payload to decoder
        bad_payload = b"\xff\xfe\xfd\xfc" * 8
        out = decoder.decode(bad_payload)
        self.assertEqual(out, b"")
        self.assertEqual(decoder.decode_errors, 1)
        self.assertEqual(decoder.total_pcm_produced, 0)
        decoder.close()

    def test_chunk_flow_from_thread_to_player(self):
        from PySide6.QtCore import QCoreApplication
        app = QCoreApplication.instance() or QCoreApplication([])

        # Verify packets flow through reader -> thread -> jitter buffer -> player
        reader = AudioStreamReader(host="127.0.0.1", port=27185)
        # Deliver 3 PCM packets of 4000 bytes each (total 12000B > jitter target 9600B)
        packets = [
            AudioPacket(pts=1000, data=b"\x05" * 4000),
            AudioPacket(pts=2000, data=b"\x06" * 4000),
            AudioPacket(pts=3000, data=b"\x07" * 4000),
            None  # Signals EOF
        ]
        reader.read_packet = MagicMock(side_effect=packets)

        hs = AudioHandshake(sample_rate=48000, channels=2, codec_id=CODEC_PCM)
        player = AudioPlayer(sample_rate=48000, channels=2)
        mock_io = MagicMock()
        mock_io.write = MagicMock(side_effect=lambda data: len(data))
        player._io_device = mock_io

        thread = AudioThread(reader, hs, player)
        started_signals = []
        thread.stream_started.connect(lambda: started_signals.append(True))

        # Directly run the run loop
        thread.run()

        # Flush Qt event loop so QueuedConnection delivers chunks to player
        app.processEvents()

        # Audio thread should have processed packets
        self.assertEqual(thread.packet_count, 3)
        self.assertEqual(thread.total_bytes_received, 12000)
        self.assertEqual(len(started_signals), 1)
        # Jitter buffer popped chunks to player.write_pcm
        self.assertGreater(player.total_pcm_written, 0)
        self.assertEqual(player.total_pcm_written, 12000)
        player.close()


class TestEndpointResolution(unittest.TestCase):
    """Tests endpoint candidate selection for Wi-Fi vs USB."""

    def test_wifi_endpoint_never_falls_back_to_localhost(self):
        # When device serial indicates Wi-Fi (has ':'), host should ONLY be phone IP
        serial = "192.168.1.6:45153"
        is_wifi = ":" in serial
        target_ip = serial.split(":")[0]
        hosts = [target_ip] if is_wifi and target_ip != "127.0.0.1" else ["127.0.0.1"]

        self.assertEqual(hosts, ["192.168.1.6"])
        self.assertNotIn("127.0.0.1", hosts)

    def test_usb_endpoint_uses_localhost_with_forward(self):
        # When device serial is USB (no ':'), host is localhost
        serial = "ZY2234ABCD"
        is_wifi = ":" in serial
        hosts = ["127.0.0.1"] if not is_wifi else [serial.split(":")[0]]

        self.assertEqual(hosts, ["127.0.0.1"])


class TestAudioRoutingAndSettings(unittest.TestCase):
    """Tests audio routing options, default mute behavior, and settings persistence."""

    def test_default_audio_dup_is_false_for_laptop_only_mute(self):
        from client.settings import AppSettings
        settings = AppSettings()
        # Default must be False: sound only on laptop, phone is muted, no mic
        self.assertFalse(settings.audio_dup)
        self.assertEqual(settings.audio_source, 0)  # Internal audio by default

    def test_adb_launch_server_audio_dup_flag(self):
        from unittest.mock import MagicMock, patch
        from client.adb import AdbManager

        adb = AdbManager()
        adb._adb_path = "adb"  # bypass ensure_adb
        with patch("subprocess.Popen") as mock_popen, patch.object(adb, "_run_adb"):
            mock_proc = MagicMock()
            mock_proc.poll.return_value = None
            mock_proc.communicate.return_value = (b"", b"")
            mock_popen.return_value = mock_proc

            # When audio_dup is False
            adb.launch_server("192.168.1.6:42893", audio=True, audio_dup=False, audio_source=0)
            args_called = mock_popen.call_args[0][0]
            self.assertIn("--no-audio-dup", args_called)
            self.assertNotIn("--audio-dup", args_called)
            self.assertIn("--audio-source", args_called)
            src_idx = args_called.index("--audio-source")
            self.assertEqual(args_called[src_idx + 1], "internal")

            # When audio_dup is True
            mock_popen.reset_mock()
            adb.launch_server("192.168.1.6:42893", audio=True, audio_dup=True, audio_source=0)
            args_called = mock_popen.call_args[0][0]
            self.assertIn("--audio-dup", args_called)
            self.assertNotIn("--no-audio-dup", args_called)

            # When audio_source is 1 (Mic)
            mock_popen.reset_mock()
            adb.launch_server("192.168.1.6:42893", audio=True, audio_dup=False, audio_source=1)
            args_called = mock_popen.call_args[0][0]
            src_idx = args_called.index("--audio-source")
            self.assertEqual(args_called[src_idx + 1], "mic")


if __name__ == "__main__":
    unittest.main()

