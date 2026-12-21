import socket
import struct
import threading
import time

from PySide6.QtWidgets import QApplication

from client.apk_receiver import ApkMirrorReceiver
from client.control import TYPE_INJECT_KEYCODE, ACTION_DOWN, KEYCODE_BACK
from client.control_manager import ControlManager
from client.stream import VideoStreamReader

_app = QApplication.instance() or QApplication([])


def test_apk_mirror_receiver_pairs_video_and_control():
    receiver = ApkMirrorReceiver(video_port=0, control_port=0)
    # Bind ephemeral ports via manual socket setup for isolated testing
    vs = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    vs.bind(("127.0.0.1", 0))
    vs.listen(2)
    cs = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    cs.bind(("127.0.0.1", 0))
    cs.listen(2)

    vport = vs.getsockname()[1]
    cport = cs.getsockname()[1]
    receiver.video_port = vport
    receiver.control_port = cport
    receiver._video_srv = vs
    receiver._ctrl_srv = cs
    receiver._running = True

    paired = []
    done = threading.Event()

    def on_ready(vsock, csock, ip):
        paired.append((vsock, csock, ip))
        done.set()

    receiver.connection_ready.connect(on_ready)
    threading.Thread(target=receiver._accept_loop, args=(vs, True), daemon=True).start()
    threading.Thread(target=receiver._accept_loop, args=(cs, False), daemon=True).start()

    c_video = socket.create_connection(("127.0.0.1", vport), timeout=3)
    c_ctrl = socket.create_connection(("127.0.0.1", cport), timeout=3)

    deadline = time.monotonic() + 3.0
    while not done.is_set() and time.monotonic() < deadline:
        _app.processEvents()
        time.sleep(0.02)
    assert done.is_set()
    assert len(paired) == 1
    srv_vsock, srv_csock, peer_ip = paired[0]
    assert peer_ip == "127.0.0.1"

    # Verify handshake over accepted VideoStreamReader
    name = b"TestPhone".ljust(64, b"\x00")
    c_video.sendall(name + struct.pack(">HHB", 720, 1280, 1))
    reader = VideoStreamReader.from_connected_socket(srv_vsock)
    hs = reader.read_handshake(timeout_sec=3.0)
    assert hs.device_name == "TestPhone"
    assert hs.width == 720
    assert hs.height == 1280
    assert hs.codec_id == 1

    # Verify control message over accepted ControlManager
    ctrl = ControlManager.from_connected_socket(srv_csock)
    ctrl.sender.inject_keycode(ACTION_DOWN, KEYCODE_BACK)
    raw = c_ctrl.recv(14)
    assert len(raw) == 14
    assert raw[0] == TYPE_INJECT_KEYCODE

    c_video.close()
    c_ctrl.close()
    reader.close()
    ctrl.close()
    receiver.stop()


def test_build_apk_mirror_window_creates_mainwindow_and_closes_on_error():
    from mirrordroid_view import build_apk_mirror_window

    class _DummyAdb:
        pass

    v_srv, v_cli = socket.socketpair()
    c_srv, c_cli = socket.socketpair()
    name = b"INFINIX MOBILITY LIMITED Infinix X689B".ljust(64, b"\x00")
    v_cli.sendall(name + struct.pack(">HHB", 560, 1280, 1))

    win = build_apk_mirror_window(
        v_srv,
        c_srv,
        peer_ip="192.168.1.50",
        adb=_DummyAdb(),
        on_switch_to_remote_pc=lambda: None,
    )
    try:
        assert win.handshake.width == 560
        assert win.handshake.height == 1280
        assert win.handshake.codec_id == 1
        assert win.serial is None
        assert win.adb is not None
        assert win._embedded_in_workspace is True
        assert win._is_apk_no_dev_mode is True
        assert "sambungkan dengan Dev Mode" in win.no_dev_banner.text()
        for btn in (
            win.mute_btn,
            win.screen_off_btn,
            win.right_screen_off_btn,
            win.rotate_btn,
            win.right_rotate_btn,
            win.apk_btn,
        ):
            assert btn.isEnabled() is False
            assert "sambungkan dengan Dev Mode" in btn.toolTip()
        assert win.back_btn.isEnabled() is True
    finally:
        win.close()
        _app.processEvents()
        v_cli.close()
        c_cli.close()

    # Error path must close both sockets instead of leaking them
    bad_v_srv, bad_v_cli = socket.socketpair()
    bad_c_srv, bad_c_cli = socket.socketpair()
    bad_v_cli.close()  # triggers handshake EOF error
    try:
        failed = False
        try:
            build_apk_mirror_window(bad_v_srv, bad_c_srv, peer_ip="127.0.0.1", adb=_DummyAdb())
        except Exception:
            failed = True
        assert failed is True
        assert bad_v_srv.fileno() == -1
        assert bad_c_srv.fileno() == -1
    finally:
        bad_c_cli.close()


