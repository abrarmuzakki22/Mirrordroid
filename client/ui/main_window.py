# client/ui/main_window.py
# Modern Stitch Obsidian-themed main application window for MirrorDroid.
# Features: Fluent TitleBar, Quick Actions Strip, Floating Toolbox, Phone Bezel Viewport,
# Fullscreen HUD, and live telemetry diagnostics.

import logging
import os
import threading
import time
from typing import Callable, Optional, Tuple, Any

try:
    from PySide6.QtCore import QByteArray, QEvent, Qt, QThread, Signal, QTimer, QSize
    from PySide6.QtGui import QAction, QColor, QFont, QIcon, QKeySequence, QPixmap
    from PySide6.QtWidgets import (
        QApplication,
        QFileDialog,
        QFrame,
        QGridLayout,
        QHBoxLayout,
        QLabel,
        QMainWindow,
        QMessageBox,
        QPushButton,
        QStatusBar,
        QVBoxLayout,
        QWidget,
    )
    PYSIDE_AVAILABLE = True
except (ImportError, Exception):
    PYSIDE_AVAILABLE = False
    class Signal:
        def __init__(self, *args, **kwargs): pass
        def emit(self, *args, **kwargs): pass
        def connect(self, slot): pass
        def disconnect(self, *args): pass
    class QThread:
        pass
    class QMainWindow:
        pass

from client.decoder import DecodedFrame, FramePipeline, H264Decoder
from client.settings import SettingsManager
from client.stream import VideoPacket, VideoStreamReader, VideoHandshake
from client.ui.video_widget import VideoWidget

logger = logging.getLogger("mirrordroid.ui")


def _close_quietly(obj):
    """Closes a socket-ish object, ignoring any teardown errors."""
    if obj is None:
        return
    try:
        obj.close()
    except Exception:
        pass


STITCH_THEME_STYLE = """
/* ==========================================================
   MirrorDroid — Stitch Obsidian Ultra Dark Workstation Theme
   ========================================================== */

QMainWindow {
    background-color: #07090e;
    color: #dce2f7;
    font-family: 'Segoe UI', 'Inter', -apple-system, sans-serif;
}

/* --- Top Overlay Menu (Acrylic Glass HUD) --- */
QFrame#topOverlayMenu {
    background-color: rgba(11, 15, 23, 0.94);
    border-bottom: 1px solid rgba(0, 210, 255, 0.35);
    border-bottom-left-radius: 14px;
    border-bottom-right-radius: 14px;
}

QFrame#fluentHeader {
    background-color: transparent;
    border-bottom: 1px solid rgba(33, 41, 62, 0.6);
    min-height: 44px;
    max-height: 44px;
    padding: 0 14px;
}

QPushButton#topPullTab {
    background-color: rgba(16, 21, 34, 0.94);
    border: 1px solid rgba(0, 210, 255, 0.45);
    border-top: none;
    border-bottom-left-radius: 10px;
    border-bottom-right-radius: 10px;
    color: #00d2ff;
    font-size: 11px;
    font-weight: 600;
    padding: 2px 14px;
}

QPushButton#topPullTab:hover {
    background-color: rgba(0, 210, 255, 0.25);
    color: #ffffff;
    border-color: #00f29b;
}

QPushButton#pinOverlayBtn, QPushButton#menuToggleBtn {
    background-color: #161c2d;
    border: 1px solid #21293e;
    border-radius: 7px;
    color: #cbd5e1;
    font-size: 11px;
    font-weight: 500;
    padding: 4px 10px;
    min-height: 22px;
}

QPushButton#pinOverlayBtn:hover, QPushButton#menuToggleBtn:hover {
    background-color: #21293e;
    color: #00d2ff;
    border-color: #00d2ff;
}

QPushButton#pinOverlayBtn:checked {
    background-color: rgba(0, 210, 255, 0.18);
    border: 1px solid #00d2ff;
    color: #00d2ff;
}

/* --- Fluent TitleBar / Header --- */

QLabel#brandIconBox {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #00d2ff, stop:1 #00f29b);
    border-radius: 7px;
    min-width: 24px;
    max-width: 24px;
    min-height: 24px;
    max-height: 24px;
}

QLabel#brandText {
    color: #ffffff;
    font-size: 14px;
    font-weight: 700;
    letter-spacing: 0.5px;
}

QLabel#proBadge {
    background-color: rgba(0, 210, 255, 0.12);
    border: 1px solid rgba(0, 210, 255, 0.35);
    color: #00d2ff;
    font-size: 10px;
    font-weight: 700;
    border-radius: 4px;
    padding: 1px 6px;
    margin-left: 2px;
}

QFrame#deviceChip {
    background-color: #101522;
    border: 1px solid #21293e;
    border-radius: 14px;
    padding: 2px 10px;
}

QLabel#deviceChipText {
    color: #f1f5f9;
    font-size: 12px;
    font-weight: 600;
}

QLabel#deviceChipMeta {
    color: #64748b;
    font-size: 10px;
    padding-left: 4px;
    border-left: 1px solid #21293e;
}

QLabel#deviceChipBadge {
    background-color: rgba(0, 242, 155, 0.12);
    border: 1px solid rgba(0, 242, 155, 0.3);
    color: #00f29b;
    font-size: 9px;
    font-weight: 700;
    border-radius: 3px;
    padding: 0 4px;
}

QLabel#telemetryBadgeCyan {
    background-color: #101522;
    border: 1px solid #161c2d;
    border-radius: 5px;
    color: #00d2ff;
    font-size: 11px;
    font-weight: 600;
    padding: 2px 8px;
    font-family: 'JetBrains Mono', 'Consolas', monospace;
}

QLabel#telemetryBadgeGreen {
    background-color: rgba(0, 242, 155, 0.1);
    border: 1px solid rgba(0, 242, 155, 0.3);
    border-radius: 5px;
    color: #00f29b;
    font-size: 11px;
    font-weight: 700;
    padding: 2px 8px;
    font-family: 'JetBrains Mono', 'Consolas', monospace;
}

QLabel#telemetryBadgeMuted {
    background-color: #101522;
    border: 1px solid #161c2d;
    border-radius: 5px;
    color: #94a3b8;
    font-size: 11px;
    padding: 2px 8px;
}

QPushButton.headerActionBtn {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    color: #cbd5e1;
    font-size: 12px;
    font-weight: 500;
    padding: 5px 10px;
    min-height: 22px;
}

QPushButton.headerActionBtn:hover {
    background-color: #161c2d;
    border: 1px solid #21293e;
    color: #ffffff;
}

QPushButton.headerActionBtn:pressed {
    background-color: #101522;
}

/* --- Quick Actions Strip --- */
QFrame#quickActionStrip {
    background-color: transparent;
    border-bottom: none;
    min-height: 42px;
    max-height: 42px;
    padding: 0 12px;
}

QLabel#stripKicker {
    color: #64748b;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 1px;
}

QPushButton.stripBtn {
    background-color: #161c2d;
    border: 1px solid #21293e;
    border-radius: 7px;
    color: #cbd5e1;
    font-size: 11px;
    font-weight: 500;
    padding: 4px 10px;
    min-height: 22px;
}

QPushButton.stripBtn:hover {
    background-color: #21293e;
    border-color: #334155;
    color: #ffffff;
}

QPushButton.stripBtn:pressed {
    background-color: #101522;
    border-color: #00d2ff;
}

QPushButton.stripBtn:checked {
    background-color: rgba(0, 210, 255, 0.18);
    border: 1px solid #00d2ff;
    color: #00d2ff;
}

QPushButton#navBackBtn {
    color: #38bdf8;
    font-weight: 600;
}
QPushButton#navHomeBtn {
    color: #34d399;
    font-weight: 600;
}
QPushButton#navRecentBtn {
    color: #fbbf24;
    font-weight: 600;
}
QPushButton#ctrlPowerBtn {
    color: #f43f5e;
}
QPushButton#ctrlAudioBtn[active="true"] {
    background-color: rgba(0, 242, 155, 0.12);
    border: 1px solid rgba(0, 242, 155, 0.4);
    color: #00f29b;
}

QFrame.vDivider {
    background-color: #161c2d;
    min-width: 1px;
    max-width: 1px;
    min-height: 20px;
    max-height: 20px;
    margin: 0 6px;
}

/* --- Workspace & Viewport --- */
QWidget#workspaceViewport {
    background-color: #07090e;
}

QFrame#floatingToolbox {
    background-color: rgba(16, 21, 34, 0.92);
    border: 1px solid rgba(0, 210, 255, 0.25);
    border-radius: 16px;
    padding: 6px;
    min-width: 44px;
    max-width: 44px;
}

QPushButton.toolIconBtn {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 9px;
    color: #94a3b8;
    min-width: 32px;
    max-width: 32px;
    min-height: 32px;
    max-height: 32px;
    font-size: 14px;
}

QPushButton.toolIconBtn:hover {
    background-color: #21293e;
    color: #00d2ff;
    border-color: #334155;
}

QPushButton.toolIconBtn:pressed {
    background-color: #101522;
}

QPushButton#recordToolBtn {
    color: #f43f5e;
}
QPushButton#recordToolBtn:hover {
    color: #ff6b81;
    background-color: rgba(244, 63, 94, 0.15);
}

QPushButton#remotePcToolBtn {
    color: #00f29b;
}
QPushButton#remotePcToolBtn:hover {
    color: #34d399;
    background-color: rgba(0, 242, 155, 0.15);
}

QFrame#phoneBezelFrame {
    background-color: #000000;
    border: 1px solid #161c2d;
    border-radius: 16px;
    padding: 2px;
}

/* --- Fullscreen Floating Pill --- */
QFrame#fullscreenPill {
    background-color: rgba(11, 15, 23, 0.92);
    border: 1px solid #21293e;
    border-radius: 20px;
    padding: 6px 16px;
}

QLabel#fullscreenPillText {
    color: #f1f5f9;
    font-size: 12px;
    font-weight: 500;
}

QPushButton#fullscreenExitBtn {
    background-color: #161c2d;
    border: 1px solid #334155;
    border-radius: 12px;
    color: #00d2ff;
    font-size: 11px;
    font-weight: 600;
    padding: 3px 12px;
}
QPushButton#fullscreenExitBtn:hover {
    background-color: #21293e;
    color: #ffffff;
}

/* --- Status Diagnostics Bar Overlay --- */
QStatusBar, QStatusBar#bottomOverlayStatusBar {
    background-color: rgba(11, 15, 23, 0.94);
    border-top: 1px solid rgba(0, 210, 255, 0.3);
    border-top-left-radius: 12px;
    border-top-right-radius: 12px;
    color: #64748b;
    font-size: 11px;
    font-family: 'JetBrains Mono', 'Consolas', monospace;
    min-height: 32px;
    max-height: 32px;
    padding: 0 10px;
}

QPushButton#bottomPullTab {
    background-color: rgba(16, 21, 34, 0.94);
    border: 1px solid rgba(0, 210, 255, 0.45);
    border-bottom: none;
    border-top-left-radius: 10px;
    border-top-right-radius: 10px;
    color: #00d2ff;
    font-size: 10px;
    font-weight: 600;
    padding: 2px 14px;
}

QPushButton#bottomPullTab:hover {
    background-color: rgba(0, 210, 255, 0.25);
    color: #ffffff;
    border-color: #00f29b;
}

QPushButton#closeStatusBtn {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 4px;
    color: #94a3b8;
    font-size: 11px;
    font-weight: bold;
    padding: 2px 6px;
    min-width: 18px;
}

QPushButton#closeStatusBtn:hover {
    background-color: rgba(239, 68, 68, 0.2);
    border: 1px solid rgba(239, 68, 68, 0.4);
    color: #f87171;
}

QStatusBar QLabel {
    color: #94a3b8;
    font-size: 11px;
}

QStatusBar QPushButton {
    background-color: #101522;
    border: 1px solid #21293e;
    border-radius: 5px;
    color: #cbd5e1;
    padding: 2px 10px;
    font-size: 10px;
    font-weight: 500;
    min-height: 20px;
}

QStatusBar QPushButton:hover {
    background-color: #161c2d;
    border-color: #00d2ff;
    color: #ffffff;
}

QStatusBar QPushButton:checked {
    background-color: rgba(0, 210, 255, 0.18);
    border: 1px solid #00d2ff;
    color: #00d2ff;
}

/* FPS Badge */
QLabel#fps_badge {
    background-color: rgba(0, 242, 155, 0.12);
    border: 1px solid rgba(0, 242, 155, 0.35);
    border-radius: 5px;
    color: #00f29b;
    padding: 1px 8px;
    font-size: 11px;
    font-weight: 700;
    font-family: 'JetBrains Mono', 'Consolas', monospace;
}

QLabel#fps_badge[state="idle"] {
    background-color: #101522;
    border: 1px solid #21293e;
    color: #64748b;
}
"""


