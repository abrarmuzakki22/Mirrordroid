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
