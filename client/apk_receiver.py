# client/apk_receiver.py
# TCP receiver for developer-mode-free Phone-to-Laptop mirroring via MirrorDroid Mobile APK.

import logging
import socket
import threading
import time
from typing import Optional

try:
    from PySide6.QtCore import QObject, Signal
    PYSIDE_AVAILABLE = True
except (ImportError, Exception):
    PYSIDE_AVAILABLE = False

    class QObject:
        pass

    class Signal:
        def __init__(self, *args, **kwargs):
            pass

        def emit(self, *args, **kwargs):
            pass

        def connect(self, *args, **kwargs):
            pass


logger = logging.getLogger("mirrordroid.apk_receiver")

APK_VIDEO_PORT = 27190
APK_CONTROL_PORT = 27191


class ApkMirrorReceiver(QObject if PYSIDE_AVAILABLE else object):
    """
    Listens on TCP ports 27190 (video) and 27191 (control) for incoming connections
    from MirrorDroid Mobile APK (no USB debugging / Developer Mode required).
    """

    connection_ready = Signal(object, object, str)  # (video_sock, control_sock, peer_ip)

    def __init__(self, video_port: int = APK_VIDEO_PORT, control_port: int = APK_CONTROL_PORT, parent=None):
        if PYSIDE_AVAILABLE:
            super().__init__(parent)
        self.video_port = video_port
        self.control_port = control_port
        self._running = False
        self._video_srv: Optional[socket.socket] = None
        self._ctrl_srv: Optional[socket.socket] = None
        self._pending_ctrl: dict[str, tuple[socket.socket, float]] = {}
        self._pending_video: dict[str, tuple[socket.socket, float]] = {}
        self._lock = threading.Lock()

    def start(self) -> bool:
        if self._running:
            return True
        try:
            vs = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            vs.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            vs.settimeout(0.5)
            vs.bind(("0.0.0.0", self.video_port))
            vs.listen(4)

            cs = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            cs.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            cs.settimeout(0.5)
            cs.bind(("0.0.0.0", self.control_port))
            cs.listen(4)

            self._video_srv = vs
            self._ctrl_srv = cs
            self._running = True

            threading.Thread(target=self._accept_loop, args=(vs, True), daemon=True, name="ApkVideoAccept").start()
            threading.Thread(target=self._accept_loop, args=(cs, False), daemon=True, name="ApkCtrlAccept").start()
            logger.info(f"ApkMirrorReceiver listening on ports {self.video_port} (video) & {self.control_port} (control)")
            return True
        except Exception as e:
            logger.warning(f"Failed to start ApkMirrorReceiver: {e}")
            self.stop()
            return False

    def _accept_loop(self, srv: socket.socket, is_video: bool):
        while self._running:
            try:
                sock, addr = srv.accept()
                peer_ip = addr[0]
                self._pair_socket(peer_ip, sock, is_video)
            except socket.timeout:
                continue
            except OSError:
                break
            except Exception as e:
                logger.debug(f"ApkMirrorReceiver accept error: {e}")

    def _pair_socket(self, peer_ip: str, sock: socket.socket, is_video: bool):
        now = time.monotonic()
        with self._lock:
            if is_video:
                pair = self._pending_ctrl.pop(peer_ip, None)
                if pair and (now - pair[1]) < 8.0:
                    ctrl_sock = pair[0]
                    video_sock = sock
                else:
                    old = self._pending_video.pop(peer_ip, None)
                    if old:
                        try:
                            old[0].close()
                        except Exception:
                            pass
                    self._pending_video[peer_ip] = (sock, now)
                    return
            else:
                pair = self._pending_video.pop(peer_ip, None)
                if pair and (now - pair[1]) < 8.0:
                    video_sock = pair[0]
                    ctrl_sock = sock
                else:
                    old = self._pending_ctrl.pop(peer_ip, None)
                    if old:
                        try:
                            old[0].close()
                        except Exception:
                            pass
                    self._pending_ctrl[peer_ip] = (sock, now)
                    return

        logger.info(f"MirrorDroid Mobile APK connected from {peer_ip}")
        self.connection_ready.emit(video_sock, ctrl_sock, peer_ip)

    def stop(self):
        self._running = False
        for srv in (self._video_srv, self._ctrl_srv):
            if srv is not None:
                try:
                    srv.close()
                except Exception:
                    pass
        self._video_srv = None
        self._ctrl_srv = None
        with self._lock:
            for d in (self._pending_video, self._pending_ctrl):
                for s, _ in d.values():
                    try:
                        s.close()
                    except Exception:
                        pass
                d.clear()