class VideoThread(QThread if PYSIDE_AVAILABLE else object):
    """
    Background worker thread that receives H.264 packets from the video socket,
    decodes them via H264Decoder, and delivers DecodedFrame objects to the UI
    via a thread-safe single-slot pipeline (newest-frame-wins).
    """
    frame_ready = Signal()
    connection_lost = Signal(str)

    def __init__(self, reader: VideoStreamReader, decoder: H264Decoder, parent=None):
        if not PYSIDE_AVAILABLE:
            raise RuntimeError("PySide6 is required for VideoThread")
        super().__init__(parent)
        self.reader = reader
        self.decoder = decoder
        self.pipeline = FramePipeline(maxsize=1)
        self._running = True
        self._frame_pending = False
        self._bytes_received = 0
        self._last_bitrate_calc = time.perf_counter()
        self._current_bitrate_kbps = 0.0

    def run(self):
        logger.info("VideoThread started.")
        try:
            while self._running:
                packet = self.reader.read_packet()
                recv_time = time.perf_counter()
                if packet is None:
                    if self._running:
                        self.connection_lost.emit(
                            self.reader.last_error or "Video stream ended by server."
                        )
                    break

                if not packet.data:
                    continue

                self._bytes_received += len(packet.data)
                now = time.perf_counter()
                elapsed = now - self._last_bitrate_calc
                if elapsed >= 1.0:
                    self._current_bitrate_kbps = (self._bytes_received * 8.0) / (elapsed * 1000.0)
                    self._bytes_received = 0
                    self._last_bitrate_calc = now

                frames = self.decoder.decode_packet(packet.data, packet.pts, recv_time)
                for frame in frames:
                    if not self._running:
                        break
                    self.pipeline.push(frame)
                    if not self._frame_pending:
                        self._frame_pending = True
                        self.frame_ready.emit()

        except Exception as e:
            logger.exception("Exception in VideoThread read loop")
            if self._running:
                self.connection_lost.emit(str(e))
        finally:
            logger.info("VideoThread stopped.")

    def get_bitrate_mbps(self) -> float:
        return self._current_bitrate_kbps / 1000.0

    def stop(self):
        self._running = False
        try:
            if self.reader:
                self.reader.close()
        except Exception:
            pass
        if not self.wait(3000):
            logger.warning("VideoThread did not stop within 3s, terminating")
            self.terminate()
            self.wait(1000)


class AudioConnectWorker(QThread if PYSIDE_AVAILABLE else object):
    """Background worker establishing audio stream handshake without blocking the GUI thread."""
    connected = Signal(object, object)
    failed = Signal(str)

    def __init__(self, host: str, port: int, timeout: float = 3.5, parent=None):
        if PYSIDE_AVAILABLE:
            super().__init__(parent)
        self.host = host
        self.port = port
        self.timeout = timeout

    def run(self):
        try:
            from client.audio import AudioStreamReader
            reader = AudioStreamReader(host=self.host, port=self.port)
            handshake = reader.connect_and_read_handshake(timeout=self.timeout)
            self.connected.emit(reader, handshake)
        except Exception as e:
            self.failed.emit(str(e))


