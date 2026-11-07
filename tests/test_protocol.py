# tests/test_protocol.py
# Unit tests for the MirrorDroid protocol encoder/decoder.
# Tests the binary serialization of all message types, including edge cases
# like partial reads, malformed packets, and boundary values.

import io
import socket
import struct
import sys
import os
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from client.stream import (
    VideoStreamReader, VideoPacket, VideoHandshake, H264FileDumper,
    HANDSHAKE_SIZE, PTS_FLAG_CONFIG, PTS_FLAG_KEYFRAME, PTS_MASK,
    MAX_PACKET_SIZE,
)
from client.control import (
    ControlSender,
    TYPE_INJECT_KEYCODE, TYPE_INJECT_TEXT, TYPE_INJECT_TOUCH,
    TYPE_INJECT_SCROLL, TYPE_BACK_OR_SCREEN_ON,
    TYPE_EXPAND_NOTIFICATION_PANEL, TYPE_COLLAPSE_NOTIFICATION_PANEL,
    TYPE_SET_CLIPBOARD, TYPE_SET_SCREEN_POWER_MODE, TYPE_ROTATE_DEVICE,
    ACTION_DOWN, ACTION_UP, KEYCODE_BACK, KEYCODE_HOME,
    MAX_TEXT_LENGTH, MAX_CLIPBOARD_SIZE,
)


class FakeSocket:
    """A fake socket that reads from a buffer and writes to a capture buffer."""

    def __init__(self, data: bytes = b''):
        self._read_buffer = io.BytesIO(data)
        self._write_buffer = io.BytesIO()
        self._closed = False

    def recv(self, bufsize: int) -> bytes:
        data = self._read_buffer.read(bufsize)
        if not data:
            return b''
        return data

    def send(self, data: bytes) -> int:
        if self._closed:
            raise BrokenPipeError("Socket closed")
        self._write_buffer.write(data)
        return len(data)

    def setsockopt(self, *args):
        pass

    def settimeout(self, *args):
        pass

    def connect(self, *args):
        pass

    def shutdown(self, *args):
        pass

    def close(self):
        self._closed = True

    def get_written_data(self) -> bytes:
        return self._write_buffer.getvalue()

    def reset_read(self, data: bytes):
        self._read_buffer = io.BytesIO(data)


class TestVideoHandshake(unittest.TestCase):
    """Tests for the video handshake parser."""

    def _make_handshake(self, name: str = "Test Device",
                        width: int = 1080, height: int = 1920,
                        codec: int = 1) -> bytes:
        """Creates a valid 69-byte handshake."""
        buf = bytearray(69)
        name_bytes = name.encode('utf-8')[:64]
        buf[:len(name_bytes)] = name_bytes
        struct.pack_into('>H', buf, 64, width)
        struct.pack_into('>H', buf, 66, height)
        buf[68] = codec
        return bytes(buf)

    def test_parse_valid_handshake(self):
        """Tests parsing a standard handshake."""
        data = self._make_handshake("Pixel 7", 1080, 2400, 1)
        reader = VideoStreamReader()
        reader._socket = FakeSocket(data)
        hs = reader.read_handshake()

        self.assertEqual(hs.device_name, "Pixel 7")
        self.assertEqual(hs.width, 1080)
        self.assertEqual(hs.height, 2400)
        self.assertEqual(hs.codec_id, 1)

    def test_parse_handshake_long_name(self):
        """Tests that device names are truncated to 64 bytes."""
        long_name = "A" * 100  # Will be truncated to 64
        data = self._make_handshake(long_name)
        reader = VideoStreamReader()
        reader._socket = FakeSocket(data)
        hs = reader.read_handshake()

        self.assertEqual(len(hs.device_name), 64)

    def test_parse_handshake_empty_name(self):
        """Tests handshake with empty device name."""
        data = self._make_handshake("")
        reader = VideoStreamReader()
        reader._socket = FakeSocket(data)
        hs = reader.read_handshake()

        self.assertEqual(hs.device_name, "")

    def test_parse_handshake_h265(self):
        """Tests handshake with H.265 codec."""
        data = self._make_handshake(codec=2)
        reader = VideoStreamReader()
        reader._socket = FakeSocket(data)
        hs = reader.read_handshake()

        self.assertEqual(hs.codec_id, 2)


