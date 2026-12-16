# tests/test_stream_stall.py
# Verifies that a silent video tunnel is reported instead of freezing the
# last frame forever (device heartbeats stop when the ADB tunnel dies).

import socket
import struct
import threading
import time

from client.stream import VideoStreamReader


def _handshake(name="Test Device", width=560, height=1280, codec=1):
    name_bytes = name.encode("utf-8")[:64].ljust(64, b"\x00")
    return name_bytes + struct.pack(">HH", width, height) + bytes([codec])


class SilentServer:
    """Accepts one client, sends a handshake plus one heartbeat, then goes silent."""

    def __init__(self):
        self._listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._listener.bind(("127.0.0.1", 0))
        self._listener.listen(1)
        self.port = self._listener.getsockname()[1]
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        conn, _ = self._listener.accept()
        try:
            conn.sendall(_handshake())
            conn.sendall(struct.pack(">QI", 1, 0))  # heartbeat (size == 0)
            self._stop.wait(10.0)
        finally:
            conn.close()
            self._listener.close()

    def close(self):
        self._stop.set()


def test_silent_stream_times_out():
    server = SilentServer()
    reader = VideoStreamReader(port=server.port)
    reader.RECV_TIMEOUT = 0.2
    reader.STALL_TIMEOUT = 1.0
    try:
        reader.connect(timeout=2.0, retries=1)
        handshake = reader.read_handshake()
        assert handshake.width == 560 and handshake.height == 1280

        heartbeat = reader.read_packet()
        assert heartbeat is not None and heartbeat.data == b""

        started = time.monotonic()
        assert reader.read_packet() is None
        assert time.monotonic() - started >= 0.8
        assert "stalled" in (reader.last_error or "")
    finally:
        reader.close()
        server.close()


def test_stall_triggers_reconnect_overlay():
    pytest = __import__("pytest")
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        pytest.skip("PySide6 not installed")

    import client.ui.main_window as mw

    server = SilentServer()
    reader = VideoStreamReader(port=server.port)
    reader.RECV_TIMEOUT = 0.2
    reader.STALL_TIMEOUT = 1.0
    app = QApplication.instance() or QApplication([])
    attempts = []

    def fail_reconnect():
        attempts.append(1)
        raise ConnectionError("device no longer visible via ADB")

    original_warning = mw.QMessageBox.warning
    mw.QMessageBox.warning = staticmethod(lambda *a, **k: mw.QMessageBox.StandardButton.Ok)
    try:
        reader.connect(timeout=2.0, retries=1)
        handshake = reader.read_handshake()
        window = mw.MainWindow(
            handshake, reader,
            reconnect_callback=fail_reconnect,
            max_reconnect_attempts=1,
        )
        window.show()

        saw_reconnecting = False
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            app.processEvents()
            overlay = (window.video_widget._overlay_message or "").lower()
            if "reconnecting" in overlay:
                saw_reconnecting = True
            if "disconnected" in overlay:
                break
            time.sleep(0.02)

        assert saw_reconnecting, "stall did not trigger the reconnect overlay"
        assert attempts, "reconnect callback was never called"
        assert "disconnected" in (window.video_widget._overlay_message or "").lower()
        window.close()
    finally:
        mw.QMessageBox.warning = original_warning
        reader.close()
        server.close()


if __name__ == "__main__":
    test_silent_stream_times_out()
    print("PASS test_silent_stream_times_out")
    test_stall_triggers_reconnect_overlay()
    print("PASS test_stall_triggers_reconnect_overlay")