def test_device_picker_show_event_restarts_apk_receiver():
    from unittest.mock import MagicMock
    from client.ui.device_picker import DevicePicker

    picker = DevicePicker.__new__(DevicePicker)
    fake_adb = MagicMock()
    picker.adb = fake_adb
    picker.current_serial = None
    picker._auto_timer = MagicMock()
    picker._apk_receiver = MagicMock()
    picker._apk_receiver._running = False
    picker.settings_manager = MagicMock()
    picker.settings_manager.current.last_wifi_ip = ""
    picker.settings_manager.current.last_serial = ""
    picker.ip_input = MagicMock()
    picker.ip_input.text.return_value = ""
    picker._auto_discover_wireless = MagicMock()

    # Simulate QWidget.showEvent being a no-op on uninitialized shell instance
    from PySide6.QtWidgets import QDialog
    original = QDialog.showEvent
    try:
        QDialog.showEvent = lambda self, e: None
        picker.showEvent(None)
    finally:
        QDialog.showEvent = original

    picker._apk_receiver.start.assert_called_once()


def test_apk_control_protocol_text_clipboard_and_rotate():
    from client.control import (
        TYPE_INJECT_TEXT,
        TYPE_SET_CLIPBOARD,
        TYPE_ROTATE_DEVICE,
        TYPE_INJECT_KEYCODE,
        AMETA_CTRL_ON,
        KEYCODE_A,
    )

    c_srv, c_cli = socket.socketpair()
    mgr = ControlManager.from_connected_socket(c_srv)
    try:
        # 1. Text injection framing
        mgr.handle_key_press(0x48, "H", 0)
        hdr = c_cli.recv(5)
        assert hdr[0] == TYPE_INJECT_TEXT
        text_len = struct.unpack(">I", hdr[1:5])[0]
        assert c_cli.recv(text_len) == b"H"

        # 2. Clipboard sync framing (>BBI = type + paste + len, NO extra 8-byte seq)
        mgr.sender.set_clipboard("halo", paste=True)
        clip_hdr = c_cli.recv(6)
        assert clip_hdr[0] == TYPE_SET_CLIPBOARD
        assert clip_hdr[1] == 1
        clip_len = struct.unpack(">I", clip_hdr[2:6])[0]
        assert clip_len == 4
        assert c_cli.recv(clip_len) == b"halo"

        # 3. Ctrl+A shortcut sends KEYCODE_A with AMETA_CTRL_ON
        mgr.handle_key_press(0x41, "", 0x04000000)
        down_pkt = c_cli.recv(14)
        up_pkt = c_cli.recv(14)
        assert down_pkt[0] == TYPE_INJECT_KEYCODE
        _, act, kc, _, meta = struct.unpack(">BBiII", down_pkt)
        assert act == ACTION_DOWN
        assert kc == KEYCODE_A
        assert meta == AMETA_CTRL_ON
        assert up_pkt[0] == TYPE_INJECT_KEYCODE

        # 4. Rotate device framing (1 byte)
        mgr.rotate_device()
        rot_pkt = c_cli.recv(1)
        assert rot_pkt == bytes([TYPE_ROTATE_DEVICE])
    finally:
        mgr.close()
        c_cli.close()