class TestVideoPacket(unittest.TestCase):
    """Tests for the video packet parser."""

    def _make_packet(self, pts: int = 0, is_config: bool = False,
                     is_keyframe: bool = False,
                     payload: bytes = b'\x00\x00\x01\x67test') -> bytes:
        """Creates a valid video packet."""
        pts_and_flags = pts & PTS_MASK
        if is_config:
            pts_and_flags |= PTS_FLAG_CONFIG
        if is_keyframe:
            pts_and_flags |= PTS_FLAG_KEYFRAME

        header = struct.pack('>QI', pts_and_flags, len(payload))
        return header + payload

    def test_parse_config_packet(self):
        """Tests parsing a config (SPS/PPS) packet."""
        sps_pps = b'\x00\x00\x00\x01\x67\x42\x00\x0a'  # Fake SPS
        data = self._make_packet(pts=0, is_config=True, payload=sps_pps)

        reader = VideoStreamReader()
        reader._socket = FakeSocket(data)
        packet = reader.read_packet()

        self.assertIsNotNone(packet)
        self.assertTrue(packet.is_config)
        self.assertFalse(packet.is_keyframe)
        self.assertEqual(packet.data, sps_pps)

    def test_parse_keyframe_packet(self):
        """Tests parsing a keyframe packet."""
        idr = b'\x00\x00\x00\x01\x65' + b'\xFF' * 100
        data = self._make_packet(pts=33333, is_keyframe=True, payload=idr)

        reader = VideoStreamReader()
        reader._socket = FakeSocket(data)
        packet = reader.read_packet()

        self.assertIsNotNone(packet)
        self.assertFalse(packet.is_config)
        self.assertTrue(packet.is_keyframe)
        self.assertEqual(packet.pts, 33333)
        self.assertEqual(packet.data, idr)

    def test_parse_regular_packet(self):
        """Tests parsing a regular P-frame packet."""
        p_frame = b'\x00\x00\x00\x01\x41' + b'\xAB' * 50
        data = self._make_packet(pts=66666, payload=p_frame)

        reader = VideoStreamReader()
        reader._socket = FakeSocket(data)
        packet = reader.read_packet()

        self.assertIsNotNone(packet)
        self.assertFalse(packet.is_config)
        self.assertFalse(packet.is_keyframe)
        self.assertEqual(packet.pts, 66666)

    def test_parse_heartbeat(self):
        """Tests parsing a heartbeat (size=0) packet."""
        header = struct.pack('>QI', 0, 0)  # No payload

        reader = VideoStreamReader()
        reader._socket = FakeSocket(header)
        packet = reader.read_packet()

        self.assertIsNotNone(packet)
        self.assertEqual(len(packet.data), 0)

    def test_parse_multiple_packets(self):
        """Tests parsing a stream of multiple packets."""
        packets_data = b''
        for i in range(5):
            payload = bytes([i]) * 10
            packets_data += self._make_packet(pts=i * 33333, payload=payload)

        reader = VideoStreamReader()
        reader._socket = FakeSocket(packets_data)

        for i in range(5):
            packet = reader.read_packet()
            self.assertIsNotNone(packet)
            self.assertEqual(packet.pts, i * 33333)
            self.assertEqual(len(packet.data), 10)

    def test_connection_closed_returns_none(self):
        """Tests that a closed connection returns None."""
        reader = VideoStreamReader()
        reader._socket = FakeSocket(b'')
        packet = reader.read_packet()

        self.assertIsNone(packet)

    def test_oversized_packet_dropped(self):
        """Tests that packets exceeding MAX_PACKET_SIZE are handled."""
        # Create a header claiming a huge payload
        pts_and_flags = 0
        size = MAX_PACKET_SIZE + 1
        header = struct.pack('>QI', pts_and_flags, size)
        # Don't provide the actual payload data — the reader should try to skip

        reader = VideoStreamReader()
        reader._socket = FakeSocket(header + b'\x00' * 100)
        packet = reader.read_packet()

        # Should return an empty packet (dropped)
        self.assertIsNotNone(packet)
        self.assertEqual(len(packet.data), 0)

    def test_partial_read_handling(self):
        """Tests that the reader handles TCP fragmentation."""
        payload = b'\x00\x00\x00\x01\x67' + b'\xFF' * 100
        data = self._make_packet(pts=12345, is_config=True, payload=payload)

        # The FakeSocket delivers all at once, which is fine.
        # Real TCP fragmentation is handled by _read_exact's loop.
        reader = VideoStreamReader()
        reader._socket = FakeSocket(data)
        packet = reader.read_packet()

        self.assertIsNotNone(packet)
        self.assertEqual(packet.pts, 12345)
        self.assertTrue(packet.is_config)
        self.assertEqual(packet.data, payload)