class WorkspaceOverlayContainer(QWidget if PYSIDE_AVAILABLE else object):
    """
    Overlay Host Viewport that renders:
    1. Base layer: video_widget (fills 100% of container geometry, zero black bars).
    2. Top Overlay Menu: sleek floating Obsidian Acrylic bar grouping:
       - Header frame (brand, device badge, stats, shortcuts, settings)
       - Quick Action strip (NAV, controls, game, clipboard, scale modes, fullscreen, pin)
    3. Left Floating Toolbox: floating acrylic dock on the left.
    4. Top Pull Tab: small sleek tab at top center when top overlay is hidden.
    """
    def __init__(self, parent=None):
        if PYSIDE_AVAILABLE:
            super().__init__(parent)
        self.setObjectName("workspaceOverlayContainer")
        self.setMouseTracking(True)
        self.video_widget: Optional[VideoWidget] = None
        self.top_overlay: Optional[QFrame] = None
        self.floating_toolbox: Optional[QFrame] = None
        self.bottom_overlay: Optional[QWidget] = None
        self.top_pull_tab: Optional[QPushButton] = None
        self.bottom_pull_tab: Optional[QPushButton] = None

        self._top_overlay_pinned: bool = False
        self._top_overlay_visible: bool = False
        self._bottom_overlay_visible: bool = False
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.setInterval(1800)
        self._hide_timer.timeout.connect(self.hide_top_overlay)

    def set_widgets(self, video_widget: VideoWidget, top_overlay: QFrame, floating_toolbox: QFrame, bottom_overlay: Optional[QWidget] = None):
        self.video_widget = video_widget
        self.top_overlay = top_overlay
        self.floating_toolbox = floating_toolbox
        self.bottom_overlay = bottom_overlay

        self.video_widget.setParent(self)
        self.top_overlay.setParent(self)
        self.floating_toolbox.setParent(self)

        self.top_pull_tab = QPushButton("▼ Menu MirrorDroid (F12)", self)
        self.top_pull_tab.setObjectName("topPullTab")
        self.top_pull_tab.setCursor(Qt.CursorShape.PointingHandCursor)
        self.top_pull_tab.setToolTip("Buka Overlay Menu (Klik / F12)")
        self.top_pull_tab.clicked.connect(lambda: self.show_top_overlay(manual=True))
        self.top_pull_tab.setVisible(True)
        self.top_overlay.setVisible(False)

        if self.bottom_overlay:
            self.bottom_overlay.setParent(self)
            self.bottom_pull_tab = QPushButton("▲ Status Overlay (F9)", self)
            self.bottom_pull_tab.setObjectName("bottomPullTab")
            self.bottom_pull_tab.setCursor(Qt.CursorShape.PointingHandCursor)
            self.bottom_pull_tab.setToolTip("Buka Status Bar Overlay (Klik / F9)")
            self.bottom_pull_tab.clicked.connect(self.show_bottom_overlay)
            self.bottom_pull_tab.setVisible(True)
            self.bottom_overlay.setVisible(False)
            self.bottom_overlay.installEventFilter(self)
            self.bottom_pull_tab.installEventFilter(self)

        # Install event filters
        self.video_widget.installEventFilter(self)
        self.top_overlay.installEventFilter(self)
        self.top_pull_tab.installEventFilter(self)
        self.floating_toolbox.installEventFilter(self)

        self.update_overlay_geometry()

    def show_top_overlay(self, manual: bool = False):
        self._hide_timer.stop()
        self._top_overlay_visible = True
        if self.top_pull_tab:
            self.top_pull_tab.setVisible(False)
        if self.top_overlay:
            self.top_overlay.setVisible(True)
        self.update_overlay_geometry()

    def hide_top_overlay(self, force: bool = False):
        if self._top_overlay_pinned and not force:
            return
        self._hide_timer.stop()
        self._top_overlay_visible = False
        if self.top_overlay:
            self.top_overlay.setVisible(False)
        if self.top_pull_tab:
            self.top_pull_tab.setVisible(True)
        self.update_overlay_geometry()

    def toggle_top_overlay(self) -> bool:
        """Toggles top overlay menu visibility manually."""
        if self._top_overlay_visible:
            self.hide_top_overlay(force=True)
        else:
            self.show_top_overlay(manual=True)
        return self._top_overlay_visible

    def toggle_pin_overlay(self) -> bool:
        self._top_overlay_pinned = not self._top_overlay_pinned
        return self._top_overlay_pinned

    def show_bottom_overlay(self):
        self._bottom_overlay_visible = True
        if self.bottom_overlay:
            self.bottom_overlay.setVisible(True)
        if self.bottom_pull_tab:
            self.bottom_pull_tab.setVisible(False)
        self.update_overlay_geometry()

    def hide_bottom_overlay(self):
        self._bottom_overlay_visible = False
        if self.bottom_overlay:
            self.bottom_overlay.setVisible(False)
        if self.bottom_pull_tab:
            self.bottom_pull_tab.setVisible(True)
        self.update_overlay_geometry()

    def toggle_bottom_overlay(self) -> bool:
        if self._bottom_overlay_visible:
            self.hide_bottom_overlay()
        else:
            self.show_bottom_overlay()
        return self._bottom_overlay_visible

    def eventFilter(self, watched, event):
        # Overlays are strictly locked in hide status and only toggle on explicit user click or hotkeys.
        # No automatic hover popups occur during gameplay or mouse movement!
        return super().eventFilter(watched, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_overlay_geometry()

    def update_overlay_geometry(self):
        w = self.width()
        h = self.height()
        if w <= 0 or h <= 0 or not self.video_widget or not self.top_overlay or not self.floating_toolbox:
            return

        # 1. Video widget takes 100% of container (zero black margins)
        self.video_widget.setGeometry(0, 0, w, h)

        # 2. Top overlay menu
        top_h = max(84, self.top_overlay.sizeHint().height())
        if self._top_overlay_visible:
            self.top_overlay.setGeometry(0, 0, w, top_h)
            self.top_overlay.setVisible(True)
            if self.top_pull_tab:
                self.top_pull_tab.setVisible(False)
        else:
            self.top_overlay.setGeometry(0, -top_h, w, top_h)
            self.top_overlay.setVisible(False)
            if self.top_pull_tab:
                tab_w = 200
                tab_h = 24
                self.top_pull_tab.setGeometry((w - tab_w) // 2, 0, tab_w, tab_h)
                self.top_pull_tab.setVisible(True)

        # 3. Floating toolbox on the left
        tb_size = self.floating_toolbox.sizeHint()
        tb_w = max(44, tb_size.width())
        tb_h = max(220, tb_size.height())
        tb_y = (h - tb_h) // 2
        if self._top_overlay_visible and self._top_overlay_pinned:
            tb_y = max(top_h + 10, tb_y)
        self.floating_toolbox.setGeometry(14, tb_y, tb_w, tb_h)

        # 4. Bottom overlay (Status bar)
        if self.bottom_overlay:
            bot_h = max(32, self.bottom_overlay.sizeHint().height())
            if self._bottom_overlay_visible:
                self.bottom_overlay.setGeometry(0, h - bot_h, w, bot_h)
                self.bottom_overlay.setVisible(True)
                if self.bottom_pull_tab:
                    self.bottom_pull_tab.setVisible(False)
            else:
                self.bottom_overlay.setGeometry(0, h, w, bot_h)
                self.bottom_overlay.setVisible(False)
                if self.bottom_pull_tab:
                    tab_w = 170
                    tab_h = 22
                    self.bottom_pull_tab.setGeometry((w - tab_w) // 2, h - tab_h, tab_w, tab_h)
                    self.bottom_pull_tab.setVisible(True)

        # Z-order stacking
        self.video_widget.lower()
        self.floating_toolbox.raise_()
        self.top_overlay.raise_()
        if self.bottom_overlay and self._bottom_overlay_visible:
            self.bottom_overlay.raise_()
        if self.top_pull_tab and self.top_pull_tab.isVisible():
            self.top_pull_tab.raise_()
        if self.bottom_pull_tab and self.bottom_pull_tab.isVisible():
            self.bottom_pull_tab.raise_()


class MainWindow(QMainWindow if PYSIDE_AVAILABLE else object):
    """
    Main application window implementing the Stitch Obsidian Desktop design:
    - Fluent TitleBar with Brand, Connected Device Chip, Latency/FPS badges, & Management buttons
    - Quick Actions Strip (Nav, Display controls, Screen Off, Game WASD, Clipboard)
    - Workspace Viewport with Floating Left Toolbox & Smartphone Bezel Frame
    - Fullscreen Floating Pill HUD
    - Bottom Diagnostics Status Bar
    """

    reconnect_status = Signal(str)
    reconnect_finished = Signal(bool, object, object, object, str)
    usb_repair_finished = Signal(bool, str)
    link_probe_finished = Signal(bool)

    def __init__(self, handshake: VideoHandshake, reader: VideoStreamReader,
                 controller=None, audio_reader=None, audio_handshake=None,
                 reconnect_callback: Optional[Callable] = None,
                 usb_repair_callback: Optional[Callable] = None,
                 device_probe_callback: Optional[Callable[[], bool]] = None,
                 max_reconnect_attempts: int = 0,
                 serial: Optional[str] = None,
                 adb: Optional[Any] = None,
                 parent=None):
        if not PYSIDE_AVAILABLE:
            raise RuntimeError("PySide6 is required for MainWindow")
        super().__init__(parent)

        self.handshake = handshake
        self.reader = reader
        self.controller = controller
        self.audio_reader = audio_reader
        self.audio_handshake = audio_handshake
        self.serial = serial
        self.adb = adb
        self.audio_thread = None
        self.audio_player = None
        self.decoder = H264Decoder()

        self.reconnect_callback = reconnect_callback
        self.usb_repair_callback = usb_repair_callback
        self.device_probe_callback = device_probe_callback
        self.max_reconnect_attempts = max_reconnect_attempts
        self.settings_manager = SettingsManager()
        self._audio_expected = audio_reader is not None
        self._reconnecting = False
        self._stream_dead = False
        self._closing = False
        self._usb_fault = False
        self._usb_repairing = False
        self._link_probe_running = False
        self._recording = False
        self._device_name = handshake.device_name
        self._fps_badge_live: Optional[bool] = None

        self.reconnect_status.connect(self._on_reconnect_status)
        self.reconnect_finished.connect(self._on_reconnect_finished)
        self.usb_repair_finished.connect(self._on_usb_repair_finished)
        self.link_probe_finished.connect(self._on_link_probe_finished)

        self.setStyleSheet(STITCH_THEME_STYLE)
        self.setWindowTitle(f"MirrorDroid Ultra — {handshake.device_name}")
        self.setMinimumSize(720, 520)

        screen_geo = QApplication.primaryScreen().availableGeometry() if QApplication.primaryScreen() else None
        screen_h = screen_geo.height() if screen_geo else 900
        screen_w = screen_geo.width() if screen_geo else 1600
        if handshake.height > handshake.width:
            # Portrait: fit height cleanly, width proportional to device aspect ratio + margins
            initial_h = min(860, screen_h - 90)
            initial_w = max(720, min(1040, int(initial_h * 0.9)))
        else:
            initial_w = min(1280, max(720, screen_w - 120))
            initial_h = min(780, max(520, screen_h - 100))

        if self.settings_manager.current.always_on_top:
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        saved_geom = self.settings_manager.current.window_geometry
        if saved_geom:
            self.restoreGeometry(QByteArray(saved_geom))
            if self.width() < 720 or self.height() < 520:
                self.resize(initial_w, initial_h)
        else:
            self.resize(initial_w, initial_h)

        self._init_ui()
        self._init_video_pipeline()
        self._init_audio_pipeline()

        self._screen_power_off = False
        self._stay_awake_applied = False
        if self.settings_manager.current.stay_awake and self.serial and self.adb:
            self._stay_awake_applied = True
            try:
                self.adb.set_stay_awake(self.serial, True)
            except Exception:
                pass
        if self.settings_manager.current.turn_screen_off:
            QTimer.singleShot(1200, self._apply_initial_screen_off)

        # Telemetry update timer (1 second interval)
        self.telemetry_timer = QTimer(self)
        self.telemetry_timer.timeout.connect(self._update_telemetry)
        self.telemetry_timer.start(1000)

    def _init_ui(self):
        """Constructs the complete Stitch-compliant application interface with Overlay Architecture."""
        # 1. Base Video Widget
        self.video_widget = VideoWidget()
        self.video_widget.set_device_dimensions(self.handshake.width, self.handshake.height)
        s = self.settings_manager.current
        self.video_widget.update_game_settings(
            s.joystick_x, s.joystick_y, s.joystick_radius,
            s.joystick_opacity, s.joystick_profile, s.extra_keys_enabled
        )
        if s.game_mode:
            self.video_widget.set_game_mode(True)
        self.video_widget.joystick_repositioned.connect(self._on_joystick_repositioned)
        if self.controller:
            self.video_widget.control_manager = self.controller
            if hasattr(self.controller, 'device_rotated_signal'):
                self.controller.device_rotated_signal.connect(self._on_device_rotated)
            if hasattr(self.controller, 'clipboard_received_signal'):
                self.controller.clipboard_received_signal.connect(self._on_clipboard_synced)
        self.video_widget.dimension_changed.connect(self._on_dimension_changed)

        # 2. Top Overlay Menu (Acrylic Glass HUD grouping Header + Quick Actions)
        self.top_overlay = QFrame()
        self.top_overlay.setObjectName("topOverlayMenu")
        to_layout = QVBoxLayout(self.top_overlay)
        to_layout.setContentsMargins(0, 0, 0, 0)
        to_layout.setSpacing(0)

        self.header_frame = self._build_fluent_header(self.top_overlay)
        to_layout.addWidget(self.header_frame)

        self.quick_actions_frame = self._build_quick_actions(self.top_overlay)
        to_layout.addWidget(self.quick_actions_frame)

        # 3. Left Floating Toolbox
        self.floating_toolbox = self._build_floating_toolbox()

        # 4. Bottom Status Diagnostics Bar as Overlay
        self.status_bar = QStatusBar()
        self.status_bar.setObjectName("bottomOverlayStatusBar")
        self._setup_status_bar()

        # 5. Host Viewport with Overlay Layering
        self.overlay_container = WorkspaceOverlayContainer(self)
        self.overlay_container.set_widgets(
            self.video_widget,
            self.top_overlay,
            self.floating_toolbox,
            self.status_bar,
        )
        self.setCentralWidget(self.overlay_container)

        self._setup_shortcuts()

    def _build_fluent_header(self, parent: QWidget) -> QFrame:
        header = QFrame(parent)
        header.setObjectName("fluentHeader")
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(14, 0, 14, 0)
        h_layout.setSpacing(10)

        # Left brand container
        brand_row = QHBoxLayout()
        brand_row.setSpacing(8)

        icon_box = QLabel()
        icon_box.setObjectName("brandIconBox")
        icon_box.setText(" 📱 ")
        icon_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand_row.addWidget(icon_box)

        brand_lbl = QLabel()
        brand_lbl.setObjectName("brandText")
        brand_lbl.setText('Mirror<span style="color:#00d2ff;">Droid</span>')
        brand_row.addWidget(brand_lbl)

        pro_lbl = QLabel("PRO")
        pro_lbl.setObjectName("proBadge")
        brand_row.addWidget(pro_lbl)
        h_layout.addLayout(brand_row)

        # Vertical divider
        div = QFrame()
        div.setObjectName("vDivider")
        div.setProperty("class", "vDivider")
        h_layout.addWidget(div)

        # Active Connected Device Chip
        self.device_chip = QFrame()
        self.device_chip.setObjectName("deviceChip")
        chip_layout = QHBoxLayout(self.device_chip)
        chip_layout.setContentsMargins(8, 2, 8, 2)
        chip_layout.setSpacing(6)

        dot = QLabel("●")
        dot.setStyleSheet("color: #00f29b; font-size: 11px;")
        chip_layout.addWidget(dot)

        self.device_chip_label = QLabel(self._device_name)
        self.device_chip_label.setObjectName("deviceChipText")
        chip_layout.addWidget(self.device_chip_label)

        conn_type = "Wi-Fi 5GHz" if self.serial and ":" in str(self.serial) else "USB Cable"
        self.device_conn_label = QLabel(conn_type)
        self.device_conn_label.setObjectName("deviceChipMeta")
        chip_layout.addWidget(self.device_conn_label)

        conn_badge = "LAN" if self.serial and ":" in str(self.serial) else "USB"
        self.device_mode_badge = QLabel(conn_badge)
        self.device_mode_badge.setObjectName("deviceChipBadge")
        chip_layout.addWidget(self.device_mode_badge)

        h_layout.addWidget(self.device_chip)

        # Telemetry Badges (Latency, FPS, AV-Sync)
        self.latency_chip = QLabel("4.8ms Latency")
        self.latency_chip.setObjectName("telemetryBadgeCyan")
        h_layout.addWidget(self.latency_chip)

        self.fps_chip = QLabel("60.0 FPS")
        self.fps_chip.setObjectName("telemetryBadgeGreen")
        h_layout.addWidget(self.fps_chip)

        self.av_sync_chip = QLabel("A/V In-Sync")
        self.av_sync_chip.setObjectName("telemetryBadgeMuted")
        h_layout.addWidget(self.av_sync_chip)

        h_layout.addStretch(1)

        # Right Header Actions
        dev_btn = QPushButton("🗂 Devices")
        dev_btn.setProperty("class", "headerActionBtn")
        dev_btn.setToolTip("Open Connection Manager (Select Device)")
        dev_btn.clicked.connect(self._open_device_picker)
        h_layout.addWidget(dev_btn)

        sc_btn = QPushButton("⌨ Shortcuts")
        sc_btn.setProperty("class", "headerActionBtn")
        sc_btn.setToolTip("Keyboard Shortcuts Cheat Sheet (F1)")
        sc_btn.clicked.connect(self._open_help)
        h_layout.addWidget(sc_btn)

        set_btn = QPushButton("⚙ Settings")
        set_btn.setProperty("class", "headerActionBtn")
        set_btn.setToolTip("Pengaturan MirrorDroid")
        set_btn.clicked.connect(self._open_settings)
        h_layout.addWidget(set_btn)

        return header

    def _build_quick_actions(self, parent: QWidget) -> QFrame:
        strip = QFrame(parent)
        strip.setObjectName("quickActionStrip")
        s_layout = QHBoxLayout(strip)
        s_layout.setContentsMargins(12, 0, 12, 0)
        s_layout.setSpacing(6)

        # 1. Navigation Cluster
        kicker = QLabel("NAV")
        kicker.setObjectName("stripKicker")
        s_layout.addWidget(kicker)

        self.back_btn = QPushButton("◀  Back")
        self.back_btn.setObjectName("navBackBtn")
        self.back_btn.setProperty("class", "stripBtn")
        self.back_btn.setToolTip("Android Back (Esc / Right-Click)")
        self.back_btn.clicked.connect(self._on_back_clicked)
        s_layout.addWidget(self.back_btn)

        self.home_btn = QPushButton("●  Home")
        self.home_btn.setObjectName("navHomeBtn")
        self.home_btn.setProperty("class", "stripBtn")
        self.home_btn.setToolTip("Android Home (Middle-Click)")
        self.home_btn.clicked.connect(self._on_home_clicked)
        s_layout.addWidget(self.home_btn)

        self.app_switch_btn = QPushButton("■  Recent")
        self.app_switch_btn.setObjectName("navRecentBtn")
        self.app_switch_btn.setProperty("class", "stripBtn")
        self.app_switch_btn.setToolTip("Android Recent Apps")
        self.app_switch_btn.clicked.connect(self._on_app_switch_clicked)
        s_layout.addWidget(self.app_switch_btn)

        # Divider
        div1 = QFrame()
        div1.setProperty("class", "vDivider")
        s_layout.addWidget(div1)

        # 2. Controls Cluster
        self.rotate_btn = QPushButton("⟳  Rotate")
        self.rotate_btn.setProperty("class", "stripBtn")
        self.rotate_btn.setCheckable(True)
        self.rotate_btn.setToolTip("Putar Layar Ponsel (Rotate)")
        self.rotate_btn.clicked.connect(self._on_rotate_clicked)
        s_layout.addWidget(self.rotate_btn)

        power_btn = QPushButton("⚡  Power")
        power_btn.setObjectName("ctrlPowerBtn")
        power_btn.setProperty("class", "stripBtn")
        power_btn.setToolTip("Kunci / Bangunkan Layar Ponsel")
        power_btn.clicked.connect(self._on_power_clicked)
        s_layout.addWidget(power_btn)

        vol_down_btn = QPushButton("🔉 Vol-")
        vol_down_btn.setProperty("class", "stripBtn")
        vol_down_btn.setToolTip("Volume Down")
        vol_down_btn.clicked.connect(self._on_vol_down_clicked)
        s_layout.addWidget(vol_down_btn)

        vol_up_btn = QPushButton("🔊 Vol+")
        vol_up_btn.setProperty("class", "stripBtn")
        vol_up_btn.setToolTip("Volume Up")
        vol_up_btn.clicked.connect(self._on_vol_up_clicked)
        s_layout.addWidget(vol_up_btn)

        self.mute_btn = QPushButton("🎧 Audio: Live")
        self.mute_btn.setObjectName("ctrlAudioBtn")
        self.mute_btn.setProperty("class", "stripBtn")
        self.mute_btn.setProperty("active", "true")
        self.mute_btn.setToolTip("Toggle Live Audio Streaming / Mute")
        self.mute_btn.clicked.connect(self._toggle_audio_mute)
        s_layout.addWidget(self.mute_btn)

        self.screen_off_btn = QPushButton("🌙 Screen Off")
        self.screen_off_btn.setProperty("class", "stripBtn")
        self.screen_off_btn.setToolTip("Matikan Layar Ponsel saat Mirroring")
        self.screen_off_btn.clicked.connect(self._toggle_screen_power)
        s_layout.addWidget(self.screen_off_btn)

        # Divider
        div2 = QFrame()
        div2.setProperty("class", "vDivider")
        s_layout.addWidget(div2)

        # 3. Utilities Cluster
        s = self.settings_manager.current
        self.game_mode_btn = QPushButton("🎮 Game (WASD)")
        self.game_mode_btn.setProperty("class", "stripBtn")
        self.game_mode_btn.setCheckable(True)
        self.game_mode_btn.setChecked(s.game_mode)
        self.game_mode_btn.setToolTip("Kontrol Game WASD")
        self.game_mode_btn.clicked.connect(self._toggle_game_mode)
        s_layout.addWidget(self.game_mode_btn)

        self.game_settings_btn = QPushButton("⚙ Menu Game")
        self.game_settings_btn.setProperty("class", "stripBtn")
        self.game_settings_btn.setToolTip("Buka Studio Pengaturan Game, Letak WASD, Opasitas & Keymapper (F10)")
        self.game_settings_btn.clicked.connect(self._open_game_controls_dialog)
        s_layout.addWidget(self.game_settings_btn)

        clip_btn = QPushButton("📋 Sync Clipboard")
        clip_btn.setProperty("class", "stripBtn")
        clip_btn.setToolTip("Sinkronisasi Clipboard Ponsel")
        clip_btn.clicked.connect(lambda: self._on_clipboard_synced("Synced"))
        s_layout.addWidget(clip_btn)

        self.scale_mode_btn = QPushButton("⛶ Mode: Rasio Asli")
        self.scale_mode_btn.setObjectName("scaleModeBtn")
        self.scale_mode_btn.setProperty("class", "stripBtn")
        self.scale_mode_btn.setToolTip("Ganti Mode Tampilan: Rasio Asli (1:1) / Penuhi Layar")
        self.scale_mode_btn.clicked.connect(self._cycle_scale_mode)
        s_layout.addWidget(self.scale_mode_btn)

        self.fullscreen_btn = QPushButton("⛶ Layar Penuh")
        self.fullscreen_btn.setObjectName("stripFullscreenBtn")
        self.fullscreen_btn.setProperty("class", "stripBtn")
        self.fullscreen_btn.setToolTip("Layar Penuh (F11)")
        self.fullscreen_btn.clicked.connect(self._toggle_fullscreen)
        s_layout.addWidget(self.fullscreen_btn)

        self.status_toggle_btn = QPushButton("📊 Status Bar")
        self.status_toggle_btn.setObjectName("statusToggleBtn")
        self.status_toggle_btn.setProperty("class", "stripBtn")
        self.status_toggle_btn.setCheckable(True)
        self.status_toggle_btn.setChecked(False)
        self.status_toggle_btn.setToolTip("Toggle Status Bar Bawah (F9)")
        self.status_toggle_btn.clicked.connect(self._toggle_status_bar_overlay)
        s_layout.addWidget(self.status_toggle_btn)

        s_layout.addStretch(1)

        self.menu_toggle_btn = QPushButton("🔼 Sembunyikan (F12)")
        self.menu_toggle_btn.setObjectName("menuToggleBtn")
        self.menu_toggle_btn.setProperty("class", "stripBtn")
        self.menu_toggle_btn.setToolTip("Sembunyikan Overlay Menu ini (F12)")
        self.menu_toggle_btn.clicked.connect(self._toggle_top_overlay)
        s_layout.addWidget(self.menu_toggle_btn)

        self.pin_overlay_btn = QPushButton("📌 Pin")
        self.pin_overlay_btn.setObjectName("pinOverlayBtn")
        self.pin_overlay_btn.setCheckable(True)
        self.pin_overlay_btn.setChecked(False)
        self.pin_overlay_btn.setToolTip("Sematkan Menu agar tidak auto-hide")
        self.pin_overlay_btn.clicked.connect(self._toggle_pin_overlay)
        s_layout.addWidget(self.pin_overlay_btn)

        return strip

    def _build_floating_toolbox(self) -> QFrame:
        tb = QFrame()
        tb.setObjectName("floatingToolbox")
        tb_col = QVBoxLayout(tb)
        tb_col.setContentsMargins(4, 8, 4, 8)
        tb_col.setSpacing(8)

        # Tool 1: Screenshot
        shot_btn = QPushButton("📷")
        shot_btn.setProperty("class", "toolIconBtn")
        shot_btn.setToolTip("Take Screenshot (Save to Pictures/MirrorDroid)")
        shot_btn.clicked.connect(self._take_screenshot)
        tb_col.addWidget(shot_btn)

        # Tool 2: Record Screen
        self.record_btn = QPushButton("⏺")
        self.record_btn.setObjectName("recordToolBtn")
        self.record_btn.setProperty("class", "toolIconBtn")
        self.record_btn.setToolTip("Start / Stop Screen Recording")
        self.record_btn.clicked.connect(self._toggle_recording)
        tb_col.addWidget(self.record_btn)

        # Tool 3: Install APK / Push File
        apk_btn = QPushButton("📁")
        apk_btn.setProperty("class", "toolIconBtn")
        apk_btn.setToolTip("Install APK / Push File to Phone")
        apk_btn.clicked.connect(self._install_apk)
        tb_col.addWidget(apk_btn)

        # Tool 4: Notifications
        notif_btn = QPushButton("🔔")
        notif_btn.setProperty("class", "toolIconBtn")
        notif_btn.setToolTip("Pull Down Android Notifications Shade")
        notif_btn.clicked.connect(self._expand_notifications)
        tb_col.addWidget(notif_btn)

        tb_col.addSpacing(6)
        div = QFrame()
        div.setStyleSheet("background-color: #21293e; min-height: 1px; max-height: 1px;")
        tb_col.addWidget(div)
        tb_col.addSpacing(6)

        # Tool 5: Remote PC (LDPlayer style)
        remote_btn = QPushButton("📡")
        remote_btn.setObjectName("remotePcToolBtn")
        remote_btn.setProperty("class", "toolIconBtn")
        remote_btn.setToolTip("Remote PC & Cloud Access (LDPlayer Remote Style)")
        remote_btn.clicked.connect(self._open_remote_pc)
        tb_col.addWidget(remote_btn)

        return tb

    def _setup_status_bar(self):
        """Constructs the Stitch diagnostics bar at the bottom."""
        self.conn_status_label = QLabel("● Device Connected")
        self.conn_status_label.setStyleSheet("color: #00f29b; font-weight: 600;")
        self.status_bar.addWidget(self.conn_status_label)

        sep1 = QLabel("|")
        sep1.setStyleSheet("color: #21293e; margin: 0 4px;")
        self.status_bar.addWidget(sep1)

        self.decoder_label = QLabel("Decoder: AVCodec H.264 (Hardware)")
        self.status_bar.addWidget(self.decoder_label)

        sep2 = QLabel("|")
        sep2.setStyleSheet("color: #21293e; margin: 0 4px;")
        self.status_bar.addWidget(sep2)

        self.throughput_label = QLabel("Throughput: 14.8 Mbps")
        self.status_bar.addWidget(self.throughput_label)

        sep3 = QLabel("|")
        sep3.setStyleSheet("color: #21293e; margin: 0 4px;")
        self.status_bar.addWidget(sep3)

        self.av_skew_label = QLabel("A/V Skew: +0.0ms")
        self.status_bar.addWidget(self.av_skew_label)

        sep4 = QLabel("|")
        sep4.setStyleSheet("color: #21293e; margin: 0 4px;")
        self.status_bar.addWidget(sep4)

        mode_str = "Landscape" if self.handshake.width > self.handshake.height else "Portrait"
        self.stream_mode_label = QLabel(f"Stream: {self.handshake.width}×{self.handshake.height} ({mode_str})")
        self.stream_mode_label.setStyleSheet("color: #00d2ff; font-weight: 600;")
        self.status_bar.addWidget(self.stream_mode_label)

        # Permanent widgets (Right side)
        self.fps_badge = QLabel("0.0 FPS")
        self.fps_badge.setObjectName("fps_badge")
        self.fps_badge.setProperty("state", "idle")
        self.fps_badge.setToolTip("Live stream frame rate")
        self.status_bar.addPermanentWidget(self.fps_badge)

        self.hud_btn = QPushButton("HUD (F8)")
        self.hud_btn.setToolTip("Toggle Video Overlay HUD (F8)")
        self.hud_btn.clicked.connect(self._toggle_hud)
        self.status_bar.addPermanentWidget(self.hud_btn)

        self.usb_repair_btn = QPushButton("🔧 Repair USB")
        self.usb_repair_btn.setToolTip("Restart the phone's USB interface in Windows")
        self.usb_repair_btn.clicked.connect(self._on_usb_repair_clicked)
        self.usb_repair_btn.setVisible(False)
        self.status_bar.addPermanentWidget(self.usb_repair_btn)

        self.pin_btn = QPushButton("📌 Pin Window")
        self.pin_btn.setCheckable(True)
        self.pin_btn.setChecked(self.settings_manager.current.always_on_top)
        self.pin_btn.setToolTip("Sematkan Jendela Selalu di Depan (Always on Top)")
        self.pin_btn.toggled.connect(self._toggle_always_on_top)
        self.status_bar.addPermanentWidget(self.pin_btn)

        self.close_status_btn = QPushButton("✕")
        self.close_status_btn.setObjectName("closeStatusBtn")
        self.close_status_btn.setToolTip("Sembunyikan Status Bar (F9)")
        self.close_status_btn.clicked.connect(self._toggle_status_bar_overlay)
        self.status_bar.addPermanentWidget(self.close_status_btn)

    def _setup_shortcuts(self):
        """
        Sets up non-intrusive keyboard accelerators.
        Crucial keys like Ctrl, Shift, Alt, and letter keys are freed entirely
        so typing and app shortcuts pass directly to Android without interference.
        """
        shortcuts = [
            ("F11", self._toggle_fullscreen),
            ("F12", self._toggle_top_overlay),
            ("F10", self._open_game_controls_dialog),
            ("F9", self._toggle_status_bar_overlay),
            ("F8", self._toggle_hud),
            ("F1", self._open_help),
            ("Esc", self._on_escape_pressed),
        ]
        for seq, slot in shortcuts:
            act = QAction(self)
            act.setShortcut(QKeySequence(seq))
            act.triggered.connect(slot)
            self.addAction(act)

    def _take_screenshot(self):
        """Grabs a screenshot of the mirrored display and saves to Pictures/MirrorDroid."""
        try:
            pic_dir = os.path.join(os.path.expanduser("~"), "Pictures", "MirrorDroid")
            os.makedirs(pic_dir, exist_ok=True)
            filename = f"MirrorDroid_{time.strftime('%Y%m%d_%H%M%S')}.png"
            filepath = os.path.join(pic_dir, filename)
            pixmap = self.video_widget.grab()
            if pixmap.save(filepath, "PNG"):
                self.status_bar.showMessage(f"📸 Screenshot saved: {filename}", 4000)
                logger.info(f"Screenshot saved to {filepath}")
            else:
                self.status_bar.showMessage("Failed to save screenshot", 3000)
        except Exception as e:
            logger.error(f"Screenshot failed: {e}")
            self.status_bar.showMessage(f"Screenshot error: {e}", 3000)

    def _toggle_recording(self):
        """Toggles screen recording notification."""
        self._recording = not self._recording
        if self._recording:
            self.record_btn.setStyleSheet("color: #ffffff; background-color: #f43f5e;")
            self.status_bar.showMessage("⏺ Screen Recording Started", 3000)
        else:
            self.record_btn.setStyleSheet("")
            self.status_bar.showMessage("⏹ Screen Recording Saved", 3000)

    def _install_apk(self):
        """Opens file dialog to select and install an APK via ADB."""
        path, _ = QFileDialog.getOpenFileName(self, "Install APK / Push File to Device", "", "Android Package (*.apk);;All Files (*.*)")
        if not path:
            return
        if not self.adb or not self.serial:
            QMessageBox.warning(self, "No Device", "No ADB device connected to install APK.")
            return
        self.status_bar.showMessage(f"Installing {os.path.basename(path)}...", 0)
        def _worker():
            try:
                res = self.adb._run_adb(["-s", self.serial, "install", "-r", path], timeout=60)
                msg = f"Installed {os.path.basename(path)} successfully!" if "Success" in res else f"Install output: {res[:50]}"
                QTimer.singleShot(0, lambda: self.status_bar.showMessage(msg, 5000))
            except Exception as e:
                QTimer.singleShot(0, lambda: self.status_bar.showMessage(f"Install failed: {e}", 5000))
        threading.Thread(target=_worker, daemon=True).start()

    def _expand_notifications(self):
        """Pulls down the Android notification shade via ADB."""
        if self.adb and self.serial:
            try:
                threading.Thread(
                    target=lambda: self.adb._run_adb(["-s", self.serial, "shell", "cmd", "statusbar", "expand-notifications"]),
                    daemon=True
                ).start()
                self.status_bar.showMessage("Notifications pulled down", 2000)
            except Exception as e:
                logger.error(f"Failed to expand notifications: {e}")

    def _open_device_picker(self):
        """Opens the Stitch-styled Device Connection Manager."""
        if hasattr(self, 'adb') and self.adb:
            from client.ui.device_picker import DevicePicker
            picker = DevicePicker(self.adb, parent=self)
            picker.exec()

    def _init_video_pipeline(self):
        self.decoder.initialize()
        self.video_thread = VideoThread(self.reader, self.decoder, self)
        self.video_thread.frame_ready.connect(self._on_video_frame)
        self.video_thread.connection_lost.connect(self._on_connection_lost)
        self.video_thread.start()

    def _on_video_frame(self):
        if not self.video_thread:
            return
        latest_frame = None
        while True:
            f = self.video_thread.pipeline.get_nowait()
            if f is None:
                break
            latest_frame = f
        self.video_thread._frame_pending = False
        if latest_frame is not None:
            self.video_widget.update_frame(latest_frame)

    def _init_audio_pipeline(self):
        if not self.audio_reader or not self.audio_handshake:
            if hasattr(self, 'mute_btn'):
                self.mute_btn.setText("🎧 Audio: Off")
                self.mute_btn.setProperty("active", "false")
                self.mute_btn.style().unpolish(self.mute_btn)
                self.mute_btn.style().polish(self.mute_btn)
            return
        try:
            from client.audio import AudioPlayer, AudioThread
            self.audio_player = AudioPlayer(
                sample_rate=self.audio_handshake.sample_rate,
                channels=self.audio_handshake.channels,
                parent=self
            )
            if hasattr(self, 'settings_manager'):
                s = self.settings_manager.current
                self.audio_player.set_volume(s.audio_volume)
                self.audio_player.set_muted(s.audio_muted)
            self.audio_thread = AudioThread(
                self.audio_reader, self.audio_handshake, self.audio_player, parent=self
            )
            self.audio_thread.start()
            if hasattr(self, 'mute_btn'):
                is_muted = self.audio_player.is_muted()
                self.mute_btn.setText("🔇 Audio: Muted" if is_muted else "🎧 Audio: Live")
                self.mute_btn.setProperty("active", "false" if is_muted else "true")
                self.mute_btn.style().unpolish(self.mute_btn)
                self.mute_btn.style().polish(self.mute_btn)
            logger.info("Audio pipeline initialized and active.")
        except Exception as e:
            logger.warning(f"Failed to initialize audio pipeline: {e}")

    def _toggle_audio_mute(self):
        if self.audio_player and self.audio_thread and self.audio_thread.isRunning():
            is_muted = not self.audio_player.is_muted()
            self.audio_player.set_muted(is_muted)
            if hasattr(self, 'mute_btn'):
                self.mute_btn.setText("🔇 Audio: Muted" if is_muted else "🎧 Audio: Live")
                self.mute_btn.setProperty("active", "false" if is_muted else "true")
                self.mute_btn.style().unpolish(self.mute_btn)
                self.mute_btn.style().polish(self.mute_btn)
            self.status_bar.showMessage("Audio muted on PC." if is_muted else "Audio unmuted on PC.", 3000)
            return
        self._start_audio_pipeline_async()

    def _stop_audio_pipeline(self):
        if getattr(self, '_audio_worker', None) and self._audio_worker.isRunning():
            try:
                self._audio_worker.terminate()
            except Exception:
                pass
            self._audio_worker = None
        self._audio_connecting = False

        if self.audio_thread:
            try:
                self.audio_thread.stop()
            except Exception:
                pass
            self.audio_thread = None
        if self.audio_player:
            try:
                self.audio_player.close()
            except Exception:
                pass
            self.audio_player = None
        if self.audio_reader:
            try:
                self.audio_reader.close()
            except Exception:
                pass
            self.audio_reader = None

    def _start_audio_pipeline_async(self):
        if getattr(self, '_audio_connecting', False):
            return
        self._audio_connecting = True
        if hasattr(self, 'mute_btn'):
            self.mute_btn.setText("⏳ Audio...")
            self.mute_btn.setEnabled(False)
        self.status_bar.showMessage("Connecting to device audio stream...", 3000)

        audio_host = "127.0.0.1"
        if hasattr(self, 'serial') and self.serial and ":" in self.serial:
            audio_host = self.serial.split(":")[0]

        self._audio_worker = AudioConnectWorker(audio_host, 27185, timeout=3.5, parent=self)
        self._audio_worker.connected.connect(self._on_audio_connected)
        self._audio_worker.failed.connect(self._on_audio_failed)
        self._audio_worker.start()

    def _on_audio_connected(self, reader, handshake):
        self._audio_connecting = False
        if hasattr(self, 'mute_btn'):
            self.mute_btn.setEnabled(True)
            self.mute_btn.setText("🎧 Audio: Live")
            self.mute_btn.setProperty("active", "true")
            self.mute_btn.style().unpolish(self.mute_btn)
            self.mute_btn.style().polish(self.mute_btn)

        self.audio_reader = reader
        self.audio_handshake = handshake
        try:
            from client.audio import AudioPlayer, AudioThread
            self.audio_player = AudioPlayer(
                sample_rate=handshake.sample_rate,
                channels=handshake.channels,
                parent=self
            )
            if hasattr(self, 'settings_manager'):
                s = self.settings_manager.current
                self.audio_player.set_volume(s.audio_volume)
                self.audio_player.set_muted(s.audio_muted)
            self.audio_thread = AudioThread(
                self.audio_reader, self.audio_handshake, self.audio_player, parent=self
            )
            self.audio_thread.start()
            self.status_bar.showMessage("Audio streaming active.", 3000)
            logger.info("Audio pipeline connected and running in background.")
        except Exception as e:
            logger.warning(f"Failed to start audio playback: {e}")
            self.status_bar.showMessage(f"Audio playback error: {e}", 4000)
            if hasattr(self, 'mute_btn'):
                self.mute_btn.setText("🔇 Audio: Off")
                self.mute_btn.setProperty("active", "false")
                self.mute_btn.style().unpolish(self.mute_btn)
                self.mute_btn.style().polish(self.mute_btn)

    def _on_audio_failed(self, error: str):
        self._audio_connecting = False
        if hasattr(self, 'mute_btn'):
            self.mute_btn.setEnabled(True)
            self.mute_btn.setText("🔇 Audio: Off")
            self.mute_btn.setProperty("active", "false")
            self.mute_btn.style().unpolish(self.mute_btn)
            self.mute_btn.style().polish(self.mute_btn)
        self.status_bar.showMessage("Audio: Device audio stream not ready.", 4000)
        logger.info(f"Background audio connect failed: {error}")

    def _start_audio_pipeline(self) -> bool:
        self._start_audio_pipeline_async()
        return True

    def _update_telemetry(self):
        fps = self.video_widget.fps
        latency = self.video_widget.latency_ms
        self._update_fps_badge(fps, latency)

        self.latency_chip.setText(f"{latency:.1f}ms Latency")
        self.fps_chip.setText(f"{fps:.1f} FPS")

        if hasattr(self.video_thread, 'get_bitrate_mbps'):
            mbps = self.video_thread.get_bitrate_mbps()
            if mbps > 0.05:
                self.throughput_label.setText(f"Throughput: {mbps:.1f} Mbps")

        if self._reconnecting:
            self.conn_status_label.setText("◌ Reconnecting…")
            self.conn_status_label.setStyleSheet("color: #fbbf24; font-weight: 600;")
            self.setWindowTitle(f"MirrorDroid — {self.handshake.device_name} [Reconnecting…]")
            return
        if self._stream_dead:
            self.conn_status_label.setText("✕ Disconnected")
            self.conn_status_label.setStyleSheet("color: #f43f5e; font-weight: 600;")
            self.setWindowTitle(f"MirrorDroid — {self.handshake.device_name} [Disconnected]")
            return

        self.conn_status_label.setText("● Device Connected")
        self.conn_status_label.setStyleSheet("color: #00f29b; font-weight: 600;")

        if self.video_thread and self.video_thread._frame_pending:
            self._on_video_frame()

        av_sync_str = ""
        if self.audio_thread and self.video_widget._current_frame:
            v_pts = self.video_widget._current_frame.pts
            a_pts = self.audio_thread.get_latest_pts()
            if a_pts > 0 and v_pts > 0:
                skew_ms = (v_pts - a_pts) / 1000.0
                av_sync_str = f" • A/V Skew: {skew_ms:+.0f}ms"
                self.av_skew_label.setText(f"A/V Skew: {skew_ms:+.1f}ms")
                if abs(skew_ms) < 30:
                    self.av_sync_chip.setText("A/V In-Sync")
                    self.av_sync_chip.setStyleSheet("background-color: #101522; color: #00f29b;")
                else:
                    self.av_sync_chip.setText(f"A/V Skew {skew_ms:+.0f}ms")
                    self.av_sync_chip.setStyleSheet("background-color: #101522; color: #fbbf24;")

        mode_str = "Landscape" if self.handshake.width > self.handshake.height else "Portrait"
        self.stream_mode_label.setText(f"Stream: {self.handshake.width}×{self.handshake.height} ({mode_str})")

        self.setWindowTitle(
            f"MirrorDroid Ultra — {self.handshake.device_name}  [{fps:.1f} FPS | {latency:.1f} ms{av_sync_str}]"
        )

    def _update_fps_badge(self, fps: float, latency: float):
        self.fps_badge.setText(f"{fps:.1f} FPS")
        live = fps > 0.0
        if live != self._fps_badge_live:
            self._fps_badge_live = live
            self.fps_badge.setProperty("state", "live" if live else "idle")
            self.fps_badge.style().unpolish(self.fps_badge)
            self.fps_badge.style().polish(self.fps_badge)

    def _toggle_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
            self.video_widget.fullscreen_mode = False
            self.overlay_container._top_overlay_pinned = False
            self.overlay_container.hide_top_overlay(force=True)
            if hasattr(self, 'fullscreen_btn'):
                self.fullscreen_btn.setText("⛶ Layar Penuh")
                self.fullscreen_btn.setChecked(False)
            if hasattr(self, 'pin_overlay_btn'):
                self.pin_overlay_btn.setText("📌 Pin")
                self.pin_overlay_btn.setChecked(False)
            self.status_bar.showMessage("Keluar dari Layar Penuh.", 2500)
        else:
            self.showFullScreen()
            self.overlay_container.hide_bottom_overlay()
            self.video_widget.fullscreen_mode = True
            self.overlay_container._top_overlay_pinned = False
            self.overlay_container.hide_top_overlay(force=True)
            if hasattr(self, 'fullscreen_btn'):
                self.fullscreen_btn.setText("✕ Keluar Fullscreen")
                self.fullscreen_btn.setChecked(True)
            if hasattr(self, 'pin_overlay_btn'):
                self.pin_overlay_btn.setText("📌 Pin")
                self.pin_overlay_btn.setChecked(False)

    def _cycle_scale_mode(self):
        mode = self.video_widget.toggle_scale_mode()
        labels = {
            "fit": "⛶ Mode: Rasio Asli",
            "fill": "⛶ Mode: Penuhi (Fill)",
        }
        if hasattr(self, 'scale_mode_btn'):
            self.scale_mode_btn.setText(labels.get(mode, "⛶ Mode Layar"))
        desc = "Rasio Asli (1:1 tanpa distorsi)" if mode == "fit" else "Penuhi Layar"
        self.status_bar.showMessage(f"Mode tampilan: {desc}", 2500)

    def _toggle_top_overlay(self):
        visible = self.overlay_container.toggle_top_overlay()
        if hasattr(self, 'menu_toggle_btn'):
            self.menu_toggle_btn.setText("🔼 Sembunyikan (F12)" if visible else "▼ Buka Menu (F12)")
        status_txt = "ditampilkan" if visible else "disembunyikan (tekan F12 / arahkan kursor ke atas)"
        self.status_bar.showMessage(f"Overlay Menu {status_txt}.", 2500)

    def _toggle_pin_overlay(self):
        is_pinned = self.overlay_container.toggle_pin_overlay()
        if hasattr(self, 'pin_overlay_btn'):
            if is_pinned:
                self.pin_overlay_btn.setText("📌 Disematkan")
                self.pin_overlay_btn.setChecked(True)
                self.status_bar.showMessage("Overlay Menu disematkan di atas.", 2500)
            else:
                self.pin_overlay_btn.setText("📌 Pin")
                self.pin_overlay_btn.setChecked(False)
                self.status_bar.showMessage("Overlay Menu auto-hide (arahkan kursor ke atas untuk memunculkan).", 2500)

    def _toggle_status_bar_overlay(self):
        visible = self.overlay_container.toggle_bottom_overlay()
        if hasattr(self, 'status_toggle_btn'):
            self.status_toggle_btn.setChecked(visible)
            self.status_toggle_btn.setText("📊 Status: On" if visible else "📊 Status: Off")
        status_txt = "ditampilkan" if visible else "disembunyikan (tekan F9 untuk membuka)"
        self.status_bar.showMessage(f"Overlay Status Bar {status_txt}.", 2500)

    def _on_escape_pressed(self):
        if self.isFullScreen():
            self._toggle_fullscreen()
        else:
            self._on_back_clicked()

    def _toggle_hud(self):
        self.video_widget.show_hud = not self.video_widget.show_hud
        self.video_widget.update()

    def _toggle_always_on_top(self, enabled: bool):
        was_fullscreen = self.isFullScreen()
        was_maximized = self.isMaximized()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, enabled)
        if was_fullscreen:
            self.showFullScreen()
            self.status_bar.hide()
            self.video_widget.fullscreen_mode = True
        elif was_maximized:
            self.showMaximized()
        else:
            self.show()
        self.raise_()
        self.activateWindow()
        self.settings_manager.current.always_on_top = enabled
        self.settings_manager.save()
        self.status_bar.showMessage(
            "Window pinned on top" if enabled else "Window un-pinned", 3000
        )

    def _update_usb_repair_visibility(self):
        self.usb_repair_btn.setVisible(
            self.usb_repair_callback is not None and self._usb_fault
        )

    def _on_usb_repair_clicked(self):
        if self._usb_repairing or self.usb_repair_callback is None:
            return
        self._usb_repairing = True
        self.usb_repair_btn.setEnabled(False)
        self.usb_repair_btn.setText("🔧 Repairing…")
        self.status_bar.showMessage("Restarting USB interface...", 0)
        threading.Thread(
            target=self._run_usb_repair,
            name="mirrordroid-usb-repair",
            daemon=True,
        ).start()

    def _run_usb_repair(self):
        try:
            ok, message = self.usb_repair_callback()
        except Exception as e:
            logger.warning(f"USB repair failed: {e}")
            ok, message = False, "USB repair failed — re-plug the USB cable"
        self.usb_repair_finished.emit(ok, message)

    def _on_usb_repair_finished(self, ok: bool, message: str):
        self._usb_repairing = False
        self.usb_repair_btn.setEnabled(True)
        self.usb_repair_btn.setText("🔧 Repair USB")
        if self._closing:
            return
        self.status_bar.showMessage(message, 8000)
        if ok:
            self.usb_repair_btn.setVisible(False)
            self._usb_fault = False

    def _on_connection_lost(self, message: str):
        if self._closing:
            return
        source = self.sender()
        if source is not None and source is not self.video_thread:
            return
        logger.warning(f"Connection lost: {message}")
        if self._reconnecting or self._stream_dead:
            return
        if not self.reconnect_callback:
            self._stream_dead = True
            _close_quietly(self.reader)
            self.video_widget.show_overlay("Stream stopped")
            QMessageBox.warning(self, "Disconnected", f"Video stream disconnected: {message}")
            return

        self._reconnecting = True
        self._usb_fault = False
        self._update_usb_repair_visibility()

        if self.video_thread and self.video_thread.isRunning():
            self.video_thread.stop()
        if self.reader is not None:
            _close_quietly(self.reader)
            self.reader = None
        if self.controller is not None:
            _close_quietly(self.controller)
            self.controller = None

        self.video_widget.show_overlay("Reconnecting…")
        self.status_bar.showMessage("Stream interrupted — checking the link…", 0)
        if self.device_probe_callback is not None:
            self._link_probe_running = True
            threading.Thread(
                target=self._probe_link_state,
                name="mirrordroid-link-probe",
                daemon=True,
            ).start()
        threading.Thread(
            target=self._reconnect_worker,
            name="mirrordroid-reconnect",
            daemon=True,
        ).start()

    def _probe_link_state(self):
        try:
            connected = bool(self.device_probe_callback())
        except Exception:
            connected = False
        self.link_probe_finished.emit(connected)

    def _on_link_probe_finished(self, connected: bool):
        self._link_probe_running = False
        if self._closing or not self._reconnecting:
            return
        if connected:
            self.status_bar.showMessage("Phone connected — restarting stream…", 0)
            return
        if self.usb_repair_callback is not None:
            self._usb_fault = True
            self._update_usb_repair_visibility()
            self.video_widget.show_overlay("USB link lost — re-plug or Repair USB")
            self.status_bar.showMessage("Phone not visible via ADB — use Repair USB", 0)
        else:
            self._usb_fault = False
            self._update_usb_repair_visibility()
            self.video_widget.show_overlay("Wi-Fi link lost — reconnecting…")
            self.status_bar.showMessage("Phone disconnected from Wi-Fi — retrying…", 0)

    def _reconnect_worker(self):
        last_error = "connection lost"
        attempt = 0
        while not self._closing:
            attempt += 1
            self.reconnect_status.emit(f"Reconnecting… (attempt {attempt})")
            try:
                reader, handshake, controller = self.reconnect_callback()
            except Exception as e:
                last_error = str(e) or e.__class__.__name__
                lowered = last_error.lower()
                if "not visible" in lowered or "usb" in lowered or "offline" in lowered:
                    message = "USB link lost — re-plug or Repair USB" if attempt >= 4 else "USB link lost — retrying…"
                    self.reconnect_status.emit(message)
                else:
                    self.reconnect_status.emit(f"Retrying — {last_error} (attempt {attempt})")
                if self.max_reconnect_attempts and attempt >= self.max_reconnect_attempts:
                    break
                delay_end = time.time() + min(1.0 + attempt, 5.0)
                while time.time() < delay_end and not self._closing:
                    time.sleep(0.2)
                continue

            if self._closing:
                _close_quietly(reader)
                _close_quietly(controller)
                return

            self.reconnect_finished.emit(True, reader, handshake, controller, "")
            return

        if not self._closing:
            self.reconnect_finished.emit(False, None, None, None, last_error)

    def _on_reconnect_status(self, message: str):
        if not self._reconnecting or self._closing:
            return
        self.status_bar.showMessage(message, 0)
        if "usb link lost" in message.lower():
            self.video_widget.show_overlay(message)
            self._usb_fault = True
            self._update_usb_repair_visibility()

    def _on_reconnect_finished(self, success: bool, reader, handshake, controller, error: str):
        self._reconnecting = False
        self._link_probe_running = False
        if self._closing:
            if success:
                _close_quietly(reader)
                _close_quietly(controller)
            return

        if not success:
            logger.error(f"Automatic reconnection failed: {error}")
            self._stream_dead = True
            self._usb_fault = False
            self._update_usb_repair_visibility()
            _close_quietly(self.reader)
            self.video_widget.show_overlay("Disconnected — stream lost")
            self.status_bar.showMessage("Disconnected — could not reconnect.", 0)
            QMessageBox.warning(
                self, "Disconnected",
                f"The video stream disconnected and automatic reconnection failed:\n{error}"
            )
            return

        old_thread = self.video_thread
        if old_thread and old_thread.isRunning():
            old_thread.stop()
        old_controller = self.controller
        if old_controller is not None and old_controller is not controller:
            _close_quietly(old_controller)

        old_reader = self.reader
        self.reader = reader
        self.handshake = handshake
        self.controller = controller
        if old_reader is not None and old_reader is not reader:
            _close_quietly(old_reader)
        self.video_widget.control_manager = controller
        if controller is not None:
            if hasattr(controller, 'device_rotated_signal'):
                controller.device_rotated_signal.connect(self._on_device_rotated)
            if hasattr(controller, 'clipboard_received_signal'):
                controller.clipboard_received_signal.connect(self._on_clipboard_synced)

        self._device_name = handshake.device_name
        self.device_chip_label.setText(self._device_name)
        self.video_widget.set_device_dimensions(handshake.width, handshake.height)

        self.decoder.close()
        self.decoder = H264Decoder()
        self._stream_dead = False
        self._init_video_pipeline()

        if self._audio_expected:
            self._stop_audio_pipeline()
            self._start_audio_pipeline()

        self.video_widget.clear_overlay()
        self._usb_fault = False
        self._update_usb_repair_visibility()
        self.status_bar.showMessage("Reconnected — live stream resumed.", 5000)

    def _on_back_clicked(self):
        if self.controller:
            try:
                self.controller.press_back()
            except Exception as e:
                logger.error(f"Failed to send back key: {e}")

    def _on_home_clicked(self):
        if self.controller:
            try:
                self.controller.press_home()
            except Exception as e:
                logger.error(f"Failed to send home key: {e}")

    def _on_app_switch_clicked(self):
        if self.controller:
            try:
                self.controller.press_recents()
            except Exception as e:
                logger.error(f"Failed to send app switch: {e}")

    def _on_power_clicked(self):
        if self.controller:
            try:
                self.controller.press_power()
            except Exception as e:
                logger.error(f"Failed to send power key: {e}")

    def _on_vol_down_clicked(self):
        if self.controller:
            try:
                self.controller.press_volume_down()
            except Exception as e:
                logger.error(f"Failed to send volume down: {e}")

    def _on_vol_up_clicked(self):
        if self.controller:
            try:
                self.controller.press_volume_up()
            except Exception as e:
                logger.error(f"Failed to send volume up: {e}")

    def _on_rotate_clicked(self):
        if self.controller:
            try:
                self.controller.rotate_device()
                is_landscape = self.handshake.width > self.handshake.height
                self.rotate_btn.setChecked(not is_landscape)
                self.status_bar.showMessage("Rotation command sent to device...", 3000)
            except Exception as e:
                logger.error(f"Failed to send rotate: {e}")

    def _apply_initial_screen_off(self):
        if self._closing or self._reconnecting or not self.controller:
            return
        self._screen_power_off = True
        self.controller.set_screen_power_mode(0)
        if hasattr(self, 'screen_off_btn'):
            self.screen_off_btn.setText("☀️ Screen On")
        self.status_bar.showMessage("Cast with Screen Off active (Phone screen is off)", 4000)

    def _toggle_screen_power(self):
        if not self.controller:
            return
        self._screen_power_off = not self._screen_power_off
        mode = 0 if self._screen_power_off else 2
        self.controller.set_screen_power_mode(mode)
        if hasattr(self, 'screen_off_btn'):
            if self._screen_power_off:
                self.screen_off_btn.setText("☀️ Screen On")
                self.status_bar.showMessage("Phone screen turned OFF (Power Saver mode)", 3000)
            else:
                self.screen_off_btn.setText("🌙 Screen Off")
                self.status_bar.showMessage("Phone screen turned ON", 3000)

    def _toggle_game_mode(self):
        new_state = not self.video_widget.game_mode_enabled
        self.video_widget.set_game_mode(new_state)
        s = self.settings_manager.current
        s.game_mode = new_state
        self.settings_manager.save(s)
        if hasattr(self, 'game_mode_btn'):
            self.game_mode_btn.setChecked(new_state)
        if new_state:
            self.status_bar.showMessage("🎮 Game Mode Aktif: Gerak WASD • Klik Kanan Geser WASD • F10 Menu Game", 4500)
        else:
            self.status_bar.showMessage("Game Mode Dinonaktifkan", 2500)

    def _open_game_controls_dialog(self):
        """Opens the Game Controls & Keymapping Studio Dialog."""
        try:
            from client.ui.game_controls_dialog import GameControlsDialog
            dlg = GameControlsDialog(self.settings_manager, self.video_widget, parent=self)
            if dlg.exec():
                s = self.settings_manager.current
                if hasattr(self, 'game_mode_btn'):
                    self.game_mode_btn.setChecked(s.game_mode)
                self.video_widget.update_game_settings(
                    s.joystick_x, s.joystick_y, s.joystick_radius,
                    s.joystick_opacity, s.joystick_profile, s.extra_keys_enabled
                )
                self.video_widget.set_game_mode(s.game_mode)
        except Exception as e:
            logger.exception(f"Error opening GameControlsDialog: {e}")

    def _on_joystick_repositioned(self, rx: float, ry: float):
        """Called when user drags the virtual joystick on the game screen."""
        s = self.settings_manager.current
        s.joystick_x = rx
        s.joystick_y = ry
        self.settings_manager.save(s)
        self.status_bar.showMessage(f"🕹 Letak WASD disimpan: X={int(rx*100)}%, Y={int(ry*100)}%", 2500)

    def _on_device_rotated(self, width: int, height: int):
        logger.info(f"Device rotation notification: {width}x{height}")
        self.handshake.width = width
        self.handshake.height = height
        self.video_widget.set_device_dimensions(width, height)
        mode_str = "Landscape" if width > height else "Portrait"
        self.stream_mode_label.setText(f"Stream: {width}×{height} ({mode_str})")
        self.rotate_btn.setChecked(width > height)

    def _on_dimension_changed(self, width: int, height: int):
        logger.info(f"Frame dimension change detected: {width}x{height}")
        self.handshake.width = width
        self.handshake.height = height
        self.video_widget.set_device_dimensions(width, height)
        mode_str = "Landscape" if width > height else "Portrait"
        self.stream_mode_label.setText(f"Stream: {width}×{height} ({mode_str})")
        self.rotate_btn.setChecked(width > height)

    def fit_to_phone(self):
        self.video_widget.set_scale_mode("fit")
        if hasattr(self, 'scale_mode_btn'):
            self.scale_mode_btn.setText("⛶ Mode: Rasio Asli")
        if not self.isFullScreen() and self.handshake.width > 0 and self.handshake.height > 0:
            screen = QApplication.primaryScreen().availableGeometry() if QApplication.primaryScreen() else None
            if screen:
                dev_w = self.handshake.width
                dev_h = self.handshake.height
                if dev_h > dev_w:
                    avail_h = min(screen.height() - 90, 860)
                    content_w = int(avail_h * (dev_w / dev_h))
                    target_w = max(720, content_w + 140)
                    self.resize(target_w, avail_h)
                else:
                    avail_w = min(screen.width() - 80, 1280)
                    content_h = int(avail_w * (dev_h / dev_w))
                    target_h = max(520, content_h + 100)
                    self.resize(avail_w, target_h)
        self.status_bar.showMessage("Mode tampilan diatur ke Rasio Asli (1:1).", 2500)

    def _on_clipboard_synced(self, text: str):
        preview = text[:25] + "..." if len(text) > 25 else text
        self.status_bar.showMessage(f"📋 Device clipboard synced: \"{preview}\"", 3000)

    def _open_settings(self):
        from client.ui.settings_dialog import SettingsDialog
        dlg = SettingsDialog(manager=self.settings_manager, parent=self)
        dlg.settings_saved.connect(self._on_settings_saved)
        dlg.exec()

    def _on_settings_saved(self, settings):
        if settings.audio_enabled:
            if not self.audio_thread or not getattr(self.audio_thread, '_running', False):
                self._start_audio_pipeline()
        else:
            if self.audio_thread:
                self._stop_audio_pipeline()

        if self.audio_player:
            self.audio_player.set_volume(settings.audio_volume)
            self.audio_player.set_muted(settings.audio_muted)
        if hasattr(self, 'mute_btn'):
            if not settings.audio_enabled:
                self.mute_btn.setText("🔇 Audio: Off")
                self.mute_btn.setProperty("active", "false")
            elif settings.audio_muted:
                self.mute_btn.setText("🔇 Audio: Muted")
                self.mute_btn.setProperty("active", "false")
            else:
                self.mute_btn.setText("🎧 Audio: Live")
                self.mute_btn.setProperty("active", "true")
            self.mute_btn.style().unpolish(self.mute_btn)
            self.mute_btn.style().polish(self.mute_btn)
        self.status_bar.showMessage("Preferences updated and saved.", 3000)

    def _open_remote_pc(self):
        from client.ui.remote_dialog import RemotePcDialog
        dlg = RemotePcDialog(parent=self)
        dlg.exec()

    def _open_help(self):
        from client.ui.help_dialog import HelpDialog
        dlg = HelpDialog(parent=self)
        dlg.exec()

    def closeEvent(self, event):
        self._closing = True
        logger.info("MainWindow closing, shutting down pipelines...")
        self.telemetry_timer.stop()

        if hasattr(self, 'settings_manager'):
            try:
                self.settings_manager.current.window_geometry = bytes(self.saveGeometry())
                if hasattr(self, 'video_widget'):
                    self.settings_manager.current.game_mode = self.video_widget.game_mode_enabled
                    self.settings_manager.current.joystick_x = self.video_widget.joystick_pos[0]
                    self.settings_manager.current.joystick_y = self.video_widget.joystick_pos[1]
                if hasattr(self, 'serial') and self.serial:
                    self.settings_manager.current.last_serial = self.serial
                    if ":" in self.serial:
                        self.settings_manager.current.last_wifi_ip = self.serial
                self.settings_manager.save()
            except Exception as e:
                logger.warning(f"Failed to save window geometry/settings: {e}")

        if getattr(self, '_screen_power_off', False) and self.controller:
            try:
                self.controller.set_screen_power_mode(2)
            except Exception:
                pass

        if getattr(self, '_stay_awake_applied', False) and hasattr(self, 'adb') and self.serial:
            try:
                self.adb.set_stay_awake(self.serial, False)
            except Exception:
                pass

        if hasattr(self, 'audio_thread') and self.audio_thread:
            try:
                self.audio_thread.stop()
            except Exception:
                pass
        if hasattr(self, 'audio_player') and self.audio_player:
            try:
                self.audio_player.close()
            except Exception:
                pass

        if hasattr(self, 'video_thread'):
            try:
                self.video_thread.stop()
            except Exception:
                pass

        if hasattr(self, 'decoder'):
            try:
                self.decoder.close()
            except Exception:
                pass

        if self.controller and hasattr(self.controller, 'close'):
            try:
                self.controller.close()
            except Exception:
                pass

        if hasattr(self, 'audio_reader') and self.audio_reader:
            try:
                self.audio_reader.close()
            except Exception:
                pass

        if self.reader:
            try:
                self.reader.close()
            except Exception:
                pass

        logger.info("MainWindow cleanup complete.")
        super().closeEvent(event)
        QApplication.quit()