class TestControlMessages(unittest.TestCase):
    """Tests for the control message serializer."""

    def test_inject_keycode(self):
        """Tests INJECT_KEYCODE message format."""
        sock = FakeSocket()
        sender = ControlSender(sock)
        sender.inject_keycode(ACTION_DOWN, KEYCODE_BACK, repeat=0, metastate=0)

        data = sock.get_written_data()
        # type(1) + action(1) + keycode(4) + repeat(4) + metastate(4) = 14
        self.assertEqual(len(data), 14)
        self.assertEqual(data[0], TYPE_INJECT_KEYCODE)
        self.assertEqual(data[1], ACTION_DOWN)

        keycode = struct.unpack('>i', data[2:6])[0]
        self.assertEqual(keycode, KEYCODE_BACK)

    def test_inject_text(self):
        """Tests INJECT_TEXT message format."""
        sock = FakeSocket()
        sender = ControlSender(sock)
        sender.inject_text("Hello")

        data = sock.get_written_data()
        self.assertEqual(data[0], TYPE_INJECT_TEXT)

        length = struct.unpack('>I', data[1:5])[0]
        self.assertEqual(length, 5)

        text = data[5:5 + length].decode('utf-8')
        self.assertEqual(text, "Hello")

    def test_inject_text_unicode(self):
        """Tests INJECT_TEXT with Unicode text."""
        sock = FakeSocket()
        sender = ControlSender(sock)
        sender.inject_text("こんにちは")

        data = sock.get_written_data()
        self.assertEqual(data[0], TYPE_INJECT_TEXT)

        length = struct.unpack('>I', data[1:5])[0]
        text = data[5:5 + length].decode('utf-8')
        self.assertEqual(text, "こんにちは")

    def test_inject_touch(self):
        """Tests INJECT_TOUCH message format."""
        sock = FakeSocket()
        sender = ControlSender(sock)
        sender.inject_touch(
            action=ACTION_DOWN,
            pointer_id=0,
            x=540, y=960,
            screen_w=1080, screen_h=1920,
            pressure=0xFFFF,
            buttons=0,
        )

        data = sock.get_written_data()
        # type(1) + action(1) + pointer_id(8) + x(4) + y(4) +
        # screen_w(2) + screen_h(2) + pressure(2) + buttons(4) = 28
        self.assertEqual(len(data), 28)
        self.assertEqual(data[0], TYPE_INJECT_TOUCH)
        self.assertEqual(data[1], ACTION_DOWN)

        # Verify coordinates
        x = struct.unpack('>i', data[10:14])[0]
        y = struct.unpack('>i', data[14:18])[0]
        self.assertEqual(x, 540)
        self.assertEqual(y, 960)

        # Verify screen dimensions
        sw = struct.unpack('>H', data[18:20])[0]
        sh = struct.unpack('>H', data[20:22])[0]
        self.assertEqual(sw, 1080)
        self.assertEqual(sh, 1920)

    def test_inject_scroll(self):
        """Tests INJECT_SCROLL message format."""
        sock = FakeSocket()
        sender = ControlSender(sock)
        sender.inject_scroll(
            x=540, y=960,
            screen_w=1080, screen_h=1920,
            h_scroll=0.0, v_scroll=-1.0,
        )

        data = sock.get_written_data()
        # type(1) + x(4) + y(4) + sw(2) + sh(2) + hscroll(4) + vscroll(4) + buttons(4) = 25
        self.assertEqual(len(data), 25)
        self.assertEqual(data[0], TYPE_INJECT_SCROLL)

        # Verify v_scroll (fixed-point 16.16, -1.0 = -65536)
        v_scroll_raw = struct.unpack('>i', data[17:21])[0]
        self.assertEqual(v_scroll_raw, -65536)

    def test_back_or_screen_on(self):
        """Tests BACK_OR_SCREEN_ON message format."""
        sock = FakeSocket()
        sender = ControlSender(sock)
        sender.back_or_screen_on(ACTION_DOWN)

        data = sock.get_written_data()
        self.assertEqual(len(data), 2)
        self.assertEqual(data[0], TYPE_BACK_OR_SCREEN_ON)
        self.assertEqual(data[1], ACTION_DOWN)

    def test_expand_notification_panel(self):
        """Tests EXPAND_NOTIFICATION_PANEL message format."""
        sock = FakeSocket()
        sender = ControlSender(sock)
        sender.expand_notification_panel()

        data = sock.get_written_data()
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0], TYPE_EXPAND_NOTIFICATION_PANEL)

    def test_collapse_notification_panel(self):
        """Tests COLLAPSE_NOTIFICATION_PANEL message format."""
        sock = FakeSocket()
        sender = ControlSender(sock)
        sender.collapse_notification_panel()

        data = sock.get_written_data()
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0], TYPE_COLLAPSE_NOTIFICATION_PANEL)

    def test_set_clipboard(self):
        """Tests SET_CLIPBOARD message format."""
        sock = FakeSocket()
        sender = ControlSender(sock)
        sender.set_clipboard("test clipboard", paste=True)

        data = sock.get_written_data()
        self.assertEqual(data[0], TYPE_SET_CLIPBOARD)
        self.assertEqual(data[1], 1)  # paste = True

        length = struct.unpack('>I', data[2:6])[0]
        text = data[6:6 + length].decode('utf-8')
        self.assertEqual(text, "test clipboard")

    def test_set_clipboard_no_paste(self):
        """Tests SET_CLIPBOARD with paste=False."""
        sock = FakeSocket()
        sender = ControlSender(sock)
        sender.set_clipboard("data", paste=False)

        data = sock.get_written_data()
        self.assertEqual(data[1], 0)  # paste = False

    def test_set_screen_power_mode(self):
        """Tests SET_SCREEN_POWER_MODE message format."""
        sock = FakeSocket()
        sender = ControlSender(sock)
        sender.set_screen_power_mode(0)  # OFF

        data = sock.get_written_data()
        self.assertEqual(len(data), 2)
        self.assertEqual(data[0], TYPE_SET_SCREEN_POWER_MODE)
        self.assertEqual(data[1], 0)

    def test_rotate_device(self):
        """Tests ROTATE_DEVICE message format."""
        sock = FakeSocket()
        sender = ControlSender(sock)
        sender.rotate_device()

        data = sock.get_written_data()
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0], TYPE_ROTATE_DEVICE)

    def test_inject_keycode_press(self):
        """Tests that keycode_press sends both DOWN and UP."""
        sock = FakeSocket()
        sender = ControlSender(sock)
        sender.inject_keycode_press(KEYCODE_HOME)

        data = sock.get_written_data()
        # Two messages of 14 bytes each
        self.assertEqual(len(data), 28)

        # First message: DOWN
        self.assertEqual(data[0], TYPE_INJECT_KEYCODE)
        self.assertEqual(data[1], ACTION_DOWN)

        # Second message: UP
        self.assertEqual(data[14], TYPE_INJECT_KEYCODE)
        self.assertEqual(data[15], ACTION_UP)


class TestH264FileDumper(unittest.TestCase):
    """Tests for the H.264 file dumper."""

    def test_dump_packets(self):
        """Tests dumping packets to a file."""
        import tempfile

        with tempfile.NamedTemporaryFile(suffix='.h264', delete=False) as f:
            path = f.name

        try:
            dumper = H264FileDumper(path)

            # Write some test packets
            for i in range(10):
                packet = VideoPacket(
                    pts=i * 33333,
                    is_config=(i == 0),
                    is_keyframe=(i == 0),
                    data=bytes([0x00, 0x00, 0x00, 0x01, 0x41]) + bytes(range(50)),
                )
                dumper.write_packet(packet)

            dumper.close()

            # Verify file was created and has content
            size = os.path.getsize(path)
            self.assertGreater(size, 0)
            self.assertEqual(size, 10 * 55)  # 10 packets * 55 bytes each

        finally:
            os.unlink(path)

    def test_dump_empty_packet(self):
        """Tests that empty packets (heartbeats) are skipped."""
        import tempfile

        with tempfile.NamedTemporaryFile(suffix='.h264', delete=False) as f:
            path = f.name

        try:
            dumper = H264FileDumper(path)
            packet = VideoPacket(pts=0, is_config=False,
                               is_keyframe=False, data=b'')
            dumper.write_packet(packet)
            dumper.close()

            self.assertEqual(os.path.getsize(path), 0)
        finally:
            os.unlink(path)


class TestPTSFlags(unittest.TestCase):
    """Tests for PTS and flags encoding/decoding."""

    def test_config_flag(self):
        """Tests that the config flag is correctly set in bit 63."""
        pts = 12345
        pts_and_flags = pts | PTS_FLAG_CONFIG

        # Decode
        decoded_config = bool(pts_and_flags & PTS_FLAG_CONFIG)
        decoded_keyframe = bool(pts_and_flags & PTS_FLAG_KEYFRAME)
        decoded_pts = pts_and_flags & PTS_MASK

        self.assertTrue(decoded_config)
        self.assertFalse(decoded_keyframe)
        self.assertEqual(decoded_pts, 12345)

    def test_keyframe_flag(self):
        """Tests that the keyframe flag is correctly set in bit 62."""
        pts = 99999
        pts_and_flags = pts | PTS_FLAG_KEYFRAME

        decoded_config = bool(pts_and_flags & PTS_FLAG_CONFIG)
        decoded_keyframe = bool(pts_and_flags & PTS_FLAG_KEYFRAME)
        decoded_pts = pts_and_flags & PTS_MASK

        self.assertFalse(decoded_config)
        self.assertTrue(decoded_keyframe)
        self.assertEqual(decoded_pts, 99999)

    def test_both_flags(self):
        """Tests both config and keyframe flags set together."""
        pts = 55555
        pts_and_flags = pts | PTS_FLAG_CONFIG | PTS_FLAG_KEYFRAME

        decoded_config = bool(pts_and_flags & PTS_FLAG_CONFIG)
        decoded_keyframe = bool(pts_and_flags & PTS_FLAG_KEYFRAME)
        decoded_pts = pts_and_flags & PTS_MASK

        self.assertTrue(decoded_config)
        self.assertTrue(decoded_keyframe)
        self.assertEqual(decoded_pts, 55555)

    def test_max_pts(self):
        """Tests maximum PTS value (62 bits)."""
        max_pts = PTS_MASK  # All 62 bits set
        pts_and_flags = max_pts | PTS_FLAG_CONFIG

        decoded_pts = pts_and_flags & PTS_MASK
        self.assertEqual(decoded_pts, max_pts)

    def test_zero_pts(self):
        """Tests zero PTS with flags."""
        pts_and_flags = PTS_FLAG_KEYFRAME
        decoded_pts = pts_and_flags & PTS_MASK
        self.assertEqual(decoded_pts, 0)


class TestFakeServerIntegration(unittest.TestCase):
    """
    Integration test: creates a fake server that feeds a recorded-style
    H.264 stream to the client.
    """

    def test_fake_server_stream(self):
        """Tests reading from a fake server over real TCP sockets."""
        import tempfile

        # Create fake H.264 data (SPS/PPS + keyframe + P-frames)
        sps_pps = b'\x00\x00\x00\x01\x67\x42\x00\x0a\xff\xe1'
        keyframe = b'\x00\x00\x00\x01\x65' + b'\xAA' * 200
        p_frame = b'\x00\x00\x00\x01\x41' + b'\xBB' * 100

        # Build protocol stream
        stream_data = bytearray()

        # Handshake
        handshake = bytearray(69)
        name = b"FakeDevice"
        handshake[:len(name)] = name
        struct.pack_into('>H', handshake, 64, 1080)
        struct.pack_into('>H', handshake, 66, 1920)
        handshake[68] = 1  # H.264
        stream_data.extend(handshake)

        # Config packet
        pts = PTS_FLAG_CONFIG
        stream_data.extend(struct.pack('>QI', pts, len(sps_pps)))
        stream_data.extend(sps_pps)

        # Keyframe
        pts = 0 | PTS_FLAG_KEYFRAME
        stream_data.extend(struct.pack('>QI', pts, len(keyframe)))
        stream_data.extend(keyframe)

        # P-frames
        for i in range(5):
            pts = (i + 1) * 33333
            stream_data.extend(struct.pack('>QI', pts, len(p_frame)))
            stream_data.extend(p_frame)

        # Start a fake server
        server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server_sock.bind(('127.0.0.1', 0))
        port = server_sock.getsockname()[1]
        server_sock.listen(1)

        def serve():
            conn, _ = server_sock.accept()
            conn.sendall(bytes(stream_data))
            time.sleep(0.1)
            conn.close()
            server_sock.close()

        server_thread = threading.Thread(target=serve, daemon=True)
        server_thread.start()

        # Connect client
        reader = VideoStreamReader(host='127.0.0.1', port=port)
        reader.connect(timeout=5, retries=5)

        # Read handshake
        hs = reader.read_handshake()
        self.assertEqual(hs.device_name, "FakeDevice")
        self.assertEqual(hs.width, 1080)
        self.assertEqual(hs.height, 1920)

        # Read config packet
        pkt = reader.read_packet()
        self.assertIsNotNone(pkt)
        self.assertTrue(pkt.is_config)
        self.assertEqual(pkt.data, sps_pps)

        # Read keyframe
        pkt = reader.read_packet()
        self.assertIsNotNone(pkt)
        self.assertTrue(pkt.is_keyframe)

        # Read P-frames
        for i in range(5):
            pkt = reader.read_packet()
            self.assertIsNotNone(pkt)
            self.assertFalse(pkt.is_config)
            self.assertFalse(pkt.is_keyframe)
            self.assertEqual(pkt.pts, (i + 1) * 33333)

        # Dump to file
        with tempfile.NamedTemporaryFile(suffix='.h264', delete=False) as f:
            dump_path = f.name

        try:
            dumper = H264FileDumper(dump_path)
            # Re-write the packets we already read (simulate)
            dumper.write_packet(VideoPacket(0, True, False, sps_pps))
            dumper.write_packet(VideoPacket(0, False, True, keyframe))
            for i in range(5):
                dumper.write_packet(VideoPacket((i+1)*33333, False, False, p_frame))
            dumper.close()

            size = os.path.getsize(dump_path)
            expected = len(sps_pps) + len(keyframe) + 5 * len(p_frame)
            self.assertEqual(size, expected)
        finally:
            os.unlink(dump_path)

        reader.close()
        server_thread.join(timeout=2)


if __name__ == '__main__':
    unittest.main()
